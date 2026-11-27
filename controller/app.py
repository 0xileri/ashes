"""ASHES controller HTTP server: spectator dashboard, read-only API and operator controls.

    python -m controller.app [--port 8080] [--public]
    python -m controller.app --archive --db .ashes/gallery.db [--host 127.0.0.1] [--port 8080]

Standard library only (ThreadingHTTPServer). Binds 127.0.0.1 by default. Read-only
endpoints return sanitized state. Operator endpoints (start/cancel) need the per-process
operator token in the `X-Ashes-Operator` header; the token is printed at startup as a
URL fragment (`#op=...`), which browsers never send to the server. `--public` disables
operator endpoints entirely.

`--archive` serves a gallery database built by scripts/import_runs.py as a public,
read-only archive of recorded runs: it implies `--public`, never reads .ashes/local.json,
never constructs an orchestrator or touches a Sprite, has no operator token, and refuses
the live ledger .ashes/ashes.db.
"""
from __future__ import annotations

import argparse
import hmac
import json
import mimetypes
import os
import re
import secrets
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from controller.orchestrator import ControllerConfig, Orchestrator, RunOptions  # noqa: E402
from controller.store import Store, TransitionError, is_live_ledger  # noqa: E402

STATIC = Path(__file__).resolve().parent / "static"
RUN_ID_RE = re.compile(r"^[0-9a-f-]{36}$")
PUBLIC_LIFE_FIELDS = ("life", "state", "started_at", "ended_at", "outcome", "death_cause", "death_turn", "turns",
                      "model_calls", "epitaph_status", "epitaph_text", "epitaph_reason", "epitaph_record_id",
                      "epitaph_verified_at", "restore_checkpoint", "restore_requested_at", "restore_verified_at",
                      "rescued_json")
PUBLIC_RUN_FIELDS = ("id", "created_at", "model", "scenario_version", "baseline_id", "state", "state_detail",
                     "max_lives", "model_calls_cap", "model_calls_used", "restores_verified", "ended_at")


