"""Durable SQLite ledger for runs, lives, transitions and the sanitized event log.

Every life-state transition is committed before the controller acts on it. `(run_id, life)`
is unique, so a duplicate start or a replayed death cannot create a second life. Event
rows get a monotonically increasing `event_id` on insertion (the spectator cursor);
worker events are deduplicated on (run_id, source, life, seq).
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

# the live controller ledger; archive tooling must never write to or serve it
LIVE_LEDGER = Path(__file__).resolve().parent.parent / ".ashes" / "ashes.db"


def is_live_ledger(path) -> bool:
    """True if `path` names the live controller ledger (resolved, case-insensitive on Windows,
    or the same file through a link)."""
    p = Path(path).resolve()
    if os.path.normcase(str(p)) == os.path.normcase(str(LIVE_LEDGER.resolve())):
        return True
    try:
        return p.exists() and LIVE_LEDGER.exists() and os.path.samefile(p, LIVE_LEDGER)
    except OSError:
        return False

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS runs (
  id TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  model TEXT NOT NULL,
  scenario_version TEXT NOT NULL,
  sprite_name TEXT NOT NULL,
  baseline_id TEXT NOT NULL,
  baseline_digest TEXT NOT NULL,
  config_json TEXT NOT NULL,
  state TEXT NOT NULL,
  state_detail TEXT,
  max_lives INTEGER NOT NULL,
  model_calls_cap INTEGER NOT NULL,
  model_calls_used INTEGER NOT NULL DEFAULT 0,
  restores_verified INTEGER NOT NULL DEFAULT 0,
  ended_at TEXT,
  report_json TEXT
);
CREATE TABLE IF NOT EXISTS lives (
  run_id TEXT NOT NULL REFERENCES runs(id),
  life INTEGER NOT NULL,
  state TEXT NOT NULL,
  lease TEXT NOT NULL,
  life_tag TEXT NOT NULL,
  started_at TEXT,
  ended_at TEXT,
  outcome TEXT,
  death_cause TEXT,
  death_turn INTEGER,
  turns INTEGER,
  model_calls INTEGER,
  epitaph_status TEXT,
  epitaph_text TEXT,
  epitaph_sha256 TEXT,
  epitaph_reason TEXT,
  epitaph_record_id TEXT,
  epitaph_verified_at TEXT,
  restore_checkpoint TEXT,
  restore_requested_at TEXT,
  restore_verified_at TEXT,
  rescued_json TEXT,
  PRIMARY KEY (run_id, life)
);
CREATE TABLE IF NOT EXISTS transitions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT NOT NULL,
  life INTEGER,
  from_state TEXT,
  to_state TEXT NOT NULL,
  at TEXT NOT NULL,
  detail TEXT
);
CREATE TABLE IF NOT EXISTS events (
  event_id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT NOT NULL,
  life INTEGER NOT NULL,
  source TEXT NOT NULL,
  seq INTEGER NOT NULL,
  type TEXT NOT NULL,
  turn INTEGER,
  payload_json TEXT NOT NULL,
  at TEXT NOT NULL,
  UNIQUE (run_id, source, life, seq)
);
CREATE TABLE IF NOT EXISTS evidence (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT,
  kind TEXT NOT NULL,
  at TEXT NOT NULL,
  payload_json TEXT NOT NULL
);
"""

TERMINAL_RUN_STATES = {"ESCAPED", "EXHAUSTED", "CANCELLED", "INFRA_ERROR", "MODEL_ERROR",
                       "BUDGET_EXHAUSTED", "PAUSED_RECONCILIATION"}

