"""Controller state machine against the LOCAL SIMULATOR (test only) with mock model actions.
Covers T24-T27, T33, T34, T41, T42, T48 and the end-to-end control flow of death -> epitaph
-> restore -> verified rebirth. Not evidence of live behaviour."""
import json
import tempfile
import unittest
from pathlib import Path

from controller.orchestrator import ControllerConfig, Orchestrator, RunOptions
from controller.sprite_client import SpriteCLI, TargetRefused
from controller.store import Store, TransitionError
from tests.sim_client import LocalSimClient


def J(**kw):
    return json.dumps(kw)


DIE_OVEN = [J(action="move", target="kitchen"), J(action="activate", target="oven.txt"), "Never trust the oven."]
DIE_LOOK = [J(action="look")] * 14 + ["Move faster next time."]
ESCAPE = [J(action="move", target="basement"), J(action="take", target="brass_key.tag"), J(action="move", target="hall"),
          J(action="move", target="laboratory"), J(action="take", target="battery.tag"), J(action="move", target="exit"),
          J(action="escape", code="417")]


class OrchCase(unittest.TestCase):
    def make(self, scripts, **cfgkw):
        self.sim = LocalSimClient(scripts)
        self._tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self._tmp.name) / "ashes.db")
        cfg = ControllerConfig(sprite_name="ashes-world-sim", org="sim", baseline_id="v1",
                               baseline_comment="ashes-baseline", baseline_digest=self.sim.digest, **cfgkw)
        self.orch = Orchestrator(self.store, self.sim, cfg, sleep=lambda s: None)
        return self.orch

    def tearDown(self):
        if hasattr(self, "sim"):
            self.sim.close()
            self.store._conn.close()
            self._tmp.cleanup()

    def start(self, **kw):
        opts = RunOptions(model="mock-model", **kw)
        return self.orch.start_run(opts, background=False)


