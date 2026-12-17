import React from "react";
import { interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { THEME } from "../theme";
import { TitleVisual } from "../types";

export const TitleScene: React.FC<{
  heading: string;
  subheading?: string;
  visual: TitleVisual;
  seriesName: string;
}> = ({ heading, subheading, visual, seriesName }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const titleEnter = spring({ frame, fps, config: { damping: 16 } });
  const opacity = interpolate(frame, [0, 15], [0, 1], { extrapolateRight: "clamp" });

  return (
    <div
      style={{
        flex: 1,
        display: "flex",
        flexDirection: "column",
        justifyContent: "center",
        padding: "80px 110px",
        opacity,
        transform: `translateY(${interpolate(titleEnter, [0, 1], [24, 0])}px)`,
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: 16, marginBottom: 28 }}>
        <div
          style={{
            background: "rgba(122, 162, 247, 0.16)",
            border: `1px solid ${THEME.blue}`,
            color: THEME.cyan,
            padding: "8px 18px",
            borderRadius: 999,
            fontSize: 20,
            fontWeight: 700,
            letterSpacing: 1.5,
            fontFamily: THEME.fontMono,
          }}
        >
          {visual.badge}
        </div>
        <div
          style={{
            background: THEME.bgElevated,
            border: `1px solid ${THEME.border}`,
            color: THEME.textMuted,
            padding: "8px 16px",
            borderRadius: 999,
            fontSize: 19,
            fontFamily: THEME.fontMono,
          }}
        >
          {seriesName}
        </div>
      </div>

      <h1
        style={{
          fontSize: 74,
          lineHeight: 1.08,
          fontWeight: 800,
          color: THEME.text,
          margin: "0 0 22px 0",
          letterSpacing: -1.2,
          maxWidth: 1500,
        }}
      >
        {heading}
      </h1>

      {subheading ? (
        <p
          style={{
            fontSize: 34,
            lineHeight: 1.35,
            color: THEME.textMuted,
            margin: "0 0 46px 0",
            maxWidth: 1350,
          }}
        >
          {subheading}
        </p>
      ) : null}

      <div style={{ display: "flex", flexWrap: "wrap", gap: 20 }}>
        {visual.highlights.map((item, idx) => {
          const itemDelay = 12 + idx * 10;
          const itemOpacity = interpolate(frame, [itemDelay, itemDelay + 14], [0, 1], {
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
          });
          return (
            <div
              key={idx}
              style={{
                opacity: itemOpacity,
                background: THEME.bgCard,
                border: `1px solid ${THEME.borderAccent}`,
                borderRadius: 16,
                padding: "20px 26px",
                fontSize: 25,
                color: THEME.teal,
                fontWeight: 600,
                maxWidth: 500,
              }}
            >
              ◆ {item}
            </div>
          );
        })}
      </div>
    </div>
  );
};
