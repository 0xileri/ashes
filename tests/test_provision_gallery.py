"""scripts/provision_gallery.py: pure helpers and the print-only path. Never runs the sprite CLI."""
import importlib.util
import io
import tarfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("ashes_provision_gallery", ROOT / "scripts" / "provision_gallery.py")
pg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pg)


class TestProvisionGallery(unittest.TestCase):
    def test_names(self):
        self.assertEqual(pg.validate_name("ashes-gallery-a1b2c3"), "ashes-gallery-a1b2c3")
        for bad in ("ashes-world-a1b2c3", "ashes-gallery-", "Ashes-gallery-abc", "ashes-gallery-abc;rm -rf /",
                    "gallery-abc", ""):
            with self.assertRaises(pg.Refused, msg=bad):
                pg.validate_name(bad)
        with self.assertRaises(pg.Refused):
            pg.validate_org("my org")

    def test_payload_is_allowlisted(self):
        names = pg.payload_names(ROOT)
        for must in ("controller/app.py", "controller/store.py", "controller/static/app.js", "scripts/import_runs.py",
                     "tests/test_archive.py", "docs/evidence/runs/0c01993d-5825-4f5e-b0eb-707cac0db290.json"):
            self.assertIn(must, names)
        for n in names:
            self.assertFalse(n.endswith(("sprite_client.py", "lock.py", "local.json", ".db", ".md")), n)
            self.assertFalse(n.startswith((".ashes/", "worker/", "scenarios/", "video/")), n)
        for bad in (".ashes/local.json", ".env", "worker/runner.py", "x/gallery.db", "controller/sprite_client.py",
                    "home/.sprites/sprites.json"):
            with self.assertRaises(pg.Refused, msg=bad):
                pg.check_payload([bad])

    def test_payload_tarball_matches_allowlist(self):
        tar_path = pg.build_payload(ROOT)
        self.addCleanup(lambda: (tar_path.unlink(missing_ok=True), tar_path.parent.rmdir()))
        with tarfile.open(tar_path) as t:
            self.assertEqual(sorted(t.getnames()), sorted(pg.payload_names(ROOT)))

    def test_commands_only_target_the_gallery(self):
        cmds = pg.commands("sprite", "myorg", "ashes-gallery-abc123")
        for key, argv in cmds.items():
            pg.assert_safe(argv)
            self.assertNotIn(argv[1], ("restore", "checkpoint"), key)
            self.assertTrue("ashes-gallery-abc123" in argv, key)
        self.assertEqual(cmds["url_public"][-2:], ["--url-auth", "public"])
        self.assertIn("-m,controller.app,--archive,--host,0.0.0.0,--port,8080,--db,/home/sprite/ashes/data/gallery.db",
                      cmds["service"])
        for unsafe in (["sprite", "restore", "-s", "ashes-gallery-abc123", "v1"],
                       ["sprite", "checkpoint", "create", "-s", "ashes-gallery-abc123"],
                       ["sprite", "exec", "-s", "ashes-world-abc123", "--", "true"]):
            with self.assertRaises(pg.Refused):
                pg.assert_safe(unsafe)

    def test_print_only_runs_nothing_and_writes_nothing(self):
        local = ROOT / ".ashes" / "local.json"
        before = local.stat().st_mtime_ns if local.exists() else None
        gallery_before = pg.GALLERY_JSON.read_bytes() if pg.GALLERY_JSON.exists() else None
        out = io.StringIO()
        with mock.patch.object(pg.subprocess, "run", side_effect=AssertionError("must not run")), redirect_stdout(out):
            code = pg.main(["--org", "myorg", "--name", "ashes-gallery-abc123", "--create", "--print-only"])
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("--url-auth public", text)
        self.assertIn("sprite-env services create gallery", text)
        self.assertNotIn("ashes-world-", text)
        self.assertEqual(local.stat().st_mtime_ns if local.exists() else None, before)
        self.assertEqual(pg.GALLERY_JSON.read_bytes() if pg.GALLERY_JSON.exists() else None, gallery_before)

    def test_needs_a_known_name_unless_creating(self):
        with mock.patch.object(pg, "load_gallery", return_value={}), \
                mock.patch.object(pg.subprocess, "run", side_effect=AssertionError("must not run")):
            self.assertEqual(pg.main(["--org", "myorg", "--install-only"]), 2)
            self.assertEqual(pg.main(["--org", "myorg", "--install-only", "--create"]), 2)


if __name__ == "__main__":
    unittest.main()
