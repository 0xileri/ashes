import React from "react";
import { AbsoluteFill, Easing, interpolate, useCurrentFrame } from "remotion";
import { HouseMap, ROOMS } from "../components/HouseMap";
import { Life, RUN, Turn, describeAction, engineText } from "../data";
import { C, F, ROOM_NAMES } from "../theme";
import { TURN_BEATS } from "../timeline";

const RES = TURN_BEATS.result; // frames after a turn starts when the engine result lands
const COL = TURN_BEATS.collapse; // ... when collapses land
const MOVE = 9; // agent travel time

const clamp = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;

type Line = { key: string; kind: "model" | "engine" | "collapse"; turn: Turn; text: string; typed?: number; note?: string };

export const LifeScene: React.FC<{
  life: Life;
  pace: { intro: number; perTurn: number };
  notes: Record<number, string>; // dry commentary keyed by turn (narration, not run data)
  inherited: string | null;
  subtitle: string;
}> = ({ life, pace, notes, inherited, subtitle }) => {
  const f = useCurrentFrame();
  const n = life.turns.length;
  const t = f - pace.intro;
  const idx = t < 0 ? -1 : Math.min(n - 1, Math.floor(t / pace.perTurn));
  const local = idx < 0 ? 0 : t - idx * pace.perTurn;
  const cur = idx >= 0 ? life.turns[idx] : null;
  const prev = idx > 0 ? life.turns[idx - 1] : null;
  const last = idx === n - 1;

  // ---- map state, straight from the observations ----
  const collapseShown = !!cur && local >= COL;
  const sealed = cur && collapseShown ? cur.sealed : prev ? prev.sealed : [];
  const collapsing: Record<string, number> = {};
  if (cur && collapseShown) for (const r of cur.collapsed) collapsing[r] = interpolate(local, [COL, COL + 14], [0, 1], clamp);
  const fromRoom = prev ? prev.room : "hall";
  const toRoom = cur ? cur.room : "hall";
  const mp = cur && toRoom !== fromRoom ? interpolate(local, [RES - 3, RES - 3 + MOVE], [0, 1], { ...clamp, easing: Easing.inOut(Easing.cubic) }) : 1;
  const [x0, y0] = ROOMS[fromRoom], [x1, y1] = ROOMS[toRoom];
  const dead = !!life.death && last && local >= COL + 8;
  const escaped = !!life.escape && last && local >= RES;
  const resultShown = !!cur && local >= RES;
  const turnNo = cur ? cur.turn : 0;
  const inventory = cur && resultShown ? cur.inventory : prev ? prev.inventory : [];
  const standing = 7 - sealed.length;

  // ---- agent log lines ----
  const lines: Line[] = [];
  life.turns.slice(0, idx + 1).forEach((tn, i) => {
    const isCur = i === idx;
    const lt = isCur ? local : 999;
    lines.push({ key: `m${i}`, kind: "model", turn: tn, text: describeAction(tn), typed: isCur ? Math.floor(lt * 4) : undefined });
    if (lt >= RES) lines.push({ key: `e${i}`, kind: "engine", turn: tn, text: engineText(tn), note: lt >= COL + 3 ? notes[tn.turn] : undefined });
    if (lt >= COL) for (const r of tn.collapsed) lines.push({ key: `c${i}${r}`, kind: "collapse", turn: tn, text: r });
  });

  const stampOpacity = interpolate(f, [0, 5, pace.intro - 10, pace.intro], [0, 1, 1, 0], clamp);
  const stampScale = interpolate(f, [0, pace.intro], [1.08, 0.96], clamp);

  return (
    <AbsoluteFill style={{ fontFamily: F.sans, color: C.ash }}>
      {/* header */}
      <div style={{ position: "absolute", left: 64, top: 40, display: "flex", alignItems: "center", gap: 26 }}>
        <div style={{ font: `700 62px/1 ${F.mono}`, letterSpacing: 6, color: dead ? C.red : escaped ? C.green : C.ash }}>
          LIFE {life.life}
        </div>
        <Chip label="turn" value={`${String(turnNo).padStart(2, "0")}/14`} hot={turnNo >= 12 && !escaped} />
        <Chip label="rooms standing" value={`${standing}/7`} />
        <Chip label="carrying" value={inventory.length ? inventory.join(" + ") : "nothing"} />
      </div>
      <div style={{ position: "absolute", left: 66, top: 116, font: `400 22px ${F.mono}`, color: C.ashDim }}>
        {subtitle}
      </div>

      {/* map */}
      <div style={{ position: "absolute", left: 58, top: 190 }}>
        <HouseMap width={900} frame={f} turn={turnNo} sealed={sealed} collapsing={collapsing}
          agent={{ x: x0 + (x1 - x0) * mp, y: y0 + (y1 - y0) * mp, state: dead ? "dead" : escaped ? "escaped" : "alive" }}
          escapedRoom={escaped ? toRoom : null} />
      </div>

      {/* inherited words */}
      <div style={{ position: "absolute", left: 64, top: 660, width: 890 }}>
        {inherited ? (
          <div style={{ padding: "16px 22px", background: "#1d1825", border: "1px solid #4d3a73", borderLeft: `6px solid ${C.purple}`, borderRadius: 8,
            boxShadow: `0 0 ${interpolate(f, [0, 30, 70], [0, 34, 0], clamp)}px ${C.purple}66` }}>
            <div style={{ font: `600 18px ${F.mono}`, letterSpacing: 3, color: C.purple, marginBottom: 8 }}>
              LIFE {life.life} WOKE KNOWING ONLY
            </div>
            <div style={{ font: `italic 400 27px/1.4 ${F.serif}`, color: C.ash }}>“{inherited}”</div>
            <div style={{ font: `400 17px ${F.mono}`, color: C.ashDim, marginTop: 10 }}>
              read from Pinecone by ID · context audit: {life.contextAudit.present} of {life.contextAudit.checked} earlier-life tags present
            </div>
          </div>
        ) : (
          <div style={{ font: `400 22px ${F.mono}`, color: C.ashDim }}>inherited words: none. Life {life.life} starts blank.</div>
        )}
      </div>

      {/* agent log */}
      <div style={{ position: "absolute", left: 1000, top: 170, width: 870, height: 720, background: "rgba(20,19,18,0.92)",
        border: `1px solid ${C.line}`, borderRadius: 12, overflow: "hidden", display: "flex", flexDirection: "column" }}>
        <div style={{ padding: "14px 22px", borderBottom: `1px solid ${C.line}`, font: `600 17px ${F.mono}`, letterSpacing: 3, color: C.ashDim, display: "flex", justifyContent: "space-between" }}>
          <span>AGENT LOG · {RUN.model}</span><span>model choice → engine result</span>
        </div>
        <div style={{ flex: 1, minHeight: 0, overflow: "hidden", display: "flex", flexDirection: "column", justifyContent: "flex-end", padding: "10px 22px 18px", gap: 4 }}>
          {lines.slice(-24).map((l) => <LogLine key={l.key} l={l} />)}
        </div>
      </div>

      {/* life stamp */}
      <AbsoluteFill style={{ justifyContent: "center", alignItems: "center", opacity: stampOpacity, background: "rgba(10,10,10,0.72)" }}>
        <div style={{ transform: `scale(${stampScale})`, textAlign: "center" }}>
          <div style={{ font: `700 150px/1 ${F.mono}`, letterSpacing: 18, color: C.ash }}>LIFE {life.life}</div>
          <div style={{ font: `400 32px ${F.mono}`, color: C.ashDim, marginTop: 18 }}>
            {life.life === 1 ? "fresh Sprite · fresh process · no memories" : "new process · new model session · one sentence of memory"}
          </div>
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

const Chip: React.FC<{ label: string; value: string; hot?: boolean }> = ({ label, value, hot }) => (
  <div style={{ background: C.panel2, border: `1px solid ${hot ? C.ember : C.line}`, borderRadius: 8, padding: "6px 14px" }}>
    <div style={{ font: `600 13px ${F.mono}`, letterSpacing: 2, color: C.ashDim, textTransform: "uppercase" }}>{label}</div>
    <div style={{ font: `600 24px ${F.mono}`, color: hot ? C.ember : C.ash, whiteSpace: "nowrap" }}>{value}</div>
  </div>
);

const LogLine: React.FC<{ l: Line }> = ({ l }) => {
  const base = { font: `400 21px/1.38 ${F.mono}`, flexShrink: 0 };
  if (l.kind === "model") {
    const full = l.text;
    const shown = l.typed === undefined ? full : full.slice(0, l.typed);
    const reasonShown = l.typed === undefined || l.typed > full.length + 2;
    return (
      <div style={{ ...base, color: C.ash, marginTop: 6 }}>
        <span style={{ color: C.ashDim }}>T{String(l.turn.turn).padStart(2, "0")} </span>
        <span style={{ color: C.blue, fontWeight: 600 }}>{shown}</span>
        {reasonShown && <span style={{ color: C.ashDim, fontStyle: "italic" }}>  “{l.turn.reason}”</span>}
      </div>
    );
  }
  if (l.kind === "collapse") {
    return (
      <div style={{ ...base, color: C.ember, paddingLeft: 52 }}>
        ✕ {ROOM_NAMES[l.text]} sealed <span style={{ color: "#a0571f" }}>rooms/{l.text} → quarantine/</span>
      </div>
    );
  }
  const won = l.turn.action === "escape" && l.turn.legal && /door opens/i.test(l.turn.message);
  return (
    <div style={{ ...base, paddingLeft: 52, color: won ? C.green : l.turn.legal ? "#bfb8ac" : "#e0a95c" }}>
      ↳ {l.text}
      {l.note && (
        <span style={{ marginLeft: 12, padding: "1px 10px", borderRadius: 6, background: "#2a2412", color: "#f2c14e",
          font: `italic 600 19px ${F.sans}`, whiteSpace: "nowrap" }}>← {l.note}</span>
      )}
    </div>
  );
};
