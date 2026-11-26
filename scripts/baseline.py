"""Create the clean baseline checkpoint of the world Sprite (explicit confirmation required).

    python scripts/baseline.py --confirm

Refuses unless the world verifies clean and no runner process is active. Records the
returned checkpoint ID and fixture digest in .ashes/local.json (outside the Sprite).
"""
from __future__ import annotations

import argparse
import sys

from common import APP_DIR, CONFIG_PATH, WORLD_DIR, Evidence, events, load_local, save_local

from controller.sprite_client import SpriteCLI

COMMENT_PREFIX = "ashes-baseline"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--confirm", action="store_true")
    a = ap.parse_args()
    local = load_local()
    cli = SpriteCLI(local["sprite_name"], local["org"])
    ev = Evidence("baseline")
    cli.verify_target()
    r = cli.exec(["python3", "-m", "worker.runner", "--world", WORLD_DIR, "--config", CONFIG_PATH, "verify-world"],
                 workdir=APP_DIR)
    ev.step("World verifies clean before baseline", ["python3", "-m", "worker.runner", "verify-world"], r)
    vs = [e for e in events(r.stdout) if e["type"] == "world_verified"]
    if not vs or not vs[-1]["data"]["clean"]:
        print("world is not clean; refusing to checkpoint", file=sys.stderr)
        return 1
    procs = cli.runner_processes()
    ev.step("No runner process active", note=f"runner processes: {procs}")
    if procs:
        print("a runner is active; refusing to checkpoint", file=sys.stderr)
        return 1
    if not a.confirm:
        print("world is clean. Re-run with --confirm to create the baseline checkpoint.")
        return 0
    import secrets
    comment = f"{COMMENT_PREFIX} {vs[-1]['data']['fixture_digest'][:8]}-{secrets.token_hex(3)}"
    cp = cli.checkpoint_create(comment)
    ev.step("Create baseline checkpoint", ["sprite", "checkpoint", "create", "-s", local["sprite_name"],
                                           "--comment", comment], note=f"checkpoint id: {cp}")
    info = cli.checkpoint_info(cp)
    ev.step("Checkpoint info", ["sprite", "checkpoint", "info", cp], note="```text\n" + info.strip() + "\n```")
    ev.step("Checkpoint list", ["sprite", "checkpoint", "list"], note="```text\n" + cli.checkpoint_list().strip() + "\n```")
    local.update({"baseline_id": cp, "baseline_comment": comment, "fixture_digest": vs[-1]["data"]["fixture_digest"]})
    save_local(local)
    print(f"baseline {cp} recorded; evidence: {ev.path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