def public_run(store: Store, orch: Optional[Orchestrator], run: dict) -> dict:
    out = {k: run[k] for k in PUBLIC_RUN_FIELDS}
    cfg = json.loads(run["config_json"])
    out["config"] = {k: cfg.get(k) for k in ("memory_mode", "rescue_pref", "max_turns", "label", "scripted_fixture")}
    lives = []
    for l in store.lives(run["id"]):
        d = {k: l[k] for k in PUBLIC_LIFE_FIELDS}
        d["rescued"] = json.loads(d.pop("rescued_json") or "[]")
        lives.append(d)
    out["lives"] = lives
    out["live_phase"] = (orch.live.get(run["id"]) if orch else None)
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = "ashes-controller/1"
    store: Store = None
    orch: Optional[Orchestrator] = None
    operator_token: Optional[str] = None
    public: bool = False
    app_config: dict = {}

    def log_message(self, fmt, *args):  # no request logging of headers/tokens
        sys.stderr.write("%s %s\n" % (self.command, urlparse(self.path).path))

    def _send(self, status: int, body: bytes, ctype: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                         "connect-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def json(self, obj, status: int = 200) -> None:
        self._send(status, json.dumps(obj, sort_keys=True).encode("utf-8"), "application/json; charset=utf-8")

    def err(self, status: int, msg: str) -> None:
        self.json({"error": msg}, status)

    # ---- GET ---------------------------------------------------------------------------
    def do_GET(self):
        u = urlparse(self.path)
        parts = [p for p in u.path.split("/") if p]
        try:
            if u.path in ("/", "/index.html"):
                return self._static("index.html")
            if parts[:1] == ["static"] and len(parts) == 2:
                return self._static(parts[1])
            if parts == ["api", "config"]:
                return self.json({**self.app_config, "operator_enabled": not self.public})
            if parts == ["api", "runs"]:
                runs = [public_run(self.store, self.orch, r) for r in self.store.list_runs(50)]
                for r in runs:
                    r.pop("lives", None)
                return self.json({"runs": runs})
            if len(parts) >= 3 and parts[:2] == ["api", "runs"]:
                rid = parts[2]
                if not RUN_ID_RE.match(rid):
                    return self.err(400, "bad run id")
                run = self.store.get_run(rid)
                if not run:
                    return self.err(404, "no such run")
                if len(parts) == 3:
                    return self.json(public_run(self.store, self.orch, run))
                if parts[3] == "events" and len(parts) == 4:
                    q = parse_qs(u.query)
                    try:
                        after = int(q.get("after", ["0"])[0])
                    except ValueError:
                        return self.err(400, "bad cursor")
                    evs = self.store.events_after(rid, after, limit=500)
                    return self.json({"events": [{"event_id": e["event_id"], "life": e["life"], "source": e["source"],
                                                  "type": e["type"], "turn": e["turn"], "at": e["at"],
                                                  "data": e["data"]} for e in evs]})
                if parts[3] == "report" and len(parts) == 4:
                    if run["report_json"]:
                        return self.json(json.loads(run["report_json"]))
                    if self.orch:
                        return self.json(self.orch.build_report(rid))
                    return self.err(404, "no report yet")
            return self.err(404, "not found")
        except Exception as e:  # never leak internals
            sys.stderr.write(f"GET error: {type(e).__name__}\n")
            return self.err(500, "internal error")

    def _static(self, name: str):
        if not re.fullmatch(r"[a-z0-9_-]+\.(html|css|js|svg|png)", name):
            return self.err(404, "not found")
        p = STATIC / name
        if not p.is_file():
            return self.err(404, "not found")
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or name.endswith(".js"):
            ctype += "; charset=utf-8"
        return self._send(200, p.read_bytes(), ctype)

    # ---- POST (operator only) ---------------------------------------------------------------
    def _drain_body(self) -> None:
        """Read and discard a small request body before refusing, so the client gets the
        refusal instead of a connection reset (bounded: at most 4096 bytes)."""
        try:
            length = min(max(int(self.headers.get("Content-Length", "0")), 0), 4096)
        except ValueError:
            return
        if length:
            self.rfile.read(length)

    def _authorized(self) -> bool:
        if self.public or not self.operator_token or self.orch is None:
            return False
        tok = self.headers.get("X-Ashes-Operator", "")
        return hmac.compare_digest(tok.encode(), self.operator_token.encode())

    def do_POST(self):
        u = urlparse(self.path)
        parts = [p for p in u.path.split("/") if p]
        if not self._authorized():
            self._drain_body()
            return self.err(403, "operator authorization required")
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self.err(400, "bad length")
        if length > 4096:
            return self.err(413, "body too large")
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self.err(400, "bad json")
        try:
            if parts == ["api", "runs"]:
                allowed = set(self.app_config.get("models", []))
                model = body.get("model")
                if model not in allowed:
                    return self.err(400, "model not in the verified list")
                opts = RunOptions(model=model, max_lives=int(body.get("max_lives", 5)),
                                  model_calls=int(body.get("model_calls", 100)),
                                  memory_mode=str(body.get("memory_mode", "inherit")),
                                  rescue_pref=str(body.get("rescue_pref", "none")),
                                  label=str(body.get("label", ""))[:60])
                rid = self.orch.start_run(opts, background=True)
                return self.json({"run_id": rid}, 201)
            if len(parts) == 4 and parts[:2] == ["api", "runs"] and parts[3] == "cancel" and RUN_ID_RE.match(parts[2]):
                if not self.store.get_run(parts[2]):
                    return self.err(404, "no such run")
                self.orch.request_cancel(parts[2])
                return self.json({"cancel_requested": True}, 202)
            return self.err(404, "not found")
        except (ValueError, TypeError) as e:
            return self.err(400, str(e)[:200])
        except TransitionError as e:
            return self.err(409, str(e)[:200])

    def do_PUT(self):
        self._drain_body()
        self.err(405, "method not allowed")

    do_DELETE = do_PATCH = do_PUT


def load_controller_config() -> ControllerConfig:
    local_path = ROOT / ".ashes" / "local.json"
    local = json.loads(local_path.read_text(encoding="utf-8"))
    for k in ("sprite_name", "org", "baseline_id", "fixture_digest"):
        if not local.get(k):
            raise SystemExit(f".ashes/local.json is missing {k}; run the provisioning scripts first")
    return ControllerConfig(
        sprite_name=local["sprite_name"], org=local["org"], baseline_id=local["baseline_id"],
        baseline_comment=local.get("baseline_comment", "ashes-baseline"), baseline_digest=local["fixture_digest"],
        life_watchdog_seconds=float(os.environ.get("ASHES_LIFE_WATCHDOG_SECONDS", "900")),
        model_calls_approved_max=int(os.environ.get("ASHES_MAX_MODEL_CALLS", "100")),
    )


def make_server(store: Store, orch: Optional[Orchestrator], host: str, port: int, public: bool,
                app_config: dict, token: Optional[str]) -> ThreadingHTTPServer:
    handler = type("BoundHandler", (Handler,), {"store": store, "orch": orch, "public": public,
                                                "app_config": app_config, "operator_token": token})
    return ThreadingHTTPServer((host, port), handler)


def parse_args(argv=None) -> argparse.Namespace:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=int(os.environ.get("ASHES_CONTROLLER_PORT", "8080")))
    ap.add_argument("--db", default=str(ROOT / ".ashes" / "ashes.db"))
    ap.add_argument("--public", action="store_true", help="read-only: no operator endpoints")
    ap.add_argument("--simulated", action="store_true",
                    help="TEST ONLY: serve a local-simulator database read-only with a 'not a real run' banner")
    ap.add_argument("--archive", action="store_true",
                    help="public read-only archive of recorded runs from a gallery database built by "
                         "scripts/import_runs.py (implies --public; no operator, no Sprite access)")
    a = ap.parse_args(argv)
    if a.archive and a.simulated:
        ap.error("--archive serves real recorded runs; it cannot be combined with --simulated")
    if a.simulated or a.archive:
        a.public = True
    if a.archive:
        if is_live_ledger(a.db):
            ap.error("--archive refuses the live controller ledger .ashes/ashes.db; build a gallery database with "
                     "scripts/import_runs.py and pass it with --db")
        if not Path(a.db).is_file():
            ap.error(f"--archive needs an existing gallery database; build it with: "
                     f"python scripts/import_runs.py --db {a.db}")
    return a


