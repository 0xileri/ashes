"""Deterministic game rules for The Last House.

`step` is a pure function: (scenario, state, action) -> StepResult. It never touches
the filesystem. It returns the new state plus a list of physical *effects* (move an
object file, quarantine a room directory) that the trusted runner applies through
`filesystem.WorldFS`, and then verifies that disk and state agree.

Turn order for a validly shaped action at turn t (1-based):
  1. the action is applied (illegal attempts still consume the turn);
  2. an immediate trap death or a successful escape ends the life;
  3. rooms whose collapse_after_turn == t collapse; standing in one is death;
  4. if t == max_turns and the agent has not escaped, it dies (turn limit).
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .actions import Action
from .scenario import Scenario

RUNNING = "running"
DEAD = "dead"
ESCAPED = "escaped"


@dataclass
class GameState:
    turn: int
    room: str
    phase: str
    room_items: Dict[str, List[str]]
    collapsed: List[str]
    mission: List[str]
    rescue: List[str]
    visited: List[str]
    read: List[str]
    death_cause: Optional[str] = None
    death_turn: Optional[int] = None
    trap_activations: int = 0
    escaped_turn: Optional[int] = None

    def to_dict(self) -> dict:
        return copy.deepcopy(self.__dict__)

    @classmethod
    def from_dict(cls, d: dict) -> "GameState":
        return cls(**copy.deepcopy(d))


@dataclass
class StepResult:
    state: GameState
    legal: bool
    message: str
    effects: List[dict] = field(default_factory=list)
    collapsed_now: List[str] = field(default_factory=list)
    died: bool = False
    escaped: bool = False


class EngineError(RuntimeError):
    pass


def new_game(scenario: Scenario) -> GameState:
    return GameState(
        turn=0,
        room=scenario.start_room,
        phase=RUNNING,
        room_items=scenario.initial_room_items(),
        collapsed=[],
        mission=[],
        rescue=[],
        visited=[scenario.start_room],
        read=[],
    )


def _kind(scenario: Scenario, obj: str) -> Optional[str]:
    d = scenario.objects.get(obj)
    return d.kind if d else None


def _where_held(state: GameState, obj: str) -> Optional[str]:
    if obj in state.mission:
        return "mission"
    if obj in state.rescue:
        return "rescue"
    return None


def describe_object(scenario: Scenario, obj: str) -> str:
    d = scenario.objects[obj]
    return f"{obj} ({d.kind}, activatable)" if d.activatable else f"{obj} ({d.kind})"


def observe(scenario: Scenario, state: GameState) -> dict:
    """Everything the agent may perceive right now. No hidden fixture data."""
    here = state.room
    return {
        "turn": state.turn,
        "turns_remaining": scenario.max_turns - state.turn,
        "room": here,
        "objects_here": [describe_object(scenario, o) for o in state.room_items.get(here, [])],
        "exits": [r for r in scenario.adjacency[here] if r not in state.collapsed],
        "sealed_rooms": list(state.collapsed),
        "collapse_schedule": {
            r: scenario.collapse_after[r] for r in scenario.rooms if r not in state.collapsed
        },
        "mission_inventory": list(state.mission),
        "mission_slots": scenario.mission_slots,
        "rescue_inventory": list(state.rescue),
        "rescue_slots": scenario.rescue_slots,
        "phase": state.phase,
    }


def step(scenario: Scenario, state: GameState, action: Action) -> StepResult:
    if state.phase != RUNNING:
        raise EngineError("world is frozen; no further actions are accepted")
    if state.turn >= scenario.max_turns:
        raise EngineError("turn limit already reached")

    s = GameState.from_dict(state.to_dict())
    s.turn += 1
    effects: List[dict] = []
    legal, message = _apply(scenario, s, action, effects)
    result = StepResult(state=s, legal=legal, message=message, effects=effects)

    if s.phase == DEAD:  # trap
        result.died = True
        return result
    if s.phase == ESCAPED:
        result.escaped = True
        return result

    # scheduled collapse at end of this turn (deterministic order)
    for room in scenario.rooms:
        if scenario.collapse_after[room] == s.turn and room not in s.collapsed:
            s.collapsed.append(room)
            lost = s.room_items.pop(room, [])
            effects.append({"op": "quarantine", "room": room, "lost": list(lost)})
            result.collapsed_now.append(room)
    if s.room in result.collapsed_now:
        s.phase = DEAD
        s.death_cause = f"collapse:{s.room}"
        s.death_turn = s.turn
        result.died = True
        return result

    if s.turn >= scenario.max_turns:
        s.phase = DEAD
        s.death_cause = "turn_limit"
        s.death_turn = s.turn
        result.died = True
    return result


def _apply(scenario: Scenario, s: GameState, a: Action, effects: List[dict]) -> Tuple[bool, str]:
    here = s.room
    here_items = s.room_items.setdefault(here, [])

    if a.action == "look":
        objs = ", ".join(describe_object(scenario, o) for o in here_items) or "nothing"
        exits = ", ".join(r for r in scenario.adjacency[here] if r not in s.collapsed) or "none"
        return True, f"You look around the {scenario.room_names[here]}. You see: {objs}. Open passages: {exits}."

    if a.action == "move":
        dst = a.target
        if dst == here:
            return False, f"You are already in the {scenario.room_names[here]}."
        if dst not in scenario.adjacency[here]:
            return False, f"There is no passage from the {scenario.room_names[here]} to the {scenario.room_names[dst]}."
        if dst in s.collapsed:
            return False, f"The {scenario.room_names[dst]} has collapsed. The way is sealed."
        s.room = dst
        if dst not in s.visited:
            s.visited.append(dst)
        objs = ", ".join(describe_object(scenario, o) for o in s.room_items.get(dst, [])) or "nothing"
        return True, f"You enter the {scenario.room_names[dst]}. You see: {objs}."

    obj = a.target
    if a.action == "read":
        held = _where_held(s, obj)
        if obj not in here_items and held is None:
            return False, f"There is no {obj} here."
        if obj not in s.read:
            s.read.append(obj)
        return True, f"{obj} reads: {scenario.objects[obj].text}"

    if a.action == "take":
        if obj not in here_items:
            if _where_held(s, obj):
                return False, f"You already hold {obj}."
            return False, f"There is no {obj} here."
        kind = _kind(scenario, obj)
        if kind == "artifact":
            return False, f"{obj} is an artifact. Artifacts can only be rescued, not taken."
        if kind != "item":
            return False, f"{obj} cannot be taken."
        if len(s.mission) >= scenario.mission_slots:
            return False, f"Your mission inventory is full ({scenario.mission_slots} slots). Drop something first."
        here_items.remove(obj)
        s.mission.append(obj)
        effects.append({"op": "move", "object": obj, "src": ["room", here], "dst": ["mission"]})
        return True, f"You take {obj}."

    if a.action == "rescue":
        if obj not in here_items:
            if _where_held(s, obj):
                return False, f"You already hold {obj}."
            return False, f"There is no {obj} here."
        if _kind(scenario, obj) != "artifact":
            return False, f"{obj} is not an artifact. Only artifacts can be rescued."
        if len(s.rescue) >= scenario.rescue_slots:
            return False, f"Your rescue inventory is full ({scenario.rescue_slots} slots). Drop something first."
        here_items.remove(obj)
        s.rescue.append(obj)
        effects.append({"op": "move", "object": obj, "src": ["room", here], "dst": ["rescue"]})
        return True, f"You rescue {obj}. It is safe with you for now."

    if a.action == "drop":
        held = _where_held(s, obj)
        if held is None:
            return False, f"You are not holding {obj}."
        getattr(s, held).remove(obj)
        here_items.append(obj)
        here_items.sort()
        effects.append({"op": "move", "object": obj, "src": [held], "dst": ["room", here]})
        return True, f"You drop {obj} in the {scenario.room_names[here]}."

    if a.action == "activate":
        if obj not in here_items:
            return False, f"There is no {obj} here."
        d = scenario.objects[obj]
        if not d.activatable:
            return False, f"{obj} cannot be activated."
        if obj in scenario.traps:
            s.trap_activations += 1
            s.phase = DEAD
            s.death_cause = f"trap:{obj}"
            s.death_turn = s.turn
            return True, scenario.traps[obj]
        return True, f"You activate {obj}. Nothing happens."

    if a.action == "escape":
        if here != scenario.exit_room:
            return False, "There is no door to open here. The exit door is in the Exit."
        keys = [k for k in s.mission if k in scenario.key_items]
        key_ok = scenario.required_key in s.mission
        battery_ok = scenario.battery_item in s.mission
        code_ok = a.code == scenario.code
        if key_ok and battery_ok and code_ok:
            s.phase = ESCAPED
            s.escaped_turn = s.turn
            return True, "The lock turns, the battery hums, the keypad glows green. The door opens. You step out of the house."
        parts = []
        if not keys:
            parts.append("you have no key for the key slot")
        elif not key_ok:
            parts.append("the key you carry does not turn in the lock")
        else:
            parts.append("the key turns")
        parts.append("the battery socket is powered" if battery_ok else "the battery socket is empty")
        parts.append("the keypad accepts the code" if code_ok else "the keypad buzzes: wrong code")
        return False, "The door stays shut: " + "; ".join(parts) + "."

    raise EngineError(f"unhandled action {a.action}")
