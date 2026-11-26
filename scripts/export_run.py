"""Export one run from the controller ledger as sanitized evidence (JSON + Markdown summary).

    python scripts/export_run.py <run_id>

Writes docs/evidence/runs/<run_id>.json (run, lives, transitions, events, evidence records,
report) and docs/evidence/runs/<run_id>.md. Leases and per-life tags are omitted; all text
passes through the same redaction as other evidence.
"""
from __future__ import annotations

import json
import sys

from common import EVIDENCE, ROOT, redact

from controller.orchestrator import Orchestrator
from controller.store import Store

HIDDEN_LIFE_KEYS = {"lease", "life_tag"}


def main() -> int:
    rid = sys.argv[1]
    store = Store(ROOT / ".ashes" / "ashes.db")
    run = store.get_run(rid)
    if not run:
        print("no such run", file=sys.stderr)
        return 2
    report = json.loads(run["report_json"]) if run["report_json"] else Orchestrator(store, None, None).build_report(rid)
    data = {
        "kind": "SCRIPTED INTEGRATION TEST (no model)" if json.loads(run["config_json"]).get("scripted_fixture")
        else "AUTONOMOUS RUN",
        "run": {k: v for k, v in run.items() if k != "report_json"},
        "lives": [{k: v for k, v in l.items() if k not in HIDDEN_LIFE_KEYS} for l in store.lives(rid)],
        "transitions": store.transitions(rid),
        "events": store.events_after(rid, 0, 100000),
        "evidence": store.evidence(rid),
        "report": report,
    }
    out = EVIDENCE / "runs"
    out.mkdir(parents=True, exist_ok=True)
    text = redact(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False))
    for tag in [l["life_tag"] for l in store.lives(rid)] + [l["lease"] for l in store.lives(rid)]:
        text = text.replace(tag, "<redacted>")
    (out / f"{rid}.json").write_text(text, encoding="utf-8")

    md = [f"# {data['kind']}: run {rid}", "",
          f"- Outcome: **{run['state']}** ({run['state_detail']})",
          f"- Model: `{run['model']}` · Sprite `{run['sprite_name']}` · baseline `{run['baseline_id']}`",
          f"- Lives: {len(data['lives'])} · verified restores: {run['restores_verified']} · model requests: {run['model_calls_used']}",
          f"- Started {run['created_at']} · ended {run['ended_at']}", "", "## Lives", ""]
    for l in data["lives"]:
        md.append(f"- Life {l['life']}: {l['outcome'] or l['state']}"
                  + (f", cause `{l['death_cause']}` on turn {l['death_turn']}" if l["death_cause"] else "")
                  + (f", last words: \"{l['epitaph_text']}\" ({l['epitaph_record_id']}, verified {l['epitaph_verified_at']})"
                     if l["epitaph_status"] == "ok" else "")
                  + (f", restore {l['restore_checkpoint']} verified {l['restore_verified_at']}" if l["restore_verified_at"] else ""))
    md += ["", "## Event log", "", "```text"]
    for e in data["events"]:
        d = e["data"]
        summary = d.get("message") or d.get("text") or d.get("phase") or (json.dumps(d.get("action")) if d.get("action") else "")
        md.append(f"{e['event_id']:>4} L{e['life']} T{e['turn'] if e['turn'] is not None else '-':<2} {e['source']:<13} {e['type']:<18} {str(summary)[:150]}")
    md += ["```", "", f"Full JSON: `{rid}.json`"]
    (out / f"{rid}.md").write_text(redact("\n".join(md)) + "\n", encoding="utf-8")
    print(out / f"{rid}.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
