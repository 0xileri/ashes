"""Life state machine: run -> life -> death -> epitaph -> restore -> verified rebirth.

The orchestrator is the only component that may restore the Sprite. It persists each
transition in the SQLite ledger before acting, fences workers (one controller, one remote
runner, per-life lease), and fails closed: anything ambiguous pauses the run in
PAUSED_RECONCILIATION instead of guessing.
"""
from __future__ import annotations

import base64
import json
import secrets
import threading
import time
import traceback
import uuid
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from .store import Store, TransitionError, now

EVENT_PREFIX = "@@ASHES@@ "
WORKER_EVENT_TYPES = {
    "worker_started", "memory_loaded", "life_started", "context_audit", "action_invalid", "action_selected",
    "action_result", "room_collapsed", "escape", "death", "epitaph_invalid", "epitaph_unavailable",
    "epitaph_candidate", "life_finished", "budget_exhausted", "model_error", "infra_error", "epitaph_saved",
    "memory_conflict", "world_verified", "epitaphs_read",
}
# fields never forwarded to the spectator log
PRIVATE_KEYS = {"lease", "sentinel", "pid"}
MAX_LIVES_ABSOLUTE = 10
MAX_TURNS = 14


@dataclass
class ControllerConfig:
    sprite_name: str
    org: str
    baseline_id: str
    baseline_comment: str
    baseline_digest: str
    app_dir: str = "/home/sprite/ashes/app"
    world_dir: str = "/home/sprite/ashes/world"
    config_path: str = "/home/sprite/ashes/config/worker.json"
    python: str = "python3"
    life_watchdog_seconds: float = 900.0
    max_lives_default: int = 5
    model_calls_default: int = 100
    model_calls_approved_max: int = 100
    scenario_version: str = "1.0.0"


@dataclass
class RunOptions:
    model: str
    max_lives: int = 5
    model_calls: int = 100
    memory_mode: str = "inherit"
    rescue_pref: str = "none"
    label: str = ""
    scripted: Optional[Dict[int, List[str]]] = None  # TEST ONLY: scripted integration fixture per life


def sanitize(value, depth=0):
    if depth > 6:
        return None
    if isinstance(value, dict):
        return {str(k)[:64]: sanitize(v, depth + 1) for k, v in value.items() if k not in PRIVATE_KEYS}
    if isinstance(value, list):
        return [sanitize(v, depth + 1) for v in value[:50]]
    if isinstance(value, str):
        if "api.sprites.dev/v1/gateway/" in value or "Authorization" in value or "Bearer " in value:
            return "[redacted]"
        return value[:2000]
    if isinstance(value, bool) or value is None or isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if value == value and abs(value) != float("inf") else None
    return str(value)[:200]


