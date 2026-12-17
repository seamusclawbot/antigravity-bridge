import React from "react";
import { interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { THEME } from "../theme";
import { ArchitectureVisual } from "../types";

export const ArchitectureScene: React.FC<{
  heading: string;
  subheading?: string;
  visual: ArchitectureVisual;
}> = ({ heading, subheading, visual }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const boxStyle = (accent: string, delay: number): React.CSSProperties => {
    const p = spring({ frame: Math.max(0, frame - delay), fps, config: { damping: 16 } });
    return {
      opacity: interpolate(frame, [delay, delay + 14], [0, 1], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
      }),
      transform: `scale(${interpolate(p, [0, 1], [0.94, 1])})`,
      background: THEME.bgCard,
      border: `2px solid ${accent}`,
      borderRadius: 22,
      padding: "36px 32px",
      minHeight: 230,
      display: "flex",
      flexDirection: "column",
      justifyContent: "center",
    };
  };

  if (visual.nodes.length === 3) {
    const [n0, n1, n2] = visual.nodes;
    const arrowStyle = (delay: number): React.CSSProperties => ({
      textAlign: "center",
      fontSize: 42,
      color: THEME.cyan,
      fontFamily: THEME.fontMono,
      opacity: interpolate(frame, [delay, delay + 12], [0, 1], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
      }),
    });

    return (
      <div style={{ flex: 1, display: "flex", flexDirection: "column", padding: "64px 90px 100px" }}>
        <div style={{ marginBottom: 42 }}>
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
            gridTemplateColumns: "1fr 90px 1.15fr 90px 1fr",
            alignItems: "center",
          }}
        >
          <div style={boxStyle(THEME.blue, 6)}>
            <div style={{ fontSize: 17, color: THEME.cyan, fontFamily: THEME.fontMono, marginBottom: 12 }}>
              {n0.tag ?? "YOUR WORKSPACE"}
            </div>
            <div style={{ fontSize: 36, fontWeight: 800, color: THEME.text, marginBottom: 12 }}>
              {n0.label}
            </div>
            <div style={{ fontSize: 24, color: THEME.textMuted, lineHeight: 1.4 }}>{n0.detail}</div>
          </div>

          <div style={arrowStyle(14)}>──▶</div>

          <div style={boxStyle(THEME.purple, 20)}>
            <div style={{ fontSize: 17, color: THEME.purple, fontFamily: THEME.fontMono, marginBottom: 12 }}>
              {n1.tag ?? "HANDLED AUTOMATICALLY"}
            </div>
            <div style={{ fontSize: 36, fontWeight: 800, color: THEME.text, marginBottom: 12 }}>
              {n1.label}
            </div>
            <div style={{ fontSize: 24, color: THEME.textMuted, lineHeight: 1.4 }}>{n1.detail}</div>
          </div>

          <div style={arrowStyle(28)}>──▶</div>

          <div style={boxStyle(THEME.teal, 34)}>
            <div style={{ fontSize: 17, color: THEME.teal, fontFamily: THEME.fontMono, marginBottom: 12 }}>
              {n2.tag ?? "ISOLATED EPHEMERAL GPU"}
            </div>
            <div style={{ fontSize: 36, fontWeight: 800, color: THEME.text, marginBottom: 12 }}>
              {n2.label}
            </div>
            <div style={{ fontSize: 24, color: THEME.textMuted, lineHeight: 1.4 }}>{n2.detail}</div>
          </div>
        </div>

        {visual.caption ? (
          <div
            style={{
              marginTop: 26,
              padding: "18px 26px",
              borderRadius: 14,
              background: THEME.bgElevated,
              border: `1px solid ${THEME.border}`,
              fontSize: 24,
              color: THEME.cyan,
              textAlign: "center",
            }}
          >
            {visual.caption}
          </div>
        ) : null}
      </div>
    );
  }

  const agyNode = visual.nodes[0] ?? { label: "Antigravity", detail: "CLI · IDE · App" };
  const proxyNode = visual.nodes[1] ?? { label: "GatewayProxy", detail: "Loopback Auth + Sync" };
  const nearNode = visual.nodes[2] ?? { label: "NEAR AI Cloud", detail: "Catalog & TEE" };
  const colabNode = visual.nodes[3] ?? { label: "Colab GPU Adjunct", detail: "HF vLLM / llama-server" };

  return (
    <div style={{ flex: 1, display: "flex", flexDirection: "column", padding: "64px 90px 100px" }}>
      <div style={{ marginBottom: 36 }}>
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
          gridTemplateColumns: "1fr 90px 1.1fr 90px 1.25fr",
          alignItems: "center",
          gap: 0,
        }}
      >
        <div style={boxStyle(THEME.blue, 6)}>
          <div style={{ fontSize: 16, color: THEME.cyan, fontFamily: THEME.fontMono, marginBottom: 10 }}>
            WORKSPACE
          </div>
          <div style={{ fontSize: 34, fontWeight: 800, color: THEME.text, marginBottom: 10 }}>
            {agyNode.label}
          </div>
          <div style={{ fontSize: 23, color: THEME.textMuted, lineHeight: 1.35 }}>{agyNode.detail}</div>
        </div>

        <div style={{ textAlign: "center", fontSize: 42, color: THEME.blue, fontFamily: THEME.fontMono }}>
          ──▶
        </div>

        <div style={boxStyle(THEME.purple, 18)}>
          <div style={{ fontSize: 16, color: THEME.purple, fontFamily: THEME.fontMono, marginBottom: 10 }}>
            LOCAL LOOPBACK BRIDGE
          </div>
          <div style={{ fontSize: 34, fontWeight: 800, color: THEME.text, marginBottom: 10 }}>
            {proxyNode.label}
          </div>
          <div style={{ fontSize: 23, color: THEME.textMuted, lineHeight: 1.35 }}>{proxyNode.detail}</div>
        </div>

        <div
          style={{
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "space-around",
            height: 360,
            fontSize: 34,
            color: THEME.teal,
            fontFamily: THEME.fontMono,
          }}
        >
          <span>↗</span>
          <span>↘</span>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 30 }}>
          <div style={boxStyle(THEME.teal, 30)}>
            <div style={{ fontSize: 16, color: THEME.teal, fontFamily: THEME.fontMono, marginBottom: 8 }}>
              PRIMARY CATALOG
            </div>
            <div style={{ fontSize: 32, fontWeight: 800, color: THEME.text, marginBottom: 8 }}>
              {nearNode.label}
            </div>
            <div style={{ fontSize: 22, color: THEME.textMuted, lineHeight: 1.35 }}>{nearNode.detail}</div>
          </div>

          <div style={boxStyle(THEME.amber, 42)}>
            <div style={{ fontSize: 16, color: THEME.amber, fontFamily: THEME.fontMono, marginBottom: 8 }}>
              DIRECT HF ADJUNCT (NON-TEE)
            </div>
            <div style={{ fontSize: 32, fontWeight: 800, color: THEME.text, marginBottom: 8 }}>
              {colabNode.label}
            </div>
            <div style={{ fontSize: 22, color: THEME.textMuted, lineHeight: 1.35 }}>{colabNode.detail}</div>
          </div>
        </div>
      </div>

      {visual.caption ? (
        <div
          style={{
            marginTop: 24,
            padding: "18px 26px",
            borderRadius: 14,
            background: THEME.bgElevated,
            border: `1px solid ${THEME.border}`,
            fontSize: 24,
            color: THEME.cyan,
            textAlign: "center",
          }}
        >
          {visual.caption}
        </div>
      ) : null}
    </div>
  );
};
