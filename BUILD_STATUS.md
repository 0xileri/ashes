# ASHES — BUILD_STATUS

Last updated: 2026-11-26 ~20:15 UTC. Everything listed as PASS was executed; evidence paths are given.

## Gate status

| Gate | Status | Evidence / notes |
|---|---|---|
| 0a Sprite CLI + dedicated Sprite | **PASS** | CLI v0.0.1-rc48 (SHA256 verified). Sprite `ashes-world-5b19f3` (org ileri, label `ashes`), Ubuntu 26.04.1, Python 3.14.4. `docs/evidence/*-provision.md` |
| 0b Pinecone connector (T21) | **PASS** | From inside the Sprite: index `ashes-memory` created via connector (dim 8, cosine, serverless), upsert, **exact-ID `vectors/fetch` read-back**, identical rewrite = no write, conflicting rewrite refused. `docs/evidence/*-preflight.md` |
| 0c Ollama connector (T20) | **BLOCKED (billing)** | Gateway reachable and authorized (`/api/tags` lists models), but `/api/chat` returns **HTTP 402 "Add usage credits or subscribe"** for gpt-oss:120b and gpt-oss:20b. Owner chose to add Ollama credits (2026-11-26). No model call has succeeded yet. |
| 1 Baseline + real restore (T22, T23) | **PASS** | Baseline checkpoint `v2` ("ashes-baseline"). Sentinel + dirtied world (kitchen quarantined, inventories filled, life.json) + Pinecone epitaph → `sprite restore v2` (4.5 s, ready +0.8 s) → world verified clean (fixture digest matches, sentinel/state/inventory absent, kitchen back), no runner process, **fresh process (pid 12 vs 101) read the same epitaph**. `docs/evidence/*-smoke_restore.md` |
| 2 Deterministic engine | PASS (offline) | engine, bounded solver, hand routes |
| 3 Worker + memory protocol | PASS (offline mock model; Linux run inside Sprite) | 79 worker tests pass inside the Sprite, incl. symlink refusal |
| 4 External controller | PASS (offline local simulator) | **no real autonomous death/restore cycle yet** (needs model) |
| 5 Dashboard | BUILT, checked against **simulated** data only | map, feed, graveyard, restore overlay, report, labelled replay; T38 escaping verified in browser |
| 6 End-to-end autonomous run | NOT STARTED | blocked on 0c |
| 7 Docs + submission | PARTIAL | README, LICENSE (MIT, default; owner may change), .env.example done. No demo, no social post, no form submission, no public repo yet. |

## Owner approvals recorded (2026-11-26)
- Install Sprite CLI; create one dedicated `ashes-world-*` Sprite; create Pinecone index `ashes-memory` via connector; model budget 100 requests per run; add Ollama credits (owner does billing).

## Tests (actual counts)
- Windows controller host, Python 3.14.7: `python -m unittest discover -s tests -t .` → **98 run, OK, 2 skipped** (symlink tests need POSIX).
- Inside the Sprite (Linux): worker suites (engine, filesystem, validation, memory, runner) → **79 run, OK, 0 skipped**.
- Live: T21, T22, T23 PASS. T20 FAILED (402 billing). T29, T30, T39-live, T42-live not yet run.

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
- Any worker code change requires `provision.py --reinstall` + a new baseline checkpoint (current baseline `v2`).
