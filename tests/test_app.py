import json
import os
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["SNOWGLOBE_DATA"] = "/tmp/snowglobe-test-state.json"
import app  # noqa: E402


class FakeProc:
    def __init__(self, payload):
        self.stdout = json.dumps(payload)


class BriefingTests(unittest.TestCase):
    def test_overdue_and_soon_are_prioritised(self):
        state = json.loads(json.dumps(app.SEED))
        state["tasks"] = [
            {"id": "a", "title": "Later", "due": "2027-01-10T00:00:00Z", "done": False},
            {"id": "b", "title": "Overdue thing", "due": "2026-12-20T00:00:00Z", "done": False},
            {"id": "c", "title": "Soon thing", "due": "2026-12-27T00:00:00Z", "done": False},
            {"id": "d", "title": "Done thing", "due": "2026-12-19T00:00:00Z", "done": True},
        ]
        brief = app.briefing(state, {"connected": False, "next_step": "connect it"},
                             now=datetime(2026, 12, 26, tzinfo=timezone.utc))
        self.assertEqual([t["id"] for t in brief["tasks"]], ["b", "c", "a"])
        self.assertEqual(brief["overdue"], 1)
        self.assertEqual(brief["due_72h"], 1)
        self.assertIn("OVERDUE: Overdue thing", brief["lines"][1])


class ConnectorTests(unittest.TestCase):
    def test_discovery_parses_gateway_without_a_key(self):
        app._connector_cache.clear()
        payload = {"match": "connected",
                   "connector": {"gateway_base_url": "http://sprite.internal/v1/gateway/github/conn_x"},
                   "next_step": "call it"}
        info = app.discover_connector("github", runner=lambda *a, **k: FakeProc(payload))
        self.assertEqual(info["match"], "connected")
        public = app.public_connector(info)
        self.assertEqual(public["gateway_host"], "sprite.internal")
        self.assertNotIn("conn_x", json.dumps(public))  # connection id stays server-side

    def test_gateway_call_sends_no_authorization_header(self):
        seen = {}

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b'{"login": "eztakesin"}'

        def opener(req, timeout=0):
            seen["url"] = req.full_url
            seen["headers"] = {k.lower(): v for k, v in req.header_items()}
            return Resp()

        info = {"gateway_base_url": "http://sprite.internal/v1/gateway/github/conn_x"}
        out = app.gateway_json(info, "/user", opener=opener)
        self.assertEqual(out["login"], "eztakesin")
        self.assertTrue(seen["url"].endswith("/user"))
        self.assertNotIn("authorization", seen["headers"])

    def test_source_never_reads_provider_keys(self):
        source = Path(app.__file__).read_text()
        for forbidden in ("GITHUB_TOKEN", "OPENROUTER_API_KEY", "ANTHROPIC_API_KEY"):
            self.assertNotIn(forbidden, source)


class AskTests(unittest.TestCase):
    def test_rules_answer_when_openrouter_not_connected(self):
        app._connector_cache.clear()
        original = app.discover_connector
        app.discover_connector = lambda p: {"provider": p, "match": "available",
                                            "gateway_base_url": "", "next_step": "set it up"}
        try:
            out = app.ask_agent("What should I do next?", json.loads(json.dumps(app.SEED)))
        finally:
            app.discover_connector = original
        self.assertIn("rules", out["engine"])
        self.assertTrue(out["answer"])


if __name__ == "__main__":
    unittest.main()
