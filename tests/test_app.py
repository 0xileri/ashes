"""Controller HTTP API (T28 public read-only + unauthorized start denied, T29 availability).
Uses the LOCAL SIMULATOR and mock model (test only)."""
import json
import threading
import unittest
import urllib.error
import urllib.request

from controller.app import make_server
from tests.test_orchestrator import DIE_OVEN, ESCAPE, OrchCase


class TestApp(OrchCase):
    def serve(self, public=False, token="tok-123"):
        srv = make_server(self.store, None if public else self.orch, "127.0.0.1", 0, public,
                          {"models": ["mock-model"], "model_calls_max": 100}, None if public else token)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        self.addCleanup(srv.shutdown)
        return f"http://127.0.0.1:{srv.server_address[1]}"

    def get(self, url):
        with urllib.request.urlopen(url, timeout=10) as r:
            return r.status, json.loads(r.read())

    def post(self, url, body, token=None):
        req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", **({"X-Ashes-Operator": token} if token else {})})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_T28_public_read_only_and_sanitized(self):
        self.make({1: DIE_OVEN, 2: ESCAPE})
        self.reason_html = None
        rid = self.start()
        base = self.serve(public=True)
        st, run = self.get(f"{base}/api/runs/{rid}")
        self.assertEqual(st, 200)
        blob = json.dumps(run)
        self.assertNotIn("lease", blob)
        self.assertNotIn("life_tag", blob)
        self.assertNotIn("ember-", blob)
        st, evs = self.get(f"{base}/api/runs/{rid}/events?after=0")
        ids = [e["event_id"] for e in evs["events"]]
        self.assertEqual(ids, sorted(ids))
        self.assertNotIn("lease", json.dumps(evs))
        st, body = self.post(f"{base}/api/runs", {"model": "mock-model"}, token="anything")
        self.assertEqual(st, 403)

    def test_operator_token_required(self):
        self.make({1: ESCAPE})
        base = self.serve(public=False, token="tok-123")
        st, _ = self.post(f"{base}/api/runs", {"model": "mock-model"})
        self.assertEqual(st, 403)
        st, _ = self.post(f"{base}/api/runs", {"model": "mock-model"}, token="wrong")
        self.assertEqual(st, 403)
        st, body = self.post(f"{base}/api/runs", {"model": "not-verified"}, token="tok-123")
        self.assertEqual(st, 400)
        st, body = self.post(f"{base}/api/runs", {"model": "mock-model", "max_lives": 1}, token="tok-123")
        self.assertEqual(st, 201)
        for t in list(self.orch._threads.values()):  # let the background run finish before teardown
            t.join(timeout=30)

    def test_static_and_bad_paths(self):
        self.make({})
        base = self.serve(public=True)
        with urllib.request.urlopen(base + "/", timeout=10) as r:
            self.assertIn(b"ASHES", r.read())
            self.assertIn("default-src 'self'", r.headers["Content-Security-Policy"])
        for bad in ["/static/../app.py", "/static/%2e%2e%2fapp.py", "/api/runs/not-a-uuid", "/api/nothing"]:
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(base + bad, timeout=10)


if __name__ == "__main__":
    unittest.main()