def build_app(a: argparse.Namespace):
    """Open the store and, only in operator mode, the orchestrator. Returns
    (store, orch, app_config, token, lock); the lock must be held while serving."""
    store = Store(Path(a.db))
    orch = None
    lock = None
    models = []
    if not a.archive:  # the archive never reads the world Sprite's private config
        local_path = ROOT / ".ashes" / "local.json"
        local = json.loads(local_path.read_text(encoding="utf-8")) if local_path.exists() else {}
        models = local.get("verified_models") or []
    if not a.public:
        from controller.lock import ControllerLock, ControllerLockHeld
        from controller.sprite_client import SpriteCLI
        try:
            lock = ControllerLock(ROOT / ".ashes" / "controller.lock").acquire()
        except ControllerLockHeld as e:
            raise SystemExit(f"{e}. Another controller (e.g. scripts/run_demo.py) is orchestrating; "
                             "start this dashboard with --public for a read-only view.")
        cfg = load_controller_config()
        orch = Orchestrator(store, SpriteCLI(cfg.sprite_name, cfg.org), cfg)
        paused = orch.reconcile_on_startup()
        if paused:
            print(f"paused for reconciliation (left active by a previous controller): {paused}")
    token = None if a.public else (os.environ.get("ASHES_OPERATOR_TOKEN") or secrets.token_urlsafe(24))
    app_config = {"models": models, "max_lives_default": 5, "max_lives_absolute": 10,
                  "model_calls_default": 100, "model_calls_max": int(os.environ.get("ASHES_MAX_MODEL_CALLS", "100")),
                  "max_turns": 14, "rescue_preferences": ["none", "personal", "research"],
                  "memory_modes": ["inherit", "control"], "simulation": bool(a.simulated),
                  "archive": bool(a.archive)}
    return store, orch, app_config, token, lock


def main(argv=None) -> int:
    a = parse_args(argv)
    store, orch, app_config, token, lock = build_app(a)
    srv = make_server(store, orch, a.host, a.port, a.public, app_config, token)
    print(f"ASHES controller on http://{a.host}:{a.port}/")
    if token:
        print(f"operator view (keep private): http://{a.host}:{a.port}/#op={token}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
