# 🎄 Snowglobe — a chief of staff in an ugly sweater

A personal agent that **lives on a Fly.io Sprite**, built during
[Fly.io Hack-mas 2026](https://fly.io/hackmas/) (Dec 26, 2026 – Jan 1, 2027).

Snowglobe is a chief of staff for a nomad builder: it watches deadlines in two
timezones at once (home base + wherever you currently are), gives a morning
briefing with one concrete next move, shows a GitHub pulse (recent repos, open
issues, stale projects), and answers questions. Its memory is a JSON file on
the Sprite's persistent disk, so it survives sleeps and restarts.

![status](https://img.shields.io/badge/runs%20on-Fly.io%20Sprites-7c3aed)

## Connectors (the Hack-mas requirement)

Snowglobe uses **two Sprites connectors**, and never holds a credential:

| Connector | What it does here |
|---|---|
| **GitHub** (OAuth) | `GET /user`, `GET /user/repos?sort=updated` through the gateway |
| **OpenRouter** (managed or BYOK) | Free-form Q&A over your briefing/tasks/GitHub context |

How it works, per the [Sprites connectors docs](https://docs.fly.io/sprites/concepts/connectors):

1. The agent discovers what it may use:
   `sprite-env connectors find github --json` (same for `openrouter`).
2. If `match` is `connected`, it calls `connector.gateway_base_url + path`
   with **no `Authorization` header** — the Sprites gateway identifies the
   Sprite, checks the access policy, and attaches the stored credential.
3. If a connector is `available`/`restricted`, the UI shows the exact
   `next_step` from discovery instead of failing silently, and a deterministic
   rules engine answers in the meantime. No fake data, ever.

The codebase contains no provider API key and never reads one from the
environment — there is a unit test that enforces this.

## Run it on a Sprite

Prerequisites: a Fly.io account, `flyctl` ≥ 0.5.34 (`fly version`), and the
GitHub + OpenRouter connectors added in the dashboard
(organization → **Connectors** → Add connection), granted to this Sprite
by name prefix `snowglobe` or a label.

```bash
fly auth login
./scripts/deploy-sprite.sh dawei-jiang snowglobe
fly sprites url -o dawei-jiang snowglobe
```

The script creates the Sprite (skipping the console), clones this repo inside
it, registers an `http` service on port 8080 running `python3 app.py`, and
prints the connector status from inside the Sprite. Make the page public from
the dashboard / service settings when you are ready to share the demo.

> Zero dependencies: Python 3.11+ standard library only. That is deliberate —
> the Sprite base image already has everything, and there is nothing to
> supply-chain-audit in a one-week hackathon.

## Run it locally (no Sprite)

```bash
python3 app.py            # http://localhost:8080
python3 -m unittest discover -s tests -v
```

Locally there is no `sprite-env`, so connectors report `unavailable` and the
rules engine answers. To point at a gateway explicitly (URL only, still no
key): `GATEWAY_GITHUB_URL=… GATEWAY_OPENROUTER_URL=… python3 app.py`.

## API

| Route | What |
|---|---|
| `GET /` | Ugly-sweater UI |
| `GET /api/health` | Liveness + whether we are on a Sprite |
| `GET /api/briefing` | Profile, briefing, GitHub pulse, connector status |
| `GET /api/connectors` | Connector status (connection ids never exposed) |
| `GET /api/github` | GitHub pulse via the connector |
| `POST /api/ask` | `{"question": "…"}` → OpenRouter if connected, else rules |
| `POST /api/tasks` | `{"title": "…", "due": "2027-01-01T23:59:00-08:00", "note": "…"}` |
| `POST /api/tasks/done` | `{"id": "…"}` |
| `POST /api/profile` | Update name / timezones / standing rule |

Set `SNOWGLOBE_TOKEN` to require an `X-Snowglobe-Token` header for writes
before making the Sprite URL public. `OPENROUTER_MODEL` overrides the model
(default `openai/gpt-4o-mini`, capped at 350 output tokens per question).

## Why an ugly sweater?

Hack-mas has a $1,000 Ugliest Sweater Award. Snowglobe is entered with a
straight face for the grand prize and a blinking, dashed-border, knit-pattern
face for the sweater. Both can be true.

## Submission blurb

> Snowglobe is a personal chief-of-staff agent living on a Fly.io Sprite: it
> tracks deadlines across my home and current timezones, briefs me with one
> next move, and pulls a GitHub pulse + model answers through Sprites
> connectors — so no API key ever touches the Sprite. Memory persists on the
> Sprite's disk; the sweater is load-bearing.
