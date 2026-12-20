export type Mode = "swarm" | "council";
export interface Settings {
  preset: string;
  panel: string[];
  tee_only: boolean;
  dlp_mode: string;
  budget_target_usd: number | null;
}
export type Selection = Settings & { mode: Mode };
export interface Saved {
  defaults: Record<Mode, Settings>;
  revision: number;
  corrupt?: boolean;
  error?: string;
}
type Field = string | number | null;
export interface Team extends Saved {
  mode: Mode;
  mode_descriptions?: Partial<Record<Mode, string>>;
  sources: { id: string; label: string; auth_kind: string; auth_ready: boolean; auth_label: string }[];
  presets: Record<string, string[]>;
  dlp_modes: string[];
  models: {
    id: string;
    source: string;
    host_label: string;
    auth_ready: boolean;
    auth_label: string;
    council_eligible: boolean;
    provider: Field;
    trust_class: "tee" | "local" | "external";
    tee_eligible: boolean;
    price_tier?: Field;
    prompt_price?: Field;
    completion_price?: Field;
    context_length: Field;
  }[];
}
interface Messages { errors: string[]; warnings: string[] }
export interface Validation extends Messages {
  valid: boolean;
  attachment: Selection | null;
  attachment_label: string;
}
export interface Usage {
  window: string;
  group_by: string;
  peer_labels?: Record<string, string>;
  usage_scope_note?: string;
  groups: Record<string, { count: number; prompt_tokens: number; completion_tokens: number; cost_usd: number }>;
  calls: number;
  tokens: number;
  spend_usd: number;
  estimated_savings_usd: number;
  health: { exists: boolean; corrupt_lines: number; dropped_records: number };
  enforcement_note: string;
}
interface Status { status?: string | null }
export interface Quota {
  captured_at_utc: string;
  antigravity: Status & { groups: {
    name: Field;
    buckets: { id?: Field; window?: Field; remaining_fraction?: number | null }[];
  }[] };
  colab: Status & { balance_cu?: number | null };
  grok: Status;
}
export interface Report extends Messages {
  ready: boolean;
  blocking_issues: string[];
  policy_valid: boolean;
  selected_count: number;
  tee_eligible_count: number;
  checks: { custom_models_sync: Status; ledger?: Status; peers: Record<string, Status> };
}
export interface Evidence {
  ok: boolean;
  verify_crypto: boolean;
  verification_summary: Record<string, Field | boolean>;
}
export interface Open {
  team: Team;
  usage: Usage;
  readiness: Report;
  initial_tab: string;
}