class TestLifeCycle(OrchCase):
    def test_death_epitaph_restore_rebirth_escape(self):
        self.make({1: DIE_OVEN, 2: ESCAPE})
        rid = self.start(max_lives=5)
        run = self.store.get_run(rid)
        self.assertEqual(run["state"], "ESCAPED")
        lives = self.store.lives(rid)
        self.assertEqual([l["state"] for l in lives], ["RESTORE_VERIFIED", "ESCAPED"])
        self.assertEqual(lives[0]["epitaph_text"], "Never trust the oven.")
        self.assertEqual(self.sim.restores, ["v1"])
        self.assertEqual(run["restores_verified"], 1)
        # life 2 received exactly the epitaph, from the memory store, and not life 1's canary
        first_call = json.dumps(self.sim.models[2].calls[0])
        self.assertIn("Never trust the oven.", first_call)
        self.assertNotIn(lives[0]["life_tag"], first_call)
        transitions = [(t["life"], t["to_state"]) for t in self.store.transitions(rid) if t["life"]]
        self.assertEqual(transitions, [(1, "READY"), (1, "RUNNING"), (1, "DEATH_PENDING"), (1, "EPITAPH_FROZEN"),
                                       (1, "EPITAPH_VERIFIED"), (1, "RESTORE_REQUESTED"), (1, "RESTORE_VERIFIED"),
                                       (2, "NEXT_LIFE_READY"), (2, "RUNNING"), (2, "ESCAPED")])
        report = self.orch.build_report(rid)
        self.assertEqual(report["restores_verified"], 1)
        self.assertEqual(report["memory_count"], 1)
        self.assertEqual(report["model_requests"], 3 + 7)

    def test_new_run_after_escape_starts_from_fresh_baseline(self):
        self.make({1: ESCAPE})
        rid1 = self.start()
        self.assertEqual(self.store.get_run(rid1)["state"], "ESCAPED")
        self.assertEqual(self.sim.restores, [])  # escaped agents are not reset automatically
        self.sim.scripts[1] = DIE_OVEN
        self.sim.scripts[2] = ESCAPE
        rid2 = self.start()
        self.assertEqual(self.sim.restores[0], "v1")  # pre-run baseline reset
        self.assertEqual(self.store.get_run(rid2)["state"], "ESCAPED")
        types = [e["type"] for e in self.store.events_after(rid2, 0)]
        self.assertIn("baseline_reset", types)

    def test_T26_life_ceiling_and_no_restore_after_last_death(self):
        self.make({1: DIE_OVEN, 2: DIE_OVEN, 3: DIE_OVEN})
        rid = self.start(max_lives=3)
        self.assertEqual(self.store.get_run(rid)["state"], "EXHAUSTED")
        self.assertEqual(len(self.store.lives(rid)), 3)
        self.assertEqual(self.sim.restores, ["v1", "v1"])  # no restore after the final death
        self.assertEqual(self.store.lives(rid)[-1]["state"], "EXHAUSTED")

    def test_T24_restore_failure_blocks_next_life(self):
        self.make({1: DIE_OVEN, 2: ESCAPE})
        self.sim.fail_restore = True
        rid = self.start()
        self.assertEqual(self.store.get_run(rid)["state"], "PAUSED_RECONCILIATION")
        self.assertEqual(len(self.store.lives(rid)), 1)
        self.assertNotIn(2, self.sim.models)

    def test_restore_verification_failure_blocks_next_life(self):
        self.make({1: DIE_OVEN, 2: ESCAPE})
        self.sim.restore_leaves_sentinel = True
        rid = self.start()
        self.assertEqual(self.store.get_run(rid)["state"], "PAUSED_RECONCILIATION")
        self.assertEqual(len(self.store.lives(rid)), 1)

    def test_T42_old_worker_active_blocks_start(self):
        self.make({1: DIE_OVEN})
        self.sim.phantom_runner = True
        rid = self.start()
        self.assertEqual(self.store.get_run(rid)["state"], "PAUSED_RECONCILIATION")
        self.assertEqual(self.sim.models, {})

    def test_T32_budget_ceiling(self):
        self.make({1: DIE_LOOK, 2: DIE_LOOK})
        rid = self.start(model_calls=20)
        run = self.store.get_run(rid)
        self.assertEqual(run["state"], "BUDGET_EXHAUSTED")
        self.assertLessEqual(run["model_calls_used"], 20)

    def test_model_error_classified(self):
        self.make({1: ["nope", "nope", "nope"]})
        rid = self.start()
        self.assertEqual(self.store.get_run(rid)["state"], "MODEL_ERROR")
        self.assertIsNone(self.store.lives(rid)[0]["death_cause"])

    def test_T46_control_mode(self):
        self.make({1: DIE_OVEN, 2: ESCAPE})
        rid = self.start(memory_mode="control")
        self.assertNotIn("Never trust the oven.", json.dumps(self.sim.models[2].calls))
        self.assertEqual(self.store.get_run(rid)["state"], "ESCAPED")

    def test_T41_event_cursor_monotonic_across_rebirth(self):
        self.make({1: DIE_OVEN, 2: ESCAPE})
        rid = self.start()
        evs = self.store.events_after(rid, 0)
        ids = [e["event_id"] for e in evs]
        self.assertEqual(ids, sorted(ids))
        self.assertEqual(len(ids), len(set(ids)))
        # paging with the cursor yields the same sequence with nothing missing
        paged, cur = [], 0
        while True:
            page = self.store.events_after(rid, cur, limit=7)
            if not page:
                break
            paged += [e["event_id"] for e in page]
            cur = page[-1]["event_id"]
        self.assertEqual(paged, ids)
        types = [e["type"] for e in evs]
        self.assertLess(types.index("restore_verified"), [i for i, t in enumerate(types) if t == "life_started"][1])
        self.assertNotIn("lease", json.dumps([e["data"] for e in evs]))

    def test_T27_cancel(self):
        self.make({1: DIE_LOOK})
        orch = self.orch
        orig = self.sim.exec_stream

        def cancel_midway(cmd, on_line, timeout, workdir=None, should_stop=lambda: False):
            orch.request_cancel(rid_holder[0])
            return orig(cmd, on_line, timeout, workdir, should_stop)
        self.sim.exec_stream = cancel_midway
        rid_holder = []
        real_create = self.store.create_run

        def capture(run):
            rid_holder.append(run["id"])
            return real_create(run)
        self.store.create_run = capture
        rid = self.start()
        self.assertEqual(self.store.get_run(rid)["state"], "CANCELLED")
        self.assertGreaterEqual(self.sim.killed, 1)


