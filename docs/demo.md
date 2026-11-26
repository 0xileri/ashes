# ASHES demo plan (60–90 s)

## Chosen approach: labelled REPLAY of autonomous run `0c01993d`

1. Start the read-only dashboard: `python -m controller.app --public` (it never writes run state).
2. Open, in a 1280×720 (or 1920×1080) browser window:
   `http://127.0.0.1:8080/?run=0c01993d-5825-4f5e-b0eb-707cac0db290&replay=1&speed=1.5&present=1`
   `present=1` hides the run picker. The sticky banner keeps saying **"REPLAY of a recorded run … at 1.5× speed. Not live."** throughout. Reload the page to restart the replay.
3. Record the window. Do not crop out the REPLAY banner.

### Timeline at 1.5× (computed from the real event log) with voice-over

| t | On screen | Voice-over (facts from the run only) |
|---|---|---|
| 0–9 s | Life 1 starts; first moves | "I built an AI that dies when its computer dies. This house lives on a Fly.io Sprite; its rooms are real folders that get sealed away as turns pass." |
| 9–28 s | Kitchen, bedroom, basement, library, laboratory seal one by one | "Every move is the model's own choice, gpt-oss through the Ollama connector. The engine decides what happens. In life one it finds the battery and pieces together the door code, but never finds the key." |
| 28–36 s | DEATH at the exit; LAST WORDS; PINECONE saved and verified | "It dies at the door. Before the world resets it may keep one sentence. That sentence goes to Pinecone through the Sprites connector, and is read back to verify it." |
| 37–42 s | Overlay: restoring checkpoint v13 → verifying clean world | "Then the whole Sprite is restored to a clean checkpoint, and every trace of that life is checked to be gone." |
| 42–59 s | Life 2 wakes "knowing only" that line; basement → brass key → laboratory → exit | "Life two is a new process and a new model session. All it knows is one sentence. Half of it is wrong (the key was never in the bedroom), but the code was right." |
| 59–63 s | ESCAPE, turn 10 | "It finds the key and walks out on turn ten." |
| 63 s+ | Graveyard + survival report | "Real restores, real connectors, one sentence. This is ASHES." Show github.com/0xileri/ashes |


Recorded from a **genuine run**. Cuts only compress waiting time and keep cause and effect; anything sped up is labelled time-lapse, and any replay is labelled REPLAY (the dashboard does this automatically). No staged dialogue, no edited memories, no hardcoded routes. If no autonomous death or escape happens in the recorded run, show the true outcome. The labelled scripted integration test (`docs/evidence/runs/6026bcda-….md`) may appear only as technical evidence of restore, never edited into an autonomous trajectory.

## Setup for recording

1. Terminal A: `python -m controller.app --public` (read-only dashboard, http://127.0.0.1:8080).
2. Terminal B: `python scripts/run_demo.py --model gpt-oss:120b --lives 5 --calls 100 --memory inherit --rescue research`.
3. Split screen: dashboard (left, ~70%) + Terminal B (right). Nothing on screen shows tokens, connection IDs, the operator URL or account email.

## Shot list

| Time | Shot | Source of truth |
|---|---|---|
| 0–8 s | Map with rooms going ember then SEALED. VO: *"I built an AI that dies when its computer dies."* | `room_collapsed` events |
| 8–20 s | Feed: MODEL chose … / ENGINE result; the death card appears | `action_selected`, `action_result`, `death` |
| 20–32 s | LAST WORDS line, then PINECONE "saved as life-000N … read back and verified" | `epitaph_candidate`, `epitaph_saved` |
| 32–45 s | Overlay: Restoring checkpoint vN → Verifying clean world; terminal shows `RESTORE` / `CLEAN world verified (x s)` | `restore_started`, `restore_verified` |
| 45–58 s | "Life N woke knowing only: …"; MEMORY 1 epitaph read by exact ID; AUDIT prior-life canaries present=0 | `memory_loaded`, `context_audit` |
| 58–75 s | Escape (or the honest final outcome); graveyard and survival report | `escape` / `run_finished`, report |
| 75–90 s | Architecture: Sprite + Ollama + Pinecone connectors; repo name | README diagram |

**Opening narration:** "I gave an AI a computer that slowly destroys itself. Every time it dies, I restore the entire computer. It gets to save just one sentence before each death. Can it learn to escape using nothing but its own last words?"

## Results to quote (from exported evidence only)

Best candidate so far: autonomous run `0c01993d` (`docs/evidence/runs/0c01993d-5825-4f5e-b0eb-707cac0db290.md`). It can be shown as a **labelled REPLAY** (dashboard → select the run → Replay; the banner says REPLAY), or a new live run can be recorded. A new run's outcome is not guaranteed; show whatever actually happens.

- Life 1: died turn 14, Exit collapsed with no key. Last words (verbatim): "Take brass key from bedroom before it collapses; use battery and code 4‑1‑7 at exit."
- Restore of baseline v13 verified clean; life 2 read exactly that record (`life-0001`) by ID; context audit: 0 of 1 earlier-life tags present.
- Life 2: basement → brass key → laboratory → battery → exit → escape with 417 on turn 10.
- 25 model requests; 1 verified restore; ~85 s end to end.
