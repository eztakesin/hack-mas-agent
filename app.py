#!/usr/bin/env python3
"""Snowglobe — a personal chief-of-staff agent that lives on a Fly.io Sprite.

Built for Fly.io Hack-mas 2026 (Dec 26, 2026 – Jan 1, 2027).

Design rules that matter for the contest:
  * It runs as one zero-dependency Python process on a Sprite, so the
    Sprite's persistent disk *is* the agent's memory (data/state.json).
  * It uses Sprites connectors (GitHub + OpenRouter). The agent discovers
    them with `sprite-env connectors find <provider> --json` and calls the
    gateway URL with NO Authorization header — the gateway attaches the
    credential, which never enters the Sprite. This file never reads a
    provider API key from the environment.
  * If no connector is connected yet, it still works: a deterministic
    briefing engine prioritises deadlines, and the UI shows the exact
    next step to connect each connector instead of pretending.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT = Path(__file__).resolve().parent
DATA_FILE = Path(os.environ.get("SNOWGLOBE_DATA", ROOT / "data" / "state.json"))
PORT = int(os.environ.get("PORT", "8080"))
MODEL = os.environ.get("OPENROUTER_MODEL", "openai/gpt-4o-mini")
WRITE_TOKEN = os.environ.get("SNOWGLOBE_TOKEN", "")

_lock = threading.Lock()
_connector_cache: dict[str, tuple[float, dict]] = {}

SEED = {
    "profile": {
        "display_name": "Dawei",
        "home_tz": "Asia/Bangkok",
        "current_tz": "Asia/Kathmandu",
        "focus": ["ship products", "remote Rust/full-stack work", "hackathons"],
        "rule": "Fully remote only. Decide routine trade-offs, escalate only codes, ID checks, money and scarce slots.",
    },
    "tasks": [
        {
            "id": "hackmas-submit",
            "title": "Submit Hack-mas entry (code + demo link + description)",
            "due": "2027-01-01T23:59:00-08:00",
            "kind": "deadline",
            "done": False,
            "note": "Share the demo on X/Bluesky/LinkedIn/Reddit and tag @flydotio first.",
        },
        {
            "id": "connect-connectors",
            "title": "Connect GitHub + OpenRouter connectors and grant this Sprite access",
            "due": "2026-12-27T18:00:00+05:45",
            "kind": "setup",
            "done": False,
            "note": "Dashboard -> organization -> Connectors. Keys stay off the Sprite.",
        },
        {
            "id": "record-demo",
            "title": "Record a 60-second demo of the briefing + GitHub pulse",
            "due": "2026-12-31T18:00:00+05:45",
            "kind": "demo",
            "done": False,
            "note": "Show: connector status, ask the agent, add a deadline, restart persistence.",
        },
    ],
    "log": [],
}


# ---------------------------------------------------------------- store
def load_state() -> dict:
    if DATA_FILE.exists():
        try:
            state = json.loads(DATA_FILE.read_text())
            if isinstance(state, dict) and "tasks" in state:
                return state
        except (ValueError, OSError):
            pass
    return json.loads(json.dumps(SEED))


def save_state(state: dict) -> None:
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = DATA_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False))
    tmp.replace(DATA_FILE)


# ---------------------------------------------------------------- time
def parse_due(value: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def fmt_in(dt: datetime, tz_name: str) -> str:
    try:
        return dt.astimezone(ZoneInfo(tz_name)).strftime("%a %b %d %H:%M %Z")
    except (ZoneInfoNotFoundError, ValueError):
        return dt.astimezone(timezone.utc).strftime("%a %b %d %H:%M UTC")


# ---------------------------------------------------------------- connectors
def discover_connector(provider: str, runner=subprocess.run) -> dict:
    """Ask the Sprite which connectors it may use. Never sees a credential."""
    env_url = os.environ.get(f"GATEWAY_{provider.upper()}_URL", "").rstrip("/")
    if env_url:  # explicit gateway URL (still not a credential)
        return {"provider": provider, "match": "connected", "gateway_base_url": env_url,
                "next_step": "Using gateway URL from environment."}
    cached = _connector_cache.get(provider)
    if cached and time.time() - cached[0] < 60:
        return cached[1]
    result: dict = {"provider": provider, "match": "unavailable", "gateway_base_url": "",
                    "next_step": "sprite-env not found — this process is probably not on a Sprite yet."}
    try:
        proc = runner(["sprite-env", "connectors", "find", provider, "--json"],
                      capture_output=True, text=True, timeout=10)
        payload = json.loads(proc.stdout or "{}")
        connector = payload.get("connector") or {}
        result = {
            "provider": provider,
            "match": payload.get("match", "none"),
            "gateway_base_url": (connector.get("gateway_base_url") or "").rstrip("/"),
            "next_step": str(payload.get("next_step") or "")[:400],
            "usage_snippet": str(connector.get("usage_snippet") or "")[:400],
        }
    except FileNotFoundError:
        pass
    except Exception as exc:  # malformed JSON, timeout, non-zero exit, ...
        result["next_step"] = f"Connector discovery failed: {type(exc).__name__}. " \
                              "Check `sprite-env connectors list` inside the Sprite."
    _connector_cache[provider] = (time.time(), result)
    return result


def public_connector(info: dict) -> dict:
    """What the UI may see: status + next step, never the connection id."""
    url = info.get("gateway_base_url", "")
    host = urllib.parse.urlparse(url).netloc if url else ""
    return {"provider": info["provider"], "match": info["match"],
            "gateway_host": host, "next_step": info.get("next_step", "")}


def gateway_json(info: dict, path: str, payload: dict | None = None, opener=urllib.request.urlopen) -> dict:
    """Call a provider through the Sprites gateway. No Authorization header:
    the gateway identifies this Sprite and attaches the stored credential."""
    url = info["gateway_base_url"] + path
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": "snowglobe-hackmas-agent",
    }, method="POST" if payload is not None else "GET")
    with opener(req, timeout=30) as resp:
        return json.loads(resp.read().decode())


def github_pulse(info: dict | None = None) -> dict:
    info = info or discover_connector("github")
    if info["match"] != "connected" or not info["gateway_base_url"]:
        return {"connected": False, "match": info["match"], "next_step": info.get("next_step", "")}
    try:
        user = gateway_json(info, "/user")
        repos = gateway_json(info, "/user/repos?sort=updated&per_page=8&type=owner")
        now = datetime.now(timezone.utc)
        rows = []
        for repo in repos if isinstance(repos, list) else []:
            pushed = parse_due(repo.get("pushed_at", "")) or now
            rows.append({
                "name": repo.get("full_name", ""),
                "url": repo.get("html_url", ""),
                "open_issues": repo.get("open_issues_count", 0),
                "days_since_push": max(0, (now - pushed).days),
                "private": bool(repo.get("private")),
            })
        return {"connected": True, "login": user.get("login", ""), "repos": rows,
                "open_issues_total": sum(r["open_issues"] for r in rows),
                "stale": [r["name"] for r in rows if r["days_since_push"] >= 14]}
    except Exception as exc:
        return {"connected": False, "match": "error",
                "next_step": f"GitHub gateway call failed ({type(exc).__name__}). "
                             "Check the connector's access policy and allowed endpoints."}


# ---------------------------------------------------------------- agent brain
def briefing(state: dict, github: dict | None = None, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    profile = state.get("profile", {})
    open_tasks = [t for t in state.get("tasks", []) if not t.get("done")]
    scored = []
    for task in open_tasks:
        due = parse_due(task.get("due", ""))
        hours = (due - now).total_seconds() / 3600 if due else 10_000
        scored.append({**task, "hours_left": round(hours, 1),
                       "due_local": fmt_in(due, profile.get("current_tz", "UTC")) if due else "no date",
                       "due_home": fmt_in(due, profile.get("home_tz", "UTC")) if due else ""})
    scored.sort(key=lambda t: t["hours_left"])
    overdue = [t for t in scored if t["hours_left"] < 0]
    soon = [t for t in scored if 0 <= t["hours_left"] <= 72]
    lines = []
    name = profile.get("display_name", "there")
    lines.append(f"Morning, {name}. It is {fmt_in(now, profile.get('current_tz','UTC'))} "
                 f"where you are, {fmt_in(now, profile.get('home_tz','UTC'))} at home base.")
    if overdue:
        lines.append("OVERDUE: " + "; ".join(t["title"] for t in overdue) + ".")
    if soon:
        lines.append("Due within 72h: " + "; ".join(
            f"{t['title']} ({t['due_local']})" for t in soon) + ".")
    if scored and not overdue:
        nxt = scored[0]
        lines.append(f"Next move: {nxt['title']} — due {nxt['due_local']} "
                     f"({nxt['hours_left']}h left). {nxt.get('note','')}".strip())
    if not scored:
        lines.append("No open deadlines. Add one and I will watch it from this Sprite.")
    if github and github.get("connected"):
        lines.append(f"GitHub pulse ({github.get('login','')}): "
                     f"{github.get('open_issues_total',0)} open issues across "
                     f"{len(github.get('repos',[]))} recently-updated repos"
                     + (f"; stale: {', '.join(github['stale'])}." if github.get("stale") else "."))
    elif github:
        lines.append("GitHub connector is not connected yet, so I cannot see your repos. "
                     + (github.get("next_step") or ""))
    return {"generated_at": now.isoformat(), "lines": lines, "tasks": scored,
            "overdue": len(overdue), "due_72h": len(soon)}


def deterministic_answer(question: str, brief: dict, github: dict) -> str:
    q = question.lower()
    if any(w in q for w in ("github", "repo", "issue", "pr ")):
        if github.get("connected"):
            top = ", ".join(f"{r['name']} ({r['open_issues']} open, pushed {r['days_since_push']}d ago)"
                            for r in github.get("repos", [])[:5])
            return f"Through the GitHub connector I can see: {top or 'no repos'}."
        return ("I cannot see GitHub yet — the connector is "
                f"'{github.get('match','unavailable')}'. {github.get('next_step','')}")
    if any(w in q for w in ("next", "first", "priorit", "today", "do")):
        return " ".join(brief["lines"])
    if any(w in q for w in ("deadline", "due", "when")):
        if not brief["tasks"]:
            return "No open deadlines on my list."
        return "Deadlines, soonest first: " + "; ".join(
            f"{t['title']} — {t['due_local']} ({t['hours_left']}h)" for t in brief["tasks"])
    return ("I am Snowglobe, your chief of staff on this Sprite. Ask me what to do next, "
            "what is due, or how GitHub looks. Connect the OpenRouter connector and I "
            "will answer free-form questions with a model instead of rules. "
            + " ".join(brief["lines"][:2]))


def ask_agent(question: str, state: dict) -> dict:
    github = github_pulse()
    brief = briefing(state, github)
    info = discover_connector("openrouter")
    if info["match"] == "connected" and info["gateway_base_url"]:
        base = info["gateway_base_url"]
        path = "/chat/completions" if base.endswith("/v1") else "/v1/chat/completions"
        context = {
            "profile": state.get("profile", {}),
            "briefing": brief["lines"],
            "tasks": [{k: t.get(k) for k in ("title", "due_local", "hours_left", "note")}
                      for t in brief["tasks"]],
            "github": github if github.get("connected") else {"connected": False},
        }
        try:
            resp = gateway_json(info, path, {
                "model": MODEL, "max_tokens": 350, "temperature": 0.4,
                "messages": [
                    {"role": "system", "content":
                     "You are Snowglobe, a concise personal chief-of-staff agent living on a "
                     "Fly.io Sprite. Answer from the JSON context only; never invent deadlines, "
                     "repos or messages. Give one concrete next action. Keep it under 150 words."},
                    {"role": "user", "content": json.dumps(context) + "\n\nQuestion: " + question},
                ]})
            text = resp["choices"][0]["message"]["content"].strip()
            return {"answer": text, "engine": f"openrouter-connector:{MODEL}", "briefing": brief}
        except Exception as exc:
            return {"answer": deterministic_answer(question, brief, github)
                    + f"\n\n(OpenRouter gateway call failed: {type(exc).__name__}; "
                      "answered with the local rules engine instead.)",
                    "engine": "rules-fallback", "briefing": brief}
    return {"answer": deterministic_answer(question, brief, github),
            "engine": "rules (OpenRouter connector not connected)", "briefing": brief}


# ---------------------------------------------------------------- http
class Handler(BaseHTTPRequestHandler):
    server_version = "Snowglobe/1.0"

    def log_message(self, fmt, *args):  # keep Sprite logs readable
        print(f"{self.address_string()} {fmt % args}", flush=True)

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json")

    def _body(self) -> dict:
        try:
            return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        except (ValueError, TypeError):
            return {}

    def _may_write(self) -> bool:
        return not WRITE_TOKEN or self.headers.get("X-Snowglobe-Token") == WRITE_TOKEN

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/":
            return self._send(200, UI.encode(), "text/html; charset=utf-8")
        if path == "/api/health":
            return self._json(200, {"ok": True, "agent": "snowglobe",
                                    "on_sprite": bool(os.environ.get("SPRITE_NAME"))
                                    or Path("/.fly").exists(),
                                    "time_utc": datetime.now(timezone.utc).isoformat()})
        if path == "/api/connectors":
            return self._json(200, [public_connector(discover_connector(p))
                                    for p in ("github", "openrouter")])
        if path == "/api/github":
            return self._json(200, github_pulse())
        if path in ("/api/briefing", "/api/state"):
            with _lock:
                state = load_state()
            github = github_pulse()
            out = {"profile": state.get("profile", {}), "briefing": briefing(state, github),
                   "github": github,
                   "connectors": [public_connector(discover_connector(p))
                                  for p in ("github", "openrouter")]}
            return self._json(200, out)
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        body = self._body()
        if path == "/api/ask":
            question = str(body.get("question", "")).strip()[:1000]
            if not question:
                return self._json(400, {"error": "question is required"})
            with _lock:
                state = load_state()
                state.setdefault("log", []).append(
                    {"at": datetime.now(timezone.utc).isoformat(), "q": question})
                state["log"] = state["log"][-50:]
                save_state(state)
            return self._json(200, ask_agent(question, state))
        if not self._may_write():
            return self._json(403, {"error": "write token required (X-Snowglobe-Token)"})
        with _lock:
            state = load_state()
            if path == "/api/tasks":
                title = str(body.get("title", "")).strip()[:200]
                due = str(body.get("due", "")).strip()
                if not title or parse_due(due) is None:
                    return self._json(400, {"error": "title and ISO-8601 due are required"})
                task = {"id": uuid.uuid4().hex[:8], "title": title, "due": due,
                        "kind": str(body.get("kind", "task"))[:30], "done": False,
                        "note": str(body.get("note", ""))[:300]}
                state["tasks"].append(task)
                save_state(state)
                return self._json(201, task)
            if path == "/api/tasks/done":
                for task in state["tasks"]:
                    if task["id"] == body.get("id"):
                        task["done"] = bool(body.get("done", True))
                        save_state(state)
                        return self._json(200, task)
                return self._json(404, {"error": "task not found"})
            if path == "/api/profile":
                for key in ("display_name", "home_tz", "current_tz", "rule"):
                    if isinstance(body.get(key), str) and body[key].strip():
                        state["profile"][key] = body[key].strip()[:200]
                save_state(state)
                return self._json(200, state["profile"])
        return self._json(404, {"error": "not found"})


UI = r"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Snowglobe — chief of staff in an ugly sweater</title>
<style>
:root{--red:#a41623;--green:#14532d;--cream:#fff7e0;--ink:#241a12}
*{box-sizing:border-box}body{margin:0;font-family:Georgia,serif;color:var(--ink);
background:repeating-linear-gradient(0deg,#7f1d1d 0 46px,#14532d 46px 92px,#fff7e0 92px 100px)}
.wrap{max-width:980px;margin:0 auto;padding:18px}
.sweater{background:var(--cream);border:6px dashed var(--red);border-radius:22px;padding:22px;
box-shadow:0 18px 50px rgba(0,0,0,.45)}
.lights{font-size:22px;letter-spacing:8px;text-align:center;animation:blink 1.2s steps(2) infinite}
@keyframes blink{50%{opacity:.35}}
h1{margin:.2em 0;font-size:clamp(30px,6vw,54px);text-align:center}
.sub{text-align:center;font-style:italic}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:14px;margin-top:16px}
.card{background:#fff;border:3px solid var(--green);border-radius:14px;padding:14px}
.card h2{margin-top:0;color:var(--red)}
.badge{display:inline-block;padding:2px 9px;border-radius:99px;background:#ddd;font-size:13px}
.ok{background:#bbf7d0}.warn{background:#fde68a}
li{margin:.45em 0}small{color:#555}
input,button,textarea{font:inherit;padding:9px;border-radius:9px;border:2px solid var(--green)}
button{background:var(--red);color:#fff;cursor:pointer;border-color:var(--red)}
.row{display:flex;gap:8px;flex-wrap:wrap}.row>*{flex:1}
#answer{white-space:pre-wrap;background:#fffbeb;border-left:6px solid var(--red);padding:12px}
footer{text-align:center;color:#fff;text-shadow:0 1px 3px #000;padding:14px}
</style></head><body><div class="wrap"><main class="sweater">
<div class="lights">🔴🟢🟡🔵🟣🟢🔴🟡🔵🟢</div>
<h1>🎄 Snowglobe 🎄</h1>
<p class="sub">Your personal chief of staff, living on a Fly.io Sprite and wearing
the ugliest sweater at Hack-mas. Deadlines in your two timezones, a GitHub pulse
through a Sprites connector, and answers through OpenRouter — with every key
staying <b>off</b> the Sprite.</p>
<section class="card"><h2>☕ Morning briefing</h2><div id="brief">Waking the Sprite…</div></section>
<div class="grid">
<section class="card"><h2>🔌 Connectors</h2><div id="conn">Checking…</div>
<p><small>Discovery: <code>sprite-env connectors find &lt;provider&gt; --json</code>.
Gateway calls carry no Authorization header; Fly attaches the credential.</small></p></section>
<section class="card"><h2>🐙 GitHub pulse</h2><div id="gh">Checking…</div></section>
<section class="card"><h2>🧶 Deadlines I am watching</h2><ul id="tasks"></ul>
<form id="add"><div class="row"><input name="title" placeholder="New deadline…" required>
<input name="due" type="datetime-local" required></div>
<p><button>Add to my list</button></p></form></section>
</div>
<section class="card"><h2>💬 Ask Snowglobe</h2>
<form id="ask"><div class="row"><input name="q" placeholder="What should I do next? / How does GitHub look?" required>
<button style="flex:0 0 110px">Ask</button></div></form>
<p id="answer">Try: “What should I do next?”</p><small id="engine"></small></section>
</main><footer>Built during Fly.io Hack-mas 2026 · runs on a Sprite · memory persists on its disk</footer></div>
<script>
const $=id=>document.getElementById(id), esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
async function load(){
 const d=await (await fetch('/api/briefing')).json();
 $('brief').innerHTML=d.briefing.lines.map(l=>'<p>'+esc(l)+'</p>').join('');
 $('conn').innerHTML=d.connectors.map(c=>'<p><b>'+esc(c.provider)+'</b> <span class="badge '+(c.match==='connected'?'ok':'warn')+'">'+esc(c.match)+'</span><br><small>'+esc(c.next_step||c.gateway_host)+'</small></p>').join('');
 $('gh').innerHTML=d.github.connected?('<p>Signed in as <b>'+esc(d.github.login)+'</b> via connector · '+d.github.open_issues_total+' open issues</p><ul>'+
   d.github.repos.map(r=>'<li><a href="'+esc(r.url)+'">'+esc(r.name)+'</a> <small>'+r.open_issues+' open · pushed '+r.days_since_push+'d ago</small></li>').join('')+'</ul>')
  :'<p>Not connected yet.</p><small>'+esc(d.github.next_step)+'</small>';
 $('tasks').innerHTML=d.briefing.tasks.map(t=>'<li><b>'+esc(t.title)+'</b><br><small>'+esc(t.due_local)+' · '+t.hours_left+'h left</small> '+
   '<button data-done="'+esc(t.id)+'">Done</button></li>').join('')||'<li>All clear 🎉</li>';
 document.querySelectorAll('[data-done]').forEach(b=>b.onclick=async()=>{
   await fetch('/api/tasks/done',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:b.dataset.done})});load();});
}
$('ask').onsubmit=async e=>{e.preventDefault();$('answer').textContent='Thinking…';
 const r=await (await fetch('/api/ask',{method:'POST',headers:{'Content-Type':'application/json'},
 body:JSON.stringify({question:e.target.q.value})})).json();
 $('answer').textContent=r.answer;$('engine').textContent='Engine: '+r.engine;};
$('add').onsubmit=async e=>{e.preventDefault();const f=e.target;
 const due=new Date(f.due.value).toISOString();
 const r=await fetch('/api/tasks',{method:'POST',headers:{'Content-Type':'application/json'},
 body:JSON.stringify({title:f.title.value,due})});
 if(!r.ok)alert((await r.json()).error);f.reset();load();};
load();
</script></body></html>"""


def main() -> None:
    with _lock:
        save_state(load_state())  # materialise seed on the Sprite's disk
    print(f"Snowglobe listening on 0.0.0.0:{PORT} (data: {DATA_FILE})", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
