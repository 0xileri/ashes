"""Regression tests for the pre-demo audit findings (26 Nov 2026)."""
import tempfile
import threading
import unittest
from pathlib import Path

from controller.lock import ControllerLock, ControllerLockHeld
from controller.sprite_client import SpriteCLI, TargetRefused
from controller.store import Store
from tests.fakes import FakePineconeGateway
from worker import runner
from worker.gateway import GatewayClient, RouteNotAllowed
from worker.memory import EpitaphStore, MemoryVerificationError, pinecone_routes

BASE = {"model": "m", "scenario_version": "1", "sprite_name": "s", "baseline_id": "v1", "baseline_digest": "d",
        "config": {}, "max_lives": 5, "model_calls_cap": 100}


class TestControllerEventsAtomic(unittest.TestCase):
    def test_concurrent_controller_events_are_never_dropped(self):
        with tempfile.TemporaryDirectory() as d:
            store = Store(Path(d) / "a.db")
            store.create_run({"id": "r1", **BASE})
            n_threads, per = 8, 25

            def emit(k):
                for i in range(per):
                    store.add_controller_event("r1", 0, "phase", None, {"t": k, "i": i})
            ts = [threading.Thread(target=emit, args=(k,)) for k in range(n_threads)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            evs = store.events_after("r1", 0, 10000)
            self.assertEqual(len(evs), n_threads * per)
            self.assertEqual(sorted(e["seq"] for e in evs), list(range(1, n_threads * per + 1)))
            store._conn.close()


class TestLeastPrivilegeRoutes(unittest.TestCase):
    def test_runtime_routes_cannot_create_indexes(self):
        gw = GatewayClient("https://api.sprites.dev/v1/gateway/pinecone/conn_x1", pinecone_routes("ashes-memory"),
                           opener=lambda *a, **k: (_ for _ in ()).throw(AssertionError("network")))
        with self.assertRaises(RouteNotAllowed):
            gw.request("POST", "/indexes", {"name": "evil"})
        with self.assertRaises(RouteNotAllowed):
            gw.request("GET", "/indexes")

    def test_smoke_routes_may_create(self):
        methods = [(m, p.pattern) for m, p in pinecone_routes("ashes-memory", allow_create=True)]
        self.assertIn(("POST", "/indexes"), methods)


class TestDimensionChecked(unittest.TestCase):
    def test_wrong_dimension_rejected_on_read(self):
        gw = FakePineconeGateway()
        s = EpitaphStore(gw, "ashes-memory", 8, read_mode="fetch", sleep=lambda x: None)
        s.save_verified("ashes-run-dim1", 1, "text", "ok")
        gw.ns["ashes-run-dim1"]["life-0001"]["values"] = [1.0, 0.0]
        with self.assertRaises(MemoryVerificationError):
            s.read_verified("ashes-run-dim1", [(1, None)], attempts=1)


class TestExpectedJsonValidation(unittest.TestCase):
    def test_bad_expected_json_refused_without_asserts(self):
        for bad in ['{"life":1}', '[{"life":"1","sha256":"' + "a" * 64 + '"}]', '[{"life":0,"sha256":"' + "a" * 64 + '"}]',
                    '[{"life":true,"sha256":"' + "a" * 64 + '"}]', '[{"life":1,"sha256":"xyz"}]', '[1]']:
            code = runner.main(["read-epitaphs", "--run-id", "run-test-0001", "--expected-json", bad])
            self.assertEqual(code, runner.EXIT_USAGE, bad)


class TestBaselineIdentity(unittest.TestCase):
    def test_comment_must_match_exactly(self):
        cli = SpriteCLI("ashes-world-test1", "ileri", cli="not-invoked")
        cli.checkpoint_info = lambda cp: f"ID: {cp}\nCreated: x\nComment: ashes-baseline 9c228f3b-abc123\nHistory: (none)\n"
        cli.verify_checkpoint("v13", "ashes-baseline 9c228f3b-abc123")
        with self.assertRaises(TargetRefused):
            cli.verify_checkpoint("v13", "ashes-baseline")  # prefix of a different baseline is not enough
        cli.checkpoint_info = lambda cp: f"ID: {cp}\nComment: pre-restore 2026\n"
        with self.assertRaises(TargetRefused):
            cli.verify_checkpoint("v14", "ashes-baseline 9c228f3b-abc123")


class TestControllerLock(unittest.TestCase):
    def test_second_controller_refused(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "controller.lock"
            first = ControllerLock(p).acquire()
            try:
                with self.assertRaises(ControllerLockHeld):
                    ControllerLock(p).acquire()
            finally:
                first.release()
            ControllerLock(p).acquire().release()  # free again after release


if __name__ == "__main__":
    unittest.main()