class Orchestrator:
    def __init__(self, store: Store, client, cfg: ControllerConfig, sleep: Callable[[float], None] = time.sleep):
        self.store = store
        self.client = client
        self.cfg = cfg
        self.sleep = sleep
        self._cancel: Dict[str, bool] = {}
        self._threads: Dict[str, threading.Thread] = {}
        self._run_lock = threading.Lock()
        self.live: Dict[str, dict] = {}  # in-memory phase hints for the dashboard

    # ---- controller events ---------------------------------------------------------------
    def cevent(self, run_id: str, life: int, type_: str, turn: Optional[int] = None, **data) -> None:
        seq = self.store.next_controller_seq(run_id)
        self.store.add_event(run_id, life, "controller", seq, type_, turn, sanitize(data))

    def set_phase(self, run_id: str, phase: str, **extra) -> None:
        self.live[run_id] = {"phase": phase, "since": now(), **extra}
        self.cevent(run_id, extra.get("life", 0), "phase", phase=phase, **{k: v for k, v in extra.items() if k != "life"})

    # ---- startup reconciliation ------------------------------------------------------------
    def reconcile_on_startup(self) -> List[str]:
        """Fail closed: any run left active by a previous controller process is paused."""
        paused = []
        for run in self.store.active_runs():
            self.store.set_run_state(run["id"], "PAUSED_RECONCILIATION",
                                     "controller restarted while run was active; manual reconciliation required")
            paused.append(run["id"])
        return paused

    # ---- run start ----------------------------------------------------------------------
    def start_run(self, opts: RunOptions, background: bool = True) -> str:
        if opts.memory_mode not in ("inherit", "control"):
            raise ValueError("memory mode must be inherit or control")
        if not 1 <= opts.max_lives <= MAX_LIVES_ABSOLUTE:
            raise ValueError(f"max_lives must be 1..{MAX_LIVES_ABSOLUTE}")
        if not 2 <= opts.model_calls <= self.cfg.model_calls_approved_max:
            raise ValueError(f"model_calls must be 2..{self.cfg.model_calls_approved_max} (approved budget)")
        if opts.rescue_pref not in ("none", "personal", "research"):
            raise ValueError("bad rescue preference")
        with self._run_lock:
            if self.store.active_runs():
                raise TransitionError("another run is active")
            run_id = str(uuid.uuid4())
            self.store.create_run({
                "id": run_id, "model": opts.model, "scenario_version": self.cfg.scenario_version,
                "sprite_name": self.cfg.sprite_name, "baseline_id": self.cfg.baseline_id,
                "baseline_digest": self.cfg.baseline_digest, "max_lives": opts.max_lives,
                "model_calls_cap": opts.model_calls,
                "config": {"memory_mode": opts.memory_mode, "rescue_pref": opts.rescue_pref, "label": opts.label,
                           "max_turns": MAX_TURNS, "model": opts.model, "scripted_fixture": bool(opts.scripted)},
            })
        self._cancel[run_id] = False
        if background:
            t = threading.Thread(target=self._run_safely, args=(run_id, opts), daemon=True, name=f"run-{run_id[:8]}")
            self._threads[run_id] = t
            t.start()
        else:
            self._run_safely(run_id, opts)
        return run_id

    def request_cancel(self, run_id: str) -> None:
        self._cancel[run_id] = True
        self.cevent(run_id, 0, "cancel_requested")

    def _run_safely(self, run_id: str, opts: RunOptions) -> None:
        try:
            self._run(run_id, opts)
        except Exception as exc:  # fail closed
            detail = f"{type(exc).__name__}: {str(exc)[:300]}"
            self.cevent(run_id, 0, "controller_error", detail=detail, trace=traceback.format_exc()[-1500:])
            try:
                self.store.set_run_state(run_id, "PAUSED_RECONCILIATION", detail)
            except TransitionError:
                pass
        finally:
            self.live.pop(run_id, None)
            try:
                self.store.set_report(run_id, self.build_report(run_id))
            except Exception:
                pass

    # ---- verification helpers -----------------------------------------------------------------
    def _runner_argv(self, *args: str) -> List[str]:
        return [self.cfg.python, "-m", "worker.runner", "--world", self.cfg.world_dir,
                "--config", self.cfg.config_path, *args]

    def _collect(self, res_stdout: str) -> List[dict]:
        out = []
        for line in res_stdout.splitlines():
            if line.startswith(EVENT_PREFIX):
                try:
                    out.append(json.loads(line[len(EVENT_PREFIX):]))
                except json.JSONDecodeError:
                    pass
        return out

    def verify_world(self, run_id: str, life: int, sentinels: List[str]) -> dict:
        args = ["verify-world"]
        if sentinels:
            args += ["--sentinels", ",".join(sentinels)]
        r = self.client.exec(self._runner_argv(*args), timeout=120, workdir=self.cfg.app_dir)
        evs = [e for e in self._collect(r.stdout) if e.get("type") == "world_verified"]
        if not evs:
            return {"clean": False, "problems": [f"verify-world produced no result (rc={r.rc})"]}
        d = evs[-1]["data"]
        if d.get("fixture_digest") != self.cfg.baseline_digest:
            d = {**d, "clean": False, "problems": d.get("problems", []) + ["fixture digest differs from baseline"]}
        return d

    def ensure_no_runner(self) -> List[str]:
        return self.client.runner_processes()

    # ---- main loop ----------------------------------------------------------------------
    def _run(self, run_id: str, opts: RunOptions) -> None:
        self.set_phase(run_id, "verifying_target")
        target = self.client.verify_target()
        cp = self.client.verify_checkpoint(self.cfg.baseline_id, self.cfg.baseline_comment)
        self.store.add_evidence(run_id, "target_verified", {**target, **cp})
        if self.ensure_no_runner():
            self.store.set_run_state(run_id, "PAUSED_RECONCILIATION", "a runner process is already active in the Sprite")
            return
        report = self.verify_world(run_id, 1, [])
        self.store.add_evidence(run_id, "initial_world", report)
        if not report.get("clean"):
            # a new run always starts from a fresh baseline (e.g. after a previous escape)
            cp = self.cfg.baseline_id
            self.set_phase(run_id, "restoring", life=0)
            self.cevent(run_id, 0, "baseline_reset", checkpoint=cp, reason="world not clean before life 1")
            try:
                self.client.verify_target()
                self.client.verify_checkpoint(cp, self.cfg.baseline_comment)
                self.client.restore(cp, expected_cp=cp)
                self.client.wait_until_ready()
            except Exception as e:
                self.store.set_run_state(run_id, "PAUSED_RECONCILIATION", f"pre-run restore of {cp} failed: {str(e)[:200]}")
                return
            report = self.verify_world(run_id, 1, [])
            self.store.add_evidence(run_id, "initial_world_after_reset", report)
            if not report.get("clean") or self.ensure_no_runner():
                self.store.set_run_state(run_id, "INFRA_ERROR", "world is not at the clean baseline before life 1")
                return
        self.store.set_run_state(run_id, "RUNNING")
        self.cevent(run_id, 0, "run_started", model=opts.model, max_lives=opts.max_lives,
                    model_calls_cap=opts.model_calls, memory_mode=opts.memory_mode, rescue_pref=opts.rescue_pref,
                    baseline=self.cfg.baseline_id, sprite=self.cfg.sprite_name)
        self.store.create_life(run_id, 1, "READY", secrets.token_hex(8), "ember-" + secrets.token_hex(4))

        life = 1
        while True:
            outcome = self._run_life(run_id, life, opts)
            if outcome != "rebirth":
                break
            life += 1
        run = self.store.get_run(run_id)
        self.cevent(run_id, life, "run_finished", state=run["state"], detail=run["state_detail"])

    def _cancelled(self, run_id: str) -> bool:
        return bool(self._cancel.get(run_id))

    def _finish_cancel(self, run_id: str, life: int) -> str:
        try:
            self.client.kill_runners()
            for _ in range(10):
                if not self.ensure_no_runner():
                    self.store.transition_life(run_id, life, "ABORTED", detail="cancelled", ended_at=now(),
                                               outcome="cancelled")
                    self.store.set_run_state(run_id, "CANCELLED", "operator cancelled; remote runner confirmed stopped")
                    return "stop"
                self.sleep(2)
        except Exception:
            pass
        self.store.set_run_state(run_id, "PAUSED_RECONCILIATION", "cancel requested but remote termination not confirmed")
        return "stop"

    def _run_life(self, run_id: str, life: int, opts: RunOptions) -> str:
        row = self.store.get_life(run_id, life)
        run = self.store.get_run(run_id)
        if self._cancelled(run_id):
            self.store.transition_life(run_id, life, "ABORTED", detail="cancelled before start", outcome="cancelled")
            self.store.set_run_state(run_id, "CANCELLED", "operator cancelled between lives")
            return "stop"
        remaining = run["model_calls_cap"] - run["model_calls_used"]
        if remaining < 2:
            self.store.transition_life(run_id, life, "ABORTED", detail="no budget", outcome="budget")
            self.store.set_run_state(run_id, "BUDGET_EXHAUSTED", f"model request ceiling reached before life {life}")
            return "stop"
        # fence: never start while any previous remote runner is alive
        if self.ensure_no_runner():
            self.store.set_run_state(run_id, "PAUSED_RECONCILIATION", f"runner still active before life {life}")
            return "stop"

        prior = [l for l in self.store.lives(run_id) if l["life"] < life]
        expected = [{"life": l["life"], "sha256": l["epitaph_sha256"]} for l in prior if l["epitaph_verified_at"]]
        if len(expected) != len(prior):
            self.store.set_run_state(run_id, "PAUSED_RECONCILIATION", "a prior life has no verified epitaph record")
            return "stop"
        forbidden = [l["life_tag"] for l in prior]
        argv = self._runner_argv(
            "play", "--run-id", run_id, "--life", str(life), "--lease", row["lease"],
            "--max-calls", str(remaining), "--memory-mode", opts.memory_mode, "--rescue-pref", opts.rescue_pref,
            "--model", opts.model, "--life-tag", row["life_tag"], "--expected-json", json.dumps(expected),
            "--forbidden-tags", ",".join(forbidden))
        if opts.scripted is not None:
            replies = opts.scripted.get(life, [])
            argv += ["--scripted-replies-b64", base64.b64encode(json.dumps(replies).encode()).decode("ascii")]
        self.store.transition_life(run_id, life, "RUNNING", started_at=now())
        self.set_phase(run_id, "life_running", life=life)

        state = {"events": [], "last_seq": 0, "bad": 0}

        def on_line(line: str) -> None:
            if not line.startswith(EVENT_PREFIX):
                return
            try:
                ev = json.loads(line[len(EVENT_PREFIX):])
            except json.JSONDecodeError:
                state["bad"] += 1
                return
            if (ev.get("run_id") != run_id or ev.get("life") != life or ev.get("lease") != row["lease"]
                    or ev.get("type") not in WORKER_EVENT_TYPES or not isinstance(ev.get("seq"), int)
                    or ev["seq"] <= state["last_seq"]):
                state["bad"] += 1
                return
            state["last_seq"] = ev["seq"]
            state["events"].append(ev)
            turn = ev.get("turn") if isinstance(ev.get("turn"), int) else None
            self.store.add_event(run_id, life, "worker", ev["seq"], ev["type"], turn, sanitize(ev.get("data", {})))
            if ev["type"] == "death":
                self.set_phase(run_id, "dying", life=life)

        err = None
        try:
            res = self.client.exec_stream(argv, on_line, timeout=self.cfg.life_watchdog_seconds,
                                          workdir=self.cfg.app_dir, should_stop=lambda: self._cancelled(run_id))
            rc = res.rc
        except Exception as e:  # watchdog, cancel or transport failure
            err = e
            rc = None

        evs = state["events"]
        by_type = {}
        for e in evs:
            by_type.setdefault(e["type"], []).append(e)
        calls = max([e["data"].get("calls_used", 0) for e in evs if isinstance(e.get("data"), dict)] + [0])
        if err is not None or rc is None:
            calls = remaining  # unknown: charge conservatively
        self.store.add_model_calls(run_id, calls)

        if err is not None:
            if self._cancelled(run_id):
                return self._finish_cancel(run_id, life)
            stopped = False
            try:
                self.client.kill_runners()
                stopped = not self.ensure_no_runner()
            except Exception:
                pass
            self.store.transition_life(run_id, life, "ABORTED", detail=str(err)[:200], ended_at=now(),
                                       outcome="infra_error", model_calls=calls)
            self.store.set_run_state(run_id, "INFRA_ERROR" if stopped else "PAUSED_RECONCILIATION",
                                     f"life {life}: {str(err)[:200]}" + ("" if stopped else "; remote runner not confirmed stopped"))
            return "stop"

        turns = max([e.get("turn") or 0 for e in evs] + [0])
        if "escape" in by_type:
            esc = by_type["escape"][-1]
            self.store.transition_life(run_id, life, "ESCAPED", ended_at=now(), outcome="escaped", turns=turns,
                                       model_calls=calls, rescued_json=json.dumps(esc["data"].get("rescued", [])))
            self.store.set_run_state(run_id, "ESCAPED", f"escaped on life {life}, turn {esc.get('turn')}")
            return "stop"

        if "death" in by_type:
            death = by_type["death"][-1]
            self.store.transition_life(run_id, life, "DEATH_PENDING", outcome="died", death_cause=death["data"].get("cause"),
                                       death_turn=death.get("turn"), turns=turns, model_calls=calls, ended_at=now())
            cands = by_type.get("epitaph_candidate", [])
            if len(cands) != 1:
                self.store.set_run_state(run_id, "PAUSED_RECONCILIATION", f"life {life} died without exactly one epitaph candidate")
                return "stop"
            return self._save_epitaph_and_continue(run_id, life, opts, cands[0], row)

        for kind, state_name in (("budget_exhausted", "BUDGET_EXHAUSTED"), ("model_error", "MODEL_ERROR"),
                                 ("infra_error", "INFRA_ERROR"), ("memory_conflict", "PAUSED_RECONCILIATION")):
            if kind in by_type:
                d = by_type[kind][-1]["data"]
                self.store.transition_life(run_id, life, "ABORTED", ended_at=now(), outcome=kind, turns=turns,
                                           model_calls=calls, detail=json.dumps(sanitize(d))[:300])
                self.store.set_run_state(run_id, state_name, f"life {life}: {kind} {json.dumps(sanitize(d))[:200]}")
                return "stop"
        self.store.transition_life(run_id, life, "ABORTED", ended_at=now(), outcome="unknown", model_calls=calls)
        self.store.set_run_state(run_id, "PAUSED_RECONCILIATION", f"life {life} ended (rc={rc}) without a terminal event")
        return "stop"

    def _save_epitaph_and_continue(self, run_id: str, life: int, opts: RunOptions, cand: dict, row: dict) -> str:
        d = cand["data"]
        text, status, sha = d.get("text", ""), d.get("status"), d.get("sha256")
        # freeze candidate text + hash in the external ledger BEFORE any upsert
        self.store.transition_life(run_id, life, "EPITAPH_FROZEN", epitaph_status=status, epitaph_text=text,
                                   epitaph_sha256=sha, epitaph_reason=d.get("reason"))
        self.cevent(run_id, life, "epitaph_frozen", status=status, text=text, sha256=sha)
        self.set_phase(run_id, "saving_epitaph", life=life)
        frozen = self.store.get_life(run_id, life)
        saved = self._save_epitaph(run_id, life, frozen)
        if saved is None:
            return "stop"
        self.store.transition_life(run_id, life, "EPITAPH_VERIFIED", epitaph_record_id=saved["record_id"],
                                   epitaph_verified_at=now())
        run = self.store.get_run(run_id)
        if life >= run["max_lives"]:
            self.store.transition_life(run_id, life, "EXHAUSTED", detail="last configured life")
            self.store.set_run_state(run_id, "EXHAUSTED", f"all {run['max_lives']} lives used")
            return "stop"
        if self._cancelled(run_id):
            self.store.set_run_state(run_id, "CANCELLED", "operator cancelled after epitaph was saved")
            return "stop"
        return self._restore_and_authorize(run_id, life, row)

    def _save_epitaph(self, run_id: str, life: int, frozen: dict) -> Optional[dict]:
        text = frozen["epitaph_text"] or ""
        argv = self._runner_argv("save-epitaph", "--run-id", run_id, "--life", str(life),
                                 "--status", frozen["epitaph_status"], "--sha256", frozen["epitaph_sha256"],
                                 "--text-b64", base64.b64encode(text.encode("utf-8")).decode("ascii"))
        for attempt in range(3):
            try:
                r = self.client.exec(argv, timeout=180, workdir=self.cfg.app_dir)
            except Exception as e:
                r = None
                last = str(e)
            evs = self._collect(r.stdout) if r else []
            for e in evs:
                self.store.add_event(run_id, life, "worker-save", 1000 * (attempt + 1) + e.get("seq", 0), e["type"],
                                     None, sanitize(e.get("data", {})))
            saved = [e for e in evs if e.get("type") == "epitaph_saved"]
            if saved and saved[-1]["data"].get("verified") and saved[-1]["data"].get("sha256") == frozen["epitaph_sha256"]:
                self.store.add_evidence(run_id, "epitaph_saved", saved[-1]["data"])
                return saved[-1]["data"]
            if any(e.get("type") == "memory_conflict" for e in evs):
                self.store.set_run_state(run_id, "PAUSED_RECONCILIATION",
                                         f"life {life}: existing Pinecone record differs from frozen epitaph")
                return None
            self.sleep(3 * (attempt + 1))
        self.store.set_run_state(run_id, "INFRA_ERROR", f"life {life}: epitaph could not be written and verified")
        return None

    def _restore_and_authorize(self, run_id: str, life: int, row: dict) -> str:
        cp = self.cfg.baseline_id
        # identity checks before any destructive call
        self.client.verify_target()
        self.client.verify_checkpoint(cp, self.cfg.baseline_comment)
        self.store.transition_life(run_id, life, "RESTORE_REQUESTED", restore_checkpoint=cp,
                                   restore_requested_at=now())
        self.set_phase(run_id, "restoring", life=life)
        self.cevent(run_id, life, "restore_started", checkpoint=cp, sprite=self.cfg.sprite_name)
        t0 = time.time()
        try:
            out = self.client.restore(cp, expected_cp=cp)
            ready_s = self.client.wait_until_ready()
        except Exception as e:
            self.store.set_run_state(run_id, "PAUSED_RECONCILIATION", f"restore of {cp} failed or is ambiguous: {str(e)[:200]}")
            return "stop"
        self.set_phase(run_id, "verifying_world", life=life)
        sentinel = f"sentinel-life-{life:04d}-{row['lease']}"
        report = self.verify_world(run_id, life, [sentinel])
        runners = self.ensure_no_runner()
        evidence = {"checkpoint": cp, "restore_seconds": round(time.time() - t0, 1), "ready_after_s": round(ready_s, 1),
                    "restore_output": (out.stdout + out.stderr).strip()[-300:], "world": report,
                    "sentinel_checked": sentinel, "runner_processes": len(runners)}
        self.store.add_evidence(run_id, "restore", evidence)
        if not report.get("clean") or runners:
            self.store.set_run_state(run_id, "PAUSED_RECONCILIATION", f"world not verified clean after restore of {cp}")
            self.cevent(run_id, life, "restore_failed", **{k: v for k, v in evidence.items() if k != "restore_output"})
            return "stop"
        self.store.verify_restore_and_authorize_next(run_id, life, secrets.token_hex(8), "ember-" + secrets.token_hex(4))
        self.cevent(run_id, life, "restore_verified", checkpoint=cp, fixture_digest=report.get("fixture_digest"),
                    sentinel_absent=True, problems=report.get("problems", []),
                    seconds=evidence["restore_seconds"])
        return "rebirth"

    # ---- report ------------------------------------------------------------------------
    def build_report(self, run_id: str) -> dict:
        run = self.store.get_run(run_id)
        lives = self.store.lives(run_id)
        events = self.store.events_after(run_id, 0, 100000)
        traps = sum(1 for e in events if e["type"] == "death" and str(e["data"].get("cause", "")).startswith("trap:"))
        rooms = set()
        for e in events:
            if e["type"] == "action_result" and isinstance(e["data"].get("room"), str):
                rooms.add(e["data"]["room"])
            if e["type"] == "life_started" and isinstance(e["data"].get("room"), str):
                rooms.add(e["data"]["room"])
        deaths_by_cause: Dict[str, int] = {}
        for l in lives:
            if l["death_cause"]:
                deaths_by_cause[l["death_cause"]] = deaths_by_cause.get(l["death_cause"], 0) + 1
        escaped = [l for l in lives if l["outcome"] == "escaped"]
        rescued = json.loads(escaped[0]["rescued_json"]) if escaped and escaped[0]["rescued_json"] else []
        cfg = json.loads(run["config_json"])
        evidence = self.store.evidence(run_id)
        return {
            "run_id": run_id, "state": run["state"], "detail": run["state_detail"], "model": run["model"],
            "scenario_version": run["scenario_version"], "sprite": run["sprite_name"], "baseline": run["baseline_id"],
            "memory_mode": cfg.get("memory_mode"), "rescue_pref": cfg.get("rescue_pref"),
            "scripted_fixture": bool(cfg.get("scripted_fixture")),
            "lives_used": len([l for l in lives if l["started_at"]]), "max_lives": run["max_lives"],
            "deaths_by_cause": deaths_by_cause, "trap_activations": traps,
            "repeated_trap_mistakes": max(0, traps - 1), "rooms_explored": sorted(rooms),
            "epitaphs": [{"life": l["life"], "status": l["epitaph_status"], "text": l["epitaph_text"],
                          "record_id": l["epitaph_record_id"], "verified": bool(l["epitaph_verified_at"])}
                         for l in lives if l["epitaph_status"]],
            "memory_count": len([l for l in lives if l["epitaph_verified_at"]]),
            "model_requests": run["model_calls_used"], "model_request_cap": run["model_calls_cap"],
            "restores_verified": run["restores_verified"], "rescued_artifacts": rescued,
            "turns_per_life": {l["life"]: l["turns"] for l in lives},
            "started_at": run["created_at"], "ended_at": run["ended_at"],
            "evidence": [{"kind": e["kind"], "at": e["at"]} for e in evidence],
        }
