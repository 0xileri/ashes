import React from "react";
import { random } from "remotion";
import { C, F, ROOM_NAMES, SCHEDULE } from "../theme";

// Same layout as the dashboard map (controller/static/app.js).
export const ROOMS: Record<string, [number, number]> = {
  library: [360, 52], bedroom: [70, 172], kitchen: [215, 172], hall: [360, 172],
  laboratory: [505, 172], exit: [650, 172], basement: [360, 292],
};
const EDGES: [string, string][] = [["bedroom", "kitchen"], ["kitchen", "hall"], ["hall", "library"], ["hall", "basement"],
  ["hall", "laboratory"], ["laboratory", "exit"]];

export type AgentState = "alive" | "dead" | "escaped" | "hidden";

export const HouseMap: React.FC<{
  width: number;
  turn: number; // turn the schedule is measured against
  sealed: string[];
  collapsing?: Record<string, number>; // room -> 0..1 crumble progress
  agent?: { x: number; y: number; state: AgentState };
  escapedRoom?: string | null;
  frame: number;
}> = ({ width, turn, sealed, collapsing = {}, agent, escapedRoom, frame }) => {
  return (
    <svg viewBox="0 0 760 360" width={width} height={(width * 360) / 760} style={{ overflow: "visible" }}>
      {EDGES.map(([a, b]) => {
        const dead = sealed.includes(a) || sealed.includes(b);
        const [x1, y1] = ROOMS[a], [x2, y2] = ROOMS[b];
        return <line key={a + b} x1={x1} y1={y1} x2={x2} y2={y2} stroke={dead ? "#2c2a27" : "#55504a"} strokeWidth={3}
          strokeDasharray={dead ? "4 6" : undefined} />;
      })}
      {Object.entries(ROOMS).map(([id, [x, y]]) => {
        const isSealed = sealed.includes(id);
        const p = collapsing[id];
        const crumbling = p !== undefined && p < 1;
        const due = SCHEDULE[id];
        const warning = !isSealed && due - turn <= 2 && due >= turn;
        const escaped = escapedRoom === id;
        const fill = escaped ? "#10261b" : crumbling ? mix("#5a2a0a", "#0b0b0b", p) : isSealed ? "#0b0b0b" : "#211f1d";
        const stroke = escaped ? C.green : crumbling ? C.ember : isSealed ? "#3a2a22" : warning ? C.ember : "#6b665e";
        const shake = crumbling ? Math.sin(frame * 2.3) * 3 * (1 - p) : 0;
        const sub = escaped ? "ESCAPED" : isSealed ? "SEALED" : `falls after T${due}`;
        const subColor = escaped ? C.green : isSealed ? C.red : warning ? C.ember : C.ashDim;
        return (
          <g key={id} transform={`translate(${shake},0)`}>
            <rect x={x - 60} y={y - 32} width={120} height={64} rx={8} fill={fill} stroke={stroke}
              strokeWidth={escaped ? 3 : 2} strokeDasharray={warning && !crumbling ? "6 4" : undefined} />
            <text x={x} y={y - 4} textAnchor="middle" fill={isSealed && !crumbling ? "#5e574f" : C.ash}
              style={{ font: `600 16px ${F.sans}` }}>{ROOM_NAMES[id]}</text>
            <text x={x} y={y + 17} textAnchor="middle" fill={subColor} style={{ font: `600 11.5px ${F.mono}` }}>{sub}</text>
            {crumbling &&
              Array.from({ length: 14 }).map((_, k) => {
                const rx = random(`crumble-${id}-${k}`), ry = random(`crumble-y-${id}-${k}`);
                return <circle key={k} cx={x + (rx - 0.5) * 130 * (0.4 + p)} cy={y - 10 - ry * 70 * p} r={1.5 + ry * 2.5}
                  fill={k % 3 ? "#9a9286" : C.ember} opacity={1 - p} />;
              })}
          </g>
        );
      })}
      {agent && agent.state !== "hidden" && (
        <g>
          <circle cx={agent.x + 46} cy={agent.y - 20} r={15} fill={agentColor(agent.state)} opacity={0.18 + 0.1 * Math.sin(frame / 5)} />
          <circle cx={agent.x + 46} cy={agent.y - 20} r={9} fill={agentColor(agent.state)} stroke="#ffffff44" strokeWidth={2} />
        </g>
      )}
    </svg>
  );
};

const agentColor = (s: AgentState) => (s === "dead" ? C.red : s === "escaped" ? C.green : C.ember);

function mix(a: string, b: string, t: number): string {
  const pa = [1, 3, 5].map((i) => parseInt(a.slice(i, i + 2), 16));
  const pb = [1, 3, 5].map((i) => parseInt(b.slice(i, i + 2), 16));
  return `rgb(${pa.map((v, i) => Math.round(v + (pb[i] - v) * Math.max(0, Math.min(1, t)))).join(",")})`;
}
