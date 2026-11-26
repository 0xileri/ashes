"""Manual reconciliation of a run left mid-transition by a controller interruption (read-only on Pinecone).

    python scripts/reconcile.py <run_id> [--close "reason"]

Fails closed. It never writes memory and never restores. For a life frozen at EPITAPH_FROZEN
it reads the exact Pinecone record from inside the Sprite and, only if text hash matches
the frozen ledger hash, commits EPITAPH_VERIFIED. It confirms no runner process is alive.
The run is then left PAUSED_RECONCILIATION (closed with --close); automatic resume is not
implemented.
"""
from __future__ import annotations

import argparse
import json
import sys

from common import APP_DIR, CONFIG_PATH, ROOT, WORLD_DIR, events, load_local

from controller.lock import ControllerLock, ControllerLockHeld
from controller.sprite_client import SpriteCLI
from controller.store import TERMINAL_RUN_STATES, Store, now


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run_id")
    ap.add_argument("--close", default=None)
    a = ap.parse_args()
    try:
        lock = ControllerLock(ROOT / ".ashes" / "controller.lock").acquire()
    except ControllerLockHeld as e:
        print(e, file=sys.stderr)
        return 2
    try:
        local = load_local()
        store = Store(ROOT / ".ashes" / "ashes.db")
        run = store.get_run(a.run_id)
        if not run:
            print("no such run", file=sys.stderr)
            return 2
        cli = SpriteCLI(local["sprite_name"], local["org"])
        procs = cli.runner_processes()
        print(f"run {a.run_id} state={run['state']}; runner processes in sprite: {procs}")
        if procs:
            print("a runner is still alive; not reconciling", file=sys.stderr)
            return 1
        if run["state"] not in TERMINAL_RUN_STATES:
            store.set_run_state(a.run_id, "PAUSED_RECONCILIATION", "controller interrupted; manual reconciliation")
        for l in store.lives(a.run_id):
            if l["state"] != "EPITAPH_FROZEN":
                continue
            r = cli.exec(["python3", "-m", "worker.runner", "--world", WORLD_DIR, "--config", CONFIG_PATH,
                          "read-epitaphs", "--run-id", a.run_id, "--expected-json",
                          json.dumps([{"life": l["life"], "sha256": l["epitaph_sha256"]}])], workdir=APP_DIR, timeout=200)
            got = [e for e in events(r.stdout) if e["type"] == "epitaphs_read"]
            if got and got[-1]["data"]["records"][0]["sha256"] == l["epitaph_sha256"]:
                store.transition_life(a.run_id, l["life"], "EPITAPH_VERIFIED", epitaph_record_id=f"life-{l['life']:04d}",
                                      epitaph_verified_at=now(), detail="verified during manual reconciliation (read-only)")
                store.add_evidence(a.run_id, "reconciliation", {"life": l["life"], "record": f"life-{l['life']:04d}",
                                                                "frozen_sha256": l["epitaph_sha256"], "matched": True,
                                                                "pinecone_writes": 0})
                print(f"life {l['life']}: Pinecone record matches frozen hash; EPITAPH_VERIFIED committed (no write)")
            else:
                store.add_evidence(a.run_id, "reconciliation", {"life": l["life"], "matched": False})
                print(f"life {l['life']}: record missing or different; left EPITAPH_FROZEN for operator decision")
        if a.close:
            detail = f"closed after manual reconciliation: {a.close}"
            with store.tx() as c:
                c.execute("UPDATE runs SET state_detail=?, ended_at=COALESCE(ended_at, ?) WHERE id=?",
                          (detail, now(), a.run_id))
            seq = store.next_controller_seq(a.run_id)
            store.add_event(a.run_id, 0, "controller", seq, "run_finished", None,
                            {"state": "PAUSED_RECONCILIATION", "detail": detail})
            print(detail)
        return 0
    finally:
        lock.release()


if __name__ == "__main__":
    sys.exit(main())
