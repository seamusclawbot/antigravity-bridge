import React from "react";
import { interpolate, useCurrentFrame } from "remotion";
import { THEME } from "../theme";
import { ComparisonVisual } from "../types";

export const ComparisonScene: React.FC<{
  heading: string;
  subheading?: string;
  visual: ComparisonVisual;
}> = ({ heading, subheading, visual }) => {
  const frame = useCurrentFrame();
  const isDense = visual.rows.length >= 6;

  return (
    <div style={{ flex: 1, display: "flex", flexDirection: "column", padding: "64px 90px 100px" }}>
      <div style={{ marginBottom: 32 }}>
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
          background: THEME.bgCard,
          border: `1px solid ${THEME.border}`,
          borderRadius: 22,
          overflow: "hidden",
          display: "flex",
          flexDirection: "column",
        }}
      >
        {/* Header Row */}
        <div
          style={{
            display: "grid",
            gridTemplateColumns: `280px repeat(${visual.columns.length}, 1fr)`,
            background: THEME.bgElevated,
            borderBottom: `2px solid ${THEME.borderAccent}`,
            padding: "22px 28px",
            gap: 24,
          }}
        >
          <div style={{ fontSize: 22, fontWeight: 700, color: THEME.textDim, fontFamily: THEME.fontMono }}>
            DIMENSION
          </div>
          {visual.columns.map((col, idx) => (
            <div
              key={idx}
              style={{
                fontSize: 26,
                fontWeight: 800,
                color: idx === 0 ? THEME.teal : THEME.cyan,
              }}
            >
              {col}
            </div>
          ))}
        </div>

        {/* Body Rows */}
        <div style={{ display: "flex", flexDirection: "column", flex: 1, justifyContent: "space-evenly" }}>
          {visual.rows.map((row, rIdx) => {
            const delay = 10 + rIdx * 10;
            const op = interpolate(frame, [delay, delay + 12], [0, 1], {
              extrapolateLeft: "clamp",
              extrapolateRight: "clamp",
            });
            return (
              <div
                key={rIdx}
                style={{
                  opacity: op,
                  display: "grid",
                  gridTemplateColumns: `280px repeat(${visual.columns.length}, 1fr)`,
                  padding: isDense ? "14px 28px" : "20px 28px",
                  gap: 24,
                  borderBottom: rIdx < visual.rows.length - 1 ? `1px solid ${THEME.border}` : "none",
                  alignItems: "center",
                }}
              >
                <div style={{ fontSize: isDense ? 21 : 23, fontWeight: 700, color: THEME.purple }}>{row[0]}</div>
                {row.slice(1).map((cell, cIdx) => (
                  <div key={cIdx} style={{ fontSize: isDense ? 21 : 23, lineHeight: 1.38, color: THEME.text }}>
                    {cell}
                  </div>
                ))}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
};
