# ASHES demo plan (about 75 s)

## Chosen approach: labelled REPLAY of autonomous run `0c01993d`

The video replays a real, already-finished autonomous run from the controller's event log. The dashboard labels it **REPLAY** in a sticky banner the whole time; do not crop the banner out.

Replay URL (read-only dashboard):

```
http://127.0.0.1:8080/?run=0c01993d-5825-4f5e-b0eb-707cac0db290&replay=1&speed=1.5&present=1
```

`present=1` hides the run picker and enlarges the feed text; `replay=1` starts the replay on load; reloading the page (F5) restarts it.

## How to record (Windows 11)

1. **Start the read-only dashboard** in a terminal in the repo folder and leave it running:
   ```
   python -m controller.app --public
   ```
   (`--public` serves no operator controls and never writes run state.)
2. **Clean the screen.** Turn on Do Not Disturb (notifications off), close other tabs, hide the bookmarks bar (Ctrl+Shift+B). Nothing on screen should show an email address, a token, the operator URL (`#op=…`) or a connection ID. The replay page shows none of these.
3. **Open the replay URL** in Chrome or Edge, press **F11** (full screen), then set browser zoom so the page lays out like 1280×720: on a 1920×1080 screen use **150 %** (Ctrl + / Ctrl −). At 100 % on a 1080p screen the text is too small for a compressed video.
4. **Start the recorder**, one of:
   - **Snipping Tool** (built in): Win+Shift+R → drag over the whole screen → Start. Turn the microphone on in its toolbar if you narrate live.
   - **Xbox Game Bar** (built in): Win+Alt+R starts/stops recording the browser window; Win+Alt+M toggles the mic.
   - **OBS Studio** (free) if you want separate mic and screen tracks.
5. **Press F5** right after the recorder starts. The replay runs about 65 s and then scrolls to the survival report. Hold on the report for 3 s.
6. **End card (5 s):** open `https://github.com/0xileri/ashes` in the same window.
7. **Stop recording.** Trim the head and tail (Clipchamp, built into Windows, or the Photos app). If you narrate afterwards, record it with the built-in Sound Recorder app and drop the audio onto the clip in Clipchamp.
8. Upload (YouTube unlisted/public, or Loom) and send the link so it can go into README.md and docs/submission.md.

Tip: rehearse once with the voice-over below; the timings are measured, so the lines land on the right beats.

## Timeline at 1.5× (measured in the browser on 26 Nov 2026) with voice-over

| t | On screen | Voice-over (facts from the run only) |
|---|---|---|
| 0–9 s | Life 1 starts; first moves | "I built an AI that dies when its computer dies. This house lives on a Fly.io Sprite; its rooms are real folders that get sealed away as turns pass." |
| 9–28 s | Kitchen, bedroom, basement, library, laboratory seal one by one | "Every move is the model's own choice, gpt-oss through the Ollama connector. The engine decides what happens. In life one it finds the battery and pieces together the door code, but never finds the key." |
| 29–37 s | DEATH card at the exit (29 s); LAST WORDS (31.5 s); PINECONE saved and read back (36 s) | "It dies at the door. Before the world resets it may keep one sentence. That sentence goes to Pinecone through the Sprites connector, and is read back to verify it." |
| 37–42 s | Overlay: restoring checkpoint v13 (37.5 s) → world verified clean (39 s) | "Then the whole Sprite is restored to a clean checkpoint, and every trace of that life is checked to be gone." |
| 42–60 s | Life 2 wakes (42 s); purple "Life 2 woke knowing only" callout under the map; basement → brass key (47–49 s) → laboratory → exit | "Life two is a new process and a new model session. All it knows is one sentence. Half of it is wrong (the key was never in the bedroom), but the code was right." |
| 60–65 s | **ESCAPED** card; the Exit turns green | "It finds the key and walks out on turn ten." |
| 65 s+ | Graveyard + survival report, then the repo | "Real restores, real connectors, one sentence. This is ASHES." |

**Opening line (optional, over the first seconds):** "I gave an AI a computer that slowly destroys itself. Every time it dies, I restore the entire computer. It gets to save just one sentence before each death. Can it learn to escape using nothing but its own last words?"

## Honesty rules for the video

Recorded from a **genuine run**. Cuts only compress waiting time and keep cause and effect; anything sped up is labelled time-lapse, and any replay is labelled REPLAY (the dashboard does this automatically). No staged dialogue, no edited memories, no hardcoded routes. The labelled scripted integration test (`docs/evidence/runs/6026bcda-….md`) may appear only as technical evidence of restore, never edited into an autonomous trajectory.

To record a new live run instead, run `python scripts/run_demo.py --model gpt-oss:120b --lives 5 --calls 100 --memory inherit --rescue none` next to the dashboard. Its outcome is not guaranteed; show whatever actually happens.

## Results to quote (from exported evidence only)

Autonomous run `0c01993d` (`docs/evidence/runs/0c01993d-5825-4f5e-b0eb-707cac0db290.md`):

- Life 1: died turn 14, Exit collapsed with no key. Last words (verbatim): "Take brass key from bedroom before it collapses; use battery and code 4‑1‑7 at exit."
- Restore of baseline v13 verified clean; life 2 read exactly that record (`life-0001`) by ID; context audit: 0 of 1 earlier-life tags present.
- Life 2: basement → brass key → laboratory → battery → exit → escape with 417 on turn 10.
- 25 model requests; 1 verified restore; ~85 s end to end.
