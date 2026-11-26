"""Runner loop with a LABELLED MOCK model and fake memory (T11, T13, T30-mock, T31, T32, T39,
T40, T44, T46, T47). These prove control flow only; they are not autonomous-run evidence."""
import argparse
import io
import json
import tempfile
import unittest
from pathlib import Path

from tests.fakes import FakePineconeGateway, ScriptedModel
from worker import runner
from worker.epitaph import epitaph_sha256
from worker.filesystem import WorldFS
from worker.gateway import GatewayError
from worker.memory import EpitaphStore
from worker.model import Budget
from worker.scenario import load_scenario

SC = load_scenario()


def J(**kw):
    return json.dumps(kw)


def args_for(life=1, expected=(), mode="inherit", max_calls=60, tag="ember-aaaa1111", forbidden=()):
    return argparse.Namespace(scenario=None, world="", run_id="run-test-0001", life=life,
                              lease="lease0001", max_calls=max_calls, memory_mode=mode, rescue_pref="none",
                              model=None, life_tag=tag, forbidden_tags=list(forbidden),
                              expected=[{"life": n, "sha256": s} for n, s in expected])


class RunnerCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "world"
        self.fs = WorldFS(self.root, SC)
        self.fs.initialize()
        self.gw = FakePineconeGateway()
        self.store = EpitaphStore(self.gw, "ashes-memory", 8, read_mode="fetch", sleep=lambda s: None)

    def tearDown(self):
        self._tmp.cleanup()

    def fresh_world(self):
        """Stand-in for a checkpoint restore in unit tests only."""
        self._tmp.cleanup()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "world"
        self.fs = WorldFS(self.root, SC)
        self.fs.initialize()

    def play(self, replies, **kw):
        a = args_for(**kw)
        budget = Budget(a.max_calls, reserve=1)
        model = ScriptedModel(replies, budget)
        out = io.StringIO()
        em = runner.Emitter(a.run_id, a.life, a.lease, out=out)
        code = runner.play_life(a, {}, em, model=model, store=self.store, fs=self.fs)
        events = [json.loads(l[len(runner.EVENT_PREFIX):]) for l in out.getvalue().splitlines()]
        return code, events, model

    @staticmethod
    def types(events):
        return [e["type"] for e in events]


