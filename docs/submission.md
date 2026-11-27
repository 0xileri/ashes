# Hacksgiving 2026 submission pack (drafts: the owner posts and submits)

Official page: https://fly.io/hacksgiving/ (re-check before submitting). Submissions close before midnight PST, Sunday 29 Nov 2026 (= Mon 30 Nov, 09:00 WAT). Target: Sunday 29 Nov, 20:00 WAT.
The form asks for a link to the code, a demo, and a sentence or two about what the agent does. One entry per developer.

## Short description

ASHES is a personal AI survival experiment living inside a collapsing Fly.io Sprite. When the agent dies, the controller restores its entire Sprite to a clean checkpoint, and only one self-chosen sentence survives in Pinecone (via the Sprites connector), so each new life has to escape the house using nothing but the last words of the lives before it. Inference runs through the Ollama Cloud connector.

## Facts that may be quoted (from real runs; see docs/evidence/runs/)

- Run `0c01993d` (gpt-oss:120b): life 1 died on turn 14 at the exit without the key, leaving "Take brass key from bedroom before it collapses; use battery and code 4‑1‑7 at exit." Its Sprite was restored and verified clean; life 2 escaped on turn 10.
- Run `9978e094`: 5 lives, 5 deaths, 4 verified restores. Not every run escapes.
- Restore + clean-world verification took ~5–7 s per rebirth on the Sprite.

## Demo

60 s video, a labelled replay of autonomous run `0c01993d`: https://youtu.be/9Vf3LxhXozA. It is rendered with Remotion from the run's evidence (`video/`).

## X post (attach out/ashes-demo.mp4 natively; under 280 characters)

> i built an AI that dies with its computer.
>
> every death, its whole @flydotio Sprite is restored from a checkpoint. one sentence survives, in Pinecone.
>
> life 1 died at the door, leaving a partly wrong clue.
> life 2 still got out on turn 10.
>
> #hacksgiving
> github.com/0xileri/ashes

Optional reply: "full video: https://youtu.be/9Vf3LxhXozA. built with Sprites + the Ollama and Pinecone connectors; every death is a real sprite restore."

(On Bluesky, tag Fly.io's account; on LinkedIn/Reddit, mention @flydotio / Fly.io as each platform allows.)

## Checklist

- [x] New ASHES repository with code and license: https://github.com/0xileri/ashes (public)
- [x] Agent runs on a Fly.io Sprite (`ashes-world-*`), not only the laptop
- [x] Official connectors used from inside the Sprite: Ollama (inference) and Pinecone (memory)
- [x] Real checkpoint restore verified and documented (docs/evidence)
- [x] Actual autonomous run with real outcome and sanitized proof (run `0c01993d`)
- [x] README instructions reproduce the run
- [x] Public code URL verified accessible (anonymous fetch HTTP 200, 26 Nov 2026)
- [x] Demo made (labelled REPLAY of real run 0c01993d) and uploaded: https://youtu.be/9Vf3LxhXozA
- [ ] Post on X / Bluesky / LinkedIn / Reddit tagging @flydotio
- [ ] Submit the official form (code link, demo link, description)
- [ ] Save submission confirmation
