// Original score for the ASHES demo, synthesized from scratch: no samples, no stock music.
// Every cue is placed from the same timeline the visuals use (src/timeline.ts) and from the
// recorded run (src/run-data.json): a tick on each real turn, a thud on each real collapse,
// a hum when the battery is taken, a chime for the brass key, a knock when the door stays shut.
// Writes public/ashes-score.wav (48 kHz, 16-bit stereo). Deterministic: same input, same file.
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { BEATS, FPS, LIFE1_PACE, LIFE2_PACE, SCENES, TOTAL, TURN_BEATS } from "../src/timeline.ts";

const here = dirname(fileURLToPath(import.meta.url));
const RUN = JSON.parse(readFileSync(join(here, "..", "src", "run-data.json"), "utf8"));
const OUT = join(here, "..", "public", "ashes-score.wav");

const SR = 48000;
const DUR = TOTAL / FPS;
const N = Math.ceil(DUR * SR);
const L = new Float32Array(N), R = new Float32Array(N), SEND = new Float32Array(N);
const TAU = Math.PI * 2;
const sec = (frame) => frame / FPS;
const at = (scene, frame = 0) => sec(SCENES[scene].from + frame);

// deterministic xorshift noise
let s0 = 2463534242;
function rnd() { s0 ^= s0 << 13; s0 ^= s0 >>> 17; s0 ^= s0 << 5; s0 >>>= 0; return s0 / 4294967296; }
const noise = () => rnd() * 2 - 1;

function place(t0, dur, fn, { pan = 0, send = 0.25, gain = 1 } = {}) {
  const i0 = Math.round(t0 * SR), n = Math.round(dur * SR);
  const gl = gain * Math.cos(((pan + 1) * Math.PI) / 4), gr = gain * Math.sin(((pan + 1) * Math.PI) / 4);
  for (let k = 0; k < n; k++) {
    const i = i0 + k;
    if (i < 0 || i >= N) continue;
    const v = fn(k / SR);
    L[i] += v * gl; R[i] += v * gr; SEND[i] += v * send * gain;
  }
}
function kf(points, t) { // piecewise-linear keyframes [[time, value], ...]
  if (t <= points[0][0]) return points[0][1];
  for (let i = 1; i < points.length; i++) {
    if (t <= points[i][0]) { const [a, va] = points[i - 1], [b, vb] = points[i]; return va + ((vb - va) * (t - a)) / (b - a); }
  }
  return points[points.length - 1][1];
}