LIFE_TRANSITIONS = {
    None: {"READY", "NEXT_LIFE_READY"},
    "READY": {"RUNNING", "ABORTED"},
    "NEXT_LIFE_READY": {"RUNNING", "ABORTED"},
    "RUNNING": {"DEATH_PENDING", "ESCAPED", "ABORTED"},
    "DEATH_PENDING": {"EPITAPH_FROZEN", "ABORTED"},
    "EPITAPH_FROZEN": {"EPITAPH_VERIFIED", "ABORTED"},
    "EPITAPH_VERIFIED": {"RESTORE_REQUESTED", "EXHAUSTED", "ABORTED"},
    "RESTORE_REQUESTED": {"RESTORE_VERIFIED", "ABORTED"},
    "RESTORE_VERIFIED": set(),
    "ESCAPED": set(),
    "EXHAUSTED": set(),
    "ABORTED": set(),
}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class TransitionError(RuntimeError):
    pass


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA)
        self._conn.execute("PRAGMA foreign_keys=ON")

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
                self._conn.execute("COMMIT")
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise

    def q(self, sql: str, args=()) -> List[sqlite3.Row]:
        with self._lock:
            return list(self._conn.execute(sql, args))

    # ---- runs --------------------------------------------------------------------
    def create_run(self, run: Dict[str, Any]) -> None:
        with self.tx() as c:
            active = c.execute("SELECT id FROM runs WHERE state NOT IN (%s)" %
                               ",".join("?" * len(TERMINAL_RUN_STATES)), tuple(TERMINAL_RUN_STATES)).fetchall()
            if active:
                raise TransitionError(f"another run is active: {active[0]['id']}")
            c.execute("""INSERT INTO runs (id, created_at, model, scenario_version, sprite_name, baseline_id,
                         baseline_digest, config_json, state, max_lives, model_calls_cap)
                         VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                      (run["id"], now(), run["model"], run["scenario_version"], run["sprite_name"],
                       run["baseline_id"], run["baseline_digest"], json.dumps(run["config"], sort_keys=True),
                       "STARTING", run["max_lives"], run["model_calls_cap"]))
            c.execute("INSERT INTO transitions (run_id, life, from_state, to_state, at) VALUES (?,?,?,?,?)",
                      (run["id"], None, None, "STARTING", now()))

    def get_run(self, run_id: str) -> Optional[dict]:
        rows = self.q("SELECT * FROM runs WHERE id=?", (run_id,))
        return dict(rows[0]) if rows else None

    def list_runs(self, limit: int = 20) -> List[dict]:
        return [dict(r) for r in self.q("SELECT * FROM runs ORDER BY created_at DESC LIMIT ?", (limit,))]

    def active_runs(self) -> List[dict]:
        return [dict(r) for r in self.q("SELECT * FROM runs WHERE state NOT IN (%s)" %
                                        ",".join("?" * len(TERMINAL_RUN_STATES)), tuple(TERMINAL_RUN_STATES))]

    def set_run_state(self, run_id: str, state: str, detail: Optional[str] = None) -> None:
        with self.tx() as c:
            row = c.execute("SELECT state FROM runs WHERE id=?", (run_id,)).fetchone()
            if row is None:
                raise TransitionError("unknown run")
            if row["state"] in TERMINAL_RUN_STATES and row["state"] != "PAUSED_RECONCILIATION":
                raise TransitionError(f"run already terminal ({row['state']})")
            ended = now() if state in TERMINAL_RUN_STATES else None
            c.execute("UPDATE runs SET state=?, state_detail=?, ended_at=COALESCE(?, ended_at) WHERE id=?",
                      (state, detail, ended, run_id))
            c.execute("INSERT INTO transitions (run_id, life, from_state, to_state, at, detail) VALUES (?,?,?,?,?,?)",
                      (run_id, None, row["state"], state, now(), detail))

    def add_model_calls(self, run_id: str, n: int) -> int:
        with self.tx() as c:
            c.execute("UPDATE runs SET model_calls_used = model_calls_used + ? WHERE id=?", (int(n), run_id))
            return c.execute("SELECT model_calls_used FROM runs WHERE id=?", (run_id,)).fetchone()[0]

    def set_report(self, run_id: str, report: dict) -> None:
        with self.tx() as c:
            c.execute("UPDATE runs SET report_json=? WHERE id=?", (json.dumps(report, sort_keys=True), run_id))

    # ---- lives -------------------------------------------------------------------
    def create_life(self, run_id: str, life: int, state: str, lease: str, life_tag: str) -> None:
        if state not in ("READY", "NEXT_LIFE_READY"):
            raise TransitionError("lives start READY or NEXT_LIFE_READY")
        with self.tx() as c:
            try:
                c.execute("INSERT INTO lives (run_id, life, state, lease, life_tag) VALUES (?,?,?,?,?)",
                          (run_id, life, state, lease, life_tag))
            except sqlite3.IntegrityError:
                raise TransitionError(f"life {life} already exists for run")
            c.execute("INSERT INTO transitions (run_id, life, from_state, to_state, at) VALUES (?,?,?,?,?)",
                      (run_id, life, None, state, now()))

    def get_life(self, run_id: str, life: int) -> Optional[dict]:
        rows = self.q("SELECT * FROM lives WHERE run_id=? AND life=?", (run_id, life))
        return dict(rows[0]) if rows else None

    def lives(self, run_id: str) -> List[dict]:
        return [dict(r) for r in self.q("SELECT * FROM lives WHERE run_id=? ORDER BY life", (run_id,))]

    def transition_life(self, run_id: str, life: int, to_state: str, expect: Optional[str] = None,
                        detail: Optional[str] = None, **fields) -> None:
        allowed_cols = {"started_at", "ended_at", "outcome", "death_cause", "death_turn", "turns", "model_calls",
                        "epitaph_status", "epitaph_text", "epitaph_sha256", "epitaph_reason", "epitaph_record_id",
                        "epitaph_verified_at", "restore_checkpoint", "restore_requested_at",
                        "restore_verified_at", "rescued_json"}
        if set(fields) - allowed_cols:
            raise TransitionError("unknown life field")
        with self.tx() as c:
            row = c.execute("SELECT state FROM lives WHERE run_id=? AND life=?", (run_id, life)).fetchone()
            if row is None:
                raise TransitionError("unknown life")
            cur = row["state"]
            if expect is not None and cur != expect:
                raise TransitionError(f"life {life} is {cur}, expected {expect}")
            if to_state not in LIFE_TRANSITIONS.get(cur, set()):
                raise TransitionError(f"illegal life transition {cur} -> {to_state}")
            if cur == "EPITAPH_FROZEN" and "epitaph_sha256" in fields:
                raise TransitionError("frozen epitaph cannot be replaced")
            sets = ", ".join(f"{k}=?" for k in fields)
            c.execute(f"UPDATE lives SET state=?{', ' + sets if sets else ''} WHERE run_id=? AND life=?",
                      (to_state, *fields.values(), run_id, life))
            c.execute("INSERT INTO transitions (run_id, life, from_state, to_state, at, detail) VALUES (?,?,?,?,?,?)",
                      (run_id, life, cur, to_state, now(), detail))

    def verify_restore_and_authorize_next(self, run_id: str, life: int, next_lease: str, next_tag: str) -> None:
        """Atomically commit RESTORE_VERIFIED for `life` and create life+1 as NEXT_LIFE_READY."""
        with self.tx() as c:
            row = c.execute("SELECT state FROM lives WHERE run_id=? AND life=?", (run_id, life)).fetchone()
            if row is None or row["state"] != "RESTORE_REQUESTED":
                raise TransitionError("restore not requested for this life")
            t = now()
            c.execute("UPDATE lives SET state='RESTORE_VERIFIED', restore_verified_at=? WHERE run_id=? AND life=?",
                      (t, run_id, life))
            c.execute("UPDATE runs SET restores_verified = restores_verified + 1 WHERE id=?", (run_id,))
            try:
                c.execute("INSERT INTO lives (run_id, life, state, lease, life_tag) VALUES (?,?,?,?,?)",
                          (run_id, life + 1, "NEXT_LIFE_READY", next_lease, next_tag))
            except sqlite3.IntegrityError:
                raise TransitionError("next life already authorized")
            c.executemany("INSERT INTO transitions (run_id, life, from_state, to_state, at) VALUES (?,?,?,?,?)",
                          [(run_id, life, "RESTORE_REQUESTED", "RESTORE_VERIFIED", t),
                           (run_id, life + 1, None, "NEXT_LIFE_READY", t)])

    # ---- events -------------------------------------------------------------------
    def add_event(self, run_id: str, life: int, source: str, seq: int, type_: str, turn: Optional[int],
                  payload: dict, at: Optional[str] = None) -> Optional[int]:
        with self.tx() as c:
            try:
                cur = c.execute("""INSERT INTO events (run_id, life, source, seq, type, turn, payload_json, at)
                                   VALUES (?,?,?,?,?,?,?,?)""",
                                (run_id, life, source, seq, type_, turn, json.dumps(payload, sort_keys=True),
                                 at or now()))
                return cur.lastrowid
            except sqlite3.IntegrityError:
                return None  # duplicate (retry / replay) - ignored

    def add_controller_event(self, run_id: str, life: int, type_: str, turn: Optional[int], payload: dict) -> int:
        """Allocate the controller sequence number and insert in ONE transaction (no lost events
        when the run thread and an HTTP/cancel thread emit at the same moment)."""
        with self.tx() as c:
            seq = c.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM events WHERE run_id=? AND source='controller'",
                            (run_id,)).fetchone()[0]
            cur = c.execute("""INSERT INTO events (run_id, life, source, seq, type, turn, payload_json, at)
                               VALUES (?,?,?,?,?,?,?,?)""",
                            (run_id, life, "controller", seq, type_, turn, json.dumps(payload, sort_keys=True), now()))
            return cur.lastrowid

    def next_controller_seq(self, run_id: str) -> int:
        rows = self.q("SELECT COALESCE(MAX(seq), 0) FROM events WHERE run_id=? AND source='controller'", (run_id,))
        return int(rows[0][0]) + 1

    def events_after(self, run_id: str, after: int = 0, limit: int = 500) -> List[dict]:
        rows = self.q("SELECT * FROM events WHERE run_id=? AND event_id>? ORDER BY event_id LIMIT ?",
                      (run_id, int(after), int(limit)))
        out = []
        for r in rows:
            d = dict(r)
            d["data"] = json.loads(d.pop("payload_json"))
            out.append(d)
        return out

    def add_evidence(self, run_id: Optional[str], kind: str, payload: dict) -> None:
        with self.tx() as c:
            c.execute("INSERT INTO evidence (run_id, kind, at, payload_json) VALUES (?,?,?,?)",
                      (run_id, kind, now(), json.dumps(payload, sort_keys=True)))

    def evidence(self, run_id: Optional[str] = None) -> List[dict]:
        rows = self.q("SELECT * FROM evidence WHERE run_id IS ? OR ? IS NULL ORDER BY id", (run_id, run_id))
        return [{**dict(r), "payload": json.loads(r["payload_json"])} for r in rows]

    def transitions(self, run_id: str) -> List[dict]:
        return [dict(r) for r in self.q("SELECT * FROM transitions WHERE run_id=? ORDER BY id", (run_id,))]
