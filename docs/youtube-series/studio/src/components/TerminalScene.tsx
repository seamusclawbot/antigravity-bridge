import React from "react";
import { interpolate, useCurrentFrame } from "remotion";
import { THEME } from "../theme";
import { TerminalVisual } from "../types";

export const TerminalScene: React.FC<{
  heading: string;
  subheading?: string;
  visual: TerminalVisual;
}> = ({ heading, subheading, visual }) => {
  const frame = useCurrentFrame();

  return (
    <div style={{ flex: 1, display: "flex", flexDirection: "column", padding: "64px 90px 100px" }}>
      <div style={{ marginBottom: 30 }}>
        <h2 style={{ fontSize: 52, fontWeight: 800, color: THEME.text, margin: "0 0 10px 0" }}>
          {heading}
        </h2>
        {subheading ? (
          <p style={{ fontSize: 26, color: THEME.textMuted, margin: 0 }}>{subheading}</p>
        ) : null}
      </div>

      <div
        style={{
          flex: 1,
          background: THEME.bgTerminal,
          border: `1px solid ${THEME.borderAccent}`,
          borderRadius: 20,
          overflow: "hidden",
          display: "flex",
          flexDirection: "column",
          boxShadow: "0 24px 60px rgba(0, 0, 0, 0.45)",
        }}
      >
        {/* Window Chrome */}
        <div
          style={{
            background: THEME.bgCard,
            borderBottom: `1px solid ${THEME.border}`,
            padding: "14px 24px",
            display: "flex",
            alignItems: "center",
            gap: 10,
          }}
        >
          <span style={{ width: 14, height: 14, borderRadius: 7, background: THEME.red, display: "inline-block" }} />
          <span style={{ width: 14, height: 14, borderRadius: 7, background: THEME.amber, display: "inline-block" }} />
          <span style={{ width: 14, height: 14, borderRadius: 7, background: THEME.green, display: "inline-block" }} />
          <span style={{ marginLeft: 14, fontFamily: THEME.fontMono, fontSize: 18, color: THEME.textMuted }}>
            antigravity-bridge — zsh
          </span>
        </div>

        {/* Terminal Body */}
        <div style={{ padding: "32px 38px", fontFamily: THEME.fontMono, flex: 1 }}>
          <div style={{ fontSize: 27, color: THEME.green, marginBottom: 24, lineHeight: 1.4 }}>
            <span style={{ color: THEME.blue }}>$ </span>
            {visual.command}
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            {visual.lines.map((line, idx) => {
              const delay = 10 + idx * 8;
              const op = interpolate(frame, [delay, delay + 10], [0, 1], {
                extrapolateLeft: "clamp",
                extrapolateRight: "clamp",
              });
              return (
                <div
                  key={idx}
                  style={{
                    opacity: op,
                    fontSize: 24,
                    lineHeight: 1.4,
                    color: line.startsWith("#") || line.startsWith("Note") ? THEME.amber : THEME.text,
                    whiteSpace: "pre-wrap",
                  }}
                >
                  {line}
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {visual.callout ? (
        <div
          style={{
            marginTop: 22,
            padding: "16px 24px",
            borderRadius: 14,
            background: "rgba(125, 207, 255, 0.10)",
            border: `1px solid ${THEME.cyan}`,
            color: THEME.cyan,
            fontSize: 24,
            fontWeight: 600,
          }}
        >
          {visual.callout}
        </div>
      ) : null}
    </div>
  );
};