// ---------------------------------------------------------------- instruments
function bell(t0, f0, amp, decay = 4, opts = {}) { // inharmonic church-bell partials
  const parts = [[0.56, 1, 1], [0.92, 0.67, 0.9], [1.19, 1, 0.65], [1.71, 0.6, 0.55], [2, 0.5, 0.42], [2.74, 0.33, 0.33], [3, 0.25, 0.3], [3.76, 0.2, 0.22], [4.07, 0.15, 0.2]];
  place(t0, decay * 1.3, (t) => {
    let v = 0;
    for (const [r, a, d] of parts) v += a * Math.sin(TAU * f0 * r * t) * Math.exp(-t / (decay * d));
    return amp * 0.22 * v * Math.min(1, t * 400);
  }, { send: 0.55, ...opts });
}
function ding(t0, f, amp = 0.15, opts = {}) { // small clean chime
  place(t0, 1.5, (t) => amp * Math.min(1, t * 600) * (Math.sin(TAU * f * t) * Math.exp(-t * 3.2)
    + 0.35 * Math.sin(TAU * f * 2.01 * t) * Math.exp(-t * 5) + 0.15 * Math.sin(TAU * f * 3 * t) * Math.exp(-t * 8)), { send: 0.45, ...opts });
}
function tick(t0, amp = 0.1, pan = 0.35) { // dry woody tick on each turn
  place(t0, 0.06, (t) => amp * (Math.sin(TAU * 1700 * t) * Math.exp(-t * 160) + (t < 0.002 ? noise() * 0.6 : 0)), { pan, send: 0.08 });
}
function crackles(t0, dur, perSec, amp) { // ember crackle
  const n = Math.round(dur * perSec);
  for (let k = 0; k < n; k++) {
    const t = t0 + rnd() * dur, a = amp * (0.3 + rnd()), pan = rnd() * 1.6 - 0.8, len = 0.002 + rnd() * 0.006;
    let prev = 0;
    place(t, len * 4, (u) => { const x = noise(); const hp = x - prev; prev = x; return a * hp * Math.exp(-u / len); }, { pan, send: 0.15 });
  }
}
// mid-band crunch (difference of two low-passes) so impacts still read on phone speakers
function crunch(t0, dur, amp, hi = 1600, lo = 350, rate = 14) {
  const ah = 1 - Math.exp((-TAU * hi) / SR), al = 1 - Math.exp((-TAU * lo) / SR);
  let h = 0, l = 0;
  place(t0, dur, (t) => { const x = noise(); h += ah * (x - h); l += al * (x - l); return amp * 2.5 * (h - l) * Math.exp(-t * rate) * Math.min(1, t * 300); }, { send: 0.3 });
}
function thud(t0, amp = 0.55) { // a room collapsing: falling sine + rumble + crunch + debris
  let lp = 0;
  place(t0, 0.9, (t) => {
    const ph = TAU * (55 * t + (110 / 9) * (1 - Math.exp(-t * 9)));
    lp += 0.06 * (noise() - lp);
    return amp * (0.8 * Math.sin(ph) * Math.exp(-t * 7) + 1.2 * lp * Math.exp(-t * 9));
  }, { send: 0.35 });
  crunch(t0, 0.5, amp * 0.55);
  crackles(t0 + 0.05, 0.45, 22, 0.05);
}
function swell(t0, dur, amp, { from = 300, to = 4000, curve = 3, send = 0.5 } = {}) { // rising filtered rush
  let y = 0;
  place(t0, dur, (t) => {
    const p = t / dur, fc = from * Math.pow(to / from, p), a = 1 - Math.exp((-TAU * fc) / SR);
    y += a * (noise() - y);
    return amp * y * Math.pow(p, curve);
  }, { send });
}
function boom(t0) { // the death
  swell(t0 - 0.9, 0.9, 0.35, { from: 200, to: 2500, curve: 2.5 });
  let lp = 0;
  place(t0, 3.2, (t) => {
    const ph = TAU * (26 * t + 15 * (1 - Math.exp(-t * 4)));
    lp += 0.02 * (noise() - lp);
    return 0.75 * Math.sin(ph) * Math.exp(-t * 1.6) + 1.6 * lp * Math.exp(-t * 2.2);
  }, { send: 0.5 });
  crunch(t0, 1.6, 0.5, 2200, 300, 3.5);
  crackles(t0, 1.5, 40, 0.06);
}
function knock(t0, count, amp = 0.28) { // a door that stays shut
  for (let k = 0; k < count; k++) {
    place(t0 + k * 0.16, 0.18, (t) => amp * (Math.sin(TAU * 140 * t) * Math.exp(-t * 30) + 0.5 * Math.sin(TAU * 310 * t) * Math.exp(-t * 45)
      + (t < 0.003 ? noise() * 0.4 : 0)), { send: 0.25, pan: 0.15 });
  }
}
function nope(t0) { // comic "eh-eh" for the wrong room
  for (const dt of [0, 0.17]) {
    place(t0 + dt, 0.13, (t) => {
      const e = Math.min(1, t * 200) * Math.min(1, (0.13 - t) * 120);
      let v = 0;
      for (const h of [1, 3, 5, 7]) v += Math.sin(TAU * 146.83 * h * t) / h;
      return 0.16 * e * v;
    }, { send: 0.12 });
  }
}
function whoosh(t0, dur, amp = 0.12) { // band-passed noise sweeping up
  let a1 = 0, a2 = 0;
  place(t0, dur, (t) => {
    const p = t / dur, fc = 300 * Math.pow(12, p), a = 1 - Math.exp((-TAU * fc) / SR);
    const x = noise(); a1 += a * (x - a1); a2 += a * 0.5 * (x - a2);
    return amp * 3 * (a1 - a2) * Math.sin(Math.PI * p);
  }, { send: 0.4 });
}
function hum(t0, dur = 0.4, amp = 0.07) { // "the battery hums"
  place(t0, dur, (t) => amp * Math.sin((Math.PI * t) / dur) * (Math.sin(TAU * 120 * t) + 0.5 * Math.sin(TAU * 240 * t) + 0.25 * Math.sin(TAU * 360 * t)), { send: 0.1, pan: -0.2 });
}
function taps(t0, t1, every, amp) { // chisel taps while the epitaph is engraved
  for (let t = t0; t < t1; t += every * (0.8 + rnd() * 0.4)) {
    const f = 2400 + rnd() * 900;
    place(t, 0.05, (u) => amp * (Math.sin(TAU * f * u) * Math.exp(-u * 90) + (u < 0.0015 ? noise() * 0.5 : 0)), { pan: rnd() * 0.4 - 0.2, send: 0.3 });
  }
}
function creak(t0, dur, amp = 0.1) { // door hinge: irregular stick-slip pulses through a resonator
  const fr = 820, bw = 120, rr = Math.exp((-Math.PI * bw) / SR), c1 = 2 * rr * Math.cos((TAU * fr) / SR), c2 = -rr * rr;
  let y1 = 0, y2 = 0, next = 0;
  place(t0, dur, (t) => {
    let x = 0;
    if (t >= next) { x = 1; const rate = 35 + 45 * (t / dur) + 25 * Math.sin(t * 9); next = t + (1 / rate) * (0.7 + rnd() * 0.6); }
    const y = x + c1 * y1 + c2 * y2; y2 = y1; y1 = y;
    return amp * 0.15 * y * Math.sin((Math.PI * t) / dur);
  }, { send: 0.3, pan: -0.5 });
}
function heartbeat(t0, amp = 0.35) {
  for (const [dt, a] of [[0, 1], [0.2, 0.7]]) {
    place(t0 + dt, 0.25, (t) => amp * a * (Math.sin(TAU * (60 * t + 4 * (1 - Math.exp(-t * 20)))) * Math.exp(-t * 14)
      + 0.4 * Math.sin(TAU * 130 * t) * Math.exp(-t * 40)), { send: 0.15 });
  }
}

