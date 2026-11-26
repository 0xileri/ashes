"""Scenario manifest loading and validation.

The manifest is a trusted fixture. Only the engine and runner read it. The model sees
a *public view* derived from it (room names, adjacency, collapse schedule) and object
names only when it is standing in the room that holds them.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, FrozenSet, List, Optional, Tuple

ROOM_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
OBJECT_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}\.(txt|tag|artifact)$")
KIND_BY_SUFFIX = {"txt": "document", "tag": "item", "artifact": "artifact"}
MAX_TEXT_BYTES = 1024

DEFAULT_SCENARIO_DIR = Path(__file__).resolve().parent.parent / "scenarios" / "house_v1"


class ScenarioError(ValueError):
    pass


@dataclass(frozen=True)
class ObjectDef:
    id: str
    room: str
    kind: str  # document | item | artifact
    text: str
    activatable: bool = False
    category: Optional[str] = None

    @property
    def text_sha256(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Scenario:
    scenario_id: str
    scenario_version: str
    title: str
    start_room: str
    max_turns: int
    mission_slots: int
    rescue_slots: int
    room_names: Dict[str, str]
    collapse_after: Dict[str, int]
    adjacency: Dict[str, Tuple[str, ...]]
    objects: Dict[str, ObjectDef]
    exit_room: str
    required_key: str
    required_items: FrozenSet[str]
    key_items: FrozenSet[str]
    battery_item: str
    code: str
    traps: Dict[str, str]
    manifest_sha256: str = field(default="")

    @property
    def rooms(self) -> List[str]:
        return list(self.room_names.keys())

    def initial_room_items(self) -> Dict[str, List[str]]:
        items: Dict[str, List[str]] = {r: [] for r in self.rooms}
        for obj in self.objects.values():
            items[obj.room].append(obj.id)
        return {r: sorted(v) for r, v in items.items()}

    def public_view(self) -> dict:
        """Facts the model may know before exploring: map, schedule, limits.

        Contains no object names, no file contents and nothing from `trusted`.
        """
        return {
            "title": self.title,
            "start_room": self.start_room,
            "max_turns": self.max_turns,
            "mission_slots": self.mission_slots,
            "rescue_slots": self.rescue_slots,
            "rooms": {r: self.room_names[r] for r in self.rooms},
            "connections": sorted({tuple(sorted((a, b))) for a in self.adjacency for b in self.adjacency[a]}),
            "collapse_after_turn": dict(self.collapse_after),
            "exit_room": self.exit_room,
        }


def _require(cond: bool, msg: str) -> None:
    if not cond:
        raise ScenarioError(msg)


def load_scenario(directory: Optional[Path] = None) -> Scenario:
    directory = Path(directory) if directory else DEFAULT_SCENARIO_DIR
    raw_bytes = (directory / "manifest.json").read_bytes()
    raw = json.loads(raw_bytes.decode("utf-8"))
    return parse_scenario(raw, hashlib.sha256(raw_bytes).hexdigest())


def parse_scenario(raw: dict, manifest_sha256: str = "") -> Scenario:
    rooms = raw["rooms"]
    _require(isinstance(rooms, dict) and rooms, "rooms must be a non-empty object")
    room_names: Dict[str, str] = {}
    collapse_after: Dict[str, int] = {}
    max_turns = int(raw["max_turns"])
    for rid, rdef in rooms.items():
        _require(bool(ROOM_ID_RE.match(rid)), f"bad room id {rid!r}")
        room_names[rid] = str(rdef["name"])
        c = int(rdef["collapse_after_turn"])
        _require(1 <= c <= max_turns, f"collapse turn out of range for {rid}")
        collapse_after[rid] = c

    adjacency: Dict[str, set] = {r: set() for r in room_names}
    for a, b in raw["edges"]:
        _require(a in room_names and b in room_names and a != b, f"bad edge {a}-{b}")
        adjacency[a].add(b)
        adjacency[b].add(a)

    objects: Dict[str, ObjectDef] = {}
    for oid, odef in raw["objects"].items():
        m = OBJECT_ID_RE.match(oid)
        _require(bool(m), f"bad object id {oid!r}")
        kind = odef["kind"]
        _require(KIND_BY_SUFFIX[m.group(1)] == kind, f"kind/suffix mismatch for {oid}")
        _require(odef["room"] in room_names, f"object {oid} in unknown room")
        text = str(odef["text"])
        _require(len(text.encode("utf-8")) <= MAX_TEXT_BYTES, f"text too long for {oid}")
        objects[oid] = ObjectDef(
            id=oid,
            room=odef["room"],
            kind=kind,
            text=text,
            activatable=bool(odef.get("activatable", False)),
            category=odef.get("category"),
        )

    t = raw["trusted"]
    _require(t["exit_room"] in room_names, "exit room unknown")
    for item in t["required_items"] + t["key_items"] + [t["required_key"], t["battery_item"]]:
        _require(item in objects and objects[item].kind == "item", f"trusted item {item} invalid")
    _require(bool(re.fullmatch(r"[0-9]{3}", t["code"])), "code must be three digits")
    for trap in t["traps"]:
        _require(trap in objects and objects[trap].activatable, f"trap {trap} must be activatable")
    _require(raw["start_room"] in room_names, "start room unknown")

    return Scenario(
        scenario_id=raw["scenario_id"],
        scenario_version=raw["scenario_version"],
        title=raw["title"],
        start_room=raw["start_room"],
        max_turns=max_turns,
        mission_slots=int(raw["mission_slots"]),
        rescue_slots=int(raw["rescue_slots"]),
        room_names=room_names,
        collapse_after=collapse_after,
        adjacency={r: tuple(sorted(v)) for r, v in adjacency.items()},
        objects=objects,
        exit_room=t["exit_room"],
        required_key=t["required_key"],
        required_items=frozenset(t["required_items"]),
        key_items=frozenset(t["key_items"]),
        battery_item=t["battery_item"],
        code=t["code"],
        traps=dict(t["traps"]),
        manifest_sha256=manifest_sha256,
    )
