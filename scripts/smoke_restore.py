"""Gate 1: real checkpoint restore smoke test (T22, T23). Hard gate before frontend work.

    python scripts/smoke_restore.py

After the baseline checkpoint exists: write a unique sentinel, dirty the world (quarantine
the kitchen, move items into inventories, write life progress), write one test epitaph
through the Pinecone connector from inside the Sprite and read it back, then restore the
exact baseline, verify sentinel absent / fixture recovered / inventories and history empty
/ no runner process, and finally read the same epitaph from a NEW process.
"""
from __future__ import annotations

import base64
import secrets
import sys
import time
from datetime import datetime, timezone

from common import APP_DIR, CONFIG_PATH, WORLD_DIR, Evidence, events, load_local, save_local

from controller.sprite_client import SpriteCLI
from worker.epitaph import epitaph_sha256


def runner(*args):
    return ["python3", "-m", "worker.runner", "--world", WORLD_DIR, "--config", CONFIG_PATH, *args]


def main() -> int:
    local = load_local()
    cp = local["baseline_id"]
    cli = SpriteCLI(local["sprite_name"], local["org"])
    ev = Evidence("smoke_restore")
    failures = []

    cli.verify_target()
    cli.verify_checkpoint(cp, local.get("baseline_comment"))
    ev.step("Target and baseline identity verified", note=f"sprite={local['sprite_name']} checkpoint={cp}")

    sentinel = f"smoke-sentinel-{secrets.token_hex(6)}"
    r = cli.exec(runner("sentinel", "--name", sentinel), workdir=APP_DIR)
    ev.step("Write sentinel AFTER checkpoint", runner("sentinel", "--name", sentinel), r)
    r = cli.exec(runner("smoke-dirty"), workdir=APP_DIR)
    ev.step("Dirty the world: quarantine kitchen, fill inventories, write life progress", runner("smoke-dirty"), r)
    r = cli.exec(["sh", "-c", f"ls -R {WORLD_DIR} | head -60"])
    ev.step("World before restore", ["ls", "-R", WORLD_DIR], r)
    r = cli.exec(runner("verify-world", "--sentinels", sentinel), workdir=APP_DIR)
    pre = [e for e in events(r.stdout) if e["type"] == "world_verified"]
    if not pre or pre[-1]["data"]["clean"]:
        failures.append("world unexpectedly clean before restore")
    ev.step("verify-world BEFORE restore (expected: not clean)", runner("verify-world", "--sentinels", sentinel), r)

    run_id = f"smoke-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(2)}"
    text = "Restore smoke test: this sentence must outlive the reset."
    sha = epitaph_sha256(text)
    args = ["save-epitaph", "--run-id", run_id, "--life", "1", "--status", "ok", "--sha256", sha,
            "--text-b64", base64.b64encode(text.encode()).decode()]
    r = cli.exec(runner(*args), workdir=APP_DIR, timeout=200)
    ev.step("Write one test epitaph via the Pinecone connector from inside the sprite", runner(*args[:5]), r)
    saved = [e for e in events(r.stdout) if e["type"] == "epitaph_saved"]
    if not saved or not saved[-1]["data"]["verified"]:
        failures.append("epitaph write not verified")

    pid_before = cli.exec(["sh", "-c", "echo $$"]).stdout.strip()
    t0 = time.time()
    r = cli.restore(cp, expected_cp=cp)
    ev.step(f"Restore baseline {cp}", ["sprite", "restore", "-s", local["sprite_name"], cp], r)
    ready = cli.wait_until_ready()
    ev.step("Sprite reachable after restore", note=f"restore call {round(time.time() - t0, 1)}s; ready after {round(ready, 1)}s")

    r = cli.exec(runner("verify-world", "--sentinels", sentinel), workdir=APP_DIR)
    post = [e for e in events(r.stdout) if e["type"] == "world_verified"]
    ev.step("T22: verify-world AFTER restore (expected: clean, sentinel absent)", runner("verify-world"), r)
    if not post or not post[-1]["data"]["clean"]:
        failures.append("world not clean after restore")
    elif post[-1]["data"]["fixture_digest"] != local["fixture_digest"]:
        failures.append("fixture digest differs from baseline")
    r = cli.exec(["sh", "-c", f"ls -R {WORLD_DIR} | head -60; ls -la {WORLD_DIR}/state {WORLD_DIR}/quarantine"])
    ev.step("World after restore", ["ls", "-R", WORLD_DIR], r)
    procs = cli.runner_processes()
    ev.step("No runner process after restore", note=f"runner processes: {procs}")
    if procs:
        failures.append("runner process still active")

    r = cli.exec(runner("read-epitaphs", "--run-id", run_id, "--expected-json",
                        f'[{{"life": 1, "sha256": "{sha}"}}]'), workdir=APP_DIR, timeout=200)
    ev.step("T23: a fresh process reads the same epitaph after restore", runner("read-epitaphs", "--run-id", run_id), r)
    got = [e for e in events(r.stdout) if e["type"] == "epitaphs_read"]
    if not got or got[-1]["data"]["records"][0]["text"] != text:
        failures.append("epitaph not read back after restore")
    else:
        ev.step("Fresh reader process", note=f"reader pid={got[-1]['data'].get('pid')} (pre-restore shell pid {pid_before})")

    passed = not failures
    ev.step("RESULT", note=("GATE 1 PASSED" if passed else "GATE 1 FAILED: " + "; ".join(failures)))
    local["gate1_passed"] = passed
    save_local(local)
    print(("GATE 1 PASSED" if passed else "GATE 1 FAILED: " + "; ".join(failures)) + f"; evidence: {ev.path}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
