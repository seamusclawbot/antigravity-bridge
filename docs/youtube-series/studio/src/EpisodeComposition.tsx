import React from "react";
import { AbsoluteFill, Audio, Series, staticFile } from "remotion";
import { ScreenshotScene } from "./components/ScreenshotScene";
import { ArchitectureScene } from "./components/ArchitectureScene";
import { ComparisonScene } from "./components/ComparisonScene";
import { OutroScene } from "./components/OutroScene";
import { PromptVsToolScene } from "./components/PromptVsToolScene";
import { TerminalScene } from "./components/TerminalScene";
import { TitleScene } from "./components/TitleScene";
import { TrustBoundaryScene } from "./components/TrustBoundaryScene";
import { THEME } from "./theme";
import {
  ArchitectureVisual,
  ComparisonVisual,
  ManifestScene,
  OutroVisual,
  PromptVsToolVisual,
  RenderManifest,
  TerminalVisual,
  TitleVisual,
  TrustBoundaryVisual,
} from "./types";

const SceneRenderer: React.FC<{
  scene: ManifestScene;
  manifest: RenderManifest;
}> = ({ scene, manifest }) => {
  if (scene.visual.screenshot || scene.visual.secondaryScreenshot) {
    return <ScreenshotScene scene={scene} />;
  }
  switch (scene.type) {
    case "title":
      return (
        <TitleScene
          heading={scene.heading}
          subheading={scene.subheading}
          visual={scene.visual as TitleVisual}
          seriesName={manifest.seriesName}
        />
      );
    case "prompt_vs_tool":
      return (
        <PromptVsToolScene
          heading={scene.heading}
          subheading={scene.subheading}
          visual={scene.visual as PromptVsToolVisual}
        />
      );
    case "architecture":
      return (
        <ArchitectureScene
          heading={scene.heading}
          subheading={scene.subheading}
          visual={scene.visual as ArchitectureVisual}
        />
      );
    case "terminal":
      return (
        <TerminalScene
          heading={scene.heading}
          subheading={scene.subheading}
          visual={scene.visual as TerminalVisual}
        />
      );
    case "comparison":
      return (
        <ComparisonScene
          heading={scene.heading}
          subheading={scene.subheading}
          visual={scene.visual as ComparisonVisual}
        />
      );
    case "trust_boundary":
      return (
        <TrustBoundaryScene
          heading={scene.heading}
          subheading={scene.subheading}
          visual={scene.visual as TrustBoundaryVisual}
        />
      );
    case "outro":
      return (
        <OutroScene
          heading={scene.heading}
          subheading={scene.subheading}
          repoUrl={manifest.repoUrl}
          visual={scene.visual as OutroVisual}
        />
      );
  }
};

export const EpisodeComposition: React.FC<{ manifest: RenderManifest }> = ({ manifest }) => {
  return (
    <AbsoluteFill
      style={{
        backgroundColor: THEME.bg,
        backgroundImage:
          "radial-gradient(rgba(122, 162, 247, 0.08) 1px, transparent 1px)",
        backgroundSize: "36px 36px",
        fontFamily: THEME.fontSans,
        color: THEME.text,
      }}
    >
      <Series>
        {manifest.scenes.map((scene, idx) => (
          <Series.Sequence key={scene.id} durationInFrames={scene.durationInFrames}>
            <AbsoluteFill>
              <Audio src={staticFile(scene.audioFile)} />
              <SceneRenderer scene={scene} manifest={manifest} />

              {/* Lower-Third Progress Bar */}
              <div
                style={{
                  position: "absolute",
                  bottom: 0,
                  left: 0,
                  right: 0,
                  height: 64,
                  background: "rgba(11, 13, 20, 0.90)",
                  borderTop: `1px solid ${THEME.border}`,
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  padding: "0 48px",
                  fontSize: 18,
                  fontFamily: THEME.fontMono,
                }}
              >
                <div style={{ color: THEME.cyan }}>
                  EP {manifest.episodeNumber} · {scene.chapter}
                </div>
                <div style={{ color: THEME.textMuted }}>
                  Scene {idx + 1} / {manifest.scenes.length} · {manifest.repoUrl}
                </div>
              </div>
            </AbsoluteFill>
          </Series.Sequence>
        ))}
      </Series>
    </AbsoluteFill>
  );
};
