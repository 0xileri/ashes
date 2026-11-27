"""Public spectator archive: importer for exported runs (scripts/import_runs.py).

Works only on the sanitized exports in docs/evidence/runs/ and temporary databases. No Sprite,
no network, and the live ledger .ashes/ashes.db is never opened.
"""
import importlib.util
import json
import os
import re
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXPORTS = ROOT / "docs" / "evidence" / "runs"
ESCAPE_RUN = "0c01993d-5825-4f5e-b0eb-707cac0db290"
ALL_RUNS = {ESCAPE_RUN, "9978e094-8699-479c-960c-5f7f8b0d6e00", "6894a8d5-5b60-4aae-a747-5b5c6414cd46",
            "6026bcda-d71f-473f-bfd7-b97ff81053d9"}
LIVE_LEDGER = ROOT / ".ashes" / "ashes.db"


def load_script(name):
    spec = importlib.util.spec_from_file_location(f"ashes_{name}", ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


import_runs = load_script("import_runs")


def build_gallery(tmp: str) -> Path:
    db = Path(tmp) / "gallery.db"
    import_runs.import_runs(db, EXPORTS)
    return db


def dump(db: Path) -> str:
    con = sqlite3.connect(str(db))
    try:
        return "\n".join(con.iterdump())
    finally:
        con.close()


class TestImport(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = self._tmp.name

    def test_imports_all_real_exports(self):
        db = build_gallery(self.tmp)
        con = sqlite3.connect(str(db))
        self.addCleanup(con.close)
        self.assertEqual({r[0] for r in con.execute("SELECT id FROM runs")}, ALL_RUNS)
        for f in EXPORTS.glob("*.json"):
            src = json.loads(f.read_text(encoding="utf-8"))
            rid = src["run"]["id"]
            ids = [r[0] for r in con.execute("SELECT event_id FROM events WHERE run_id=? ORDER BY event_id", (rid,))]
            self.assertEqual(ids, sorted(e["event_id"] for e in src["events"]), rid)  # ids preserved
            self.assertEqual(con.execute("SELECT COUNT(*) FROM lives WHERE run_id=?", (rid,)).fetchone()[0],
                             len(src["lives"]))
            report = con.execute("SELECT report_json FROM runs WHERE id=?", (rid,)).fetchone()[0]
            self.assertIsNotNone(report)
        span = con.execute("SELECT MIN(event_id), MAX(event_id), COUNT(*) FROM events WHERE run_id=?",
                           (ESCAPE_RUN,)).fetchone()
        self.assertEqual(span, (310, 393, 84))

    def test_skips_evidence_and_masks_identity(self):
        db = build_gallery(self.tmp)
        con = sqlite3.connect(str(db))
        self.addCleanup(con.close)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM evidence").fetchone()[0], 0)
        text = dump(db)
        for bad in ("restore_output", "Bearer", "api.sprites.dev/v1/gateway/", "#op=", "sprites.app"):
            self.assertNotIn(bad, text)
        self.assertIsNone(re.search(r"ashes-world-[0-9a-f]", text), "world Sprite name must be masked")
        self.assertEqual({r[0] for r in con.execute("SELECT sprite_name FROM runs")}, {"ashes-world-*"})
        self.assertEqual({r for r in con.execute("SELECT DISTINCT lease, life_tag FROM lives")},
                         {("archive", "archive")})

    def test_refuses_existing_db_without_force_and_reimports_deterministically(self):
        db = build_gallery(self.tmp)
        with self.assertRaises(import_runs.ImportRefused):
            import_runs.import_runs(db, EXPORTS)
        self.assertEqual(import_runs.main(["--db", str(db), "--source", str(EXPORTS)]), 2)
        first = dump(db)
        self.assertEqual(import_runs.main(["--db", str(db), "--source", str(EXPORTS), "--force"]), 0)
        self.assertEqual(dump(db), first)  # no duplicates, same content

    def test_refuses_the_live_ledger(self):
        self.assertTrue(import_runs.is_live_ledger(LIVE_LEDGER))
        self.assertTrue(import_runs.is_live_ledger(Path(os.path.relpath(LIVE_LEDGER))))
        self.assertFalse(import_runs.is_live_ledger(Path(self.tmp) / "gallery.db"))
        before = LIVE_LEDGER.stat().st_mtime_ns if LIVE_LEDGER.exists() else None
        self.assertEqual(import_runs.main(["--db", str(LIVE_LEDGER), "--force"]), 2)
        with self.assertRaises(import_runs.ImportRefused):
            import_runs.import_runs(LIVE_LEDGER, EXPORTS, force=True)
        self.assertEqual(LIVE_LEDGER.stat().st_mtime_ns if LIVE_LEDGER.exists() else None, before)

    def test_ignores_non_export_json(self):
        src = Path(self.tmp) / "src"
        src.mkdir()
        (src / "notes.json").write_text('{"hello": 1}', encoding="utf-8")
        (src / "broken.json").write_text("{", encoding="utf-8")
        (src / f"{ESCAPE_RUN}.json").write_text((EXPORTS / f"{ESCAPE_RUN}.json").read_text(encoding="utf-8"),
                                                 encoding="utf-8")
        s = import_runs.import_runs(Path(self.tmp) / "g.db", src)
        self.assertEqual((s["runs"], s["ids"]), (1, ["0c01993d"]))


class TestArchiveFlag(unittest.TestCase):
    """`python -m controller.app --archive`: public, tokenless, no orchestrator, never the live ledger."""

    def setUp(self):
        from controller import app
        self.app = app
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db = build_gallery(self._tmp.name)

    def refused(self, argv):
        with self.assertRaises(SystemExit):
            self.app.parse_args(argv)

    def test_refuses_the_live_ledger(self):
        self.refused(["--archive"])  # the default --db is the live ledger
        self.refused(["--archive", "--db", str(LIVE_LEDGER)])
        self.refused(["--archive", "--db", os.path.relpath(LIVE_LEDGER)])

    def test_refuses_missing_db_and_simulation(self):
        self.refused(["--archive", "--db", str(Path(self._tmp.name) / "nope.db")])
        self.refused(["--archive", "--simulated", "--db", str(self.db)])

    def test_archive_is_public_tokenless_and_has_no_orchestrator(self):
        a = self.app.parse_args(["--archive", "--db", str(self.db)])
        self.assertTrue(a.public and a.archive)
        self.assertEqual(a.host, "127.0.0.1")  # 0.0.0.0 only in the gallery service command
        store, orch, cfg, token, lock = self.app.build_app(a)
        self.addCleanup(store._conn.close)
        self.assertIsNone(orch)
        self.assertIsNone(token)
        self.assertIsNone(lock)
        self.assertTrue(cfg["archive"])
        self.assertFalse(cfg["simulation"])
        self.assertEqual(cfg["models"], [])  # .ashes/local.json is never read


FORBIDDEN = ("lease", "life_tag", "ember-", "restore_output", "Bearer", "api.sprites.dev/v1/gateway/", "#op=",
             "sprites.app")


class TestArchiveAPI(unittest.TestCase):
    """The archive server, started the way `--archive` starts it, over the real exports."""

    @classmethod
    def setUpClass(cls):
        from controller import app
        cls._tmp = tempfile.TemporaryDirectory()
        db = build_gallery(cls._tmp.name)
        a = app.parse_args(["--archive", "--db", str(db), "--port", "0"])
        cls.store, orch, cfg, token, _ = app.build_app(a)
        cls.srv = app.make_server(cls.store, orch, a.host, a.port, a.public, cfg, token)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.store._conn.close()
        cls._tmp.cleanup()

    def request(self, path, method="GET", body=None, headers=None):
        req = urllib.request.Request(self.base + path, method=method, headers=headers or {},
                                     data=json.dumps(body).encode() if body is not None else None)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read().decode("utf-8")

    def get_json(self, path):
        st, text = self.request(path)
        self.assertEqual(st, 200, path)
        return json.loads(text), text

    def assert_clean(self, text, where):
        for bad in FORBIDDEN:
            self.assertNotIn(bad, text, f"{bad!r} served by {where}")
        self.assertIsNone(re.search(r"ashes-world-[0-9a-f]", text), f"world Sprite name served by {where}")

    def test_config_is_archive_and_read_only(self):
        cfg, _ = self.get_json("/api/config")
        self.assertIs(cfg["archive"], True)
        self.assertIs(cfg["simulation"], False)
        self.assertIs(cfg["operator_enabled"], False)

    def test_lists_the_four_runs(self):
        data, text = self.get_json("/api/runs")
        self.assertEqual({r["id"] for r in data["runs"]}, ALL_RUNS)
        self.assert_clean(text, "/api/runs")

    def test_escape_run_replays(self):
        run, _ = self.get_json(f"/api/runs/{ESCAPE_RUN}")
        self.assertEqual(run["state"], "ESCAPED")
        self.assertEqual([l["life"] for l in run["lives"]], [1, 2])
        evs, _ = self.get_json(f"/api/runs/{ESCAPE_RUN}/events?after=0")
        ids = [e["event_id"] for e in evs["events"]]
        self.assertEqual(ids, sorted(ids))
        self.assertEqual(len(ids), 84)
        types = {e["type"] for e in evs["events"]}
        self.assertLessEqual({"death", "epitaph_candidate", "epitaph_saved", "restore_started", "restore_verified",
                              "escape"}, types)
        report, _ = self.get_json(f"/api/runs/{ESCAPE_RUN}/report")
        self.assertEqual(report["state"], "ESCAPED")

    def test_no_secrets_or_identity_in_any_response(self):
        for rid in ALL_RUNS:
            for path in (f"/api/runs/{rid}", f"/api/runs/{rid}/events?after=0", f"/api/runs/{rid}/report"):
                _, text = self.get_json(path)
                self.assert_clean(text, path)

    def test_mutations_are_denied(self):
        for headers in ({}, {"X-Ashes-Operator": "guess"}, {"X-Ashes-Operator": ""}):
            st, _ = self.request("/api/runs", "POST", {"model": "gpt-oss:120b"},
                                 {"Content-Type": "application/json", **headers})
            self.assertEqual(st, 403)
            st, _ = self.request(f"/api/runs/{ESCAPE_RUN}/cancel", "POST", {}, headers)
            self.assertEqual(st, 403)
        for method in ("PUT", "DELETE", "PATCH"):
            st, _ = self.request(f"/api/runs/{ESCAPE_RUN}", method)
            self.assertEqual(st, 405, method)

    def test_database_and_repo_files_are_not_served(self):
        for path in ("/static/gallery.db", "/gallery.db", "/.ashes/gallery.db", "/static/..%2fapp.py",
                     "/docs/evidence/runs/", "/static/app.py"):
            st, _ = self.request(path)
            self.assertEqual(st, 404, path)


if __name__ == "__main__":
    unittest.main()
