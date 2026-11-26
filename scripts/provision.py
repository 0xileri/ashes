"""Provision (or select) the dedicated ASHES world Sprite and install the worker into it.

    python scripts/provision.py --org ileri [--name ashes-world-xxxx] [--create]

Creates a Sprite only with --create (owner-approved). Installs worker code and scenario,
builds the pristine world, and verifies it. It does NOT create the baseline checkpoint:
run scripts/baseline.py for that after reviewing the output.
"""
from __future__ import annotations

import argparse
import io
import secrets
import sys
import tarfile
import tempfile
from pathlib import Path

from common import APP_DIR, CONFIG_PATH, ROOT, WORLD_DIR, Evidence, events, load_local, save_local

from controller.sprite_client import SPRITE_NAME_RE, SpriteCLI, SpriteError

PAYLOAD_DIRS = ["worker", "scenarios", "tests"]


def build_payload() -> Path:
    tmp = Path(tempfile.mkdtemp(prefix="ashes-payload-"))
    out = tmp / "ashes-app.tar.gz"
    with tarfile.open(out, "w:gz") as tar:
        for d in PAYLOAD_DIRS:
            for p in sorted((ROOT / d).rglob("*")):
                if p.is_file() and "__pycache__" not in p.parts and p.suffix in (".py", ".json"):
                    tar.add(p, arcname=p.relative_to(ROOT).as_posix())
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--org", required=True)
    ap.add_argument("--name", default=None)
    ap.add_argument("--create", action="store_true", help="create the Sprite (owner-approved)")
    ap.add_argument("--reinstall", action="store_true", help="wipe app + world before installing (pre-baseline only)")
    a = ap.parse_args()
    local = load_local()
    name = a.name or local.get("sprite_name") or f"ashes-world-{secrets.token_hex(3)}"
    if not SPRITE_NAME_RE.match(name):
        print("sprite name must match ashes-world-*", file=sys.stderr)
        return 2
    ev = Evidence("provision")
    cli = SpriteCLI(name, a.org)

    listed = cli.list_names()
    ev.step("Existing ASHES sprites in org", note=f"{listed}")
    if name not in listed:
        if not a.create:
            print(f"{name} does not exist; rerun with --create to create it", file=sys.stderr)
            return 2
        r = cli.run([cli.cli, "create", "-o", a.org, "--skip-console", "--label", "ashes", name], timeout=300)
        ev.step("Create dedicated sprite", [cli.cli, "create", "-o", a.org, "--skip-console", "--label", "ashes", name], r)
    local.update({"sprite_name": name, "org": a.org})
    save_local(local)
    ev.step("Sprite info", None, cli.run([cli.cli, "info", "-o", a.org, name], timeout=60, check=False))
    ev.step("Python inside sprite", ["python3", "--version"], cli.exec(["python3", "--version"]))
    ev.step("OS inside sprite", ["cat", "/etc/os-release"], cli.exec(["sh", "-c", "head -3 /etc/os-release; id; pwd"]))

    if local.get("baseline_id") and not a.reinstall:
        print("a baseline already exists; refusing to modify the world (use a new sprite or --reinstall deliberately)",
              file=sys.stderr)
        return 2
    if a.reinstall:
        r = cli.exec(["sh", "-c", "rm -rf /home/sprite/ashes/app /home/sprite/ashes/world"])
        ev.step("Reinstall: remove previous app and world (pre-baseline)", None, r)
        local.pop("baseline_id", None)
        save_local(local)

    payload = build_payload()
    cli.exec(["mkdir", "-p", APP_DIR, "/home/sprite/ashes/config"], check=True)
    cli.push_file(str(payload), "/home/sprite/ashes/ashes-app.tar.gz")
    r = cli.exec(["sh", "-c", f"cd {APP_DIR} && tar -xzf /home/sprite/ashes/ashes-app.tar.gz && "
                              "rm /home/sprite/ashes/ashes-app.tar.gz && find . -type f | wc -l"], check=True)
    ev.step("Install worker code", ["sprite", "file", "push", "ashes-app.tar.gz", "..."], r)

    worker_tests = ["tests.test_engine", "tests.test_filesystem", "tests.test_validation", "tests.test_memory",
                    "tests.test_runner"]  # controller tests run on the controller host, not in the world
    r = cli.exec(["python3", "-m", "unittest", *worker_tests], workdir=APP_DIR, timeout=300)
    ev.step("Offline worker unit tests inside the sprite (Linux; includes symlink tests)",
            ["python3", "-m", "unittest", *worker_tests], r)

    r = cli.exec(["python3", "-m", "worker.runner", "--world", WORLD_DIR, "--config", CONFIG_PATH, "init-world"],
                 workdir=APP_DIR)
    ev.step("Initialize world fixture", ["python3", "-m", "worker.runner", "init-world"], r)
    r = cli.exec(["python3", "-m", "worker.runner", "--world", WORLD_DIR, "--config", CONFIG_PATH, "verify-world"],
                 workdir=APP_DIR)
    ev.step("Verify pristine world", ["python3", "-m", "worker.runner", "verify-world"], r)
    vs = [e for e in events(r.stdout) if e["type"] == "world_verified"]
    if not vs or not vs[-1]["data"]["clean"]:
        print("world did not verify clean", file=sys.stderr)
        return 1
    local["fixture_digest"] = vs[-1]["data"]["fixture_digest"]
    save_local(local)
    print(f"provisioned {name}; evidence: {ev.path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
