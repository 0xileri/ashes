import React from "react";
import { Composition } from "remotion";
import { AshesDemo, DemoProps } from "./AshesDemo";
import { FPS, TOTAL } from "./timeline";

const defaults: DemoProps = { audio: null, audioVolume: 0.8 };

export const RemotionRoot: React.FC = () => (
  <Composition
    id="AshesDemo"
    component={AshesDemo}
    durationInFrames={TOTAL}
    fps={FPS}
    width={1920}
    height={1080}
    defaultProps={defaults}
  />
);
