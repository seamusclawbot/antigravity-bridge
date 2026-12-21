import React from "react";
import { Img, staticFile, useCurrentFrame } from "remotion";
import { THEME } from "../theme";
import { ManifestScene, SceneVisual } from "../types";

function talkingPoints(v: SceneVisual): (string | undefined)[] {
  if ("highlights" in v) return [v.badge, ...v.highlights];
  if ("command" in v) return [v.command, ...v.lines, v.callout];
  if ("automatedSteps" in v) return [v.prompt, ...v.automatedSteps, v.footer];
  if ("nodes" in v) return [...v.nodes.map(n => n.label + " · " + n.detail), v.caption];
  if ("rows" in v) return v.rows.map(row => row.join(" · "));
  if ("items" in v) return [v.badge, ...v.items.map(i => i.title + " · " + i.detail)];
  return [...v.takeaways, v.nextEpisode, v.disclaimer];
}

export const ScreenshotScene: React.FC<{ scene: ManifestScene }> = ({ scene }) => {
  const frame = useCurrentFrame();
  const { screenshot, secondaryScreenshot } = scene.visual;
  // Give each portrait the full available height above the progress bar.
  const image = frame < scene.durationInFrames / 2
    ? screenshot ?? secondaryScreenshot
    : secondaryScreenshot ?? screenshot;
  if (!image) return null;

  return (
    <div style={{ height: 1016, display: "flex", alignItems: "center", justifyContent: "space-evenly" }}>
      <div style={{ width: 1130 }}>
        <div style={{ fontSize: 58, fontWeight: 800 }}>{scene.heading}</div>
        <div style={{ fontSize: 34, color: THEME.cyan, margin: "16px 0 36px" }}>
          {scene.subheading}
        </div>
        {talkingPoints(scene.visual).map((point, i) => point && (
          <div key={i} style={{
            fontSize: 32, lineHeight: 1.3, marginTop: 14, padding: "12px 22px",
            background: THEME.bgCard, borderLeft: "5px solid " + THEME.teal,
          }}>
            {point}
          </div>
        ))}
      </div>
      <Img src={staticFile(image.src.replace(/^docs\//, ""))} alt={image.alt}
        style={{ width: 540, height: 980, objectFit: "contain" }} />
    </div>
  );
};
