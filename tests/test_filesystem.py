"""World filesystem tests (T07 physical, T12 traversal/symlink). Uses a temp directory."""
import os
import tempfile
import unittest
from pathlib import Path

from worker.actions import Action
from worker.engine import new_game, step
from worker.filesystem import UnsafePathError, WorldFS, WorldIntegrityError
from worker.scenario import load_scenario

SC = load_scenario()


def can_symlink(tmp: Path) -> bool:
    try:
        (tmp / "probe_target").write_text("x")
        os.symlink(tmp / "probe_target", tmp / "probe_link")
        return True
    except (OSError, NotImplementedError):
        return False


class FSCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.root = self.tmp / "world"
        self.fs = WorldFS(self.root, SC)
        self.fs.initialize()

    def tearDown(self):
        self._tmp.cleanup()

    def play(self, actions):
        s = new_game(SC)
        for a in actions:
            r = step(SC, s, a)
            for e in r.effects:
                self.fs.apply(e)
            s = r.state
            self.fs.verify_matches_state(s)
        return s


class TestBaseline(FSCase):
    def test_T01_initial_hashes_stable(self):
        report = self.fs.verify_baseline()
        self.assertTrue(report["clean"], report["problems"])
        self.assertEqual(report["file_count"], 15)
        self.assertEqual(self.fs.actual_hashes(), self.fs.baseline_hashes())

    def test_refuses_to_initialize_over_existing_world(self):
        with self.assertRaises(WorldIntegrityError):
            WorldFS(self.root, SC).initialize()

    def test_sentinel_and_state_detected(self):
        self.fs.write_state_file("sentinel-life-0001", {"life": 1})
        report = self.fs.verify_baseline(sentinel_names=["sentinel-life-0001"])
        self.assertFalse(report["clean"])
        self.assertTrue(any("sentinel" in p for p in report["problems"]))

    def test_tampered_fixture_detected(self):
        (self.root / "rooms" / "hall" / "notice.txt").write_text("changed", encoding="utf-8")
        self.assertFalse(self.fs.verify_baseline()["clean"])
        with self.assertRaises(WorldIntegrityError):
            self.fs.read_verified(["room", "hall"], "notice.txt")


class TestPhysicalEffects(FSCase):
    def test_T07_collapse_moves_directory_to_quarantine(self):
        s = self.play([Action("look")] * 4)
        self.assertIn("kitchen", s.collapsed)
        self.assertFalse((self.root / "rooms" / "kitchen").exists())
        self.assertTrue((self.root / "quarantine" / "kitchen" / "oven.txt").is_file())
        with self.assertRaises(WorldIntegrityError):
            self.fs.read_verified(["room", "kitchen"], "oven.txt")  # room dir is gone
        report = self.fs.verify_baseline()
        self.assertFalse(report["clean"])

    def test_take_and_rescue_move_files(self):
        self.play([Action("rescue", target="map.artifact"), Action("move", target="basement"),
                   Action("take", target="brass_key.tag")])
        self.assertTrue((self.root / "inventory" / "rescue" / "map.artifact").is_file())
        self.assertTrue((self.root / "inventory" / "mission" / "brass_key.tag").is_file())

    def test_read_verified_returns_fixture_text(self):
        self.assertEqual(self.fs.read_verified(["room", "hall"], "notice.txt"), SC.objects["notice.txt"].text)


class TestT12PathSafety(FSCase):
    def test_traversal_identifiers_rejected(self):
        bad = ["../etc/passwd", "..", "/etc/passwd", "a/b.txt", "notice.txt/..", "NOTICE.TXT",
               "notice.txt\x00", "..\\x.txt", "x" * 80 + ".txt", "", "notice"]
        for b in bad:
            with self.assertRaises(UnsafePathError, msg=b):
                self.fs.object_path(["room", "hall"], b)
        for b in ["../hall", "hall/..", "/", "Hall", "nowhere"]:
            with self.assertRaises(UnsafePathError, msg=b):
                self.fs.room_dir(b)
        with self.assertRaises(UnsafePathError):
            self.fs._location_dir(["..", "x"])

    def test_unknown_object_rejected_even_if_well_formed(self):
        with self.assertRaises(UnsafePathError):
            self.fs.object_path(["room", "hall"], "secret.txt")

    def test_symlink_refused(self):
        if not can_symlink(self.tmp):
            self.skipTest("symlinks not permitted on this host")
        outside = self.tmp / "outside.txt"
        outside.write_text("outside", encoding="utf-8")
        target = self.root / "rooms" / "hall" / "notice.txt"
        target.unlink()
        os.symlink(outside, target)
        with self.assertRaises(UnsafePathError):
            self.fs.read_verified(["room", "hall"], "notice.txt")
        self.assertFalse(self.fs.verify_baseline()["clean"])
        self.assertEqual(outside.read_text(encoding="utf-8"), "outside")

    def test_symlinked_room_dir_refused(self):
        if not can_symlink(self.tmp):
            self.skipTest("symlinks not permitted on this host")
        elsewhere = self.tmp / "elsewhere"
        elsewhere.mkdir()
        room = self.root / "rooms" / "library"
        os.rename(room, self.tmp / "library_moved")
        os.symlink(elsewhere, room, target_is_directory=True)
        with self.assertRaises(UnsafePathError):
            self.fs.room_dir("library")

    def test_relative_root_rejected(self):
        with self.assertRaises(UnsafePathError):
            WorldFS(Path("relative/world"), SC)


if __name__ == "__main__":
    unittest.main()
