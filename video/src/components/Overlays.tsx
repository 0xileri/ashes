import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { RUN } from "../data";
import { C, F } from "../theme";
import { REPLAY_RANGE, XFADE } from "../timeline";
import { ACTIVE_CAPTIONS } from "../vo";

// Burned-in captions so the video works muted; they show exactly the narrated words.
export const Captions: React.FC = () => {
  const frame = useCurrentFrame();
  const cap = ACTIVE_CAPTIONS.find((c) => frame >= c.from && frame < c.to);
  if (!cap) return null;
  const opacity = interpolate(frame, [cap.from, cap.from + 5, cap.to - 5, cap.to], [0, 1, 1, 0], {
    extrapolateLeft: "clamp", extrapolateRight: "clamp",
  });
  const lift = interpolate(frame, [cap.from, cap.from + 6], [10, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  return (
    <AbsoluteFill style={{ justifyContent: "flex-end", alignItems: "center", paddingBottom: 46, pointerEvents: "none" }}>
      <div
        style={{
          opacity, transform: `translateY(${lift}px)`, maxWidth: 1780, padding: "14px 30px", borderRadius: 14,
          background: "rgba(8,8,8,0.82)", border: "1px solid rgba(255,255,255,0.08)",
          color: "#fff", font: `600 46px/1.25 ${F.sans}`, textAlign: "center", letterSpacing: 0.2,
        }}
      >
        {cap.text}
      </div>
    </AbsoluteFill>
  );
};

// Every frame built from run data carries this label.
export const ReplayBadge: React.FC = () => {
  const frame = useCurrentFrame();
  const [a, b] = REPLAY_RANGE;
  if (frame < a || frame >= b + XFADE) return null;
  const opacity = interpolate(frame, [a, a + XFADE, b, b + XFADE], [0, 1, 1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const pulse = 0.55 + 0.45 * Math.abs(Math.sin(frame / 12));
  return (
    <div
      style={{
        position: "absolute", top: 34, right: 44, opacity, display: "flex", alignItems: "center", gap: 14,
        padding: "10px 18px", borderRadius: 10, background: "rgba(18,35,45,0.92)", border: `1px solid #2b5b78`,
        font: `600 22px ${F.mono}`, color: C.blue, letterSpacing: 1,
      }}
    >
      <span style={{ width: 13, height: 13, borderRadius: "50%", background: C.blue, opacity: pulse }} />
      <span>REPLAY</span>
      <span style={{ color: "#6f9fbf", fontWeight: 400, fontSize: 18, letterSpacing: 0 }}>
        real run {RUN.runShort} · {RUN.date} · time-compressed
      </span>
    </div>
  );
};

// Fades a scene in (except the first) and out over XFADE frames, so neighbours cross-fade.
export const SceneFade: React.FC<{ dur: number; first?: boolean; last?: boolean; children: React.ReactNode }> = ({ dur, first, last, children }) => {
  const frame = useCurrentFrame();
  const fadeIn = first ? 1 : interpolate(frame, [0, XFADE], [0, 1], { extrapolateRight: "clamp" });
  const fadeOut = last ? 1 : interpolate(frame, [dur, dur + XFADE], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  return <AbsoluteFill style={{ opacity: Math.min(fadeIn, fadeOut) }}>{children}</AbsoluteFill>;
};

export const Tag: React.FC<{ children: React.ReactNode; color?: string }> = ({ children, color = C.ashDim }) => (
  <div style={{ font: `600 20px ${F.mono}`, letterSpacing: 4, textTransform: "uppercase", color }}>{children}</div>
);
