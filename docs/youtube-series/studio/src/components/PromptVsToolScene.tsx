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
    <div style={{ flex: 1, display: "flex", flexDirection: "column", padding: "56px 90px 96px" }}>
      <div style={{ opacity: headerOpacity, marginBottom: 28 }}>
        <h2 style={{ fontSize: 46, fontWeight: 800, color: THEME.text, margin: "0 0 8px 0" }}>
          {heading}
        </h2>
        {subheading ? (
          <p style={{ fontSize: 23, color: THEME.textMuted, margin: 0 }}>{subheading}</p>
        ) : null}
      </div>

      <div style={{ display: "flex", gap: 32, flex: 1, alignItems: "stretch" }}>
        {/* Left: What the User Actually Prompts */}
        <div
          style={{
            flex: "0 0 50%",
            background: THEME.bgCard,
            border: `2px solid ${THEME.cyan}`,
            boxShadow: "0 12px 36px rgba(122, 162, 247, 0.18)",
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
                border: `1px solid ${THEME.borderAccent}`,
                borderRadius: 16,
                padding: 30,
                fontSize: 40,
                lineHeight: 1.28,
                color: THEME.text,
                fontWeight: 700,
              }}
            >
              “{visual.prompt}”
            </div>
          </div>

          <div
            style={{
              marginTop: 22,
              padding: "16px 20px",
              borderRadius: 12,
              background: "rgba(158, 206, 106, 0.10)",
              border: "1px solid rgba(158, 206, 106, 0.35)",
              color: THEME.green,
              fontSize: 21,
              fontWeight: 600,
            }}
          >
            {visual.footer ?? "Zero manual setup scripts or boilerplate wiring required."}
          </div>
        </div>

        {/* Right: Everything agy-bridge Automates */}
        <div
          style={{
            flex: 1,
            background: THEME.bgCard,
            border: `1px solid ${THEME.border}`,
            borderRadius: 22,
            padding: 30,
            display: "flex",
            flexDirection: "column",
          }}
        >
          <div
            style={{
              fontSize: 17,
              fontWeight: 700,
              letterSpacing: 1.4,
              color: THEME.purple,
              fontFamily: THEME.fontMono,
              marginBottom: 16,
            }}
          >
            WHAT AGY-BRIDGE AUTOMATES FOR YOU
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 12, flex: 1, justifyContent: "center" }}>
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
                    gap: 14,
                    background: THEME.bgElevated,
                    border: `1px solid ${THEME.border}`,
                    borderRadius: 12,
                    padding: "14px 18px",
                  }}
                >
                  <span
                    style={{
                      color: THEME.teal,
                      fontWeight: 800,
                      fontSize: 21,
                      fontFamily: THEME.fontMono,
                      lineHeight: 1.25,
                    }}
                  >
                    ✓
                  </span>
                  <span style={{ fontSize: 21, lineHeight: 1.32, color: THEME.textMuted }}>{step}</span>
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
};
