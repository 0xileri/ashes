"""Import exported ASHES runs into the read-only gallery database.

    python scripts/import_runs.py --db .ashes/gallery.db
    python scripts/import_runs.py --db .ashes/gallery.db --source docs/evidence/runs --force

Reads every docs/evidence/runs/*.json written by scripts/export_run.py (a JSON object with
`kind`, `run` and `events`) and builds the database that the public archive serves with
`python -m controller.app --archive --db ...`.

- Imports the run (with its report), lives, transitions and events. Event ids are kept, so
  the spectator cursor and replay order match the original ledger.
- Skips the `evidence` records entirely: they hold raw CLI output and the org/Sprite identity.
- Gives lives inert `lease` / `life_tag` placeholders ("archive"), which the API never serves.
- Masks the world Sprite's name (`ashes-world-<id>` becomes `ashes-world-*`) everywhere it
  appears, so no Sprite identity reaches the gallery database.
- Refuses to write to the live controller ledger `.ashes/ashes.db`, and refuses to replace an
  existing database unless `--force` is given (a forced re-import is deterministic).

Standard library only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, List, Optional

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from controller.store import Store, is_live_ledger  # noqa: E402

DEFAULT_SOURCE = ROOT / "docs" / "evidence" / "runs"
DEFAULT_DB = ROOT / ".ashes" / "gallery.db"
RUN_ID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
WORLD_SPRITE_RE = re.compile(r"ashes-world-[a-z0-9-]{3,40}")
MASKED_SPRITE = "ashes-world-*"
PLACEHOLDER = "archive"
RUN_COLUMNS = ("id", "created_at", "model", "scenario_version", "sprite_name", "baseline_id", "baseline_digest",
               "config_json", "state", "state_detail", "max_lives", "model_calls_cap", "model_calls_used",
               "restores_verified", "ended_at")
LIFE_COLUMNS = ("life", "state", "started_at", "ended_at", "outcome", "death_cause", "death_turn", "turns",
                "model_calls", "epitaph_status", "epitaph_text", "epitaph_sha256", "epitaph_reason",
                "epitaph_record_id", "epitaph_verified_at", "restore_checkpoint", "restore_requested_at",
                "restore_verified_at", "rescued_json")


class ImportRefused(RuntimeError):
    pass


def mask(value: Any) -> Any:
    """Recursively replace the world Sprite's name in every string."""
    if isinstance(value, str):
        return WORLD_SPRITE_RE.sub(MASKED_SPRITE, value)
    if isinstance(value, list):
        return [mask(v) for v in value]
    if isinstance(value, dict):
        return {k: mask(v) for k, v in value.items()}
    return value


def load_exports(source: Path) -> List[dict]:
    """Exported run objects in `source`, in file-name order. Other JSON files are skipped."""
    out = []
    for p in sorted(Path(source).glob("*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            print(f"skip {p.name}: not readable JSON", file=sys.stderr)
            continue
        if not (isinstance(data, dict) and {"kind", "run", "events"} <= set(data)):
            print(f"skip {p.name}: not a run export", file=sys.stderr)
            continue
        if not RUN_ID_RE.match(str(data["run"].get("id", ""))):
            raise ImportRefused(f"{p.name}: run id is not a UUID")
        out.append(data)
    return out


def _remove_db(db: Path) -> None:
    for suffix in ("", "-wal", "-shm"):
        f = Path(str(db) + suffix)
        if f.exists():
            f.unlink()


def import_runs(db: Path, source: Path = DEFAULT_SOURCE, force: bool = False) -> dict:
    """Build `db` from the exports in `source`. Returns a summary dict."""
    db = Path(db)
    if is_live_ledger(db):
        raise ImportRefused("refusing to write into the live controller ledger .ashes/ashes.db")
    if db.exists() and not force:
        raise ImportRefused(f"{db} already exists; pass --force to rebuild it")
    exports = load_exports(source)
    ids = [x["run"]["id"] for x in exports]
    if len(ids) != len(set(ids)):
        raise ImportRefused("the same run appears in more than one export file")
    if force:
        _remove_db(db)
    store = Store(db)
    events = 0
    try:
        with store.tx() as c:  # one transaction for the whole import
            used_event_ids = set()
            for x in exports:
                run = mask(x["run"])
                report = mask(x.get("report"))
                c.execute(f"INSERT INTO runs ({', '.join(RUN_COLUMNS)}, report_json) "
                          f"VALUES ({', '.join('?' * (len(RUN_COLUMNS) + 1))})",
                          (*[run.get(k) for k in RUN_COLUMNS],
                           json.dumps(report, sort_keys=True) if report is not None else None))
                for life in mask(x.get("lives") or []):
                    c.execute(f"INSERT INTO lives (run_id, lease, life_tag, {', '.join(LIFE_COLUMNS)}) "
                              f"VALUES ({', '.join('?' * (len(LIFE_COLUMNS) + 3))})",
                              (run["id"], PLACEHOLDER, PLACEHOLDER, *[life.get(k) for k in LIFE_COLUMNS]))
                for t in sorted(mask(x.get("transitions") or []), key=lambda t: t.get("id") or 0):
                    c.execute("INSERT INTO transitions (run_id, life, from_state, to_state, at, detail) "
                              "VALUES (?,?,?,?,?,?)",
                              (run["id"], t.get("life"), t.get("from_state"), t["to_state"], t["at"], t.get("detail")))
                evs = sorted(x["events"], key=lambda e: e["event_id"])
                # keep original event ids unless they clash with a run imported earlier
                keep_ids = not any(e["event_id"] in used_event_ids for e in evs)
                for e in evs:
                    row = (run["id"], e["life"], e["source"], e["seq"], e["type"], e["turn"],
                           json.dumps(mask(e["data"]), sort_keys=True), e["at"])
                    if keep_ids:
                        c.execute("INSERT INTO events (event_id, run_id, life, source, seq, type, turn, payload_json, at) "
                                  "VALUES (?,?,?,?,?,?,?,?,?)", (e["event_id"], *row))
                        used_event_ids.add(e["event_id"])
                    else:
                        c.execute("INSERT INTO events (run_id, life, source, seq, type, turn, payload_json, at) "
                                  "VALUES (?,?,?,?,?,?,?,?)", row)
                events += len(evs)
        store._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        store._conn.close()
    return {"runs": len(exports), "events": events, "ids": [i[:8] for i in ids]}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Import exported ASHES runs into the read-only gallery database.")
    ap.add_argument("--db", default=str(DEFAULT_DB), help="gallery database to build (default .ashes/gallery.db)")
    ap.add_argument("--source", default=str(DEFAULT_SOURCE), help="directory of exported run JSON files")
    ap.add_argument("--force", action="store_true", help="replace an existing gallery database")
    a = ap.parse_args(argv)
    try:
        s = import_runs(Path(a.db), Path(a.source), force=a.force)
    except ImportRefused as e:
        print(f"import_runs: {e}", file=sys.stderr)
        return 2
    print(f"imported {s['runs']} runs, {s['events']} events into {a.db}: {', '.join(s['ids'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