// ---------------------------------------------------------------- cues
const LIFE1 = RUN.lives[0], LIFE2 = RUN.lives[1];

// title: crackle under each flickering letter, an opening bell
BEATS.titleLetters.forEach((fr) => crackles(sec(fr), 0.18, 30, 0.05));
bell(0.35, 220, 0.5, 5);
// the house: the illustrated kitchen collapse
thud(at("house", BEATS.houseCollapse), 0.45);

function scoreLife(life, scene, pace, bellF, heartbeatFrom) {
  bell(at(scene), bellF, 0.32, 4);
  life.turns.forEach((t, i) => {
    const start = SCENES[scene].from + pace.intro + i * pace.perTurn;
    const res = sec(start + TURN_BEATS.result);
    tick(sec(start), 0.09);
    t.collapsed.forEach((_, k) => thud(sec(start + TURN_BEATS.collapse) + k * 0.14, 0.5 - k * 0.12));
    if (t.action === "take" && t.target === "battery.tag") hum(res);
    if (t.action === "take" && t.target === "brass_key.tag") { ding(res, 1760, 0.14); ding(res + 0.09, 2637.02, 0.08); }
    if (t.action === "escape") {
      if (/door opens/i.test(t.message)) [880, 1108.73, 1318.51].forEach((f, k) => ding(res + k * 0.07, f, 0.1));
      else knock(res, /stays shut/i.test(t.message) ? 2 : 1);
    }
    if (heartbeatFrom && t.turn >= heartbeatFrom) heartbeat(sec(start + 3));
  });
}
scoreLife(LIFE1, "life1", LIFE1_PACE, 220, 12);

// death, gravestone, engraving
boom(at("death"));
bell(at("death", BEATS.deathRise + 8), 174.61, 0.55, 6);
bell(at("death", BEATS.deathRise + 8) + 2.6, 174.61, 0.28, 6);
const typeStart = at("death", BEATS.epitaphType);
taps(typeStart, typeStart + LIFE1.epitaph.text.length / 1.6 / FPS, 0.09, 0.05);

// fact-check: dings for the right parts, "eh-eh" for the bedroom
BEATS.checkMarks.forEach((fr, i) => (i === 1 ? nope(at("check", fr)) : ding(at("check", fr), [1318.51, 0, 1567.98, 1760][i], 0.15)));

// Pinecone: up through the gateway, two row ticks, a chime for the verified read-back
whoosh(at("save", 10), 1.0);
whoosh(at("save", 26), 0.7, 0.09);
BEATS.saveRows.forEach((fr, i) => (i < 2 ? tick(at("save", fr), 0.07, 0) : (ding(at("save", fr), 1318.51, 0.12), ding(at("save", fr) + 0.08, 1760, 0.1))));

// restore: enter, the dead world burns, a rush, the checkpoint shimmers back, three checks, all clean
tick(at("restore", 6), 0.1, 0);
crackles(at("restore", BEATS.restoreBurn), 36 / FPS, 45, 0.07);
swell(at("restore", BEATS.restoreBurn + 10), (BEATS.restoreRebuild - BEATS.restoreBurn - 10) / FPS, 0.22, { from: 400, to: 6000, curve: 2.2 });
for (let k = 0; k < 10; k++) ding(at("restore", BEATS.restoreRebuild) + k * 0.09, [1760, 2093, 2637.02, 3135.96][k % 4], 0.04, { pan: k % 2 ? 0.5 : -0.5 });
BEATS.restoreChecks.forEach((fr, i) => ding(at("restore", fr), [880, 1108.73, 1318.51][i], 0.11));
bell(at("restore", BEATS.restoreClean), 440, 0.3, 3.5);

