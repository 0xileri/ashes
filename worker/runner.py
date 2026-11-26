"""ASHES trusted runner. Runs inside the dedicated world Sprite, one process per life.

The model proposes typed JSON actions; this runner validates them, the deterministic
engine adjudicates them, and the path-safe filesystem layer applies the physical effects
to the disposable world. Events go to stdout as `@@ASHES@@ <json>` lines for the external
controller. The model never receives this channel, the controller log, or any tool.

Subcommands
  init-world      build the pristine world from the manifest (provisioning only)
  verify-world    check the world is exactly the baseline fixture
  configure       discover connector gateway URLs from inside the Sprite, write worker config
  smoke-model     one real inference call through the Ollama connector
  smoke-memory    upsert + exact read-back of a test record through the Pinecone connector
  play            run one life
  save-epitaph    write the frozen epitaph candidate to Pinecone and verify it
  read-epitaphs   exact read-back of expected epitaph records
  sentinel        write a named sentinel file (restore smoke test)
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import secrets
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Tuple

from . import prompts
from .actions import ActionValidationError, parse_action
from .engine import observe, new_game, step
from .epitaph import EpitaphValidationError, epitaph_sha256, validate_epitaph
from .filesystem import WorldFS, WorldIntegrityError
from .gateway import GatewayClient, GatewayError, discover_connections
from .memory import EpitaphStore, MemoryConflict, MemoryError_, pinecone_routes, record_id
from .model import OLLAMA_ROUTES, Budget, BudgetExhausted, ModelClient
from .scenario import load_scenario

EVENT_PREFIX = "@@ASHES@@ "
APP_HOME = Path(os.environ.get("ASHES_HOME", "/home/sprite/ashes"))
DEFAULT_WORLD = APP_HOME / "world"
DEFAULT_CONFIG = APP_HOME / "config" / "worker.json"
RUN_ID_RE = re.compile(r"^[a-z0-9-]{8,64}$")
TOKEN_RE = re.compile(r"^[a-z0-9]{8,64}$")
MAX_REPAIRS = 2
MAX_EPITAPH_REPAIRS = 2

EXIT_OK = 0
EXIT_INFRA = 10
EXIT_MODEL = 11
EXIT_BUDGET = 12
EXIT_WORLD = 13
EXIT_USAGE = 2


class ScriptedReplies:
    """SCRIPTED INTEGRATION FIXTURE (test only). Replays fixed replies instead of calling a model,
    so the real Sprite/Pinecone/restore path can be exercised without inference. Never autonomous."""

    model = "scripted-test-fixture"

    def __init__(self, replies: List[str], budget: Budget):
        self.replies = list(replies)
        self.budget = budget  # never charged: no model request is made
        self.last_meta = {}

    def chat(self, messages, gameplay: bool = True) -> str:
        if not self.replies:
            raise GatewayError("bad_response", None, "scripted fixture exhausted")
        return self.replies.pop(0)


class Emitter:
    def __init__(self, run_id: str = "", life: int = 0, lease: str = "", out=None):
        self.run_id, self.life, self.lease = run_id, life, lease
        self.seq = 0
        self.out = out or sys.stdout

    def emit(self, type_: str, turn: Optional[int] = None, **data) -> None:
        self.seq += 1
        ev = {"v": 1, "run_id": self.run_id, "life": self.life, "lease": self.lease, "seq": self.seq,
              "type": type_, "turn": turn, "at": datetime.now(timezone.utc).isoformat(), "data": data}
        self.out.write(EVENT_PREFIX + json.dumps(ev, ensure_ascii=False, separators=(",", ":")) + "\n")
        self.out.flush()


def load_config(path: Path) -> dict:
    cfg = {}
    if path.exists():
        cfg = json.loads(path.read_text(encoding="utf-8"))
    env_map = {"ASHES_OLLAMA_GATEWAY_URL": "ollama_base", "ASHES_PINECONE_GATEWAY_URL": "pinecone_base",
               "ASHES_MODEL": "model", "ASHES_PINECONE_INDEX": "index"}
    for env, key in env_map.items():
        if os.environ.get(env):
            cfg[key] = os.environ[env]
    cfg.setdefault("index", "ashes-memory")
    cfg.setdefault("dimension", 8)
    cfg.setdefault("read_mode", None)
    cfg.setdefault("model_timeout", 90)
    cfg.setdefault("num_predict", 1024)
    cfg.setdefault("temperature", 0.6)
    cfg.setdefault("think", False)
    return cfg


def make_model(cfg: dict, budget: Budget, model_override: Optional[str] = None) -> ModelClient:
    if not cfg.get("ollama_base"):
        raise GatewayError("not_configured")
    gw = GatewayClient(cfg["ollama_base"], OLLAMA_ROUTES, timeout=float(cfg["model_timeout"]))
    model = model_override or cfg["model"]
    opts = {**{"temperature": cfg["temperature"], "num_predict": cfg["num_predict"], "think": cfg.get("think")},
            **(cfg.get("model_options") or {}).get(model, {})}
    return ModelClient(gw, model, budget, temperature=float(opts["temperature"]),
                       num_predict=int(opts["num_predict"]), think=opts.get("think"))


def make_store(cfg: dict, read_mode: Optional[str] = None) -> EpitaphStore:
    if not cfg.get("pinecone_base"):
        raise GatewayError("not_configured")
    mode = read_mode or cfg.get("read_mode")
    if mode not in ("fetch", "filter"):
        raise MemoryError_("exact-read mode not verified; run smoke-memory first")
    gw = GatewayClient(cfg["pinecone_base"], pinecone_routes(cfg["index"]), timeout=30.0)
    return EpitaphStore(gw, cfg["index"], int(cfg["dimension"]), read_mode=mode)


def namespace_for(run_id: str) -> str:
    return f"ashes-{run_id}"


def acquire_lock(path: Path):
    """Single-runner fence inside the Sprite (POSIX flock; no-op where unavailable)."""
    fh = open(path, "a+")
    try:
        import fcntl
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except ImportError:  # pragma: no cover - non-POSIX test hosts
        pass
    except OSError:
        fh.close()
        return None
    return fh


# ------------------------------------------------------------------------------------
def describe_death(scenario, state, engine_message: str) -> str:
    cause = state.death_cause or ""
    if cause.startswith("trap:"):
        return f"You died: {engine_message}"
    if cause.startswith("collapse:"):
        room = cause.split(":", 1)[1]
        return f"You died: the {scenario.room_names[room]} collapsed while you were inside it."
    return "You died: your time ran out and the house fell."


def result_text(scenario, res) -> str:
    parts = [res.message]
    for room in res.collapsed_now:
        if res.state.room == room and res.died:
            parts.append(f"The {scenario.room_names[room]} collapses around you.")
        else:
            parts.append(f"The {scenario.room_names[room]} collapses and is sealed.")
    return " ".join(parts)


def play_life(args, cfg: dict, em: Emitter, model: Optional[ModelClient] = None,
              store: Optional[EpitaphStore] = None, fs: Optional[WorldFS] = None) -> int:
    scenario = load_scenario(Path(args.scenario) if args.scenario else None)
    fs = fs or WorldFS(Path(args.world), scenario)
    budget = model.budget if model else Budget(args.max_calls, reserve=1)

    report = fs.verify_baseline()
    if not report["clean"]:
        em.emit("infra_error", kind="world_not_clean", problems=report["problems"][:5])
        return EXIT_WORLD
    lock = acquire_lock(fs.state_dir() / "runner.lock")
    if lock is None:
        em.emit("infra_error", kind="runner_already_active")
        return EXIT_INFRA
    try:
        return _play_locked(args, cfg, em, model, store, fs, scenario, budget, report)
    finally:
        lock.close()


def _play_locked(args, cfg, em, model, store, fs, scenario, budget, report) -> int:
    sentinel = f"sentinel-life-{args.life:04d}-{args.lease}"
    fs.write_state_file(sentinel, {"run_id": args.run_id, "life": args.life, "pid": os.getpid(),
                                   "started": datetime.now(timezone.utc).isoformat()})
    em.emit("worker_started", pid=os.getpid(), sentinel=sentinel, fixture_digest=report["fixture_digest"],
            python=sys.version.split()[0])

    # ---- inherited memory: exact records from Pinecone only ---------------------------
    expected: List[Tuple[int, Optional[str]]] = [(int(e["life"]), e["sha256"]) for e in args.expected]
    epitaphs: Optional[Tuple[Tuple[int, str], ...]] = ()
    try:
        if expected:
            store = store or make_store(cfg)
            records = store.read_verified(namespace_for(args.run_id), expected)
            loaded = tuple((n, text) for n, text, _status in records)
        else:
            loaded = ()
    except (GatewayError, MemoryError_) as e:
        em.emit("infra_error", kind="memory_read_failed", detail=getattr(e, "kind", type(e).__name__))
        return EXIT_INFRA
    epitaphs = loaded if args.memory_mode == "inherit" else None
    em.emit("memory_loaded", mode=args.memory_mode, record_ids=[record_id(n) for n, _ in expected],
            verified=len(loaded), included_in_prompt=epitaphs is not None)

    scripted = bool(getattr(args, "scripted_replies_b64", None))
    try:
        if model is None and scripted:
            replies = json.loads(base64.b64decode(args.scripted_replies_b64).decode("utf-8"))
            if not isinstance(replies, list) or not all(isinstance(r, str) for r in replies):
                raise ValueError("scripted replies must be a list of strings")
            model = ScriptedReplies(replies, budget)
        model = model or make_model(cfg, budget, args.model)
    except GatewayError as e:
        em.emit("infra_error", kind="model_not_configured")
        return EXIT_INFRA

    system_prompt = prompts.build_system_prompt(scenario.public_view(), args.rescue_pref)
    state = new_game(scenario)
    ctx = prompts.LifeContext(system_prompt=system_prompt, epitaphs=epitaphs, life_tag=args.life_tag,
                              initial_observation=observe(scenario, state))
    turns: List[prompts.TurnRecord] = []
    fs.write_state_file("life.json", {"life": args.life, "state": state.to_dict()})
    em.emit("life_started", turn=0, room=state.room, observation=observe(scenario, state),
            inherited=len(loaded), memory_mode=args.memory_mode, model=model.model,
            scripted_fixture=isinstance(model, ScriptedReplies))

    audited = False
    room_ids = scenario.rooms
    while True:
        ctx = prompts.LifeContext(system_prompt, epitaphs, args.life_tag, ctx.initial_observation, tuple(turns))
        base = prompts.build_turn_messages(ctx)
        if not audited:
            em.emit("context_audit", **context_audit(base, args.forbidden_tags, epitaphs))
            audited = True
        if not budget.can_play():
            em.emit("budget_exhausted", turn=state.turn, calls_used=budget.used)
            return EXIT_BUDGET
        msgs = base
        action = None
        for attempt in range(MAX_REPAIRS + 1):
            try:
                raw = model.chat(msgs, gameplay=True)
            except BudgetExhausted:
                em.emit("budget_exhausted", turn=state.turn, calls_used=budget.used)
                return EXIT_BUDGET
            except GatewayError as e:
                em.emit("infra_error", turn=state.turn, kind=f"model_{e.kind}", status=e.status,
                        calls_used=budget.used)
                return EXIT_INFRA
            try:
                action = parse_action(raw, room_ids)
                break
            except ActionValidationError as e:
                em.emit("action_invalid", turn=state.turn, attempt=attempt + 1, error=str(e),
                        calls_used=budget.used)
                msgs = prompts.build_repair_messages(base, str(e))
        if action is None:
            em.emit("model_error", turn=state.turn, kind="invalid_after_repairs", calls_used=budget.used)
            return EXIT_MODEL

        em.emit("action_selected", turn=state.turn + 1, action=action.to_public(), calls_used=budget.used)
        res = step(scenario, state, action)
        try:
            if action.action == "read" and res.legal:
                loc = ["mission"] if action.target in state.mission else ["rescue"] if action.target in state.rescue \
                    else ["room", state.room]
                disk = fs.read_verified(loc, action.target)
                if disk != scenario.objects[action.target].text:
                    raise WorldIntegrityError("read mismatch")
            for eff in res.effects:
                fs.apply(eff)
            fs.verify_matches_state(res.state)
        except WorldIntegrityError as e:
            em.emit("infra_error", turn=res.state.turn, kind="world_integrity", detail=type(e).__name__)
            return EXIT_WORLD
        state = res.state
        text = result_text(scenario, res)
        obs = observe(scenario, state)
        turns.append(prompts.TurnRecord(action.canonical_json(), text, obs))
        fs.write_state_file("life.json", {"life": args.life, "state": state.to_dict()})
        em.emit("action_result", turn=state.turn, legal=res.legal, message=text, room=state.room,
                observation=obs)
        for room in res.collapsed_now:
            em.emit("room_collapsed", turn=state.turn, room=room)

        if res.escaped:
            rescued = [{"id": o, "category": scenario.objects[o].category, "text": scenario.objects[o].text}
                       for o in state.rescue]
            em.emit("escape", turn=state.turn, rescued=rescued, calls_used=budget.used,
                    rooms_visited=state.visited)
            em.emit("life_finished", turn=state.turn, outcome="escaped", calls_used=budget.used)
            return EXIT_OK

        if res.died:
            death_msg = describe_death(scenario, state, res.message)
            em.emit("death", turn=state.turn, cause=state.death_cause, message=death_msg,
                    trap_activations=state.trap_activations, rooms_visited=state.visited)
            ctx = prompts.LifeContext(system_prompt, epitaphs, args.life_tag, ctx.initial_observation, tuple(turns))
            status, text, reason = epitaph_phase(ctx, death_msg, model, budget, em, state.turn)
            em.emit("epitaph_candidate", turn=state.turn, status=status, text=text,
                    sha256=epitaph_sha256(text), reason=reason, calls_used=budget.used)
            em.emit("life_finished", turn=state.turn, outcome="died", calls_used=budget.used)
            return EXIT_OK


def epitaph_phase(ctx, death_msg, model: ModelClient, budget: Budget, em: Emitter, turn: int):
    base = prompts.build_epitaph_messages(ctx, death_msg)
    msgs = base
    last_error = "no attempt"
    for attempt in range(MAX_EPITAPH_REPAIRS + 1):
        if budget.remaining < 1:
            return "empty", "", "budget_exhausted"
        try:
            raw = model.chat(msgs, gameplay=False)
        except BudgetExhausted:
            return "empty", "", "budget_exhausted"
        except GatewayError as e:
            em.emit("epitaph_unavailable", turn=turn, kind=e.kind, status=e.status)
            return "empty", "", f"model_unavailable:{e.kind}"
        try:
            return "ok", validate_epitaph(raw), None
        except EpitaphValidationError as e:
            last_error = str(e)
            em.emit("epitaph_invalid", turn=turn, attempt=attempt + 1, error=last_error)
            msgs = prompts.build_epitaph_repair(base, last_error)
    return "empty", "", f"invalid_after_repairs:{last_error}"


def context_audit(messages: List[dict], forbidden: List[str], epitaphs) -> dict:
    blob = json.dumps(messages, ensure_ascii=False)
    epitaph_blob = " ".join(t for _, t in (epitaphs or ()))
    present = [t for t in forbidden if t and t in blob]
    via_epitaph = [t for t in present if t in epitaph_blob]
    return {"digest": prompts.messages_digest(messages), "messages": len(messages), "chars": len(blob),
            "epitaphs_in_prompt": len(epitaphs) if epitaphs is not None else None,
            "forbidden_checked": len([t for t in forbidden if t]),
            "forbidden_present": len(present) - len(via_epitaph), "forbidden_via_epitaph": len(via_epitaph),
            "roles": [m["role"] for m in messages]}


# ------------------------------------------------------------------------------------
def cmd_save_epitaph(args, cfg, em: Emitter, store: Optional[EpitaphStore] = None) -> int:
    text = base64.b64decode(args.text_b64.encode()).decode("utf-8") if args.text_b64 else ""
    if epitaph_sha256(text) != args.sha256:
        em.emit("infra_error", kind="candidate_hash_mismatch")
        return EXIT_USAGE
    if args.status == "ok":
        try:
            if validate_epitaph(text) != text:
                raise EpitaphValidationError("not canonical")
        except EpitaphValidationError:
            em.emit("infra_error", kind="candidate_invalid")
            return EXIT_USAGE
    try:
        store = store or make_store(cfg)
        res = store.save_verified(namespace_for(args.run_id), args.life, text, args.status)
    except MemoryConflict:
        em.emit("memory_conflict", record_id=record_id(args.life))
        return EXIT_INFRA
    except (GatewayError, MemoryError_) as e:
        em.emit("infra_error", kind="memory_write_failed", detail=getattr(e, "kind", type(e).__name__))
        return EXIT_INFRA
    em.emit("epitaph_saved", record_id=res["record_id"], sha256=res["sha256"], wrote=res["wrote"],
            verified=res["verified"], namespace=namespace_for(args.run_id), read_mode=store.read_mode,
            status=args.status)
    return EXIT_OK


def cmd_read_epitaphs(args, cfg, em: Emitter) -> int:
    expected = [(int(e["life"]), e["sha256"]) for e in args.expected]
    try:
        store = make_store(cfg)
        recs = store.read_verified(namespace_for(args.run_id), expected)
    except (GatewayError, MemoryError_) as e:
        em.emit("infra_error", kind="memory_read_failed", detail=getattr(e, "kind", type(e).__name__))
        return EXIT_INFRA
    em.emit("epitaphs_read", records=[{"life": n, "text": t, "status": s, "sha256": epitaph_sha256(t)}
                                      for n, t, s in recs], pid=os.getpid())
    return EXIT_OK


def _find_bases(listing) -> dict:
    """Extract {provider: gateway_base_url} from the gateway/list response, whatever its nesting."""
    found = {}

    def walk(node, provider_hint=None):
        if isinstance(node, dict):
            prov = None
            for k in ("provider", "slug", "type", "name", "id"):
                if isinstance(node.get(k), str):
                    prov = node[k].lower()
                    break
            url = node.get("gateway_base_url")
            if isinstance(url, str) and url.startswith("https://api.sprites.dev/v1/gateway/"):
                slug = url.split("/v1/gateway/", 1)[1].split("/", 1)[0]
                found.setdefault(slug, url.rstrip("/"))
            for k, v in node.items():
                walk(v, prov or provider_hint)
        elif isinstance(node, list):
            for v in node:
                walk(v, provider_hint)
    walk(listing)
    return found


def redact(url: str) -> str:
    parts = url.rstrip("/").split("/")
    return "/".join(parts[:-1] + ["<connection-id>"])


def cmd_configure(args, em: Emitter) -> int:
    try:
        listing = discover_connections()
    except GatewayError as e:
        em.emit("infra_error", kind=f"gateway_list_{e.kind}", status=e.status)
        return EXIT_INFRA
    bases = _find_bases(listing)
    path = Path(args.config)
    cfg = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if "ollama" in bases:
        cfg["ollama_base"] = bases["ollama"]
    if "pinecone" in bases:
        cfg["pinecone_base"] = bases["pinecone"]
    if args.model:
        cfg["model"] = args.model
        mo = cfg.setdefault("model_options", {}).setdefault(args.model, {})
        if args.think is not None:
            mo["think"] = {"false": False, "true": True}.get(args.think, args.think)
        if args.num_predict is not None:
            mo["num_predict"] = int(args.num_predict)
    cfg["index"] = args.index or cfg.get("index", "ashes-memory")
    cfg["dimension"] = int(args.dimension or cfg.get("dimension", 8))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, indent=2, sort_keys=True), encoding="utf-8")
    os.chmod(path, 0o600)
    em.emit("configured", providers=sorted(bases), redacted={k: redact(v) for k, v in bases.items()},
            model=cfg.get("model"), index=cfg["index"], dimension=cfg["dimension"],
            model_options=cfg.get("model_options", {}))
    return EXIT_OK


def cmd_smoke_model(args, cfg, em: Emitter) -> int:
    budget = Budget(args.max_calls, reserve=0)
    try:
        model = make_model(cfg, budget, args.model)
        t0 = time.time()
        raw = model.chat([{"role": "system", "content": "Reply with exactly one JSON object and nothing else."},
                          {"role": "user", "content": 'Return {"action":"look"} exactly.'}], gameplay=False)
        dt = time.time() - t0
    except GatewayError as e:
        em.emit("smoke_model", ok=False, kind=e.kind, status=e.status, calls_used=budget.used)
        return EXIT_INFRA
    try:
        parsed = parse_action(raw, [])
        valid = parsed.to_public()
    except ActionValidationError as e:
        valid = {"invalid": str(e)}
    em.emit("smoke_model", ok=True, latency_s=round(dt, 2), reply=raw[:200], parsed=valid,
            meta=model.last_meta, calls_used=budget.used)
    return EXIT_OK


def cmd_smoke_memory(args, cfg, em: Emitter) -> int:
    from .memory import EpitaphStore as ES
    cfgp = Path(args.config)
    try:
        gw = GatewayClient(cfg["pinecone_base"], pinecone_routes(cfg["index"], allow_create=args.create_index),
                           timeout=30.0)
    except (KeyError, ValueError):
        em.emit("smoke_memory", ok=False, stage="config")
        return EXIT_INFRA
    probe = ES(gw, cfg["index"], int(cfg["dimension"]), read_mode="fetch")
    steps = {}
    try:
        desc = probe.describe_index()
        steps["describe"] = "found" if desc else "missing"
        if desc is None:
            if not args.create_index:
                em.emit("smoke_memory", ok=False, stage="index_missing", steps=steps)
                return EXIT_INFRA
            probe.create_index()
            desc = probe.wait_ready()
            steps["created"] = True
        dim = desc.get("dimension")
        steps["dimension"] = dim
        steps["metric"] = desc.get("metric")
        steps["ready"] = bool((desc.get("status") or {}).get("ready"))
        if dim != int(cfg["dimension"]):
            em.emit("smoke_memory", ok=False, stage="dimension_mismatch", steps=steps)
            return EXIT_INFRA
        ns = args.namespace
        text = f"Smoke test epitaph written at {datetime.now(timezone.utc).strftime('%H:%M:%S')} UTC"
        rec = probe.build_record(1, text, "ok")
        probe.upsert(ns, rec)
        steps["upsert"] = "ok"
        mode = None
        for candidate in ("fetch", "filter"):
            probe.read_mode = candidate
            try:
                recs = probe.read_verified(ns, [(1, rec["metadata"]["sha256"])], attempts=8)
                if recs and recs[0][1] == text:
                    mode = candidate
                    steps[f"read_{candidate}"] = "exact"
                    break
            except (GatewayError, MemoryError_) as e:
                steps[f"read_{candidate}"] = f"failed:{getattr(e, 'kind', type(e).__name__)}"
        if mode is None:
            em.emit("smoke_memory", ok=False, stage="no_exact_read", steps=steps)
            return EXIT_INFRA
        # duplicate-write behaviour: identical is idempotent, different must be refused
        same = probe.save_verified(ns, 1, text, "ok")
        steps["idempotent_rewrite_wrote"] = same["wrote"]
        try:
            probe.save_verified(ns, 1, text + " changed", "ok")
            steps["conflicting_rewrite"] = "ACCEPTED (bad)"
        except MemoryConflict:
            steps["conflicting_rewrite"] = "refused"
        if args.save_mode:
            c = json.loads(cfgp.read_text(encoding="utf-8")) if cfgp.exists() else {}
            c["read_mode"] = mode
            cfgp.write_text(json.dumps(c, indent=2, sort_keys=True), encoding="utf-8")
        em.emit("smoke_memory", ok=True, namespace=ns, read_mode=mode, record_id=rec["id"], text=text,
                sha256=rec["metadata"]["sha256"], steps=steps)
        return EXIT_OK
    except (GatewayError, MemoryError_) as e:
        em.emit("smoke_memory", ok=False, stage="exception", kind=getattr(e, "kind", type(e).__name__),
                status=getattr(e, "status", None), steps=steps)
        return EXIT_INFRA


# ------------------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ashes-runner")
    p.add_argument("--world", default=str(DEFAULT_WORLD))
    p.add_argument("--config", default=str(DEFAULT_CONFIG))
    p.add_argument("--scenario", default=None)
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init-world")
    v = sub.add_parser("verify-world")
    v.add_argument("--sentinels", default="")

    c = sub.add_parser("configure")
    c.add_argument("--model", default=None)
    c.add_argument("--index", default=None)
    c.add_argument("--dimension", type=int, default=None)
    c.add_argument("--think", choices=["false", "true", "low", "medium", "high"], default=None)
    c.add_argument("--num-predict", type=int, default=None)

    sm = sub.add_parser("smoke-model")
    sm.add_argument("--model", default=None)
    sm.add_argument("--max-calls", type=int, default=3)

    sub.add_parser("list-models")

    smm = sub.add_parser("smoke-memory")
    smm.add_argument("--namespace", required=True)
    smm.add_argument("--create-index", action="store_true")
    smm.add_argument("--save-mode", action="store_true")

    for name in ("play", "save-epitaph", "read-epitaphs"):
        sp = sub.add_parser(name)
        sp.add_argument("--run-id", required=True)
        if name != "read-epitaphs":
            sp.add_argument("--life", type=int, required=True)
        if name in ("play", "read-epitaphs"):
            sp.add_argument("--expected-json", default="[]")
        if name == "play":
            sp.add_argument("--lease", required=True)
            sp.add_argument("--max-calls", type=int, required=True)
            sp.add_argument("--memory-mode", choices=["inherit", "control"], default="inherit")
            sp.add_argument("--rescue-pref", choices=sorted(prompts.RESCUE_PREFERENCES), default="none")
            sp.add_argument("--model", default=None)
            sp.add_argument("--life-tag", required=True)
            sp.add_argument("--forbidden-tags", default="")
            sp.add_argument("--scripted-replies-b64", default=None,
                            help="TEST ONLY: scripted integration fixture instead of a model")
        if name == "save-epitaph":
            sp.add_argument("--status", choices=["ok", "empty"], required=True)
            sp.add_argument("--text-b64", default="")
            sp.add_argument("--sha256", required=True)

    s = sub.add_parser("sentinel")
    s.add_argument("--name", required=True)
    sub.add_parser("smoke-dirty", help="TEST ONLY: dirty the world like a life would (restore smoke test)")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if getattr(args, "run_id", None) is not None and not RUN_ID_RE.match(args.run_id):
        print("bad run id", file=sys.stderr)
        return EXIT_USAGE
    em = Emitter(getattr(args, "run_id", "") or "", getattr(args, "life", 0) or 0, getattr(args, "lease", "") or "")
    if hasattr(args, "expected_json"):
        try:
            args.expected = json.loads(args.expected_json)
            if not isinstance(args.expected, list):
                raise ValueError("expected must be a list")
            for e in args.expected:
                if not (isinstance(e, dict) and set(e) == {"life", "sha256"} and isinstance(e["life"], int)
                        and not isinstance(e["life"], bool) and e["life"] >= 1
                        and isinstance(e["sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", e["sha256"])):
                    raise ValueError("bad expected record")
        except (ValueError, TypeError):
            print("bad expected-json", file=sys.stderr)
            return EXIT_USAGE
    if getattr(args, "lease", None) is not None and not TOKEN_RE.match(args.lease):
        print("bad lease", file=sys.stderr)
        return EXIT_USAGE
    if hasattr(args, "forbidden_tags"):
        args.forbidden_tags = [t for t in args.forbidden_tags.split(",") if t]
    cfg = load_config(Path(args.config))

    if args.cmd == "init-world":
        scenario = load_scenario(Path(args.scenario) if args.scenario else None)
        fs = WorldFS(Path(args.world), scenario)
        hashes = fs.initialize()
        em.emit("world_initialized", files=len(hashes), report=fs.verify_baseline())
        return EXIT_OK
    if args.cmd == "verify-world":
        scenario = load_scenario(Path(args.scenario) if args.scenario else None)
        fs = WorldFS(Path(args.world), scenario)
        names = [n for n in args.sentinels.split(",") if n]
        report = fs.verify_baseline(sentinel_names=names)
        em.emit("world_verified", **report, scenario_version=scenario.scenario_version,
                manifest_sha256=scenario.manifest_sha256)
        return EXIT_OK if report["clean"] else EXIT_WORLD
    if args.cmd == "sentinel":
        scenario = load_scenario(Path(args.scenario) if args.scenario else None)
        fs = WorldFS(Path(args.world), scenario)
        fs.write_state_file(args.name, {"written": datetime.now(timezone.utc).isoformat(),
                                        "nonce": secrets.token_hex(8)})
        em.emit("sentinel_written", name=args.name)
        return EXIT_OK
    if args.cmd == "smoke-dirty":
        scenario = load_scenario(Path(args.scenario) if args.scenario else None)
        fs = WorldFS(Path(args.world), scenario)
        fs.apply({"op": "move", "object": "brass_key.tag", "src": ["room", "basement"], "dst": ["mission"]})
        fs.apply({"op": "move", "object": "map.artifact", "src": ["room", "hall"], "dst": ["rescue"]})
        fs.apply({"op": "quarantine", "room": "kitchen"})
        fs.write_state_file("life.json", {"life": 0, "note": "restore smoke test progress"})
        em.emit("world_dirtied", report=fs.verify_baseline())
        return EXIT_OK
    if args.cmd == "configure":
        return cmd_configure(args, em)
    if args.cmd == "list-models":
        try:
            gw = GatewayClient(cfg["ollama_base"], OLLAMA_ROUTES, timeout=30.0)
            _, data = gw.request("GET", "/api/tags")
        except (KeyError, ValueError, GatewayError) as e:
            em.emit("models_listed", ok=False, kind=getattr(e, "kind", type(e).__name__))
            return EXIT_INFRA
        models = [{"name": str(m.get("name", ""))[:80], "size": m.get("size") if isinstance(m.get("size"), int) else None,
                   "family": str((m.get("details") or {}).get("family", ""))[:40],
                   "params": str((m.get("details") or {}).get("parameter_size", ""))[:20]}
                  for m in (data or {}).get("models", []) if isinstance(m, dict)]
        em.emit("models_listed", ok=True, models=models)
        return EXIT_OK
    if args.cmd == "smoke-model":
        return cmd_smoke_model(args, cfg, em)
    if args.cmd == "smoke-memory":
        return cmd_smoke_memory(args, cfg, em)
    if args.cmd == "play":
        return play_life(args, cfg, em)
    if args.cmd == "save-epitaph":
        return cmd_save_epitaph(args, cfg, em)
    if args.cmd == "read-epitaphs":
        return cmd_read_epitaphs(args, cfg, em)
    return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main())
