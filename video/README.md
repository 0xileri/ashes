# ASHES demo video (Remotion)

A 60 s, 1920×1080, 30 fps video for X with narration and burned-in captions. Every number, turn, move and quote comes from the sanitized evidence of autonomous run `0c01993d` (`docs/evidence/runs/0c01993d-….json`). The house scene is an illustration of the mechanism, and every replayed frame carries a **REPLAY · time-compressed** badge.

## Render

```
cd video
npm install
npm run render          # -> ../out/ashes-demo.mp4 and ../out/ashes-demo.srt
```

`out/ashes-demo.srt` contains closed captions for YouTube, timed to the narration. Its text matches the burned-in captions. Regenerate it alone with `npm run captions`.

`npm run render` first runs `scripts/extract-run.mjs`. That script copies an allowlist of fields from the evidence into `src/run-data.json` and refuses to write it if the data contains a Sprite name, org, connection ID, operator URL, email or token. The composition then checks the facts it depends on (outcome, death and escape turns, verified epitaph, restored baseline) and fails the render if any of them changed.

**Windows on ARM:** Remotion ships no ARM64 Windows renderer. `scripts/render.mjs` uses Remotion's x64 binaries, which run under emulation, and the system Microsoft Edge as the browser. Install the x64 binaries once:

```
npm install --no-save --force @remotion/compositor-win32-x64-msvc@4.0.547
```

## Soundtrack

`npm run render` also runs `npm run score`, which synthesizes an original score into `public/ashes-score.wav` with `scripts/make-soundtrack.mjs`. It uses no samples or stock music, and the same input always produces the same file. Its cues are placed from `src/timeline.ts` and the run data, so they stay in sync with the picture:
- a tick on every real turn and a thud on every real collapse;
- a hum when the battery is taken and a chime for the brass key;
- a knock when the door stays shut;
- the boom and funeral bell at the death, and chisel taps while the epitaph is engraved;
- dings and an "eh-eh" during the fact-check;
- a rush and shimmer for the restore;
- a creaking door into A major at the escape.

To use your own track instead, put it at `public/soundtrack.mp3`. It takes priority over the generated score.

## Narration

The voice-over is 15 lines read by the preset voice "Arthur" on Higgsfield (Seed Audio). They were generated once and saved as `public/vo/00.wav` … `14.wav`, one clip per cue. The cues, with the spoken text and the caption text, are in `VO` in `src/timeline.ts`. Each cue starts on the beat it describes.

`npm run vo` (part of `npm run render`) fits the clips to the cues without regenerating them:
- it trims edge silence and shortens long pauses, writing `public/vo/fit/`;
- it applies a pitch-preserving speed-up of at most 1.25×, only where a line would overrun;
- it writes `src/vo-manifest.json`.

Captions start when their line is actually spoken. The score drops to 45% while the narrator speaks. If you change a line's words, regenerate that clip on Higgsfield and overwrite its `NN.wav`. Without the clips, the video renders with no narration.

## Preview / edit

```
npm run studio
```

Narration cues, captions and scene timings are in `src/timeline.ts`. Scenes are in `src/scenes/`.
