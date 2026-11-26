"""Allowlisted, path-safe access to the disposable world filesystem.

Layout under the fixed world root:

    rooms/<room_id>/<object_id>     intact rooms and the objects lying in them
    quarantine/<room_id>/...        collapsed rooms, moved here whole; never readable by the game
    inventory/mission/<object_id>   mission items held (keys, battery)
    inventory/rescue/<object_id>    rescued artifacts
    state/                          current-life progress, sentinel and runner lock

Every path is built from manifest identifiers only. Identifiers are pattern-checked,
`..`, separators and absolute paths are impossible by construction and rejected anyway,
every component under the root is checked with lstat so symlinks are refused, and
objects must be regular files. Nothing is ever deleted: collapse is a rename into
quarantine, and the whole tree is reset only by restoring the Sprite checkpoint.
"""
from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path
from typing import Dict, List, Optional

from .scenario import OBJECT_ID_RE, ROOM_ID_RE, Scenario

TOP_LEVEL = ("rooms", "quarantine", "inventory", "state")


class WorldIntegrityError(RuntimeError):
    pass


class UnsafePathError(WorldIntegrityError):
    pass


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class WorldFS:
    def __init__(self, root: Path, scenario: Scenario):
        root = Path(root)
        if not root.is_absolute():
            raise UnsafePathError("world root must be absolute")
        self.root = root
        self.scenario = scenario

    # ---- safe path construction -------------------------------------------------
    def _check_component(self, name: str, pattern) -> None:
        if not isinstance(name, str) or not pattern.match(name):
            raise UnsafePathError("malformed identifier")
        if name in (".", "..") or "/" in name or "\\" in name or "\x00" in name:
            raise UnsafePathError("malformed identifier")

    def _assert_no_symlinks(self, path: Path) -> None:
        """Every existing component from the root down must be a real dir/file, not a link."""
        rel = path.relative_to(self.root)
        cur = self.root
        st = os.lstat(cur)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            raise UnsafePathError("world root is not a real directory")
        for part in rel.parts:
            cur = cur / part
            try:
                st = os.lstat(cur)
            except FileNotFoundError:
                return
            if stat.S_ISLNK(st.st_mode):
                raise UnsafePathError("symlink inside world root refused")

    def _inside(self, path: Path) -> Path:
        resolved_root = self.root.resolve()
        resolved = path.resolve()
        if resolved != resolved_root and resolved_root not in resolved.parents:
            raise UnsafePathError("path escapes world root")
        self._assert_no_symlinks(path)
        return path

    def room_dir(self, room: str) -> Path:
        self._check_component(room, ROOM_ID_RE)
        if room not in self.scenario.room_names:
            raise UnsafePathError("unknown room")
        return self._inside(self.root / "rooms" / room)

    def quarantine_dir(self, room: str) -> Path:
        self._check_component(room, ROOM_ID_RE)
        if room not in self.scenario.room_names:
            raise UnsafePathError("unknown room")
        return self._inside(self.root / "quarantine" / room)

    def inventory_dir(self, which: str) -> Path:
        if which not in ("mission", "rescue"):
            raise UnsafePathError("unknown inventory")
        return self._inside(self.root / "inventory" / which)

    def state_dir(self) -> Path:
        return self._inside(self.root / "state")

    def _location_dir(self, loc: List[str]) -> Path:
        if loc[0] == "room" and len(loc) == 2:
            return self.room_dir(loc[1])
        if loc[0] in ("mission", "rescue") and len(loc) == 1:
            return self.inventory_dir(loc[0])
        raise UnsafePathError("bad location")

    def object_path(self, loc: List[str], obj: str) -> Path:
        self._check_component(obj, OBJECT_ID_RE)
        if obj not in self.scenario.objects:
            raise UnsafePathError("unknown object")
        return self._inside(self._location_dir(loc) / obj)

    # ---- world creation (provisioning only, before the baseline checkpoint) -------
    def initialize(self) -> Dict[str, str]:
        if self.root.exists() and any(self.root.iterdir()):
            raise WorldIntegrityError("world root is not empty; refusing to initialize over it")
        self.root.mkdir(parents=True, exist_ok=True)
        for top in TOP_LEVEL:
            (self.root / top).mkdir(exist_ok=True)
        (self.root / "inventory" / "mission").mkdir(exist_ok=True)
        (self.root / "inventory" / "rescue").mkdir(exist_ok=True)
        for room in self.scenario.rooms:
            (self.root / "rooms" / room).mkdir()
        for obj in self.scenario.objects.values():
            p = self.object_path(["room", obj.room], obj.id)
            with open(p, "x", encoding="utf-8", newline="\n") as fh:
                fh.write(obj.text)
        return self.baseline_hashes()

    # ---- hashing and verification ------------------------------------------------
    def baseline_hashes(self) -> Dict[str, str]:
        """Expected hashes of the pristine fixture (derived from the manifest)."""
        return {
            f"rooms/{o.room}/{o.id}": sha256_bytes(o.text.encode("utf-8"))
            for o in sorted(self.scenario.objects.values(), key=lambda x: (x.room, x.id))
        }

    def _walk_files(self, base: Path) -> Dict[str, Path]:
        out: Dict[str, Path] = {}
        if not base.exists():
            return out
        for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
            for name in dirnames + filenames:
                p = Path(dirpath) / name
                if stat.S_ISLNK(os.lstat(p).st_mode):
                    raise UnsafePathError(f"symlink found: {p.relative_to(self.root).as_posix()}")
            for name in filenames:
                p = Path(dirpath) / name
                out[p.relative_to(self.root).as_posix()] = p
        return out

    def actual_hashes(self) -> Dict[str, str]:
        files = self._walk_files(self.root / "rooms")
        out = {}
        for rel, p in sorted(files.items()):
            st = os.lstat(p)
            if not stat.S_ISREG(st.st_mode):
                raise UnsafePathError("non-regular file in rooms")
            out[rel] = sha256_bytes(p.read_bytes())
        return out

    def verify_baseline(self, sentinel_names: Optional[List[str]] = None) -> dict:
        """Check that the world is exactly the pristine fixture. Returns a report dict."""
        problems: List[str] = []
        try:
            for top in TOP_LEVEL:
                p = self.root / top
                if not p.is_dir() or stat.S_ISLNK(os.lstat(p).st_mode):
                    problems.append(f"missing or unsafe top-level dir {top}")
            expected = self.baseline_hashes()
            actual = self.actual_hashes()
            if actual != expected:
                missing = sorted(set(expected) - set(actual))
                extra = sorted(set(actual) - set(expected))
                changed = sorted(k for k in expected if k in actual and actual[k] != expected[k])
                problems.append(f"fixture mismatch missing={missing} extra={extra} changed={changed}")
            for room in self.scenario.rooms:
                if not (self.root / "rooms" / room).is_dir():
                    problems.append(f"room dir missing: {room}")
            if self._walk_files(self.root / "quarantine") or any((self.root / "quarantine").iterdir()):
                problems.append("quarantine not empty")
            for inv in ("mission", "rescue"):
                if any((self.root / "inventory" / inv).iterdir()):
                    problems.append(f"{inv} inventory not empty")
            state_entries = sorted(p.name for p in (self.root / "state").iterdir())
            if state_entries:
                problems.append(f"state dir not empty: {state_entries}")
            for name in sentinel_names or []:
                if (self.root / "state" / name).exists():
                    problems.append(f"sentinel present: {name}")
        except (OSError, WorldIntegrityError) as exc:
            problems.append(f"verification error: {type(exc).__name__}")
        manifest_hash = sha256_bytes(json.dumps(self.baseline_hashes(), sort_keys=True).encode())
        return {"clean": not problems, "problems": problems, "fixture_digest": manifest_hash,
                "file_count": len(self.baseline_hashes())}

    # ---- applying engine effects ----------------------------------------------------
    def apply(self, effect: dict) -> None:
        op = effect["op"]
        if op == "move":
            src = self.object_path(effect["src"], effect["object"])
            dst = self.object_path(effect["dst"], effect["object"])
            st = os.lstat(src)
            if not stat.S_ISREG(st.st_mode):
                raise UnsafePathError("object is not a regular file")
            if dst.exists():
                raise WorldIntegrityError("destination already exists")
            os.rename(src, dst)
        elif op == "quarantine":
            src = self.room_dir(effect["room"])
            dst = self.quarantine_dir(effect["room"])
            if dst.exists():
                raise WorldIntegrityError("room already quarantined")
            os.rename(src, dst)
        else:
            raise WorldIntegrityError("unknown effect")

    def read_verified(self, loc: List[str], obj: str) -> str:
        p = self.object_path(loc, obj)
        try:
            st = os.lstat(p)
        except FileNotFoundError:
            raise WorldIntegrityError("object missing from expected location")
        if not stat.S_ISREG(st.st_mode) or st.st_size > 4096:
            raise UnsafePathError("object is not a small regular file")
        data = p.read_bytes()
        if sha256_bytes(data) != self.scenario.objects[obj].text_sha256:
            raise WorldIntegrityError("object contents differ from fixture")
        return data.decode("utf-8")

    def verify_matches_state(self, state) -> None:
        """Disk must agree exactly with engine state after every action."""
        expected = set()
        for room, items in state.room_items.items():
            if room in state.collapsed:
                continue
            for o in items:
                expected.add(f"rooms/{room}/{o}")
        for o in state.mission:
            expected.add(f"inventory/mission/{o}")
        for o in state.rescue:
            expected.add(f"inventory/rescue/{o}")
        actual = set(self._walk_files(self.root / "rooms")) | set(self._walk_files(self.root / "inventory"))
        if expected != actual:
            raise WorldIntegrityError(
                f"disk/state mismatch missing={sorted(expected - actual)} extra={sorted(actual - expected)}")
        for room in self.scenario.rooms:
            in_q = (self.root / "quarantine" / room).is_dir()
            in_r = (self.root / "rooms" / room).is_dir()
            if room in state.collapsed and not (in_q and not in_r):
                raise WorldIntegrityError(f"collapsed room {room} not quarantined")
            if room not in state.collapsed and not (in_r and not in_q):
                raise WorldIntegrityError(f"intact room {room} missing")

    # ---- life-local state ---------------------------------------------------------
    def write_state_file(self, name: str, payload: dict) -> Path:
        if not isinstance(name, str) or not name.replace("-", "").replace("_", "").replace(".", "").isalnum() or ".." in name:
            raise UnsafePathError("bad state file name")
        p = self._inside(self.state_dir() / name)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
        os.replace(tmp, p)
        return p
