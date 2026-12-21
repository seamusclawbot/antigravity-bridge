export type SceneType =
  | "title"
  | "prompt_vs_tool"
  | "architecture"
  | "terminal"
  | "comparison"
  | "trust_boundary"
  | "outro";

export interface TitleVisual {
  badge: string;
  highlights: string[];
}

export interface PromptVsToolVisual {
  prompt: string;
  automatedSteps: string[];
  footer?: string;
}

export interface ArchitectureNode {
  label: string;
  detail: string;
  tag?: string;
}

export interface ArchitectureVisual {
  nodes: ArchitectureNode[];
  caption?: string;
}

export interface TerminalVisual {
  prompt?: string;
  command: string;
  lines: string[];
  callout?: string;
}

export interface ComparisonVisual {
  columns: string[];
  rows: string[][];
}

export interface TrustBoundaryItem {
  title: string;
  detail: string;
  tone?: "benefit" | "caution";
}

export interface TrustBoundaryVisual {
  badge?: string;
  items: TrustBoundaryItem[];
}

export interface OutroVisual {
  takeaways: string[];
  nextEpisode: string;
  disclaimer: string;
}

export type SceneVisual =
  | TitleVisual
  | PromptVsToolVisual
  | ArchitectureVisual
  | TerminalVisual
  | ComparisonVisual
  | TrustBoundaryVisual
  | OutroVisual;

export interface Screenshot {
  src: string;
  alt: string;
  caption?: string;
}

export interface ManifestScene {
  id: string;
  chapter: string;
  type: SceneType;
  heading: string;
  subheading?: string;
  narration: string;
  audioFile: string;
  durationSec: number;
  durationInFrames: number;
  visual: SceneVisual & { screenshot?: Screenshot; secondaryScreenshot?: Screenshot };
}

export interface RenderManifest {
  episodeNumber: string;
  title: string;
  subtitle: string;
  seriesName: string;
  repoUrl: string;
  fps: number;
  width: number;
  height: number;
  totalDurationInFrames: number;
  scenes: ManifestScene[];
}
