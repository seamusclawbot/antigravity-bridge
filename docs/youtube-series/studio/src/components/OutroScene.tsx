import React from "react";
import { interpolate, useCurrentFrame } from "remotion";
import { THEME } from "../theme";
import { OutroVisual } from "../types";

export const OutroScene: React.FC<{
  heading: string;
  subheading?: string;
  repoUrl: string;
  visual: OutroVisual;
}> = ({ heading, subheading, repoUrl, visual }) => {
  const frame = useCurrentFrame();

  return (
    <div
      style={{
        flex: 1,
        display: "flex",
        flexDirection: "column",
        justifyContent: "space-between",
        padding: "70px 100px 100px",
      }}
    >
      <div>
        <h2 style={{ fontSize: 56, fontWeight: 800, color: THEME.text, margin: "0 0 12px 0" }}>
          {heading}
        </h2>
        {subheading ? (
          <p style={{ fontSize: 28, color: THEME.textMuted, margin: 0 }}>{subheading}</p>
        ) : null}
      </div>

      <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
        {visual.takeaways.map((t, idx) => {
          const delay = 8 + idx * 12;
          const op = interpolate(frame, [delay, delay + 12], [0, 1], {
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
          });
          return (
            <div
              key={idx}
              style={{
                opacity: op,
                background: THEME.bgCard,
                border: `1px solid ${THEME.borderAccent}`,
                borderRadius: 16,
                padding: "20px 28px",
                fontSize: 27,
                color: THEME.text,
              }}
            >
              <span style={{ color: THEME.teal, fontWeight: 800, marginRight: 14 }}>→</span>
              {t}
            </div>
          );
        })}
      </div>

      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          background: THEME.bgElevated,
          border: `1px solid ${THEME.border}`,
          borderRadius: 18,
          padding: "24px 32px",
        }}
      >
        <div>
          <div style={{ fontSize: 24, fontWeight: 700, color: THEME.cyan, fontFamily: THEME.fontMono }}>
            {repoUrl}
          </div>
          <div style={{ fontSize: 20, color: THEME.textMuted, marginTop: 6 }}>{visual.disclaimer}</div>
        </div>
        <div
          style={{
            background: "rgba(187, 154, 247, 0.14)",
            border: `1px solid ${THEME.purple}`,
            color: THEME.purple,
            borderRadius: 14,
            padding: "14px 22px",
            fontSize: 21,
            fontWeight: 700,
            maxWidth: 560,
          }}
        >
          Up Next: {visual.nextEpisode}
        </div>
      </div>
    </div>
  );
};
