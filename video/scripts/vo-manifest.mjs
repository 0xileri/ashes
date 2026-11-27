// Fits the narration clips (public/vo/NN.wav, generated once on Higgsfield: voice "Arthur",
// Seed Audio) to the cues in src/timeline.ts, without regenerating anything:
//   1. trims leading/trailing silence and shortens long pauses inside a line (crossfaded cuts),
//      writing public/vo/fit/NN.wav;
//   2. picks a gentle per-line speed-up (pitch-preserving, at most MAX_TEMPO) only where needed;
//   3. starts a line on its cue, or just after the previous line if that one is still speaking.
// Writes src/vo-manifest.json, which the composition and the captions read.
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { FPS, TOTAL, VO } from "../src/timeline.ts";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const MAX_PAUSE = 0.22; // s: longest pause kept inside a line
const MAX_TEMPO = 1.25; // pitch-preserving speed-up ceiling
const MAX_LATE = 0.25; // s: a line starting later than this after its cue speeds up the line before it
const GAP = 0.12; // s: minimum breath between lines
const TAIL = 0.6; // s: quiet after the last line, before the video ends
const THRESH_DB = -40;

function readWav(path) {
  const b = readFileSync(path);
  let o = 12, fmt = null, data = null;
  while (o + 8 <= b.length) {
    const id = b.toString("ascii", o, o + 4), size = b.readUInt32LE(o + 4);
    if (id === "fmt ") fmt = { channels: b.readUInt16LE(o + 10), rate: b.readUInt32LE(o + 12), bits: b.readUInt16LE(o + 22) };
    if (id === "data") data = { start: o + 8, size: Math.min(size, b.length - o - 8) };
    o += 8 + size + (size % 2);
  }
  if (!fmt || !data || fmt.bits !== 16) throw new Error(`${path}: expected 16-bit PCM WAV`);
  const frames = Math.floor(data.size / (2 * fmt.channels));
  const ch = Array.from({ length: fmt.channels }, () => new Float32Array(frames));
  for (let i = 0; i < frames; i++) for (let c = 0; c < fmt.channels; c++) ch[c][i] = b.readInt16LE(data.start + (i * fmt.channels + c) * 2) / 32768;
  return { rate: fmt.rate, ch };
}
function writeWav(path, rate, ch) {
  const n = ch[0].length, nc = ch.length, buf = Buffer.alloc(44 + n * nc * 2);
  buf.write("RIFF", 0); buf.writeUInt32LE(36 + n * nc * 2, 4); buf.write("WAVE", 8); buf.write("fmt ", 12);
  buf.writeUInt32LE(16, 16); buf.writeUInt16LE(1, 20); buf.writeUInt16LE(nc, 22); buf.writeUInt32LE(rate, 24);
  buf.writeUInt32LE(rate * nc * 2, 28); buf.writeUInt16LE(nc * 2, 32); buf.writeUInt16LE(16, 34); buf.write("data", 36); buf.writeUInt32LE(n * nc * 2, 40);
  for (let i = 0; i < n; i++) for (let c = 0; c < nc; c++) buf.writeInt16LE(Math.round(Math.max(-1, Math.min(1, ch[c][i])) * 32767), 44 + (i * nc + c) * 2);
  writeFileSync(path, buf);
}

