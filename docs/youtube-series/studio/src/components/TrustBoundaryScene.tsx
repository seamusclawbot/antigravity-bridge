import React from "react";
import { interpolate, useCurrentFrame } from "remotion";
import { THEME } from "../theme";
import { TrustBoundaryVisual } from "../types";

export const TrustBoundaryScene: React.FC<{
  heading: string;
  subheading?: string;
  visual: TrustBoundaryVisual;
}> = ({ heading, subheading, visual }) => {
  const frame = useCurrentFrame();
  const hasBenefit = visual.items.some((item) => item.tone === "benefit");

  return (
    <div style={{ flex: 1, display: "flex", flexDirection: "column", padding: "64px 90px 100px" }}>
      <div style={{ marginBottom: 32 }}>
        <div
          style={{
            display: "inline-block",
            background: hasBenefit ? "rgba(115, 218, 202, 0.12)" : THEME.amberBg,
            border: hasBenefit ? "1px solid rgba(115, 218, 202, 0.45)" : `1px solid ${THEME.amberBorder}`,
            color: hasBenefit ? THEME.teal : THEME.amber,
            padding: "6px 16px",
            borderRadius: 999,
            fontSize: 18,
            fontWeight: 700,
            fontFamily: THEME.fontMono,
            marginBottom: 14,
          }}
        >
          {visual.badge ?? "PRIVACY & COMPUTE HYGIENE"}
        </div>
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
          display: "grid",
          gridTemplateColumns: "1fr 1fr",
          gap: 28,
          alignContent: "center",
        }}
      >
        {visual.items.map((item, idx) => {
          const delay = 10 + idx * 12;
          const op = interpolate(frame, [delay, delay + 12], [0, 1], {
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
          });
          const isBenefit = item.tone === "benefit";
          return (
            <div
              key={idx}
              style={{
                opacity: op,
                background: isBenefit ? "rgba(115, 218, 202, 0.10)" : THEME.amberBg,
                border: isBenefit ? "2px solid rgba(115, 218, 202, 0.45)" : `2px solid ${THEME.amberBorder}`,
                borderRadius: 20,
                padding: 32,
                display: "flex",
                flexDirection: "column",
                gap: 12,
              }}
            >
              <div style={{ fontSize: 27, fontWeight: 800, color: isBenefit ? THEME.teal : THEME.amber }}>
                {isBenefit ? "✓" : "⚠"} {item.title}
              </div>
              <div style={{ fontSize: 23, lineHeight: 1.42, color: THEME.text }}>{item.detail}</div>
            </div>
          );
        })}
      </div>
    </div>
  );
};
