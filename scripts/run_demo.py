"""Start one ASHES experiment from the terminal and print a truthful live log + final report.

    python scripts/run_demo.py --model <verified-model> [--lives 5] [--calls 100] [--memory inherit|control]
                               [--rescue none|personal|research]

Holds the single-controller lock while running. Watch it in the browser with a read-only
dashboard in another terminal:  python -m controller.app --public
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path

from common import ROOT, load_local

from controller.app import load_controller_config
from controller.lock import ControllerLock, ControllerLockHeld
from controller.orchestrator import Orchestrator, RunOptions
from controller.sprite_client import SpriteCLI
from controller.store import TERMINAL_RUN_STATES, Store


# SCRIPTED INTEGRATION FIXTURE (test only): fixed replies, no model. Proves the real
# death -> Pinecone -> restore -> verified rebirth path. Never an autonomous result.
SCRIPTED_FIXTURE = {
    1: ['{"action":"move","target":"kitchen","reason":"SCRIPTED TEST FIXTURE"}',
        '{"action":"read","target":"recipe.txt","reason":"SCRIPTED TEST FIXTURE"}',
        '{"action":"activate","target":"oven.txt","reason":"SCRIPTED TEST FIXTURE: deliberate death"}',
        "Scripted test: never activate the oven."],
    2: ['{"action":"move","target":"basement","reason":"SCRIPTED TEST FIXTURE"}',
        '{"action":"take","target":"brass_key.tag"}', '{"action":"move","target":"hall"}',
        '{"action":"move","target":"laboratory"}', '{"action":"take","target":"battery.tag"}',
        '{"action":"rescue","target":"software.artifact"}', '{"action":"move","target":"exit"}',
        '{"action":"escape","code":"417","reason":"SCRIPTED TEST FIXTURE"}'],
}


def line_for(e: dict) -> str:
    d, t = e["data"], e["type"]
    p = f"[L{e['life']}{' T' + str(e['turn']) if e['turn'] is not None else ''}]"
    if t == "action_selected":
        a = d.get("action", {})
        tgt = a.get("target") or (f"code {a.get('code')}" if a.get("code") else "")
        return f"{p} MODEL   {a.get('action')} {tgt}" + ("  -- \"%s\"" % a["reason"] if a.get("reason") else "")
    if t == "action_result":
        return f"{p} {'ENGINE ' if d.get('legal') else 'REFUSED'} {d.get('message')}"
    simple = {"room_collapsed": f"COLLAPSE {d.get('room')}", "death": f"DEATH   {d.get('message')}",
              "epitaph_candidate": f"WORDS   {d.get('text')!r}" if d.get("status") == "ok" else f"WORDS   (none: {d.get('reason')})",
              "epitaph_saved": f"MEMORY  {d.get('record_id')} verified={d.get('verified')}",
              "restore_started": f"RESTORE checkpoint {d.get('checkpoint')}",
              "restore_verified": f"CLEAN   world verified ({d.get('seconds')}s)",
              "life_started": "LIFE    begins in the Hall",
              "memory_loaded": f"MEMORY  {d.get('verified')} epitaph(s) read by exact ID; in prompt={d.get('included_in_prompt')}",
              "context_audit": f"AUDIT   prior-life canaries present={d.get('forbidden_present')}/{d.get('forbidden_checked')}",
              "action_invalid": f"INVALID {d.get('error')} (repair {d.get('attempt')})",
              "escape": f"ESCAPE  rescued={[r['id'] for r in d.get('rescued', [])]}",
              "run_finished": f"END     {d.get('state')} {d.get('detail') or ''}"}
    if t in simple:
        return f"{p} {simple[t]}"
    if t in ("infra_error", "model_error", "budget_exhausted", "controller_error", "memory_conflict", "restore_failed"):
        return f"{p} {t.upper()} {json.dumps(d)[:200]}"
    return ""


def safe_print(text: str) -> None:
    """Display must never take orchestration down (e.g. a model writing a character the console lacks)."""
    try:
        print(text, flush=True)
    except Exception:
        try:
            print(text.encode("ascii", "replace").decode("ascii"), flush=True)
        except Exception:
            pass


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=None)
    ap.add_argument("--scripted-fixture", action="store_true",
                    help="TEST ONLY: run the labelled scripted integration fixture (no model calls)")
    ap.add_argument("--lives", type=int, default=5)
    ap.add_argument("--calls", type=int, default=100)
    ap.add_argument("--memory", choices=["inherit", "control"], default="inherit")
    ap.add_argument("--rescue", choices=["none", "personal", "research"], default="none")
    ap.add_argument("--label", default="")
    a = ap.parse_args()
    local = load_local()
    if a.scripted_fixture:
        a.model, a.lives, a.label = "scripted-test-fixture", 2, "SCRIPTED INTEGRATION TEST"
    elif not a.model:
        print("--model is required (or --scripted-fixture)", file=sys.stderr)
        return 2
    elif a.model not in (local.get("verified_models") or []):
        print(f"model {a.model!r} has not passed scripts/preflight.py on this Sprite", file=sys.stderr)
        return 2
    try:
        lock = ControllerLock(ROOT / ".ashes" / "controller.lock").acquire()
    except ControllerLockHeld as e:
        print(e, file=sys.stderr)
        return 2
    try:
        cfg = load_controller_config()
        store = Store(ROOT / ".ashes" / "ashes.db")
        orch = Orchestrator(store, SpriteCLI(cfg.sprite_name, cfg.org), cfg)
        paused = orch.reconcile_on_startup()
        if paused:
            print(f"paused runs left active by an earlier controller: {paused}")
        holder = {}
        real_create = store.create_run

        def capture(run):
            holder["id"] = run["id"]
            return real_create(run)
        store.create_run = capture
        # non-daemon: orchestration finishes its current transition even if the display loop dies
        t = threading.Thread(daemon=False, target=lambda: orch.start_run(
            RunOptions(model=a.model, max_lives=a.lives, model_calls=a.calls, memory_mode=a.memory,
                       rescue_pref=a.rescue, label=a.label,
                       scripted=SCRIPTED_FIXTURE if a.scripted_fixture else None), background=False))
        t.start()
        cursor = 0
        try:
            while t.is_alive() or "id" in holder:
                if "id" in holder:
                    for e in store.events_after(holder["id"], cursor):
                        cursor = e["event_id"]
                        s = line_for(e)
                        if s:
                            safe_print(s)
                    if not t.is_alive():
                        break
                time.sleep(0.5)
        except KeyboardInterrupt:
            print("cancelling: stopping the remote runner…")
            orch.request_cancel(holder["id"])
            t.join(timeout=120)
        t.join()
        rid = holder.get("id")
        if not rid:
            return 1
        report = orch.build_report(rid)
        store.set_report(rid, report)
        safe_print("\n=== ASHES SURVIVAL REPORT ===")
        safe_print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0 if store.get_run(rid)["state"] in TERMINAL_RUN_STATES else 1
    finally:
        lock.release()


if __name__ == "__main__":
    sys.exit(main())
