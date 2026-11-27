import React from "react";
import { AbsoluteFill, random, useCurrentFrame, useVideoConfig } from "remotion";
import { C } from "../theme";

// Deterministic falling ash and a few rising embers. `boost` adds density for heavier moments.
export const Ash: React.FC<{ count?: number; seed?: string; boost?: number }> = ({ count = 90, seed = "ash", boost = 1 }) => {
  const frame = useCurrentFrame();
  const { width, height } = useVideoConfig();
  const n = Math.round(count * boost);
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      {Array.from({ length: n }).map((_, i) => {
        const r1 = random(`${seed}-x-${i}`), r2 = random(`${seed}-y-${i}`), r3 = random(`${seed}-s-${i}`), r4 = random(`${seed}-p-${i}`);
        const ember = r4 < 0.13;
        const speed = ember ? -(0.7 + r3 * 1.3) : 0.35 + r3 * 0.95;
        const size = ember ? 2 + r3 * 3 : 2.5 + r3 * 5.5;
        const span = height + 80;
        const y = (((r2 * span + frame * speed) % span) + span) % span - 40;
        const x = r1 * width + Math.sin(frame / (38 + r3 * 55) + r4 * 6.28) * (14 + r3 * 28);
        const opacity = ember ? 0.45 + 0.45 * Math.sin(frame / 6 + i) : 0.16 + r3 * 0.34;
        return (
          <div
            key={i}
            style={{
              position: "absolute", left: x, top: y, width: size, height: ember ? size : size * 0.7,
              borderRadius: ember ? "50%" : "40%", background: ember ? C.ember : "#c4bdb1", opacity,
              filter: ember ? "blur(0.4px)" : `blur(${r3 > 0.7 ? 1.4 : 0.5}px)`,
              boxShadow: ember ? `0 0 ${6 + size * 3}px ${C.ember}` : "none",
              transform: `rotate(${frame * (r4 - 0.5) * 3}deg)`,
            }}
          />
        );
      })}
    </AbsoluteFill>
  );
};

export const Vignette: React.FC = () => (
  <AbsoluteFill
    style={{
      pointerEvents: "none",
      background:
        "radial-gradient(ellipse at 50% 45%, rgba(0,0,0,0) 45%, rgba(0,0,0,0.55) 100%), linear-gradient(to top, rgba(60,55,48,0.18), rgba(0,0,0,0) 30%)",
    }}
  />
);
