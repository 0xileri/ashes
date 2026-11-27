// Narration placement, from src/vo-manifest.json (written by scripts/vo-manifest.mjs).
// With no clips, the video renders without narration and the captions keep their cue timing.
import manifest from "./vo-manifest.json";
import { CAPTIONS, TOTAL, VO } from "./timeline";

export type VoClip = { index: number; file: string; cueFrame: number; startFrame: number; endFrame: number; tempo: number };
export const VO_CLIPS = manifest as VoClip[];
const complete = VO_CLIPS.length === VO.length;

// captions start when their line is actually spoken
export const ACTIVE_CAPTIONS = complete
  ? VO_CLIPS.map((c, k) => ({ from: c.startFrame, to: k + 1 < VO_CLIPS.length ? VO_CLIPS[k + 1].startFrame : TOTAL, text: VO[c.index].text }))
  : CAPTIONS;

// 0..1: how much narration is speaking at this frame (6-frame ramps), for ducking the score
export function voActivity(frame: number): number {
  let a = 0;
  for (const c of VO_CLIPS) {
    const up = Math.min(1, (frame - (c.startFrame - 6)) / 6), down = Math.min(1, (c.endFrame + 8 - frame) / 8);
    a = Math.max(a, Math.max(0, Math.min(up, down)));
  }
  return a;
}
