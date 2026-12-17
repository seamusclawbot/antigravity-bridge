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
  const hasPrompt = Boolean(visual.prompt && visual.prompt.trim().length > 0);

  return (
    <div style={{ flex: 1, display: "flex", flexDirection: "column", padding: "52px 90px 92px" }}>
      <div style={{ marginBottom: 18 }}>
        <h2 style={{ fontSize: 44, fontWeight: 800, color: THEME.text, margin: "0 0 8px 0" }}>
          {heading}
        </h2>
        {!hasPrompt && subheading ? (
          <p style={{ fontSize: 22, color: THEME.textMuted, margin: 0 }}>{subheading}</p>
        ) : null}
      </div>

      {hasPrompt ? (
        <div
          style={{
            background: THEME.bgCard,
            border: `2px solid ${THEME.cyan}`,
            boxShadow: "0 12px 36px rgba(122, 162, 247, 0.20)",
            borderRadius: 18,
            padding: "24px 32px",
            marginBottom: 22,
          }}
        >
          <div
            style={{
              fontSize: 16,
              fontWeight: 700,
              letterSpacing: 1.4,
              color: THEME.cyan,
              fontFamily: THEME.fontMono,
              marginBottom: 10,
            }}
          >
            WHAT YOU TYPE IN ANTIGRAVITY
          </div>
          <div
            style={{
              fontSize: 38,
              fontWeight: 700,
              lineHeight: 1.28,
              color: THEME.text,
            }}
          >
            “{visual.prompt}”
          </div>
        </div>
      ) : null}

      <div
        style={{
          flex: 1,
          background: THEME.bgTerminal,
          border: `1px solid ${THEME.borderAccent}`,
          borderRadius: 18,
          overflow: "hidden",
          display: "flex",
          flexDirection: "column",
          boxShadow: "0 18px 44px rgba(0, 0, 0, 0.35)",
        }}
      >
        {/* Window Chrome */}
        <div
          style={{
            background: THEME.bgCard,
            borderBottom: `1px solid ${THEME.border}`,
            padding: "11px 22px",
            display: "flex",
            alignItems: "center",
            gap: 9,
          }}
        >
          <span style={{ width: 12, height: 12, borderRadius: 6, background: THEME.red, display: "inline-block" }} />
          <span style={{ width: 12, height: 12, borderRadius: 6, background: THEME.amber, display: "inline-block" }} />
          <span style={{ width: 12, height: 12, borderRadius: 6, background: THEME.green, display: "inline-block" }} />
          <span style={{ marginLeft: 12, fontFamily: THEME.fontMono, fontSize: 16, color: THEME.textDim }}>
            behind the scenes — automated by antigravity-bridge
          </span>
        </div>

        {/* Terminal Body */}
        <div style={{ padding: "20px 28px", fontFamily: THEME.fontMono, flex: 1 }}>
          <div style={{ fontSize: 20, color: THEME.teal, marginBottom: 14, lineHeight: 1.35 }}>
            <span style={{ color: THEME.blue }}>$ </span>
            {visual.command}
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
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
                    fontSize: 18,
                    lineHeight: 1.35,
                    color: line.startsWith("#") || line.startsWith("Note") ? THEME.amber : THEME.textMuted,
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
            marginTop: 14,
            padding: "12px 20px",
            borderRadius: 12,
            background: "rgba(125, 207, 255, 0.10)",
            border: `1px solid ${THEME.cyan}`,
            color: THEME.cyan,
            fontSize: 20,
            fontWeight: 600,
          }}
        >
          {visual.callout}
        </div>
      ) : null}
    </div>
  );
};
