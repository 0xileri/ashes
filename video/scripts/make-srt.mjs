// Writes ../out/ashes-demo.srt: closed captions for YouTube, timed from src/vo-manifest.json so they
// match the narration exactly. Each caption shows while its line is spoken (plus a short hold,
// never overlapping the next line). The text is the same as the burned-in captions.
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { FPS, TOTAL, VO } from "../src/timeline.ts";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const out = join(root, "..", "out", "ashes-demo.srt");
const clips = JSON.parse(readFileSync(join(root, "src", "vo-manifest.json"), "utf8"));
const HOLD = 0.4; // s after the last word

// with narration: speech timing; without it: the cue windows from the timeline
const rows = clips.length === VO.length
  ? clips.map((c, k) => ({ text: VO[c.index].text, from: c.startFrame / FPS,
      to: Math.min(c.endFrame / FPS + HOLD, k + 1 < clips.length ? clips[k + 1].startFrame / FPS - 0.05 : TOTAL / FPS) }))
  : VO.map((c, i) => ({ text: c.text, from: c.at / FPS, to: (i + 1 < VO.length ? VO[i + 1].at : TOTAL) / FPS - 0.05 }));

const ts = (s) => {
  const ms = Math.round(s * 1000), h = Math.floor(ms / 3600000), m = Math.floor((ms % 3600000) / 60000), sec = Math.floor((ms % 60000) / 1000);
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")},${String(ms % 1000).padStart(3, "0")}`;
};
const srt = rows.map((r, i) => `${i + 1}\n${ts(r.from)} --> ${ts(r.to)}\n${r.text}\n`).join("\n");
mkdirSync(dirname(out), { recursive: true });
writeFileSync(out, srt, "utf8");
console.log(`Wrote ${out} (${rows.length} captions)`);
