# ASHES — BUILD_STATUS

Last updated: 2026-11-26 ~20:25 UTC. Everything listed as PASS was executed; evidence paths are given.

## Gate status

| Gate | Status | Evidence / notes |
|---|---|---|
| 0a Sprite CLI + dedicated Sprite | **PASS** | CLI v0.0.1-rc48 (SHA256 verified). Sprite `ashes-world-5b19f3` (org ileri, label `ashes`), Ubuntu 26.04.1, Python 3.14.4. `docs/evidence/*-provision.md` |
| 0b Pinecone connector (T21) | **PASS** | From inside the Sprite: index `ashes-memory` created via connector (dim 8, cosine, serverless), upsert, **exact-ID `vectors/fetch` read-back**, identical rewrite = no write, conflicting rewrite refused. `docs/evidence/*-preflight.md` |
| 0c Ollama connector (T20) | **BLOCKED (billing)** | Gateway reachable and authorized (`/api/tags` lists models), but `/api/chat` returns **HTTP 402 "Add usage credits or subscribe"** for gpt-oss:120b and gpt-oss:20b. Owner chose to add Ollama credits (2026-11-26). No model call has succeeded yet. |
| 1 Baseline + real restore (T22, T23) | **PASS** | First baseline `v2` ("ashes-baseline"); current baseline **`v4`** after a worker reinstall. Sentinel + dirtied world (kitchen quarantined, inventories filled, life.json) + Pinecone epitaph → `sprite restore v2` (4.5 s, ready +0.8 s) → world verified clean (fixture digest matches, sentinel/state/inventory absent, kitchen back), no runner process, **fresh process (pid 12 vs 101) read the same epitaph**. `docs/evidence/*-smoke_restore.md` |
| 2 Deterministic engine | PASS (offline) | engine, bounded solver, hand routes |
| 3 Worker + memory protocol | PASS (offline mock model; Linux run inside Sprite) | 79 worker tests pass inside the Sprite, incl. symlink refusal |
| 4 External controller | **PASS (live, labelled scripted fixture)** | Run `6026bcda` on the real Sprite, **SCRIPTED INTEGRATION TEST, no model**: life 1 died on the oven trap (T3) → last words frozen in ledger → written to Pinecone `life-0001` and verified → `sprite restore v4` → world verified clean in 6.5 s → life 2 (new process) read the epitaph by exact ID, context audit found 0/1 earlier-life tags → escaped T8 with `software.artifact`. ~20 s end to end. `docs/evidence/runs/6026bcda-….md`. **No autonomous (model-driven) death yet.** |
| 5 Dashboard | BUILT, checked against **simulated** data only | map, feed, graveyard, restore overlay, report, labelled replay; T38 escaping verified in browser |
| 6 End-to-end autonomous run | NOT STARTED | blocked on 0c |
| 7 Docs + submission | PARTIAL | README, LICENSE (MIT, default; owner may change), .env.example done. No demo, no social post, no form submission, no public repo yet. |

## Owner approvals recorded (2026-11-26)
- Install Sprite CLI; create one dedicated `ashes-world-*` Sprite; create Pinecone index `ashes-memory` via connector; model budget 100 requests per run; add Ollama credits (owner does billing).

## Tests (actual counts)
- Windows controller host, Python 3.14.7: `python -m unittest discover -s tests -t .` → **98 run, OK, 2 skipped** (symlink tests need POSIX).
- Inside the Sprite (Linux): worker suites (engine, filesystem, validation, memory, runner) → **79 run, OK, 0 skipped**.
- Live: T21, T22, T23 PASS. T20 FAILED (402 billing). Scripted fixture on the real Sprite exercised T25/T41 (one life row per life, monotonic events), T39 (context audit 0/1), T42 (pgrep fence before each life), T29 (dashboard served during restore, overlay showed real phases). T30 (autonomous run) not yet run.

Mock model actions (`tests/fakes.py`) and `tests/sim_client.py` are test-only; `scripts/dev_sim_db.py` produces UI test data that the dashboard labels "TEST SIMULATION DATA — NOT A REAL RUN".

## Deviations from spec (deliberate)
- Standard library only (`http.server`, `urllib`, `sqlite3`, `unittest`) instead of FastAPI/httpx/pytest: nothing to install on the Sprite or the controller.
- Life lifecycle adds `EPITAPH_FROZEN` (candidate text + hash committed before upsert).
- Object identifiers are pattern-validated (not a per-life allowlist); an unknown object costs a turn, so repairs cannot probe hidden names.
- Live context-isolation proof via per-life `ember-xxxx` tags audited in later lives (`context_audit` event).
- Ollama adapter also allows `GET /api/tags` (model listing for preflight).
- Windows `sprite file push` requires `-p`; without it the CLI checks `\home\...` and fails.

## Known risks / open items
- Ollama billing (blocking).
- `sprite exec` streams stdout progressively? Not yet observed under a long-running life (affects live dashboard latency, not correctness).
- Any worker code change requires `provision.py --reinstall` + a new baseline checkpoint (current baseline `v4`).
- Each `sprite restore` makes the platform create an automatic `pre-restore` checkpoint (seen as `v3`). Copy-on-write, but storage grows with many restores; prune old non-baseline checkpoints after the event if needed (owner approval).
- A new run restores the baseline first if the world is not clean (e.g. after an escape); recorded as a `baseline_reset` event.