// keep [start, end) sample ranges: speech plus at most MAX_PAUSE of each pause
function keptRanges({ rate, ch }) {
  const w = Math.round(rate / 100), n = ch[0].length, thr = Math.pow(10, THRESH_DB / 20), loud = [];
  for (let i = 0; i + w <= n; i += w) {
    let s = 0;
    for (let k = 0; k < w; k++) { let m = 0; for (const c of ch) m += c[i + k]; m /= ch.length; s += m * m; }
    loud.push(Math.sqrt(s / w) > thr);
  }
  const first = loud.indexOf(true), last = loud.lastIndexOf(true);
  if (first < 0) throw new Error("clip is silent");
  const ranges = [];
  let runStart = first, k = first;
  const half = Math.round((MAX_PAUSE / 2) * 100);
  while (k <= last) {
    if (loud[k]) { k++; continue; }
    let j = k; while (j <= last && !loud[j]) j++;
    if (j - k > 2 * half) { ranges.push([runStart * w, (k + half) * w]); runStart = j - half; }
    k = j;
  }
  ranges.push([runStart * w, Math.min(n, (last + 3) * w)]); // + 20 ms tail
  return ranges;
}
function splice({ rate, ch }, ranges) {
  const xf = Math.round(rate * 0.01);
  const total = ranges.reduce((s, [a, b]) => s + (b - a), 0);
  const out = ch.map(() => new Float32Array(total));
  let o = 0;
  for (const [a, b] of ranges) {
    for (let i = a; i < b; i++, o++) {
      const fade = Math.min(1, (i - a) / xf, (b - 1 - i) / xf);
      ch.forEach((c, ci) => { out[ci][o] = c[i] * fade; });
    }
  }
  return out;
}

mkdirSync(join(root, "public", "vo", "fit"), { recursive: true });
const clips = [];
VO.forEach((cue, i) => {
  const name = `${String(i).padStart(2, "0")}.wav`;
  const src = join(root, "public", "vo", name);
  if (!existsSync(src)) return;
  const wav = readWav(src);
  const fitted = splice(wav, keptRanges(wav));
  writeWav(join(root, "public", "vo", "fit", name), wav.rate, fitted);
  clips.push({ i, name, raw: wav.ch[0].length / wav.rate, speech: fitted[0].length / wav.rate });
});

// greedy placement; when a line would start late, speed up the line before it a little and retry
const floor = clips.map(() => 1);
let cues = [], prevEnd = 0;
for (let pass = 0; pass < 200; pass++) {
  cues = []; prevEnd = 0;
  let lateAt = -1;
  clips.forEach((c, k) => {
    const want = VO[c.i].at / FPS;
    const nextAt = Math.min(c.i + 1 < VO.length ? VO[c.i + 1].at / FPS : TOTAL / FPS - TAIL, (VO[c.i].until ?? Infinity) / FPS + GAP);
    const start = Math.max(want, prevEnd + GAP);
    if (lateAt < 0 && start - want > MAX_LATE) lateAt = k;
    const tempo = Math.min(MAX_TEMPO, Math.max(floor[k], c.speech / (nextAt - start - GAP)));
    const end = start + c.speech / tempo;
    prevEnd = end;
    cues.push({ index: c.i, file: `vo/fit/${c.name}`, cueFrame: VO[c.i].at, startFrame: Math.round(start * FPS), endFrame: Math.ceil(end * FPS),
      tempo: +tempo.toFixed(3), raw: +c.raw.toFixed(2), fitted: +c.speech.toFixed(2) });
  });
  if (lateAt <= 0 || floor[lateAt - 1] >= MAX_TEMPO) break;
  floor[lateAt - 1] = Math.min(MAX_TEMPO, Math.max(floor[lateAt - 1], cues[lateAt - 1].tempo) + 0.02);
}
for (const c of cues) {
  const late = (c.startFrame - c.cueFrame) / FPS;
  console.log(`${String(c.index).padStart(2)}  ${c.raw.toFixed(2)} s -> ${c.fitted.toFixed(2)} s  x${c.tempo.toFixed(2)}  frames ${c.startFrame}-${c.endFrame}${late > 0.05 ? `  (starts ${late.toFixed(2)} s after its cue)` : ""}`);
}
if (prevEnd > TOTAL / FPS - 0.3) throw new Error(`narration runs to ${prevEnd.toFixed(2)} s; the video is ${(TOTAL / FPS).toFixed(1)} s`);
writeFileSync(join(root, "src", "vo-manifest.json"), JSON.stringify(cues, null, 2) + "\n");
console.log(`vo-manifest.json: ${cues.length} lines, narration ends at ${prevEnd.toFixed(2)} s`);
