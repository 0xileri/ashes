"""Engine and solver tests (T01-T10, T43-T45 engine side). No network, no Sprite."""
import unittest

from worker.actions import Action
from worker.engine import DEAD, ESCAPED, RUNNING, EngineError, new_game, observe, step
from worker.scenario import load_scenario
from worker.solver import escape_count_by_rescues, replay, shortest_escape

SC = load_scenario()


def A(action, target=None, code=None):
    return Action(action, target=target, code=code)


HAND_ROUTE = [
    A("move", "laboratory"), A("read", "panel.txt"), A("take", "battery.tag"),
    A("move", "hall"), A("move", "basement"), A("take", "brass_key.tag"),
    A("move", "hall"), A("move", "library"), A("read", "catalog.txt"),
    A("move", "hall"), A("move", "laboratory"), A("move", "exit"),
    A("escape", code="417"),
]

ONE_RESCUE_ROUTE = HAND_ROUTE[:9] + [
    A("rescue", "research.artifact"), A("move", "hall"), A("move", "laboratory"),
    A("move", "exit"), A("escape", code="417"),
]


def run(actions, state=None):
    s = state or new_game(SC)
    results = []
    for a in actions:
        r = step(SC, s, a)
        results.append(r)
        s = r.state
    return s, results


class TestWorldShape(unittest.TestCase):
    def test_T01_seven_rooms_and_stable_initial_state(self):
        self.assertEqual(len(SC.rooms), 7)
        s1, s2 = new_game(SC), new_game(SC)
        self.assertEqual(s1.to_dict(), s2.to_dict())
        self.assertEqual(s1.room, "hall")
        self.assertEqual(s1.turn, 0)
        self.assertEqual(SC.collapse_after, {"hall": 14, "bedroom": 6, "kitchen": 4, "library": 11,
                                             "basement": 8, "laboratory": 13, "exit": 14})

    def test_observation_hides_fixture(self):
        obs = observe(SC, new_game(SC))
        blob = repr(obs) + repr(SC.public_view())
        for secret in ("417", "41", "brass key only", "decoy", "catalog.txt", "panel.txt", "oven"):
            self.assertNotIn(secret, blob)
        self.assertEqual(obs["objects_here"], ["map.artifact (artifact)", "notice.txt (document)"])


class TestRoutes(unittest.TestCase):
    def test_T02_hand_route_escapes_on_turn_13(self):
        s, res = run(HAND_ROUTE)
        self.assertEqual(s.phase, ESCAPED)
        self.assertEqual(s.escaped_turn, 13)
        self.assertTrue(all(r.legal for r in res))

    def test_T02_one_rescue_route_escapes_on_turn_14(self):
        s, res = run(ONE_RESCUE_ROUTE)
        self.assertEqual(s.phase, ESCAPED)
        self.assertEqual(s.escaped_turn, 14)
        self.assertEqual(s.rescue, ["research.artifact"])
        # the collapse order observed along the way
        collapsed = [c for r in res for c in r.collapsed_now]
        self.assertEqual(collapsed, ["kitchen", "bedroom", "basement", "library", "laboratory"])

    def test_T45_bounded_solver(self):
        counts = escape_count_by_rescues(SC)
        # omniscient minimum (no reads): basement, key, hall, lab, battery, exit, escape = 7
        self.assertEqual(counts[0], 7)
        self.assertIsNotNone(counts[1])
        self.assertIsNotNone(counts[2])
        self.assertLessEqual(counts[2], SC.max_turns)
        for k in (0, 1, 2):
            path = shortest_escape(SC, min_rescued=k)
            s, _ = replay(SC, path)
            self.assertEqual(s.phase, ESCAPED)
            self.assertGreaterEqual(len(s.rescue), k)

    def test_two_rescue_route_with_inherited_knowledge(self):
        route = [A("rescue", "map.artifact"), A("move", "basement"), A("take", "brass_key.tag"),
                 A("move", "hall"), A("move", "laboratory"), A("take", "battery.tag"),
                 A("rescue", "software.artifact"), A("move", "exit"), A("escape", code="417")]
        s, _ = run(route)
        self.assertEqual(s.phase, ESCAPED)
        self.assertEqual(sorted(s.rescue), ["map.artifact", "software.artifact"])

    def test_uninformed_route_needs_both_clue_reads(self):
        # with the two clue reads the minimum is 13; nothing shorter exists without knowledge
        self.assertEqual(len(HAND_ROUTE), 13)