scoreLife(LIFE2, "life2", LIFE2_PACE, 220, 0);

// escape: the hinge, then a bright A major
creak(at("escape", 3), 0.9, 0.12);
const pop = at("escape", BEATS.escapePop);
swell(pop - 0.6, 0.6, 0.12, { from: 500, to: 8000 });
[880, 1108.73, 1318.51, 1760].forEach((f, k) => ding(pop + k * 0.12, f, 0.16, { pan: -0.3 + k * 0.2 }));
bell(pop, 110, 0.45, 6);

// outro: one last low toll
bell(at("outro", BEATS.outroWordmark), 110, 0.5, 7);
ding(at("outro", BEATS.outroWordmark) + 0.4, 1318.51, 0.08);

// a bed of faint embers throughout
crackles(0, DUR - 1.5, 2.5, 0.03);

// ---------------------------------------------------------------- pad, tension, wind
const CHORDS = [ // A minor → F (death) → D minor (memory, restore) → A sus2 (life 2) → A major (escape)
  { t0: 0, t1: at("death"), notes: [110, 164.81, 220, 261.63, 329.63], sub: 55 },
  { t0: at("death"), t1: at("save"), notes: [87.31, 174.61, 220, 261.63, 349.23], sub: 43.65 },
  { t0: at("save"), t1: at("life2"), notes: [146.83, 220, 293.66, 349.23, 440], sub: 73.42 },
  { t0: at("life2"), t1: at("escape"), notes: [110, 220, 246.94, 329.63, 440], sub: 55 },
  { t0: at("escape"), t1: DUR, notes: [110, 220, 277.18, 329.63, 440, 554.37], sub: 55 },
];
const XF = 0.8;
const LEVEL = [[0, 0], [3, 1], [10, 1], [22.9, 1.25], [23.1, 0.35], [25.5, 0.9], [37.5, 1], [39.5, 0.5], [41, 1], [51.4, 1], [52.6, 1.45], [DUR - 2.5, 1.25], [DUR - 0.2, 0]];
const CUTOFF = [[0, 420], [10, 520], [22.9, 1400], [23.1, 360], [30, 600], [37.5, 700], [39.6, 360], [41, 1000], [51.4, 1100], [52.6, 3000], [DUR - 0.2, 1400]];
const WIND = [[0, 0.6], [22.9, 1], [23.2, 1.8], [27, 1], [51.4, 0.8], [DUR - 0.2, 0]];
const phases = CHORDS.map((c) => c.notes.map(() => [rnd(), rnd(), rnd()]));
const subPh = CHORDS.map(() => 0);
let l1 = 0, l2 = 0, r1 = 0, r2 = 0, wl = 0, wr = 0, wl2 = 0, wr2 = 0;
const clamp01 = (x) => (x < 0 ? 0 : x > 1 ? 1 : x);
for (let i = 0; i < N; i++) {
  const t = i / SR;
  let pl = 0, pr = 0, sb = 0;
  for (let c = 0; c < CHORDS.length; c++) {
    const ch = CHORDS[c];
    const w = (c === 0 ? 1 : clamp01((t - ch.t0 + XF / 2) / XF)) * (c === CHORDS.length - 1 ? 1 : clamp01((ch.t1 + XF / 2 - t) / XF));
    if (w <= 0) continue;
    ch.notes.forEach((f, n) => {
      const p = phases[c][n];
      p[0] = (p[0] + (f * 1.002) / SR) % 1; p[1] = (p[1] + (f * 0.998) / SR) % 1; p[2] = (p[2] + f / SR) % 1;
      const a = w / (1 + n * 0.35), s = Math.sin(TAU * p[2]);
      pl += a * ((2 * p[0] - 1) * 0.5 + s * 0.5);
      pr += a * ((2 * p[1] - 1) * 0.5 + s * 0.5);
    });
    subPh[c] = (subPh[c] + ch.sub / SR) % 1;
    sb += w * Math.sin(TAU * subPh[c]);
  }
  const ac = 1 - Math.exp((-TAU * kf(CUTOFF, t)) / SR);
  l1 += ac * (pl - l1); l2 += ac * (l1 - l2); r1 += ac * (pr - r1); r2 += ac * (r1 - r2);
  const lvl = kf(LEVEL, t);
  // a high beating pair that tightens during life 1
  const tension = t > 10 && t < 23 ? 0.03 * ((t - 10) / 13) * (Math.sin(TAU * 220 * t) + Math.sin(TAU * 221.3 * t)) * 0.5 : 0;
  // wind: two band-limited noise channels for width
  const wf = 1 - Math.exp((-TAU * (500 + 300 * Math.sin(t * 0.31))) / SR), wf2 = 1 - Math.exp((-TAU * 90) / SR);
  wl += wf * (noise() - wl); wr += wf * (noise() - wr); wl2 += wf2 * (wl - wl2); wr2 += wf2 * (wr - wr2);
  const wind = 0.11 * kf(WIND, t);
  const vl = 0.085 * lvl * l2 + 0.04 * lvl * sb + tension + wind * (wl - wl2);
  const vr = 0.085 * lvl * r2 + 0.04 * lvl * sb + tension + wind * (wr - wr2);
  L[i] += vl; R[i] += vr; SEND[i] += 0.3 * (vl + vr);
}

