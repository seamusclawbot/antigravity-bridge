# Empirical Cross-Provider Benchmarking & Model/Team Evals · UC18

## Developer Problem & Why It Matters

Static leaderboards and synthetic token-price tables rarely tell you which model—or multi-model team—actually completes *your* engineering tasks reliably and cheaply inside Antigravity. `UC18` separates fast **Tier 1 transport qualification** from **Tier 2 empirical cost-per-successful-task evaluations**, logs sanitized local evaluation history for `pro recommend`, integrates cleanly with Cloud Harbor and OpenTelemetry traces, and wires NVIDIA NIM (`connect nim`) as a strictly non-TEE, rate-limited prototyping tier whose unknown trial pricing is never coerced to `$0.00`.

## Prompt vs. Automated Work Quick Reference

| What the user actually prompts (1–2 lines) | Everything `agy-bridge` automates behind the scenes (so the user doesn't have to) |
|---|---|
| Check which models qualify for agentic tool-calling tasks before benchmarking. | Runs `eval qualify` to separate transport support (tool calling, structured JSON, streaming, context window) from empirical scoring, flags `nim` as `prototyping_only` (`~40 RPM`), and classifies canonical `TrustDescriptor` tiers. |
| Compare a single model against a planner/coder/reviewer team on cost per successful task. | Runs `eval run` with a mandatory `--sandbox-mode`, computes honest `cost_per_successful_task_usd` (never coercing unknown/trial pricing to `$0.00`), attributes per-role tokens/costs, enforces NIM `max_workers=1`, and flags `non_equivalent_comparison` when prompt profiles or sandboxes differ. |
| Export sanitized tasks to Cloud Harbor or ingest OpenTelemetry eval spans. | `eval export-harbor` scans every string field with Layer A `scan_text_for_secrets` (fail closed), adds the explicit GCS disclosure notice, and writes `0600` JSON; `eval ingest-otel` normalizes OTel JSON spans into canonical ranked records. |
| Keep local empirical rankings and inform `pro recommend` without promoting prototyping tiers. | Appends secret-free summary metrics (no raw prompts) under an `fcntl.flock`-locked `0600` `eval_history.jsonl`, ranks by pass rate → cost/task → p50 TTFT, excludes `prototyping_only` (NIM) from production defaults, and lets you inspect or purge history anytime. |

## Sub-Flows

### UC18.1 · Tier 1 Qualification & NVIDIA NIM Prototyping Guard (`eval qualify`, `connect nim`)

**What the user actually prompts (1–2 lines)**

> Qualify my candidate models for agentic tasks and try an NVIDIA NIM prototyping endpoint safely.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`eval qualify` checks tool-calling, structured JSON, streaming, and minimum context thresholds before spending evaluation tokens. Models failing tool calling are excluded from agentic task classes with explicit reasons. NVIDIA NIM (`https://integrate.api.nvidia.com/v1`, `NVIDIA_API_KEY`) is registered on the shared provider descriptor registry with `tee_capable = False`, `pricing_source = "unknown"` (`"unknown_rate_limited_trial"`), `NIM_MAX_RPM = 40`, and `prototyping_only = True`. `connect nim` emits non-TEE/rate-limit/DLP warnings and flags keys missing the `nvapi-` prefix without echoing key contents.

```sh
agy-bridge eval qualify --offline --json
agy-bridge eval qualify --candidates nearai:deepseek-ai/DeepSeek-V4.1-Flash-1017,nim:nvidia/nemotron-3.5-super-vl-120b-a12b --task-class agentic --json
agy-bridge connect nim --model nvidia/nemotron-3.5-super-vl-120b-a12b --dlp redact --dry-run --json
```

### UC18.2 · Tier 2 Cost-per-Successful-Task & Team Evals (`eval run`)

**What the user actually prompts (1–2 lines)**

> Benchmark my solo local model against a three-role hybrid team and show honest cost per successful task.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`eval run` requires an explicit `--sandbox-mode` (`disposable_tempdir`, `worktree_only`, or `external_harbor`) and exits `2` if missing or set to `none`. It refuses `max_workers > 1` when any candidate or team role uses `nim` (`NIM_MAX_RPM = 40`). It attributes tokens and measured costs per role (`planner`, `coder`, `reviewer`), returns `cost_per_successful_task_usd = None` (`pricing_incomplete = True`) whenever any billed hop lacks catalog pricing or zero tasks pass, explicitly marks local hardware `free_local`, and flags `non_equivalent_comparison = True` when `prompt_profile` (`full` vs. `lightweight`) or `sandbox_mode` differs across candidates.

```sh
agy-bridge eval run \
  --candidates ./candidates.json \
  --tasks ./tasks.json \
  --sandbox-mode disposable_tempdir \
  --record-history \
  --out ./out/eval-report.json \
  --json
```

### UC18.3 · Sanitized Cloud Harbor Export (`eval export-harbor`)

**What the user actually prompts (1–2 lines)**

> Export these sanitized evaluation tasks as a Cloud Harbor bundle.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`eval export-harbor` walks every string field in every task and runs Layer A `scan_text_for_secrets`. On any match, it fails closed (exit `2`) without creating the output file and without echoing the secret. Clean bundles are written atomically (`mode=0o600`) with `harbor_spec_version` and an explicit `gcs_disclosure_notice` stating that Cloud Harbor exports trajectories, prompts, and logs to Google Cloud Storage (GCS).

```sh
agy-bridge eval export-harbor --tasks ./tasks.json --out ./out/harbor-bundle.json --json
```

### UC18.4 · OpenTelemetry Span Ingestion (`eval ingest-otel`)

**What the user actually prompts (1–2 lines)**

> Turn this OpenTelemetry eval trace into a canonical model ranking.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`eval ingest-otel` parses OTLP `resourceSpans` JSON or flat span lists (reading `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `agy.task.passed`, `agy.ttft_ms`, and `duration_ms`), applies the same honest-pricing rules and NIM prototyping flags, and emits ranked canonical records. Add `--record-history` to append sanitized summaries to local eval history.

```sh
agy-bridge eval ingest-otel --input ./otel-trace.json --record-history --json
```

### UC18.5 · Local Eval History & `pro recommend` Learning Loop (`eval rank`, `eval history`)

**What the user actually prompts (1–2 lines)**

> Rank my recorded evaluation history for TEE-eligible models and purge stale entries when I'm done.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`eval_history.jsonl` stores only allowlisted summary metrics (zero raw prompts, responses, or secrets), protected with `fcntl.flock`, `0o600` permissions, and symlink rejection. `eval rank` sorts by `(pass_rate desc, cost_per_successful_task_usd asc with None last, ttft_ms_p50 asc)` and excludes `prototyping_only` entries (including NVIDIA NIM) by default unless `--include-prototyping` is passed. `pro recommend` consults this history automatically alongside `benchmark_matrix.json`, respecting `tee_only` for `privacy`/`security` domains while never promoting prototyping tiers into production defaults.

```sh
agy-bridge eval rank --task-class agentic --tee-only --json
agy-bridge eval history --action show --limit 20 --json
agy-bridge eval history --action purge --json
agy-bridge pro recommend "code review this pull request" --json
```

## Prerequisites

Complete [initial setup](11-onboarding-and-diagnostics.md). `eval qualify --offline`, `eval run` (with embedded `task_results`), `eval rank`, `eval export-harbor`, `eval ingest-otel`, and `eval history` run 100% locally with Python 3.10+ stdlib only (zero added runtime dependencies). Connecting live to NVIDIA NIM requires `NVIDIA_API_KEY` (expected `nvapi-` prefix).

## Trust, Privacy & Cost

- **Honest pricing invariant:** Unknown, subscription, or trial pricing (including NVIDIA NIM) is **never** coerced to `$0.00`. Results report `pricing_status = "unknown_rate_limited_trial"` (or `"unknown"`), `pricing_incomplete = True`, and `cost_per_successful_task_usd = None`. Only user-operated local hardware sets `pricing_status = "free_local"`.
- **NVIDIA NIM prototyping guard:** External, **non-TEE** (`tee_capable = False`), sanitized/public inputs only, client-side `NIM_MAX_RPM = 40` (`max_workers = 1` enforced in `eval run`), excluded from automatic production default recommendations.
- **Mandatory sandbox:** `eval run` rejects missing or `none` sandbox modes (valid values: `disposable_tempdir`, `worktree_only`, `external_harbor`).
- **Cloud Harbor GCS disclosure:** Cloud Harbor exports trajectories, prompts, and logs to Google Cloud Storage. `export-harbor` enforces fail-closed Layer A secret scanning locally before writing the bundle.
- **Zero-prompt local history:** `eval_history.jsonl` strips raw prompts/responses, enforces `0o600` permissions, rejects symlinks, and can be deleted anytime via `eval history --action purge`.

Antigravity Bridge (`agy-bridge`) is an independent, unofficial, MIT-licensed community project. It has no affiliation with, endorsement from or sponsorship by Google LLC or NEAR AI.

## Troubleshooting

- **Exit code `2` on `eval run`:** Check that `--sandbox-mode` is one of `disposable_tempdir`, `worktree_only`, or `external_harbor`, and that `--max-workers` is `1` whenever any candidate or team role uses `nim`.
- **Exit code `2` on `eval export-harbor`:** Remove the flagged secret kind from the referenced task ID before re-running (the secret value itself is never echoed).
- **Empty `eval rank` output:** Pass `--record-history` on `eval run` or `eval ingest-otel`, or pass `--include-prototyping` to inspect `prototyping_only` tiers such as `nim`.

## Related Video Episodes

| Episode | Topic | Status |
|---|---|---|
| 31 | Graduate Open Models From Hosted Colab to Local & Real Evals | [Watch Ep 31](https://youtu.be/_LYVEO-14q8) |
