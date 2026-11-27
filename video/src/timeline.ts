// All timings in frames at 30 fps. Scenes overlap by XFADE frames for quick cross-fades.
export const FPS = 30;
export const XFADE = 8;

export const SCENES = {
  title: { from: 0, dur: 120 },
  house: { from: 120, dur: 180 },
  life1: { from: 300, dur: 390 },
  death: { from: 690, dur: 210 },
  check: { from: 900, dur: 120 },
  save: { from: 1020, dur: 105 },
  restore: { from: 1125, dur: 135 },
  life2: { from: 1260, dur: 285 },
  escape: { from: 1545, dur: 105 },
  outro: { from: 1650, dur: 150 },
} as const;

export const TOTAL = 1800; // 60 s

// every frame from the first move of life 1 to the escape is replayed run data
export const REPLAY_RANGE: [number, number] = [SCENES.life1.from, SCENES.outro.from];

// life scenes: frames before the first turn, and frames per turn
export const LIFE1_PACE = { intro: 36, perTurn: 24 };
export const LIFE2_PACE = { intro: 52, perTurn: 21 };
// within a turn: when the engine result lands, and when collapses land
export const TURN_BEATS = { result: 9, collapse: 13 };

// scene-relative beats shared by the visuals and the score (scripts/make-soundtrack.mjs)
export const BEATS = {
  titleLetters: [6, 11, 16, 21, 26],
  houseCollapse: 100,
  deathRise: 18,
  epitaphType: 92,
  checkMarks: [14, 34, 56, 70], // ✓ brass key, ✗ bedroom, ✓ battery, ✓ 4-1-7
  saveRows: [30, 46, 64],
  restoreBurn: 16,
  restoreRebuild: 66,
  restoreChecks: [74, 84, 94],
  restoreClean: 104,
  escapePop: 18,
  outroWordmark: 24,
};

// Narration (voice "Arthur", Higgsfield Seed Audio). Each cue starts on the beat it describes;
// `say` is what the voice reads (spelled for speech), `text` is the burned-in caption, shown until
// the next cue. Facts only from run 0c01993d.
export const VO: { at: number; say: string; text: string; until?: number }[] = [
  { at: 15, say: "I built an AI that dies when its computer dies.", text: "I built an AI that dies when its computer dies." },
  { at: 122, say: "It lives on a Fly dot io Sprite.", text: "It lives on a Fly.io Sprite." },
  { at: 200, say: "Every room is a real folder. They collapse on a schedule.", text: "Every room is a real folder. They collapse on a schedule." },
  { at: 304, say: "Life one. Every move is its own choice,", text: "Life 1. Every move is its own choice," },
  // continues the previous sentence, so it follows it closely
  { at: 388, say: "made by G P T O S S on Ollama Cloud, through the Sprites gateway.", text: "made by gpt-oss on Ollama Cloud, through the Sprites gateway." },
  // must finish before the death hit at the start of the death scene (frame 690)
  { at: 530, until: 686, say: "It finds the battery, and the code: four, one, seven. It never finds the key.", text: "It finds the battery and the code 4-1-7. It never finds the key." },
  // a third of a second after the death boom, so the hit lands before the voice
  { at: 702, say: "Turn fourteen. It reaches the door with no key.", text: "Turn 14. It reaches the door with no key." },
  { at: 790, say: "Before the reset, it gets to keep one sentence.", text: "Before the reset, it gets to keep one sentence." },
  { at: 902, say: "Part of it is wrong. The key was never in the bedroom.", text: "Part of it is wrong. The key was never in the bedroom." },
  { at: 1022, say: "It's saved to Pinecone, then read back to verify it.", text: "It's saved to Pinecone, then read back to verify it." },
  { at: 1127, say: "Then the whole Sprite is restored from a checkpoint. Life one is wiped.", text: "Then the whole Sprite is restored from a checkpoint. Life 1 is wiped." },
  { at: 1262, say: "Life two wakes, knowing only that sentence.", text: "Life 2 wakes knowing only that sentence." },
  { at: 1350, say: "It goes to the basement instead, and takes the brass key.", text: "It goes to the basement instead, and takes the brass key." },
  // on the frame turn 10 appears in the agent log (life 2 intro + 9 turns)
  { at: 1500, say: "Turn ten. Key, battery, four, one, seven. The door opens.", text: "Turn 10. Key, battery, 4-1-7. The door opens." },
  { at: 1652, say: "Real restores. Real connectors. One sentence. This is Ashes.", text: "Real restores. Real connectors. One sentence. This is ASHES." },
];

export const CAPTIONS: { from: number; to: number; text: string }[] = VO.map((c, i) => ({
  from: c.at, to: i + 1 < VO.length ? VO[i + 1].at : TOTAL, text: c.text,
}));
