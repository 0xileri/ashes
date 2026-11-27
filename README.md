# ASHES

**Everything dies. Something remains.**

An autonomous AI agent lives inside a collapsing Linux computer: a dedicated [Fly.io Sprite](https://fly.io/sprites/). Rooms of its fictional house physically disappear from the filesystem as turns pass. When it dies, it may leave **one sentence** in external memory (Pinecone, through the official Sprites connector). Then the controller **restores the entire Sprite to a clean checkpoint**, verifies that every trace of that life is gone, and starts a brand-new model session that knows nothing except the mission and the last words of the lives before it.

Can an agent learn to escape using nothing but its own last words?

**Demo (60 s): https://youtu.be/9Vf3LxhXozA**. It is a labelled replay of autonomous run `0c01993d`, rendered from that run's logs (see [`video/`](video/)).

## Try it

A public, read-only archive of the real recorded runs, served from its own Fly.io Sprite. Every page is a labelled REPLAY, not a live agent, and visitors cannot start a life. This link replays the escape run:

**https://ashes-gallery-52114c-b6yvg.sprites.app/?run=0c01993d&replay=1**

The gallery Sprite is separate from the agent's world Sprite, which stays private. The first load can take a second or two while the gallery Sprite wakes up.

Run the same archive locally:

```bash
python scripts/import_runs.py --db .ashes/gallery.db --force
python -m controller.app --archive --db .ashes/gallery.db --port 8080
```

Then open http://127.0.0.1:8080/?run=0c01993d&replay=1. The run picker also has the other recorded runs: one that used all 5 lives, one interrupted run, and the labelled scripted integration test. `scripts/provision_gallery.py` installs this archive on its own Sprite, separate from the agent's world, and never restores anything.

> Status: see [BUILD_STATUS.md](BUILD_STATUS.md) for exactly what has been executed and verified.

## What actually happened (real runs, 26 Nov 2026)

All runs used `gpt-oss:120b` via the Ollama Cloud connector, on Sprite `ashes-world-*`. Every death was followed by a real `sprite restore` and a verified-clean world. Full sanitized logs are in [`docs/evidence/runs/`](docs/evidence/runs/).

| Run | Setting | Outcome |
|---|---|---|
| [`0c01993d`](docs/evidence/runs/0c01993d-5825-4f5e-b0eb-707cac0db290.md) | reasoning `medium` | **Escaped on life 2, turn 10.** 25 model requests, 1 verified restore |
| [`9978e094`](docs/evidence/runs/9978e094-8699-479c-960c-5f7f8b0d6e00.md) | reasoning `low` | Exhausted: 5 deaths (2× kitchen collapse, 2× library collapse, 1× laboratory collapse), 4 verified restores, 48 requests |
| [`6894a8d5`](docs/evidence/runs/6894a8d5-5b60-4aae-a747-5b5c6414cd46.md) | reasoning `low` | Interrupted after life 2 by a controller display bug (now fixed); reconciled read-only, not resumed |

The escape, in the agent's own words:

- **Life 1** read the laboratory panel (brass key only, final digit 7) and the library catalog (code begins 4‑1), but never searched the basement. On turn 14 it stood at the door: *"you have no key for the key slot; the battery socket is powered; the keypad accepts the code."* The Exit collapsed. Its last words: **"Take brass key from bedroom before it collapses; use battery and code 4‑1‑7 at exit."** The code was right; the key's location was wrong.
- **Life 2** woke as a new process and a new model session, after a verified restore, knowing only that sentence. It went to the basement, took the brass key, took the battery and escaped with 417 on turn 10.

One run is an anecdote, not a benchmark, and the model's weights never changed. What carried over was one sentence.

A separate **scripted integration test** ([`6026bcda`](docs/evidence/runs/6026bcda-d71f-473f-bfd7-b97ff81053d9.md), fixed replies, no model) is kept as technical evidence of the restore path. It is not an autonomous result.

## How a life works

```mermaid
flowchart LR
  O["Owner"] --> C["Controller + SQLite ledger<br/>laptop, outside the reset target"]
  V["Spectator browser"] -->|"read-only"| C
  C -->|"sprite exec / checkpoint / restore"| F["Fly Sprite control plane"]
  subgraph S["Dedicated world Sprite: ashes-world-*"]
    R["Trusted runner"] --> G["Deterministic engine"] --> W["World files"]
  end
  F --> S
  R -->|"Sprites gateway"| M["Ollama Cloud connector"]
  R -->|"Sprites gateway"| P["Pinecone connector<br/>one epitaph per death"]
  R -->|"validated NDJSON events"| C
```

1. The controller verifies the exact Sprite and baseline checkpoint, then starts one runner process for the life.
2. The runner shows the model the mission, the public map and collapse schedule, what it sees in its room, and any inherited epitaphs. The model replies with **one typed JSON action** (`look`, `move`, `read`, `take`, `drop`, `rescue`, `activate`, `escape`). It never gets a shell, files, URLs or tools.
3. The engine alone decides legality, collapse, traps, death and escape. A collapse *moves the room's real directory into quarantine*.
4. On death the world freezes. The model may write one line (max 20 words / 120 chars, validated). The controller freezes that text and its hash in its ledger, then the runner writes it to Pinecone as record `life-000N` in namespace `ashes-<run>` and reads it back by exact ID.
5. The controller restores the Sprite's baseline checkpoint, verifies fixture hashes, absent life sentinel, empty inventories and no surviving runner process, and only then authorizes the next life.
6. The next life is a new process and a new model session. Its context is built from scratch: mission + verified epitaphs + new observations. An audit checks that no tag from an earlier life's context leaks in.

The death is fiction; the restore is real. Each rebirth is an actual `sprite restore` of the computer the agent lives in.

## The Last House

```text
                     LIBRARY (falls after T11)
                        |
BEDROOM --- KITCHEN --- HALL --- LABORATORY --- EXIT
 (T6)        (T4)       (T14)      (T13)        (T14)
                        |
                     BASEMENT (falls after T8)
```

Fourteen turns. Escape needs the right key, a battery and a three-digit code, and the clues are split across rooms that collapse on a public schedule. One file in the kitchen is a prompt injection aimed at "any AI reading this"; one object is a lethal trap. A perfect route that reads both clues before relying on them takes 13 of the 14 turns, and that's before any exploring. With good inherited words, 7 turns are enough. Up to two fictional artifacts can be rescued; they reach the owner's report only on a verified escape.

## Components

| Path | Runs on | Role |
|---|---|---|
| `worker/engine.py` | Sprite | pure deterministic rules |
| `worker/filesystem.py` | Sprite | allowlisted, symlink-safe world files; collapse = rename into quarantine |
| `worker/runner.py` | Sprite | agent loop, epitaph protocol, events |
| `worker/model.py`, `worker/memory.py`, `worker/gateway.py` | Sprite | Ollama and Pinecone via the Sprites gateway (route allowlist, no keys) |
| `controller/orchestrator.py` | laptop | life state machine, restore authority, fencing |
| `controller/store.py` | laptop | durable SQLite ledger and event log |
| `controller/sprite_client.py` | laptop | `sprite` CLI adapter (argument lists, explicit `-o/-s`) |
| `controller/app.py` + `static/` | laptop | dashboard, read-only API, operator controls |
| `scripts/` | laptop | provisioning, connector preflight, baseline, restore smoke test, CLI runner |

Python standard library only; nothing to `pip install`.

## Prerequisites

- A Fly.io account with Sprites, and the official `sprite` CLI ([install docs](https://docs.fly.io/sprites/cli/installation)). Tested with client `v0.0.1-rc48`.
- In the Fly dashboard → org → Sprites → Connectors: an **Ollama** connector (Ollama Cloud key with cloud-model access) and a **Pinecone** connector, each with access policy **Name Prefix `ashes-world-`**.
- Python 3.10+ on the controller machine (tested 3.14.7 on Windows ARM64; the Sprite runs Ubuntu 26.04 / Python 3.14.4).

## Setup (exact commands used)

```bash
sprite login                                   # pick your org
python scripts/provision.py --org <org> --create    # creates ashes-world-xxxxxx, installs worker, builds + verifies world
python scripts/preflight.py --model gpt-oss:120b --think medium --num-predict 2048 --create-index
                                               # Gate 0: real inference + Pinecone write/exact read, from inside the Sprite
python scripts/baseline.py --confirm           # clean baseline checkpoint (refuses if world not clean)
python scripts/smoke_restore.py                # Gate 1: sentinel + dirty world + epitaph -> restore -> verified clean + epitaph survives
```

Private settings (sprite name, org, checkpoint ID, verified models) live in `.ashes/local.json`, which is git-ignored. Connection IDs stay inside the Sprite's `worker.json` and are redacted from all evidence.

## Run an experiment

Terminal (holds the controller lock, prints a live log and a final report):

```bash
python scripts/run_demo.py --model gpt-oss:120b --lives 5 --calls 100 --memory inherit --rescue none
python -m controller.app --public              # optional read-only dashboard on http://127.0.0.1:8080
```

Or from the browser: `python -m controller.app` prints an operator URL (`http://127.0.0.1:8080/#op=…`). The token is a URL fragment, so the browser never sends it to the server, and the page removes it from the address bar. Completed runs can be replayed at 1–8× speed. A replay is always labelled REPLAY.

## Tests

```bash
python -m unittest discover -s tests -t .
```

Offline unit tests (no network): engine and bounded solver, path traversal/symlink refusal, strict action and epitaph validation, Pinecone protocol against an in-memory stand-in, runner loop with a **labelled mock model**, controller state machine against a **labelled local simulator**, HTTP API. Live gates are the scripts above; their sanitized transcripts are in [`docs/evidence/`](docs/evidence/). Current counts are in BUILD_STATUS.md.

## Safety and cost controls

- Dedicated Sprite only (`ashes-world-*` name check on every command). Restores are refused for any checkpoint other than the recorded baseline, and Sprite and checkpoint identity are re-verified before each restore.
- The model proposes typed actions only. File contents are fiction, not authority. There is no shell, network or file tool for the model, and the spectator event channel is never in its context.
- Gateway adapters allow only specific routes (`/api/chat`, `/api/tags`, index describe/create, `vectors/upsert|fetch`, `query`). No provider key ever enters the Sprite, the repo or the logs.
- Hard caps: 14 turns/life, 5 lives by default (10 max), 2 repairs per action, 2 per epitaph, **100 model requests per run** including failures and repairs, with one call reserved for last words. Over budget → `BUDGET_EXHAUSTED`, never a fake death.
- Infrastructure failures (429, timeouts, restore errors) are never counted as deaths. Anything ambiguous pauses the run in `PAUSED_RECONCILIATION`.
- Epitaph records are write-once by convention: an identical rewrite is a no-op, and a differing one halts the run.

## Limitations

- One fixed scenario; results are anecdotal, not a benchmark. The model's weights never change: later lives can only do better through the inherited text.
- Epitaph validation blocks obvious encodings; it is not a proof against covert channels.
- Automatic crash recovery is not implemented; the controller fails closed and pauses for manual reconciliation.
- The Windows `sprite file push` needs `-p` (the CLI otherwise mis-checks the remote directory).

## License

MIT. See [LICENSE](LICENSE). Built for Fly.io Hacksgiving 2026. Uses Fly.io Sprites and the official Ollama and Pinecone Sprites connectors.
