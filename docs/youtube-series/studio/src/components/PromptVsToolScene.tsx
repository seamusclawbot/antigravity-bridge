import React from "react";
import { interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { THEME } from "../theme";
import { PromptVsToolVisual } from "../types";

export const PromptVsToolScene: React.FC<{
  heading: string;
  subheading?: string;
  visual: PromptVsToolVisual;
}> = ({ heading, subheading, visual }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const headerOpacity = interpolate(frame, [0, 12], [0, 1], { extrapolateRight: "clamp" });

  return (
    <div style={{ flex: 1, display: "flex", flexDirection: "column", padding: "64px 90px 100px" }}>
      <div style={{ opacity: headerOpacity, marginBottom: 34 }}>
        <h2 style={{ fontSize: 52, fontWeight: 800, color: THEME.text, margin: "0 0 10px 0" }}>
          {heading}
        </h2>
        {subheading ? (
          <p style={{ fontSize: 26, color: THEME.textMuted, margin: 0 }}>{subheading}</p>
        ) : null}
      </div>

      <div style={{ display: "flex", gap: 36, flex: 1, alignItems: "stretch" }}>
        {/* Left: What the User Actually Prompts */}
        <div
          style={{
            flex: "0 0 42%",
            background: THEME.bgCard,
            border: `2px solid ${THEME.blue}`,
            borderRadius: 22,
            padding: 36,
            display: "flex",
            flexDirection: "column",
            justifyContent: "space-between",
          }}
        >
          <div>
            <div
              style={{
                fontSize: 18,
                fontWeight: 700,
                letterSpacing: 1.4,
                color: THEME.cyan,
                fontFamily: THEME.fontMono,
                marginBottom: 18,
              }}
            >
              WHAT YOU TYPE (1 PROMPT)
            </div>
            <div
              style={{
                background: THEME.bgTerminal,
                border: `1px solid ${THEME.border}`,
                borderRadius: 16,
                padding: 28,
                fontSize: 30,
                lineHeight: 1.42,
                color: THEME.text,
                fontWeight: 500,
              }}
            >
              “{visual.prompt}”
            </div>
          </div>

          <div
            style={{
              marginTop: 24,
              padding: "16px 20px",
              borderRadius: 12,
              background: "rgba(158, 206, 106, 0.10)",
              border: "1px solid rgba(158, 206, 106, 0.35)",
              color: THEME.green,
              fontSize: 22,
              fontWeight: 600,
            }}
          >
            Zero manual tunnel setup, token wiring, or settings JSON edits.
          </div>
        </div>

        {/* Right: Everything agy-bridge Automates */}
        <div
          style={{
            flex: 1,
            background: THEME.bgCard,
            border: `1px solid ${THEME.border}`,
            borderRadius: 22,
            padding: 36,
            display: "flex",
            flexDirection: "column",
          }}
        >
          <div
            style={{
              fontSize: 18,
              fontWeight: 700,
              letterSpacing: 1.4,
              color: THEME.purple,
              fontFamily: THEME.fontMono,
              marginBottom: 20,
            }}
          >
            WHAT AGY-BRIDGE AUTOMATES FOR YOU
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 16, flex: 1, justifyContent: "center" }}>
            {visual.automatedSteps.map((step, idx) => {
              const delay = 14 + idx * 14;
              const s = spring({ frame: Math.max(0, frame - delay), fps, config: { damping: 18 } });
              const op = interpolate(frame, [delay, delay + 12], [0, 1], {
                extrapolateLeft: "clamp",
                extrapolateRight: "clamp",
              });
              return (
                <div
                  key={idx}
                  style={{
                    opacity: op,
                    transform: `translateX(${interpolate(s, [0, 1], [18, 0])}px)`,
                    display: "flex",
                    alignItems: "flex-start",
                    gap: 16,
                    background: THEME.bgElevated,
                    border: `1px solid ${THEME.border}`,
                    borderRadius: 14,
                    padding: "16px 20px",
                  }}
                >
                  <span
                    style={{
                      color: THEME.teal,
                      fontWeight: 800,
                      fontSize: 24,
                      fontFamily: THEME.fontMono,
                      lineHeight: 1.25,
                    }}
                  >
                    ✓
                  </span>
                  <span style={{ fontSize: 24, lineHeight: 1.32, color: THEME.text }}>{step}</span>
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
};