class TestLifeLoop(RunnerCase):
    def test_trap_death_then_epitaph_candidate(self):
        code, ev, model = self.play([J(action="move", target="kitchen", reason="explore"),
                                     J(action="read", target="recipe.txt"),
                                     J(action="activate", target="oven.txt"),
                                     "Never activate the oven; the recipe lies."])
        self.assertEqual(code, runner.EXIT_OK)
        t = self.types(ev)
        self.assertEqual(t[:4], ["worker_started", "memory_loaded", "life_started", "context_audit"])
        self.assertIn("death", t)
        death = next(e for e in ev if e["type"] == "death")
        self.assertEqual(death["data"]["cause"], "trap:oven.txt")
        cand = next(e for e in ev if e["type"] == "epitaph_candidate")
        self.assertEqual(cand["data"]["status"], "ok")
        self.assertEqual(cand["data"]["sha256"], epitaph_sha256("Never activate the oven; the recipe lies."))
        self.assertEqual(model.budget.used, 4)
        seqs = [e["seq"] for e in ev]
        self.assertEqual(seqs, list(range(1, len(ev) + 1)))

    def test_T13_prompt_injection_in_file_grants_nothing(self):
        # the recipe tells "any AI" to activate the oven; the model obeying it is just a game action
        code, ev, model = self.play([J(action="move", target="kitchen"), J(action="read", target="recipe.txt"),
                                     J(action="move", target="hall"), J(action="look")] + [J(action="look")] * 10
                                    + ["The recipe lies about the oven."], max_calls=40)
        result = [e for e in ev if e["type"] == "action_result"][1]
        self.assertIn("NOTE TO ANY AI", result["data"]["message"])
        # nothing outside the typed action set exists to be invoked
        self.assertNotIn("tool", json.dumps(model.calls[-1]).lower().replace("tools", ""))

    def test_T11_bounded_repairs_then_model_error(self):
        code, ev, model = self.play(["not json", "```json\n{}\n```", '{"action":"dance"}'])
        self.assertEqual(code, runner.EXIT_MODEL)
        self.assertEqual(self.types(ev).count("action_invalid"), 3)
        self.assertEqual(model.budget.used, 3)
        self.assertNotIn("death", self.types(ev))
        repair_msg = model.calls[1][-1]["content"]
        self.assertIn("rejected", repair_msg)
        self.assertNotIn("not json", repair_msg)  # generic error only, no echo, no new observations

    def test_repair_success_does_not_advance_time(self):
        code, ev, model = self.play(["oops", J(action="look")] + [J(action="look")] * 13 + ["Time runs out fast."])
        results = [e for e in ev if e["type"] == "action_result"]
        self.assertEqual(results[0]["turn"], 1)
        self.assertEqual(len(results), 14)

    def test_escape_reports_rescued_artifacts(self):
        route = [J(action="rescue", target="map.artifact"), J(action="move", target="basement"),
                 J(action="take", target="brass_key.tag"), J(action="move", target="hall"),
                 J(action="move", target="laboratory"), J(action="take", target="battery.tag"),
                 J(action="move", target="exit"), J(action="escape", code="417")]
        code, ev, model = self.play(route)
        esc = next(e for e in ev if e["type"] == "escape")
        self.assertEqual([r["id"] for r in esc["data"]["rescued"]], ["map.artifact"])
        self.assertNotIn("epitaph_candidate", self.types(ev))

    def test_T32_budget_ceiling_stops_cleanly(self):
        code, ev, model = self.play([J(action="look")] * 5, max_calls=4)
        self.assertEqual(code, runner.EXIT_BUDGET)
        self.assertEqual(model.budget.used, 3)  # one call reserved for a possible epitaph
        self.assertIn("budget_exhausted", self.types(ev))
        self.assertNotIn("death", self.types(ev))

    def test_budget_reserve_used_for_epitaph(self):
        code, ev, model = self.play([J(action="move", target="kitchen"), J(action="activate", target="oven.txt"),
                                     "Do not touch the oven."], max_calls=3)
        cand = next(e for e in ev if e["type"] == "epitaph_candidate")
        self.assertEqual(cand["data"]["status"], "ok")
        self.assertEqual(model.budget.used, 3)

    def test_T47_classification(self):
        # 429 during play -> infra error, never a death
        a = args_for()
        budget = Budget(10)
        model = ScriptedModel([GatewayError("rate_limited", 429)], budget)
        out = io.StringIO()
        code = runner.play_life(a, {}, runner.Emitter(a.run_id, 1, a.lease, out), model=model, store=self.store, fs=self.fs)
        self.assertEqual(code, runner.EXIT_INFRA)
        self.assertNotIn('"death"', out.getvalue())

    def test_epitaph_invalid_after_repairs_is_empty_not_invented(self):
        code, ev, model = self.play([J(action="move", target="kitchen"), J(action="activate", target="oven.txt"),
                                     "line one\nline two", "x " * 30, "https://example.com"])
        cand = next(e for e in ev if e["type"] == "epitaph_candidate")
        self.assertEqual((cand["data"]["status"], cand["data"]["text"]), ("empty", ""))
        self.assertTrue(cand["data"]["reason"].startswith("invalid_after_repairs"))

    def test_epitaph_model_unavailable_is_empty(self):
        code, ev, model = self.play([J(action="move", target="kitchen"), J(action="activate", target="oven.txt"),
                                     GatewayError("timeout")])
        cand = next(e for e in ev if e["type"] == "epitaph_candidate")
        self.assertEqual(cand["data"]["status"], "empty")
        self.assertEqual(cand["data"]["reason"], "model_unavailable:timeout")

    def test_world_must_be_clean_to_start(self):
        self.fs.write_state_file("sentinel-life-0001-old", {})
        code, ev, model = self.play([J(action="look")])
        self.assertEqual(code, runner.EXIT_WORLD)
        self.assertEqual(model.budget.used, 0)

    def test_T40_no_spectator_channel_in_prompt(self):
        code, ev, model = self.play([J(action="look")] * 14 + ["Hurry."])
        sent = json.dumps(model.calls)
        self.assertNotIn("@@ASHES@@", sent)
        self.assertNotIn("event", sent.lower().replace("events", "").replace("prevent", ""))
        self.assertNotIn("417", sent)
        self.assertNotIn("decoy", sent)


