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
}

export interface ArchitectureNode {
  label: string;
  detail: string;
}

export interface ArchitectureVisual {
  nodes: ArchitectureNode[];
  caption?: string;
}

export interface TerminalVisual {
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
}

export interface TrustBoundaryVisual {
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
  visual: SceneVisual;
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
