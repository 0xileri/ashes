"""Bounded exhaustive search over the deterministic engine (test and calibration tool).

The solver is omniscient: it knows the fixture and ignores what the agent would need to
read to learn the code. It is used only to prove that the fixed scenario is solvable and
to measure how much slack inherited knowledge buys. It is never shown to the model.
"""
from __future__ import annotations

from collections import deque
from typing import Dict, List, Optional, Tuple

from .actions import Action
from .engine import ESCAPED, RUNNING, GameState, new_game, step
from .scenario import Scenario


def _key(s: GameState) -> Tuple:
    return (
        s.turn,
        s.room,
        tuple(sorted((r, tuple(v)) for r, v in s.room_items.items())),
        tuple(sorted(s.collapsed)),
        tuple(sorted(s.mission)),
        tuple(sorted(s.rescue)),
    )


def candidate_actions(scenario: Scenario, s: GameState, allow_drop: bool = True) -> List[Action]:
    acts: List[Action] = []
    for r in scenario.adjacency[s.room]:
        if r not in s.collapsed:
            acts.append(Action("move", target=r))
    for o in s.room_items.get(s.room, []):
        kind = scenario.objects[o].kind
        if kind == "item" and len(s.mission) < scenario.mission_slots:
            acts.append(Action("take", target=o))
        if kind == "artifact" and len(s.rescue) < scenario.rescue_slots:
            acts.append(Action("rescue", target=o))
    if allow_drop:
        for o in s.mission + s.rescue:
            acts.append(Action("drop", target=o))
    if s.room == scenario.exit_room:
        acts.append(Action("escape", code=scenario.code))
    return acts


def shortest_escape(scenario: Scenario, min_rescued: int = 0,
                    start: Optional[GameState] = None) -> Optional[List[Action]]:
    """Breadth-first search for the fewest-turn escape carrying >= min_rescued artifacts.

    Read and look actions only spend turns, so the omniscient search skips them; callers
    add the reads an uninformed agent would need and re-check with `replay`.
    """
    s0 = start or new_game(scenario)
    queue = deque([(s0, [])])
    seen = {_key(s0)}
    while queue:
        s, path = queue.popleft()
        for a in candidate_actions(scenario, s):
            res = step(scenario, s, a)
            ns = res.state
            if ns.phase == ESCAPED:
                if len(ns.rescue) >= min_rescued:
                    return path + [a]
                continue
            if ns.phase != RUNNING:
                continue
            k = _key(ns)
            if k in seen:
                continue
            seen.add(k)
            queue.append((ns, path + [a]))
    return None


def replay(scenario: Scenario, actions: List[Action]) -> Tuple[GameState, List[dict]]:
    s = new_game(scenario)
    log = []
    for a in actions:
        res = step(scenario, s, a)
        log.append({"turn": res.state.turn, "action": a.to_public(), "legal": res.legal,
                    "collapsed": res.collapsed_now, "phase": res.state.phase})
        s = res.state
        if s.phase != RUNNING:
            break
    return s, log


def escape_count_by_rescues(scenario: Scenario) -> Dict[int, Optional[int]]:
    out: Dict[int, Optional[int]] = {}
    for k in range(scenario.rescue_slots + 1):
        path = shortest_escape(scenario, min_rescued=k)
        out[k] = len(path) if path else None
    return out
