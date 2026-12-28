import React from "react";
import { Composition } from "remotion";
import ep00Manifest from "../../00-what-is-antigravity-bridge/render_manifest.json";
import ep01Manifest from "../../01-first-setup/render_manifest.json";
import ep02Manifest from "../../02-discover-nearai-models/render_manifest.json";
import ep03Manifest from "../../03-run-models-cli-ide-app/render_manifest.json";
import ep04Manifest from "../../04-delegate-to-specialists/render_manifest.json";
import ep05Manifest from "../../05-recommend-and-benchmark/render_manifest.json";
import ep06Manifest from "../../06-multi-model-code-review/render_manifest.json";
import ep07Manifest from "../../07-break-debugging-loops/render_manifest.json";
import ep08Manifest from "../../08-quotas-and-outages/render_manifest.json";
import ep09Manifest from "../../09-local-and-lan-servers/render_manifest.json";
import ep10Manifest from "../../10-reuse-paid-subscriptions/render_manifest.json";
import ep11Manifest from "../../11-two-layer-dlp/render_manifest.json";
import ep12Manifest from "../../12-private-routing-and-abliterated/render_manifest.json";
import ep13Manifest from "../../13-attestation-and-e2ee/render_manifest.json";
import ep14Manifest from "../../14-vision-search-transcribe/render_manifest.json";
import ep15Manifest from "../../15-budget-and-usage-ledger/render_manifest.json";
import ep16Manifest from "../../16-colab-direct-hf-serving/render_manifest.json";
import ep17Manifest from "../../17-colab-hf-fit-and-mode-a/render_manifest.json";
import ep18Manifest from "../../18-colab-shrink-for-edge/render_manifest.json";
import ep19Manifest from "../../19-colab-lora-finetune/render_manifest.json";
import ep20Manifest from "../../20-colab-gpu-and-scientific-compute/render_manifest.json";
import ep21Manifest from "../../21-outbound-mcp-server/render_manifest.json";
import ep22Manifest from "../../22-probes-and-systems-tests/render_manifest.json";
import ep23Manifest from "../../23-quotas-and-hard-spend-limits/render_manifest.json";
import ep24Manifest from "../../24-clean-swarm-collaboration/render_manifest.json";
import ep25Manifest from "../../25-custom-multi-provider-team/render_manifest.json";
import ep26Manifest from "../../26-lightweight-side-pane-ui/render_manifest.json";
import ep27Manifest from "../../27-mobile-spend-caps-and-grok/render_manifest.json";
import ep28Manifest from "../../28-inspect-data-hops-and-private-delegation/render_manifest.json";
import ep29Manifest from "../../29-validated-teams-and-automated-watchdogs/render_manifest.json";
import ep30Manifest from "../../30-offline-gemma4-litert-and-local-search/render_manifest.json";
import ep31Manifest from "../../31-graduate-colab-models-and-real-evals/render_manifest.json";
import ep32Manifest from "../../32-compat-cloudrun-attest-and-v28/render_manifest.json";
import ep33Manifest from "../../33-pypi-supply-chain-and-nim-v28/render_manifest.json";
import { EpisodeComposition } from "./EpisodeComposition";
import { RenderManifest } from "./types";

const EPISODES: Array<{ id: string; manifest: RenderManifest }> = [
  { id: "Episode00", manifest: ep00Manifest as RenderManifest },
  { id: "Episode01", manifest: ep01Manifest as RenderManifest },
  { id: "Episode02", manifest: ep02Manifest as RenderManifest },
  { id: "Episode03", manifest: ep03Manifest as RenderManifest },
  { id: "Episode04", manifest: ep04Manifest as RenderManifest },
  { id: "Episode05", manifest: ep05Manifest as RenderManifest },
  { id: "Episode06", manifest: ep06Manifest as RenderManifest },
  { id: "Episode07", manifest: ep07Manifest as RenderManifest },
  { id: "Episode08", manifest: ep08Manifest as RenderManifest },
  { id: "Episode09", manifest: ep09Manifest as RenderManifest },
  { id: "Episode10", manifest: ep10Manifest as RenderManifest },
  { id: "Episode11", manifest: ep11Manifest as RenderManifest },
  { id: "Episode12", manifest: ep12Manifest as RenderManifest },
  { id: "Episode13", manifest: ep13Manifest as RenderManifest },
  { id: "Episode14", manifest: ep14Manifest as RenderManifest },
  { id: "Episode15", manifest: ep15Manifest as RenderManifest },
  { id: "Episode16", manifest: ep16Manifest as RenderManifest },
  { id: "Episode17", manifest: ep17Manifest as RenderManifest },
  { id: "Episode18", manifest: ep18Manifest as RenderManifest },
  { id: "Episode19", manifest: ep19Manifest as RenderManifest },
  { id: "Episode20", manifest: ep20Manifest as RenderManifest },
  { id: "Episode21", manifest: ep21Manifest as RenderManifest },
  { id: "Episode22", manifest: ep22Manifest as RenderManifest },
  { id: "Episode23", manifest: ep23Manifest as RenderManifest },
  { id: "Episode24", manifest: ep24Manifest as RenderManifest },
  { id: "Episode25", manifest: ep25Manifest as RenderManifest },
  { id: "Episode26", manifest: ep26Manifest as RenderManifest },
  { id: "Episode27", manifest: ep27Manifest as RenderManifest },
  { id: "Episode28", manifest: ep28Manifest as RenderManifest },
  { id: "Episode29", manifest: ep29Manifest as RenderManifest },
  { id: "Episode30", manifest: ep30Manifest as RenderManifest },
  { id: "Episode31", manifest: ep31Manifest as RenderManifest },
  { id: "Episode32", manifest: ep32Manifest as RenderManifest },
  { id: "Episode33", manifest: ep33Manifest as RenderManifest },
];

export const RemotionRoot: React.FC = () => {
  return (
    <>
      {EPISODES.map(({ id, manifest }) => (
        <Composition
          key={id}
          id={id}
          component={EpisodeComposition}
          durationInFrames={manifest.totalDurationInFrames}
          fps={manifest.fps}
          width={manifest.width}
          height={manifest.height}
          defaultProps={{ manifest }}
        />
      ))}
    </>
  );
};