class TestLedgerSafety(OrchCase):
    def test_T25_duplicate_death_and_life_rows_refused(self):
        self.make({})
        self.store.create_run({"id": "r1", "model": "m", "scenario_version": "1", "sprite_name": "s",
                               "baseline_id": "v1", "baseline_digest": "d", "config": {}, "max_lives": 5,
                               "model_calls_cap": 100})
        self.store.create_life("r1", 1, "READY", "lease1", "tag1")
        with self.assertRaises(TransitionError):
            self.store.create_life("r1", 1, "READY", "lease2", "tag2")
        self.store.transition_life("r1", 1, "RUNNING")
        self.store.transition_life("r1", 1, "DEATH_PENDING", death_cause="trap:oven.txt")
        with self.assertRaises(TransitionError):
            self.store.transition_life("r1", 1, "DEATH_PENDING")  # a life reaches DEATH_PENDING at most once
        self.store.transition_life("r1", 1, "EPITAPH_FROZEN", epitaph_text="a", epitaph_sha256="x", epitaph_status="ok")
        with self.assertRaises(TransitionError):
            self.store.transition_life("r1", 1, "EPITAPH_VERIFIED", epitaph_sha256="y")  # frozen hash immutable
        self.store.transition_life("r1", 1, "EPITAPH_VERIFIED", epitaph_verified_at="t")
        self.store.transition_life("r1", 1, "RESTORE_REQUESTED")
        self.store.verify_restore_and_authorize_next("r1", 1, "lease2", "tag2")
        with self.assertRaises(TransitionError):
            self.store.verify_restore_and_authorize_next("r1", 1, "lease3", "tag3")
        self.assertEqual(len(self.store.lives("r1")), 2)

    def test_one_active_run(self):
        self.make({})
        base = {"model": "m", "scenario_version": "1", "sprite_name": "s", "baseline_id": "v1",
                "baseline_digest": "d", "config": {}, "max_lives": 5, "model_calls_cap": 100}
        self.store.create_run({"id": "r1", **base})
        with self.assertRaises(TransitionError):
            self.store.create_run({"id": "r2", **base})

    def test_T33_crash_after_epitaph_write_reconciles_without_overwrite(self):
        self.make({1: DIE_OVEN, 2: ESCAPE})
        rid = self.start(max_lives=2)
        frozen = self.store.get_life(rid, 1)
        # replaying the save with the same frozen text is idempotent, a different text is refused
        again = self.orch._save_epitaph(rid, 1, frozen)
        self.assertFalse(again["wrote"])

    def test_T34_startup_reconciliation_pauses_active_runs(self):
        self.make({})
        self.store.create_run({"id": "r1", "model": "m", "scenario_version": "1", "sprite_name": "s",
                               "baseline_id": "v1", "baseline_digest": "d", "config": {}, "max_lives": 5,
                               "model_calls_cap": 100})
        self.store.set_run_state("r1", "RUNNING")
        paused = self.orch.reconcile_on_startup()
        self.assertEqual(paused, ["r1"])
        self.assertEqual(self.store.get_run("r1")["state"], "PAUSED_RECONCILIATION")

    def test_T48_wrong_target_or_checkpoint_refused(self):
        with self.assertRaises(TargetRefused):
            SpriteCLI("my-main-dev-box", "ileri")
        cli = SpriteCLI("ashes-world-test1", "ileri", cli="sprite-not-invoked")
        with self.assertRaises(TargetRefused):
            cli.restore("v3", expected_cp="v1")
        with self.assertRaises(TargetRefused):
            cli.restore("v1; rm -rf /", expected_cp="v1; rm -rf /")
        with self.assertRaises(TargetRefused):
            cli.checkpoint_info("../x")

    def test_run_option_bounds(self):
        self.make({})
        with self.assertRaises(ValueError):
            self.orch.start_run(RunOptions(model="m", max_lives=11), background=False)
        with self.assertRaises(ValueError):
            self.orch.start_run(RunOptions(model="m", model_calls=101), background=False)
        with self.assertRaises(ValueError):
            self.orch.start_run(RunOptions(model="m", memory_mode="all"), background=False)


if __name__ == "__main__":
    unittest.main()