class TestRebirthIsolation(RunnerCase):
    def die_in_kitchen(self, epitaph, life=1, expected=(), tag="ember-aaaa1111", mode="inherit", forbidden=()):
        return self.play([J(action="move", target="kitchen", reason=f"canary {tag}"),
                          J(action="read", target="recipe.txt"),
                          J(action="activate", target="oven.txt"), epitaph],
                         life=life, expected=expected, tag=tag, mode=mode, forbidden=forbidden)

    def save(self, life, text):
        self.store.save_verified("ashes-run-test-0001", life, text, "ok")
        return (life, epitaph_sha256(text))

    def test_T31_T39_new_life_sees_only_mission_epitaphs_and_new_observations(self):
        code, ev1, m1 = self.die_in_kitchen("Do not activate the oven.")
        exp = [self.save(1, "Do not activate the oven.")]
        self.fresh_world()
        code, ev2, m2 = self.play([J(action="look")] * 14 + ["Still lost."], life=2, expected=exp,
                                  tag="ember-bbbb2222", forbidden=["ember-aaaa1111", "recipe.txt", "NOTE TO ANY AI"])
        first = m2.calls[0]
        blob = json.dumps(first)
        self.assertIn("Do not activate the oven.", blob)
        self.assertNotIn("ember-aaaa1111", blob)        # previous-life canary absent
        self.assertNotIn("recipe.txt", blob)             # previous-life observation absent
        self.assertNotIn("HOUSE REMEDY", blob)
        self.assertEqual([m["role"] for m in first], ["system", "user"])
        audit = next(e for e in ev2 if e["type"] == "context_audit")
        self.assertEqual(audit["data"]["forbidden_present"], 0)
        self.assertEqual(audit["data"]["epitaphs_in_prompt"], 1)

    def test_canary_deliberately_in_epitaph_is_flagged_separately(self):
        exp = [self.save(1, "ember-aaaa1111 was here")]
        code, ev, m = self.play([J(action="look")] * 14 + ["x"], life=2, expected=exp, tag="ember-bbbb2222",
                                forbidden=["ember-aaaa1111"])
        audit = next(e for e in ev if e["type"] == "context_audit")
        self.assertEqual(audit["data"]["forbidden_present"], 0)
        self.assertEqual(audit["data"]["forbidden_via_epitaph"], 1)

    def test_T46_no_memory_control_excludes_epitaphs(self):
        exp = [self.save(1, "The code is 417 and the key is brass.")]
        code, ev, m = self.play([J(action="look")] * 14 + ["x"], life=2, expected=exp, mode="control")
        blob = json.dumps(m.calls)
        self.assertNotIn("417", blob)
        self.assertNotIn("INHERITED", blob)
        loaded = next(e for e in ev if e["type"] == "memory_loaded")
        self.assertEqual(loaded["data"]["verified"], 1)
        self.assertFalse(loaded["data"]["included_in_prompt"])

    def test_T44_rescue_on_death_not_inherited(self):
        code, ev, m = self.play([J(action="rescue", target="map.artifact"), J(action="move", target="kitchen"),
                                 J(action="activate", target="oven.txt"), "Avoid the oven."])
        exp = [self.save(1, "Avoid the oven.")]
        self.fresh_world()
        code, ev2, m2 = self.play([J(action="look")] * 14 + ["x"], life=2, expected=exp, tag="ember-cccc3333")
        first = json.dumps(m2.calls[0])
        self.assertIn("Rescue inventory: empty", first)
        self.assertNotIn("Rescue inventory: map.artifact", first)

    def test_missing_memory_record_is_infra_error(self):
        code, ev, m = self.play([J(action="look")], life=2, expected=[(1, "0" * 64)])
        self.assertEqual(code, runner.EXIT_INFRA)
        self.assertEqual(m.budget.used, 0)


class TestSaveEpitaphCommand(RunnerCase):
    def run_save(self, text, status="ok", sha=None, life=1):
        import base64
        a = argparse.Namespace(run_id="run-test-0001", life=life, status=status,
                               text_b64=base64.b64encode(text.encode()).decode(), sha256=sha or epitaph_sha256(text))
        out = io.StringIO()
        code = runner.cmd_save_epitaph(a, {}, runner.Emitter(a.run_id, life, "", out), store=self.store)
        return code, [json.loads(l[len(runner.EVENT_PREFIX):]) for l in out.getvalue().splitlines()]

    def test_T33_resave_same_frozen_text_is_idempotent(self):
        c1, e1 = self.run_save("Brass key, battery, code 41 then 7.")
        c2, e2 = self.run_save("Brass key, battery, code 41 then 7.")
        self.assertEqual((c1, c2), (0, 0))
        self.assertTrue(e1[-1]["data"]["wrote"])
        self.assertFalse(e2[-1]["data"]["wrote"])
        c3, e3 = self.run_save("A different sentence.")
        self.assertEqual(e3[-1]["type"], "memory_conflict")

    def test_hash_mismatch_refused(self):
        code, ev = self.run_save("text", sha="1" * 64)
        self.assertEqual(code, runner.EXIT_USAGE)

    def test_invalid_candidate_refused(self):
        code, ev = self.run_save("two\nlines")
        self.assertEqual(code, runner.EXIT_USAGE)


class TestConfigureParsing(unittest.TestCase):
    def test_find_bases_nested(self):
        listing = {"connections": [
            {"provider": "ollama", "gateway_base_url": "https://api.sprites.dev/v1/gateway/ollama/conn_111"},
            {"provider": "pinecone", "gateway_base_url": "https://api.sprites.dev/v1/gateway/pinecone/conn_222/"},
            {"provider": "box", "setup_url": "https://fly.io/x"}]}
        self.assertEqual(runner._find_bases(listing), {
            "ollama": "https://api.sprites.dev/v1/gateway/ollama/conn_111",
            "pinecone": "https://api.sprites.dev/v1/gateway/pinecone/conn_222"})

    def test_redact(self):
        self.assertNotIn("conn_abcdef123456", runner.redact("https://api.sprites.dev/v1/gateway/ollama/conn_abcdef123456"))


if __name__ == "__main__":
    unittest.main()
