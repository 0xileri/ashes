import React from "react";
import { AbsoluteFill, Easing, interpolate, random, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { HouseMap } from "../components/HouseMap";
import { Tag } from "../components/Overlays";
import { LIFE1, LIFE2, RUN } from "../data";
import { C, F, ROOM_FILES, ROOM_NAMES } from "../theme";
import { BEATS } from "../timeline";

const clamp = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;
const fadeUp = (f: number, start: number, len = 10) => ({
  opacity: interpolate(f, [start, start + len], [0, 1], clamp),
  transform: `translateY(${interpolate(f, [start, start + len], [18, 0], { ...clamp, easing: Easing.out(Easing.cubic) })}px)`,
});
const typed = (text: string, f: number, start: number, cps = 2.2) => text.slice(0, Math.max(0, Math.floor((f - start) * cps)));

// ------------------------------------------------------------------ title
export const Title: React.FC = () => {
  const f = useCurrentFrame();
  const letters = "ASHES".split("");
  return (
    <AbsoluteFill style={{ justifyContent: "center", alignItems: "center" }}>
      <div style={{ ...fadeUp(f, 0, 14), marginBottom: 26 }}><Tag>Fly.io Hacksgiving 2026</Tag></div>
      <div style={{ display: "flex", gap: 34 }}>
        {letters.map((ch, i) => {
          const start = BEATS.titleLetters[i];
          const flick = f < start + 12 ? (random(`flick-${i}-${f}`) > 0.35 ? 1 : 0.25) : 1;
          return (
            <span key={i} style={{ font: `700 210px/1 ${F.mono}`, color: i === 0 ? C.ember : C.ash,
              opacity: interpolate(f, [start, start + 6], [0, 1], clamp) * flick,
              textShadow: i === 0 ? `0 0 ${30 + 12 * Math.sin(f / 6)}px ${C.ember}aa` : "0 0 24px #00000088" }}>{ch}</span>
          );
        })}
      </div>
      <div style={{ ...fadeUp(f, 40, 16), marginTop: 30, font: `italic 400 46px ${F.serif}`, color: C.ashDim }}>
        Everything dies. Something remains.
      </div>
    </AbsoluteFill>
  );
};

// ------------------------------------------------------------------ the house (how it works; not run data)
export const House: React.FC = () => {
  const f = useCurrentFrame();
  const collapseAt = BEATS.houseCollapse; // illustrate one collapse: the kitchen (falls after turn 4)
  const p = interpolate(f, [collapseAt, collapseAt + 16], [0, 1], clamp);
  const sealed = p >= 1 ? ["kitchen"] : [];
  const collapsing = f >= collapseAt && p < 1 ? { kitchen: p } : {};
  return (
    <AbsoluteFill>
      <div style={{ position: "absolute", left: 64, top: 52, ...fadeUp(f, 0) }}>
        <Tag color={C.ember}>The Last House · how it works</Tag>
        <div style={{ font: `600 44px ${F.sans}`, color: C.ash, marginTop: 10 }}>7 rooms · 15 files · 14 turns to get out</div>
      </div>
      <div style={{ position: "absolute", left: 40, top: 230, ...fadeUp(f, 6) }}>
        <HouseMap width={960} frame={f} turn={f >= collapseAt ? 4 : 1} sealed={sealed} collapsing={collapsing} />
      </div>
      {/* the world tree, as it sits on the Sprite */}
      <div style={{ position: "absolute", left: 1060, top: 175, width: 800, padding: "22px 28px", background: "rgba(20,19,18,0.92)",
        border: `1px solid ${C.line}`, borderRadius: 12, font: `400 23px/1.5 ${F.mono}`, ...fadeUp(f, 12) }}>
        <div style={{ color: C.ashDim }}>/home/sprite/ashes/world/</div>
        <div style={{ color: C.ash }}>├─ rooms/</div>
        {ROOM_FILES.map(([room, files], i) => {
          const gone = room === "kitchen" ? interpolate(f, [collapseAt, collapseAt + 14], [0, 1], clamp) : 0;
          return (
            <div key={room} style={{ display: "flex", color: C.ash, opacity: (1 - gone * 0.75) * interpolate(f, [16 + i * 4, 24 + i * 4], [0, 1], clamp),
              textDecoration: gone > 0.5 ? "line-through" : "none" }}>
              <span style={{ width: 230, color: gone > 0.3 ? C.ember : C.ash }}>│  ├─ {room}/</span>
              <span style={{ color: C.ashDim, fontSize: 19 }}>{files.join("  ")}</span>
            </div>
          );
        })}
        <div style={{ color: C.ash }}>├─ quarantine/
          <span style={{ color: C.ember, opacity: interpolate(f, [collapseAt + 8, collapseAt + 18], [0, 1], clamp) }}>  kitchen/ ← sealed after T4</span>
        </div>
        <div style={{ color: C.ashDim }}>└─ inventory/  state/</div>
      </div>
      <div style={{ position: "absolute", left: 1062, top: 690, width: 800, display: "flex", gap: 12, flexWrap: "wrap", ...fadeUp(f, 40) }}>
        {[["brain", "Ollama Cloud"], ["memory", "Pinecone"], ["both via", "Sprites connector gateway"]].map(([k, v]) => (
          <div key={k} style={{ padding: "8px 16px", borderRadius: 8, background: C.panel2, border: `1px solid ${C.line}`, font: `400 21px ${F.mono}` }}>
            <span style={{ color: C.ashDim }}>{k} </span><span style={{ color: C.ash }}>{v}</span>
          </div>
        ))}
      </div>
    </AbsoluteFill>
  );
};

// ------------------------------------------------------------------ death + gravestone
export const Death: React.FC = () => {
  const f = useCurrentFrame();
  const { fps } = useVideoConfig();
  const ep = LIFE1.epitaph!;
  const rise = spring({ frame: f - BEATS.deathRise, fps, config: { damping: 15, stiffness: 80 } });
  const T = BEATS.epitaphType;
  const shake = f < 16 ? Math.sin(f * 2.7) * (16 - f) * 0.9 : 0;
  return (
    <AbsoluteFill style={{ transform: `translateX(${shake}px)` }}>
      <AbsoluteFill style={{ background: `radial-gradient(ellipse at 50% 110%, #3a1a10 0%, rgba(0,0,0,0) 55%)`,
        opacity: interpolate(f, [0, 10], [1, 0.6], clamp) }} />
      <div style={{ position: "absolute", top: 104, width: "100%", textAlign: "center", ...fadeUp(f, 0, 8) }}>
        <div style={{ font: `700 34px ${F.mono}`, color: C.red, letterSpacing: 4 }}>✕ LIFE 1 · DIED ON TURN {LIFE1.death!.turn}</div>
        <div style={{ font: `400 25px ${F.mono}`, color: "#c98b8d", marginTop: 8 }}>{LIFE1.death!.message}</div>
      </div>
      {/* the stone */}
      <div style={{ position: "absolute", left: 960 - 470, top: 222, width: 940, height: 668,
        transform: `translateY(${(1 - rise) * 700}px)`,
        borderRadius: "470px 470px 18px 18px / 290px 290px 18px 18px",
        background: "linear-gradient(160deg, #6b6760 0%, #4a4741 55%, #34322e 100%)",
        boxShadow: "inset 0 -30px 60px #0006, inset 0 10px 30px #fff1, 0 30px 80px #000c",
        display: "flex", flexDirection: "column", alignItems: "center", paddingTop: 78 }}>
        <Engraved size={28} spacing={10}>HERE LIES</Engraved>
        <Engraved size={104} spacing={14} weight={700}>LIFE 1</Engraved>
        <Engraved size={24} spacing={3} mono>turns 1–14 · {RUN.date}</Engraved>
        <div style={{ marginTop: 14, opacity: interpolate(f, [60, 72], [0, 1], clamp) }}>
          <Engraved size={30} italic>knew the code. not the key.</Engraved>
        </div>
        <div style={{ width: 620, height: 2, background: "#2a2825", margin: "30px 0 22px", boxShadow: "0 1px 0 #ffffff22" }} />
        <div style={{ opacity: interpolate(f, [T - 8, T], [0, 1], clamp) }}>
          <Engraved size={18} spacing={5} mono>LAST WORDS · max 20 words</Engraved>
        </div>
        <div style={{ width: 760, marginTop: 12, textAlign: "center", minHeight: 120 }}>
          <Engraved size={36} italic lh={1.35}>{f >= T ? `“${typed(ep.text, f, T, 1.6)}${f < T + ep.text.length / 1.6 ? "▍" : "”"}` : ""}</Engraved>
        </div>
      </div>
      {/* ground fog */}
      <AbsoluteFill style={{ background: "linear-gradient(to top, #1b1a18 0%, rgba(27,26,24,0.85) 9%, rgba(0,0,0,0) 26%)" }} />
    </AbsoluteFill>
  );
};

const Engraved: React.FC<{ children: React.ReactNode; size: number; spacing?: number; weight?: number; italic?: boolean; mono?: boolean; lh?: number }> =
  ({ children, size, spacing = 0, weight = 400, italic, mono, lh = 1.2 }) => (
    <div style={{ font: `${italic ? "italic " : ""}${weight} ${size}px/${lh} ${mono ? F.mono : F.serif}`, letterSpacing: spacing,
      color: "#24221f", textShadow: "0 1px 0 rgba(255,255,255,0.22), 0 -1px 0 rgba(0,0,0,0.35)" }}>{children}</div>
  );

// ------------------------------------------------------------------ fact-check the epitaph
const SEGMENTS: { s: string; mark?: "ok" | "bad"; note?: string; at?: number }[] = [
  { s: "Take " },
  { s: "brass key", mark: "ok", note: "right key", at: BEATS.checkMarks[0] },
  { s: " from " },
  { s: "bedroom", mark: "bad", note: "wrong room: it was in the basement", at: BEATS.checkMarks[1] },
  { s: " before it collapses; use " },
  { s: "battery", mark: "ok", note: "needed", at: BEATS.checkMarks[2] },
  { s: " and code " },
  { s: "4‑1‑7", mark: "ok", note: "right code", at: BEATS.checkMarks[3] },
  { s: " at exit." },
];

export const Check: React.FC = () => {
  const f = useCurrentFrame();
  const text = LIFE1.epitaph!.text;
  if (SEGMENTS.map((x) => x.s).join("") !== text) throw new Error("fact-check segments no longer match the recorded epitaph");
  return (
    <AbsoluteFill style={{ justifyContent: "center", alignItems: "center" }}>
      <div style={{ position: "absolute", top: 120, ...fadeUp(f, 0) }}><Tag color={C.purple}>fact-checking the last words of life 1</Tag></div>
      <div style={{ width: 1500, textAlign: "center", font: `italic 400 64px/2.3 ${F.serif}`, color: C.ash, marginTop: -40 }}>
        “{SEGMENTS.map((seg, i) => {
          if (!seg.mark) return <span key={i}>{seg.s}</span>;
          const on = interpolate(f, [seg.at!, seg.at! + 8], [0, 1], clamp);
          const col = seg.mark === "ok" ? C.green : C.red;
          return (
            <span key={i} style={{ position: "relative", display: "inline-block", whiteSpace: "nowrap" }}>
              <span style={{ color: on > 0.5 ? col : C.ash, textDecoration: seg.mark === "bad" && on > 0.5 ? "line-through" : "none",
                textDecorationThickness: 5 }}>{seg.s}</span>
              <span style={{ position: "absolute", left: "50%", top: "78%", transform: `translateX(-50%) translateY(${(1 - on) * 10}px)`, opacity: on,
                font: `600 26px/1.2 ${F.sans}`, fontStyle: "normal", color: col, whiteSpace: "nowrap",
                padding: "3px 12px", borderRadius: 8, background: seg.mark === "ok" ? "#10261b" : "#2a1214" }}>
                {seg.mark === "ok" ? "✓" : "✗"} {seg.note}
              </span>
            </span>
          );
        })}”
      </div>
    </AbsoluteFill>
  );
};

// ------------------------------------------------------------------ Pinecone save
export const Save: React.FC = () => {
  const f = useCurrentFrame();
  const ep = LIFE1.epitaph!;
  const nsShort = ep.namespace.slice(0, "ashes-".length + 8) + "…";
  const rows: [string, string, number][] = [
    ["ledger", `sha256 ${ep.sha256.slice(0, 12)}…  frozen by the controller before writing`, BEATS.saveRows[0]],
    ["upsert", `${ep.recordId}  →  namespace ${nsShort}`, BEATS.saveRows[1]],
    ["fetch", `${ep.recordId} by ID  →  ${ep.verified ? "✓ read back, hash matches" : "NOT verified"}`, BEATS.saveRows[2]],
  ];
  const flow = interpolate(f, [10, 40], [0, 1], clamp);
  return (
    <AbsoluteFill>
      <div style={{ position: "absolute", left: 120, top: 110, ...fadeUp(f, 0) }}><Tag color={C.purple}>one sentence leaves the machine</Tag></div>
      <div style={{ position: "absolute", left: 120, top: 210, width: 1680, display: "flex", alignItems: "center", gap: 26 }}>
        <Box title="LAST WORDS" color={C.purple} style={fadeUp(f, 2)}>
          <div style={{ font: `italic 400 25px/1.35 ${F.serif}`, color: C.ash, width: 470 }}>“{ep.text}”</div>
        </Box>
        <Arrow p={flow} />
        <Box title="SPRITES CONNECTOR GATEWAY" color={C.ash} style={fadeUp(f, 12)}>
          <div style={{ font: `400 22px/1.4 ${F.mono}`, color: C.ashDim, width: 380 }}>no API key on the Sprite;<br />route allowlist only</div>
        </Box>
        <Arrow p={interpolate(f, [26, 46], [0, 1], clamp)} />
        <Box title="PINECONE" color={C.green} style={fadeUp(f, 22)}>
          <div style={{ font: `600 30px ${F.mono}`, color: C.ash }}>{ep.recordId}</div>
          <div style={{ font: `400 20px ${F.mono}`, color: C.ashDim, marginTop: 6 }}>exact-ID record, not similarity search</div>
        </Box>
      </div>
      <div style={{ position: "absolute", left: 120, top: 560, width: 1680, padding: "22px 30px", background: "rgba(20,19,18,0.92)",
        border: `1px solid ${C.line}`, borderRadius: 12 }}>
        {rows.map(([k, v, at]) => (
          <div key={k} style={{ font: `400 28px/1.65 ${F.mono}`, ...fadeUp(f, at, 8) }}>
            <span style={{ color: C.purple, display: "inline-block", width: 150 }}>{k}</span>
            <span style={{ color: k === "fetch" ? C.green : C.ash }}>{v}</span>
          </div>
        ))}
      </div>
    </AbsoluteFill>
  );
};

const Box: React.FC<{ title: string; color: string; children: React.ReactNode; style?: React.CSSProperties }> = ({ title, color, children, style }) => (
  <div style={{ padding: "20px 24px", background: C.panel, border: `1px solid ${C.line}`, borderTop: `4px solid ${color}`, borderRadius: 10, ...style }}>
    <div style={{ font: `600 17px ${F.mono}`, letterSpacing: 3, color, marginBottom: 12 }}>{title}</div>
    {children}
  </div>
);
const Arrow: React.FC<{ p: number }> = ({ p }) => (
  <div style={{ width: 90, height: 4, background: `linear-gradient(to right, ${C.purple} ${p * 100}%, ${C.line} ${p * 100}%)`, position: "relative" }}>
    <div style={{ position: "absolute", right: -4, top: -8, width: 0, height: 0, borderLeft: `14px solid ${p >= 1 ? C.purple : C.line}`,
      borderTop: "10px solid transparent", borderBottom: "10px solid transparent" }} />
  </div>
);

// ------------------------------------------------------------------ restore
export const Restore: React.FC = () => {
  const f = useCurrentFrame();
  const r = LIFE1.restore!;
  const burn = interpolate(f, [BEATS.restoreBurn, BEATS.restoreBurn + 36], [0, 1], clamp); // the dead world burns away
  const rebuild = interpolate(f, [BEATS.restoreRebuild, BEATS.restoreRebuild + 30], [0, 1], clamp); // the checkpoint comes back
  const lines: [string, string, number][] = [
    ["$", `sprite restore ${r.checkpoint}`, 6],
    ...r.cliLines.map((l, i) => ["", l, 22 + i * 16] as [string, string, number]),
    ["✓", `world fixtures match the baseline (${r.fileCount} files)`, BEATS.restoreChecks[0]],
    ["✓", "life 1 sentinel gone", BEATS.restoreChecks[1]],
    ["✓", `${r.runnerProcesses} runner processes alive`, BEATS.restoreChecks[2]],
  ];
  const carried = LIFE1.turns[LIFE1.turns.length - 1].inventory;
  const deadTree = ["rooms/   (empty: all 7 rooms sealed)", "quarantine/   hall kitchen bedroom library basement laboratory exit",
    `inventory/mission/   ${carried.join(" ") || "(empty)"}`];
  const cleanTree = ["rooms/   hall kitchen bedroom library basement laboratory exit", "quarantine/   (empty)", "inventory/   (empty)"];
  // the dead world at the end of life 1, straight from its last observation
  const lastSealed = LIFE1.turns[LIFE1.turns.length - 1].sealed;
  if (lastSealed.length !== 7) throw new Error("restore scene assumes all rooms were sealed at the end of life 1");
  return (
    <AbsoluteFill>
      <div style={{ position: "absolute", left: 110, top: 100, ...fadeUp(f, 0) }}>
        <Tag color={C.ember}>checkpoint restore · the whole Sprite</Tag>
      </div>
      <div style={{ position: "absolute", left: 110, top: 190, width: 820, padding: "24px 28px", background: "rgba(20,19,18,0.92)",
        border: `1px solid ${C.line}`, borderRadius: 12, font: `400 19px/1.9 ${F.mono}`, minHeight: 330, whiteSpace: "nowrap" }}>
        <div style={{ color: C.ashDim, marginBottom: 6 }}>/home/sprite/ashes/world/</div>
        {(rebuild > 0 ? cleanTree : deadTree).map((l, i) => {
          const op = rebuild > 0 ? interpolate(rebuild, [i * 0.2, i * 0.2 + 0.5], [0, 1], clamp) : 1 - interpolate(burn, [i * 0.15, i * 0.15 + 0.6], [0, 1], clamp);
          return (
            <div key={(rebuild > 0 ? "c" : "d") + i} style={{ opacity: op, color: rebuild > 0 ? C.ash : "#a39a8d",
              filter: rebuild > 0 ? "none" : `blur(${(1 - op) * 3}px)`, transform: rebuild > 0 ? "none" : `translateY(${(1 - op) * -24}px)` }}>
              {l}
            </div>
          );
        })}
        {burn > 0 && rebuild === 0 && <Embers p={burn} />}
      </div>
      <div style={{ position: "absolute", left: 980, top: 190, width: 830, padding: "24px 28px", background: "#0b0b0b",
        border: `1px solid ${C.line}`, borderRadius: 12, font: `400 25px/1.75 ${F.mono}`, minHeight: 330 }}>
        {lines.map(([p, l, at], i) => (
          <div key={i} style={{ opacity: interpolate(f, [at, at + 4], [0, 1], clamp), color: p === "$" ? C.ash : p === "✓" || l.startsWith("✓") ? C.green : C.ashDim }}>
            {p && <span style={{ color: p === "$" ? C.ember : C.green }}>{p} </span>}{l}
          </div>
        ))}
      </div>
      <div style={{ position: "absolute", left: 110, width: 1700, top: 600, textAlign: "center", ...fadeUp(f, BEATS.restoreClean, 10) }}>
        <div style={{ font: `700 72px ${F.mono}`, color: C.green }}>world verified clean in {r.seconds} s</div>
        <div style={{ font: `400 24px ${F.mono}`, color: C.ashDim, marginTop: 6 }}>the next life is only authorized after this check</div>
      </div>
    </AbsoluteFill>
  );
};

const Embers: React.FC<{ p: number }> = ({ p }) => (
  <>
    {Array.from({ length: 40 }).map((_, k) => {
      const rx = random(`burn-x-${k}`), ry = random(`burn-y-${k}`), rs = random(`burn-s-${k}`);
      return <div key={k} style={{ position: "absolute", left: 30 + rx * 760, top: 60 + ry * 240 - p * (80 + rs * 160),
        width: 3 + rs * 4, height: 3 + rs * 4, borderRadius: "50%", background: k % 3 ? "#9a9286" : C.ember, opacity: (1 - p) * 0.9,
        boxShadow: k % 3 ? "none" : `0 0 10px ${C.ember}` }} />;
    })}
  </>
);

// ------------------------------------------------------------------ escape
export const Escape: React.FC = () => {
  const f = useCurrentFrame();
  const { fps } = useVideoConfig();
  const open = interpolate(f, [4, 30], [0, 1], { ...clamp, easing: Easing.out(Easing.cubic) });
  const pop = spring({ frame: f - BEATS.escapePop, fps, config: { damping: 12, stiffness: 120 } });
  const last = LIFE2.turns[LIFE2.turns.length - 1];
  const stats: [string, string][] = [
    [String(RUN.totals.lives), "lives"],
    [String(RUN.totals.restoresVerified), "verified restore"],
    [String(RUN.totals.modelRequests), "model requests"],
    [`${RUN.totals.elapsedSeconds} s`, "end to end"],
  ];
  return (
    <AbsoluteFill>
      <AbsoluteFill style={{ background: `radial-gradient(ellipse at 22% 50%, rgba(76,195,138,${0.32 * open}) 0%, rgba(0,0,0,0) 50%)` }} />
      {/* the door: light behind it, a frame, and a leaf that swings inward */}
      <div style={{ position: "absolute", left: 186, top: 196, width: 328, height: 548, background: "#2a2825", borderRadius: 8,
        boxShadow: "0 20px 60px #000c" }} />
      <div style={{ position: "absolute", left: 200, top: 210, width: 300, height: 520, background: `rgba(76,195,138,${0.9 * open})`,
        boxShadow: `0 0 ${160 * open}px rgba(76,195,138,0.75)` }} />
      <div style={{ position: "absolute", left: 200, top: 210, width: 300, height: 520, perspective: 2200 }}>
        <div style={{ position: "relative", width: "100%", height: "100%", transformOrigin: "left center", transform: `rotateY(${72 * open}deg)`,
          background: "linear-gradient(90deg, #4a4741, #2f2d29)", border: "3px solid #57524b" }}>
          <div style={{ position: "absolute", right: 30, top: 250, width: 22, height: 22, borderRadius: "50%", background: "#a08a5a" }} />
        </div>
      </div>
      <div style={{ position: "absolute", left: 640, top: 200, transform: `scale(${0.85 + 0.15 * pop})`, transformOrigin: "left center", opacity: Math.min(1, pop * 1.4) }}>
        <div style={{ font: `700 150px/1 ${F.mono}`, letterSpacing: 16, color: C.green, textShadow: `0 0 40px ${C.green}66` }}>ESCAPED</div>
        <div style={{ font: `600 40px ${F.mono}`, color: C.ash, marginTop: 18 }}>life {LIFE2.life} · turn {LIFE2.escape!.turn} · code {last.code}</div>
        <div style={{ font: `italic 400 30px/1.4 ${F.serif}`, color: "#b9d9c8", marginTop: 16, width: 1100 }}>“{last.message}”</div>
      </div>
      <div style={{ position: "absolute", left: 640, top: 610, display: "flex", gap: 18 }}>
        {stats.map(([v, k], i) => (
          <div key={k} style={{ padding: "14px 22px", background: C.panel, border: `1px solid ${C.line}`, borderRadius: 10, ...fadeUp(f, 34 + i * 6, 8) }}>
            <div style={{ font: `700 44px ${F.mono}`, color: C.ash }}>{v}</div>
            <div style={{ font: `400 20px ${F.mono}`, color: C.ashDim }}>{k}</div>
          </div>
        ))}
      </div>
    </AbsoluteFill>
  );
};

// ------------------------------------------------------------------ outro
export const Outro: React.FC = () => {
  const f = useCurrentFrame();
  return (
    <AbsoluteFill style={{ justifyContent: "center", alignItems: "center", textAlign: "center" }}>
      <div style={{ ...fadeUp(f, 0), display: "flex", gap: 40 }}>
        {["Real restores.", "Real connectors.", "One sentence."].map((s, i) => (
          <span key={s} style={{ font: `600 46px ${F.sans}`, color: i === 2 ? C.purple : C.ash, ...fadeUp(f, i * 7, 8) }}>{s}</span>
        ))}
      </div>
      <div style={{ ...fadeUp(f, BEATS.outroWordmark, 12), marginTop: 50, font: `700 170px/1 ${F.mono}`, letterSpacing: 30, color: C.ash }}>
        <span style={{ color: C.ember, textShadow: `0 0 34px ${C.ember}aa` }}>A</span>SHES
      </div>
      <div style={{ ...fadeUp(f, 36, 12), marginTop: 26, font: `600 44px ${F.mono}`, color: C.ember }}>github.com/0xileri/ashes</div>
      <div style={{ ...fadeUp(f, 46, 12), marginTop: 22, font: `400 26px ${F.mono}`, color: C.ashDim }}>
        #Hacksgiving · Fly.io Sprites · Ollama Cloud · Pinecone
      </div>
    </AbsoluteFill>
  );
};

export { ROOM_NAMES };
