import React from "react";
import { Composition } from "remotion";
import ep20Manifest from "../../20-colab-direct-hf-serving/render_manifest.json";
import { EpisodeComposition } from "./EpisodeComposition";
import { RenderManifest } from "./types";

const manifest = ep20Manifest as RenderManifest;

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition
        id="Episode20"
        component={EpisodeComposition}
        durationInFrames={manifest.totalDurationInFrames}
        fps={manifest.fps}
        width={manifest.width}
        height={manifest.height}
        defaultProps={{ manifest }}
      />
    </>
  );
};
