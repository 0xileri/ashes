import React from "react";
import { AbsoluteFill, Audio, Sequence, interpolate, staticFile, useCurrentFrame } from "remotion";
import { Ash, Vignette } from "./components/Ash";
import { Captions, ReplayBadge, SceneFade } from "./components/Overlays";
import { LIFE1, LIFE2 } from "./data";
import { LifeScene } from "./scenes/LifeScene";
import { Check, Death, Escape, House, Outro, Restore, Save, Title } from "./scenes/Story";
import { C } from "./theme";
import { LIFE1_PACE, LIFE2_PACE, SCENES, TOTAL, XFADE } from "./timeline";
import { VO_CLIPS, voActivity } from "./vo";

const DUCK = 0.45; // score level while the narrator speaks (about -7 dB)

export type DemoProps = {
  // soundtrack file in video/public/ ("ashes-score.wav" from `npm run score`, or your own "soundtrack.mp3"); null renders silent
  audio: string | null;
  audioVolume: number;
};

// Dry commentary shown next to log lines (narration, clearly not engine output).
const NOTES1: Record<number, string> = { 11: "right code, wrong room", 12: "it's a floppy disk", 14: "no key" };
const NOTES2: Record<number, string> = { 3: "the epitaph said bedroom", 4: "the right key", 10: "key + battery + 4-1-7" };

export const AshesDemo: React.FC<DemoProps> = ({ audio, audioVolume }) => {
  const frame = useCurrentFrame();
  const heavy = frame >= SCENES.death.from && frame < SCENES.save.from ? 1.6 : frame >= SCENES.restore.from && frame < SCENES.life2.from ? 1.4 : 1;
  const scenes: [keyof typeof SCENES, React.ReactNode][] = [
    ["title", <Title />],
    ["house", <House />],
    ["life1", <LifeScene life={LIFE1} pace={LIFE1_PACE} notes={NOTES1} inherited={null}
      subtitle="brain: gpt-oss:120b on Ollama Cloud, via the Sprites connector gateway" />],
    ["death", <Death />],
    ["check", <Check />],
    ["save", <Save />],
    ["restore", <Restore />],
    ["life2", <LifeScene life={LIFE2} pace={LIFE2_PACE} notes={NOTES2} inherited={LIFE1.epitaph!.text}
      subtitle="same model, same house, restored Sprite: all it has is one sentence" />],
    ["escape", <Escape />],
    ["outro", <Outro />],
  ];
  return (
    <AbsoluteFill style={{ background: C.bg }}>
      <Ash count={80} boost={heavy} />
      {scenes.map(([id, node], i) => {
        const s = SCENES[id];
        const lastScene = i === scenes.length - 1;
        return (
          <Sequence key={id} from={s.from} durationInFrames={lastScene ? s.dur : s.dur + XFADE} name={id}>
            <SceneFade dur={s.dur} first={i === 0} last={lastScene}>{node}</SceneFade>
          </Sequence>
        );
      })}
      <Vignette />
      <ReplayBadge />
      <Captions />
      {audio ? (
        <Audio src={staticFile(audio)}
          volume={(f) => audioVolume * (1 - (1 - DUCK) * voActivity(f))
            * interpolate(f, [0, 3, TOTAL - 30, TOTAL], [0, 1, 1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" })} />
      ) : null}
      {/* narration: voice "Arthur" (Higgsfield Seed Audio), one clip per caption cue */}
      {VO_CLIPS.map((c) => (
        <Sequence key={c.file} from={c.startFrame} durationInFrames={c.endFrame - c.startFrame + 6} name={`vo ${c.index}`}>
          <Audio src={staticFile(c.file)} playbackRate={c.tempo} />
        </Sequence>
      ))}
    </AbsoluteFill>
  );
};