// ---------------------------------------------------------------- reverb (Freeverb-style) and master
function reverb(input) {
  const scale = SR / 44100;
  const combs = [1116, 1188, 1277, 1356, 1422, 1491, 1557, 1617].map((d) => Math.round(d * scale));
  const aps = [556, 441, 341, 225].map((d) => Math.round(d * scale));
  const outs = [];
  for (const spread of [0, 23]) {
    const out = new Float32Array(N);
    const cb = combs.map((d) => ({ buf: new Float32Array(d + spread), idx: 0, store: 0 }));
    const ab = aps.map((d) => ({ buf: new Float32Array(d + spread), idx: 0 }));
    for (let i = 0; i < N; i++) {
      const x = input[i] * 0.015;
      let s = 0;
      for (const c of cb) { const y = c.buf[c.idx]; c.store = y * 0.75 + c.store * 0.25; c.buf[c.idx] = x + c.store * 0.86; c.idx = (c.idx + 1) % c.buf.length; s += y; }
      for (const a of ab) { const b = a.buf[a.idx]; const y = b - s; a.buf[a.idx] = s + b * 0.5; a.idx = (a.idx + 1) % a.buf.length; s = y; }
      out[i] = s;
    }
    outs.push(out);
  }
  return outs;
}
const [wetL, wetR] = reverb(SEND);
let peak = 0, sumDry = 0, sumWet = 0;
for (let i = 0; i < N; i++) {
  sumDry += L[i] * L[i]; sumWet += wetL[i] * wetL[i];
  L[i] += wetL[i] * 2.2; R[i] += wetR[i] * 2.2;
  peak = Math.max(peak, Math.abs(L[i]), Math.abs(R[i]));
}
const drive = 1.6, norm = Math.tanh(drive);
let rms = 0;
for (let i = 0; i < N; i++) {
  const t = i / SR, edge = Math.min(1, t / 0.02, (DUR - t) / 0.3);
  L[i] = (0.89 * Math.tanh((drive * L[i]) / peak) * edge) / norm;
  R[i] = (0.89 * Math.tanh((drive * R[i]) / peak) * edge) / norm;
  rms += L[i] * L[i];
}

const buf = Buffer.alloc(44 + N * 4);
buf.write("RIFF", 0); buf.writeUInt32LE(36 + N * 4, 4); buf.write("WAVE", 8); buf.write("fmt ", 12);
buf.writeUInt32LE(16, 16); buf.writeUInt16LE(1, 20); buf.writeUInt16LE(2, 22); buf.writeUInt32LE(SR, 24);
buf.writeUInt32LE(SR * 4, 28); buf.writeUInt16LE(4, 32); buf.writeUInt16LE(16, 34); buf.write("data", 36); buf.writeUInt32LE(N * 4, 40);
for (let i = 0; i < N; i++) {
  buf.writeInt16LE(Math.round(Math.max(-1, Math.min(1, L[i])) * 32767), 44 + i * 4);
  buf.writeInt16LE(Math.round(Math.max(-1, Math.min(1, R[i])) * 32767), 46 + i * 4);
}
mkdirSync(dirname(OUT), { recursive: true });
writeFileSync(OUT, buf);
const db = (x) => (20 * Math.log10(x)).toFixed(1);
console.log(`ashes-score.wav: ${DUR.toFixed(1)} s, RMS ${db(Math.sqrt(rms / N))} dBFS, dry/wet ${db(Math.sqrt(sumDry / N))}/${db(Math.sqrt(sumWet / N) * 2.2)} dBFS`);
