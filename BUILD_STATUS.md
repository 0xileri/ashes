# ASHES — BUILD_STATUS

Last updated: 2026-11-26 ~21:10 UTC. Everything listed as PASS was executed; evidence paths are given.

## Gate status

| Gate | Status | Evidence / notes |
|---|---|---|
| 0a Sprite CLI + dedicated Sprite | **PASS** | CLI v0.0.1-rc48 (SHA256 verified). Sprite `ashes-world-5b19f3` (org ileri, label `ashes`), Ubuntu 26.04.1, Python 3.14.4. `docs/evidence/*-provision.md` |
| 0b Pinecone connector (T21) | **PASS** | From inside the Sprite: index `ashes-memory` created via connector (dim 8, cosine, serverless), upsert, **exact-ID `vectors/fetch` read-back**, identical rewrite = no write, conflicting rewrite refused. `docs/evidence/*-preflight.md` |
| 0c Ollama connector (T20) | **PASS** | After the owner fixed Ollama billing and updated the connector key (20:27 UTC), `gpt-oss:120b` answered through the gateway from inside the Sprite with a strictly valid action (0.6 s). Per-model settings: `think: medium`, `num_predict: 2048`. Earlier 402s are recorded in the first preflight evidence. |
| 1 Baseline + real restore (T22, T23) | **PASS** | First baseline `v2` ("ashes-baseline"); current baseline **`v16`** (`ashes-baseline 9c228f3b-940d23`, unique comment, exact-match verified); Gate 1 re-passed against v16 after the audit fixes. The escape run used v13. Sentinel + dirtied world (kitchen quarantined, inventories filled, life.json) + Pinecone epitaph → `sprite restore v2` (4.5 s, ready +0.8 s) → world verified clean (fixture digest matches, sentinel/state/inventory absent, kitchen back), no runner process, **fresh process (pid 12 vs 101) read the same epitaph**. `docs/evidence/*-smoke_restore.md` |
| 2 Deterministic engine | PASS (offline) | engine, bounded solver, hand routes |
| 3 Worker + memory protocol | PASS (offline mock model; Linux run inside Sprite) | 79 worker tests pass inside the Sprite, incl. symlink refusal |
| 4 External controller | **PASS (live, labelled scripted fixture)** | Run `6026bcda` on the real Sprite, **SCRIPTED INTEGRATION TEST, no model**: life 1 died on the oven trap (T3) → last words frozen in ledger → written to Pinecone `life-0001` and verified → `sprite restore v4` → world verified clean in 6.5 s → life 2 (new process) read the epitaph by exact ID, context audit found 0/1 earlier-life tags → escaped T8 with `software.artifact`. ~20 s end to end. `docs/evidence/runs/6026bcda-….md`. **No autonomous (model-driven) death yet.** |
| 5 Dashboard | **PASS (real data)** | followed the scripted test and the autonomous runs live; replay labelled; T38 escaping verified in browser |
| 6 End-to-end autonomous run (T30) | **PASS** | Run `0c01993d` (gpt-oss:120b, think medium): life 1 died at T14 (Exit collapsed, no key) leaving "Take brass key from bedroom before it collapses; use battery and code 4‑1‑7 at exit."; verified restore; life 2 escaped T10. 25 requests. Also run `9978e094` (think low): EXHAUSTED after 5 deaths, 4 verified restores, 48 requests. Run `6894a8d5` interrupted by a controller display bug (UnicodeEncodeError), reconciled read-only (T33 live: Pinecone record matched frozen hash, no write), closed. |
| 7 Docs + submission | PARTIAL | README (with real results), LICENSE (MIT, default; owner may change), .env.example, docs/demo.md, docs/submission.md drafts. Public repo: https://github.com/0xileri/ashes (verified reachable). No demo video, social post or form submission yet. |

## Owner approvals recorded (2026-11-26)
- Install Sprite CLI; create one dedicated `ashes-world-*` Sprite; create Pinecone index `ashes-memory` via connector; model budget 100 requests per run; add Ollama credits (owner does billing).

