// Builds src/run-data.json from the sanitized evidence export of autonomous run 0c01993d.
// Only allowlisted fields are copied: no Sprite name, org, checkpoint comments, raw CLI output,
// connection IDs or anything from worker.json / .env ever reaches the video bundle.
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const RUN_ID = "0c01993d-5825-4f5e-b0eb-707cac0db290";
const src = join(here, "..", "..", "docs", "evidence", "runs", `${RUN_ID}.json`);
const out = join(here, "..", "src", "run-data.json");

const ev = JSON.parse(readFileSync(src, "utf8"));
const events = ev.events;
const byType = (t, life) => events.filter((e) => e.type === t && (life === undefined || e.life === life));
const one = (t, life) => {
  const xs = byType(t, life);
  if (xs.length !== 1) throw new Error(`expected exactly one ${t} for life ${life}, got ${xs.length}`);
  return xs[0];
};

// Short, verbatim excerpt of an engine message: for documents keep the sentences that carry a clue.
function excerpt(msg) {
  const m = /^(\S+) reads: (.*)$/.exec(msg);
  if (!m) return msg;
  const sentences = m[2].match(/[^.]+\.?/g).map((s) => s.trim()).filter(Boolean);
  const clues = sentences.filter((s) => /(digit|code begins|brass key only)/i.test(s));
  return `${m[1]}: ${(clues.length ? clues : sentences.slice(0, 1)).join(" … ")}`;
}

const run = one("run_started").data;
const lives = [];
for (const lifeNo of [...new Set(events.filter((e) => e.life > 0).map((e) => e.life))].sort()) {
  const selected = byType("action_selected", lifeNo);
  const results = byType("action_result", lifeNo);
  if (selected.length !== results.length) throw new Error("selected/result mismatch");
  let sealedBefore = [];
  const turns = selected.map((s, i) => {
    const r = results[i];
    if (r.turn !== s.turn) throw new Error("turn mismatch");
    const obs = r.data.observation;
    const collapsed = obs.sealed_rooms.filter((x) => !sealedBefore.includes(x));
    sealedBefore = obs.sealed_rooms;
    const a = s.data.action;
    return {
      turn: s.turn, action: a.action, target: a.target ?? null, code: a.code ?? null, reason: a.reason,
      legal: r.data.legal, message: r.data.message, excerpt: excerpt(r.data.message),
      room: obs.room, sealed: obs.sealed_rooms, collapsed, inventory: obs.mission_inventory,
    };
  });
  // rooms that collapse after the last action (e.g. at the death) come from room_collapsed events
  const lastTurn = turns[turns.length - 1];
  const allCollapsed = byType("room_collapsed", lifeNo).map((e) => e.data.room);
  const finalCollapsed = allCollapsed.filter((x) => !lastTurn.sealed.includes(x));
  const death = byType("death", lifeNo)[0];
  const escape = byType("escape", lifeNo)[0];
  const cand = byType("epitaph_candidate", lifeNo)[0];
  const saved = byType("epitaph_saved", lifeNo)[0];
  const rv = byType("restore_verified", lifeNo)[0];
  const audit = one("context_audit", lifeNo).data;
  const life = events.find((e) => e.type === "life_finished" && e.life === lifeNo).data;
  const restoreEvidence = ev.evidence.find((x) => x.kind === "restore" && rv && x.payload.checkpoint === rv.data.checkpoint);
  lives.push({
    life: lifeNo,
    turns,
    finalCollapsed,
    modelCalls: life.calls_used,
    memoryLoaded: one("memory_loaded", lifeNo).data.verified,
    contextAudit: { present: audit.forbidden_present, checked: audit.forbidden_checked, epitaphsInPrompt: audit.epitaphs_in_prompt },
    death: death ? { turn: death.turn, cause: death.data.cause, message: death.data.message } : null,
    escape: escape ? { turn: escape.turn, rescued: escape.data.rescued.map((x) => x.id) } : null,
    epitaph: cand ? {
      text: cand.data.text, sha256: cand.data.sha256,
      recordId: saved.data.record_id, namespace: saved.data.namespace, readMode: saved.data.read_mode,
      verified: saved.data.verified === true && saved.data.sha256 === cand.data.sha256,
    } : null,
    restore: rv ? {
      checkpoint: rv.data.checkpoint, seconds: rv.data.seconds, sentinelAbsent: rv.data.sentinel_absent,
      problems: rv.data.problems.length, fileCount: restoreEvidence.payload.world.file_count,
      runnerProcesses: restoreEvidence.payload.runner_processes,
      // the CLI's own progress lines, minus the first line (it names the org and Sprite)
      cliLines: restoreEvidence.payload.restore_output.split("\n").slice(1).filter((l) => l.trim()),
    } : null,
  });
}

const finished = one("run_finished").data;
const t0 = new Date(events[0].at), t1 = new Date(events[events.length - 1].at);
const data = {
  runId: RUN_ID, runShort: RUN_ID.slice(0, 8), date: "26 Nov 2026",
  model: run.model, baseline: run.baseline, maxLives: run.max_lives, callsCap: run.model_calls_cap,
  outcome: finished.state, outcomeDetail: finished.detail,
  lives,
  totals: {
    lives: lives.length,
    restoresVerified: lives.filter((l) => l.restore).length,
    modelRequests: lives.reduce((n, l) => n + l.modelCalls, 0),
    elapsedSeconds: Math.round((t1 - t0) / 1000),
  },
};

const json = JSON.stringify(data, null, 2);
// fail closed if anything identifying slipped through
for (const bad of [/ashes-world-[0-9a-f]/, /\bileri\b/, /conn_[A-Za-z0-9]/, /#op=/, /@[a-z0-9.-]+\.[a-z]{2,}/i, /token/i]) {
  if (bad.test(json)) throw new Error(`refusing to write run-data.json: matched ${bad}`);
}
writeFileSync(out, json + "\n");
console.log(`run-data.json: ${lives.length} lives, ${data.totals.modelRequests} model requests, outcome ${data.outcome}`);