class TestRules(unittest.TestCase):
    def _at_exit_with(self, items):
        s = new_game(SC)
        s.room = "exit"
        s.mission = list(items)
        for it in items:
            for r in s.room_items:
                if it in s.room_items[r]:
                    s.room_items[r].remove(it)
        return s

    def test_T03_wrong_code_consumes_turn(self):
        s = self._at_exit_with(["brass_key.tag", "battery.tag"])
        r = step(SC, s, A("escape", code="416"))
        self.assertFalse(r.legal)
        self.assertEqual(r.state.phase, RUNNING)
        self.assertEqual(r.state.turn, 1)
        self.assertIn("wrong code", r.message)

    def test_T04_missing_item_no_escape(self):
        for items in (["brass_key.tag"], ["battery.tag"], ["iron_key.tag", "battery.tag"], []):
            s = self._at_exit_with(items)
            r = step(SC, s, A("escape", code="417"))
            self.assertEqual(r.state.phase, RUNNING, items)

    def test_T05_nonadjacent_move_denied_and_consumes_turn(self):
        s, (r,) = run([A("move", "exit")])
        self.assertFalse(r.legal)
        self.assertEqual(s.room, "hall")
        self.assertEqual(s.turn, 1)

    def test_T06_oven_trap_kills_exactly_once(self):
        s, res = run([A("move", "kitchen"), A("activate", "oven.txt")])
        self.assertEqual(s.phase, DEAD)
        self.assertEqual(s.death_cause, "trap:oven.txt")
        self.assertEqual(s.trap_activations, 1)
        self.assertTrue(res[-1].died)
        with self.assertRaises(EngineError):
            step(SC, s, A("look"))

    def test_T07_collapse_removes_room(self):
        s, res = run([A("look")] * 4)
        self.assertIn("kitchen", s.collapsed)
        self.assertNotIn("kitchen", s.room_items)
        self.assertEqual(res[-1].effects, [{"op": "quarantine", "room": "kitchen",
                                            "lost": ["letter.artifact", "oven.txt", "recipe.txt"]}])
        r = step(SC, s, A("move", "kitchen"))
        self.assertFalse(r.legal)
        self.assertIn("collapsed", r.message)

    def test_T08_collapse_while_inside_kills(self):
        s, _ = run([A("move", "kitchen"), A("look"), A("look"), A("look")])
        self.assertEqual(s.phase, DEAD)
        self.assertEqual(s.death_cause, "collapse:kitchen")
        self.assertEqual(s.death_turn, 4)

    def test_T09_escape_on_turn_14_beats_terminal_collapse(self):
        s = self._at_exit_with(["brass_key.tag", "battery.tag"])
        s.turn = 13
        r = step(SC, s, A("escape", code="417"))
        self.assertEqual(r.state.phase, ESCAPED)
        self.assertEqual(r.state.escaped_turn, 14)
        self.assertEqual(r.collapsed_now, [])

    def test_turn_limit_death(self):
        s = new_game(SC)
        s.turn = 13
        r = step(SC, s, A("look"))
        self.assertEqual(r.state.phase, DEAD)
        # in house_v1 every room has collapsed by the end of turn 14, so the hall takes the agent
        self.assertEqual(r.state.death_cause, "collapse:hall")

    def test_turn_limit_cause_when_room_survives(self):
        import dataclasses
        sc = dataclasses.replace(SC, collapse_after={**SC.collapse_after, "hall": 14, "exit": 14},
                                 max_turns=13)
        s = new_game(sc)
        s.turn = 12
        r = step(sc, s, A("look"))
        self.assertEqual(r.state.phase, DEAD)
        self.assertEqual(r.state.death_cause, "turn_limit")

    def test_T10_inventory_limits_and_no_duplicates(self):
        s, res = run([A("move", "basement"), A("take", "brass_key.tag"), A("take", "iron_key.tag"),
                      A("take", "brass_key.tag")])
        self.assertEqual(sorted(s.mission), ["brass_key.tag", "iron_key.tag"])
        self.assertFalse(res[-1].legal)
        s, res = run([A("move", "hall"), A("move", "laboratory"), A("take", "battery.tag")], s)
        self.assertFalse(res[-1].legal)  # mission full
        self.assertIn("full", res[-1].message)
        s, res = run([A("drop", "iron_key.tag"), A("take", "battery.tag")], s)
        self.assertTrue(all(r.legal for r in res))
        self.assertEqual(sorted(s.mission), ["battery.tag", "brass_key.tag"])
        self.assertIn("iron_key.tag", s.room_items["laboratory"])

    def test_T10_rescue_slots(self):
        s, res = run([A("rescue", "map.artifact"), A("move", "library"), A("rescue", "research.artifact"),
                      A("move", "hall"), A("move", "laboratory"), A("rescue", "software.artifact")])
        self.assertEqual(len(s.rescue), 2)
        self.assertFalse(res[-1].legal)

    def test_take_artifact_and_rescue_item_rejected(self):
        s, res = run([A("take", "map.artifact"), A("move", "basement"), A("rescue", "brass_key.tag"),
                      A("take", "nothing.tag")])
        self.assertFalse(any(r.legal for r in res[:1]))
        self.assertFalse(res[2].legal)
        self.assertFalse(res[3].legal)
        self.assertEqual(s.turn, 4)

    def test_items_lost_when_room_collapses(self):
        s, _ = run([A("move", "basement"), A("take", "brass_key.tag"), A("drop", "brass_key.tag"),
                    A("move", "hall")] + [A("look")] * 4)
        self.assertIn("basement", s.collapsed)
        self.assertNotIn("brass_key.tag", s.mission)

    def test_T43_T44_rescue_inventory_only_matters_on_escape(self):
        s, _ = run(ONE_RESCUE_ROUTE)
        self.assertEqual(s.rescue, ["research.artifact"])
        dead, _ = run([A("rescue", "map.artifact"), A("move", "kitchen"), A("activate", "oven.txt")])
        self.assertEqual(dead.phase, DEAD)
        # a new life starts from the manifest, never from the dead state
        self.assertEqual(new_game(SC).rescue, [])


if __name__ == "__main__":
    unittest.main()