## Tests (actual counts)
- Windows controller host, Python 3.14.7: `python -m unittest discover -s tests -t .` → **106 run, OK, 2 skipped** (symlink tests need POSIX).
- Inside the Sprite (Linux): worker suites (engine, filesystem, validation, memory, runner) → **79 run, OK, 0 skipped**.
- Live: T20, T21, T22, T23, T30 PASS; T33 exercised live by reconciliation. Scripted fixture on the real Sprite exercised T25/T41 (one life row per life, monotonic events), T39 (context audit 0/1), T42 (pgrep fence before each life), T29 (dashboard served during restore, overlay showed real phases). T30 (autonomous run) not yet run.

Mock model actions (`tests/fakes.py`) and `tests/sim_client.py` are test-only; `scripts/dev_sim_db.py` produces UI test data that the dashboard labels "TEST SIMULATION DATA — NOT A REAL RUN".

## Deviations from spec (deliberate)
- Standard library only (`http.server`, `urllib`, `sqlite3`, `unittest`) instead of FastAPI/httpx/pytest: nothing to install on the Sprite or the controller.
- Life lifecycle adds `EPITAPH_FROZEN` (candidate text + hash committed before upsert).
- Object identifiers are pattern-validated (not a per-life allowlist); an unknown object costs a turn, so repairs cannot probe hidden names.
- Live context-isolation proof via per-life `ember-xxxx` tags audited in later lives (`context_audit` event).
- Ollama adapter also allows `GET /api/tags` (model listing for preflight).
- Windows `sprite file push` requires `-p`; without it the CLI checks `\home\...` and fails.

## Calibration (documented, no solution hints)
1. Run 1 (think low): deaths from off-by-one turn arithmetic ("enter kitchen before it collapses" on its collapse turn) and generic epitaphs. → Observations now state "your next action will be turn N" and flag passages that are fatal to enter; mission notes objects are listed on arrival; epitaph prompt says verified concrete facts usually help more than general advice.
2. Run 2 (think low): warnings heeded, but one-step planning (fled into the dead-end bedroom). → reasoning effort raised to `medium`.
3. Run 3 (think medium): escaped on life 2.
The scenario, fixture, rules and solution were never changed.

## Known risks / open items
- Not yet done: demo recording, social post, submission form (owner actions).
- P2 paired memory vs no-memory control run not done (needs budget approval).
- `sprite exec` streams stdout progressively? Not yet observed under a long-running life (affects live dashboard latency, not correctness).
- Any worker code change requires `provision.py --reinstall` + a new baseline checkpoint (current baseline `v16`).
- Each `sprite restore` makes the platform create an automatic `pre-restore` checkpoint (seen as `v3`). Copy-on-write, but storage grows with many restores; prune old non-baseline checkpoints after the event if needed (owner approval).
- A new run restores the baseline first if the world is not clean (e.g. after an escape); recorded as a `baseline_reset` event.

## Pre-demo audit (2026-11-26 ~21:00 UTC)

Checked: public README rendering, Sprite code vs repo (13 worker/scenario files hash-identical), Sprite contents and processes, critical code paths, spec P0 list, secrets in the public repo.

| # | Finding | Fix |
|---|---|---|
| 1 | README Mermaid diagram failed to render on GitHub (parentheses in a node label) | labels quoted |
| 2 | Controller event sequence allocated outside the insert transaction; concurrent cancel/run events could be silently dropped as "duplicates" | `Store.add_controller_event` allocates + inserts in one transaction; 8-thread test |
| 3 | Agent runtime Pinecone allowlist included index creation | creation route only with `--create-index` (smoke); runtime test |
| 4 | Five checkpoints shared the comment `ashes-baseline`; identity check matched a substring | unique per-baseline comment, exact `Comment:` match before every restore |
| 5 | Debug probe scripts in `/tmp` were captured in baseline v13 | removed; new baseline v16 |
| 6 | `--expected-json` validated with `assert` (stripped under `python -O`) | explicit checks; life must be int ≥ 1 |
| 7 | Exact reads did not re-check vector dimension (spec §10.4) | dimension checked on every fetch |
| 8 | README setup commands omitted the flags actually used | exact commands |
| 9 | Controller lock untested | test added |

No secrets found in the public repo (only fake IDs in unit tests). Not changed: the scripted-fixture path stays in the runner, labelled in run config, events, report, export and dashboard.
