# Privacy-Preserving Delegation & Data-Flow Inspection · UC16

## Developer Problem & Why It Matters

Before delegating sensitive analysis to a peer model—or approving a profile in CI—you need to know every hop your prompt can take (including secondary embedding or privacy-filter calls), verify that secrets are blocked before leaving your machine, and return only a minimal receipt without leaking local file paths, branch names, or raw prompts back to an orchestrator.

## Prompt vs. Automated Work Quick Reference

| What the user actually prompts (1–2 lines) | Everything `agy-bridge` automates behind the scenes (so the user doesn't have to) |
|---|---|
| Show me every destination this profile can send data to, including secondary hops. | Compiles primary routes offline, appends optional Layer B `privacy-filter` and `semantic_search` embedding hops, and surfaces Auto-mode and fail-open hook advisories. |
| Dry-run my DLP policy against this file without echoing any secrets. | Scans payload text locally with Layer A regex + entropy detection, reports finding counts and kinds only, and exits `2` when blocked. |
| Fail CI if this profile has external routes without `redact` or `block` DLP. | Evaluates `external_hops` and `unprotected_external_hops` offline and exits `2` on policy violations. |
| Run a fresh-context delegation and return only a minimal receipt. | Builds a zero-history `[system, user]` message list, checks `--strict-dlp` before any network call, streams output atomically (`0600`), and prints only a `<= 1024`-byte allowlisted receipt with SHA-256 digest and no local paths. |

## Sub-Flows

### UC16.1 · Inspect primary and secondary data-flow hops (`privacy explain`)

**What the user actually prompts (1–2 lines)**

> Show me every destination this profile can send data to, including secondary hops.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`privacy explain` runs strictly offline using `compile_execution_plan` and emits every primary route plus secondary hops when enabled (`--privacy-filter` adds the NEAR AI TEE `openai/privacy-filter` hop when any primary hop is external; `--include-search` adds the remote `semantic_search` embedding hop). It always reports two advisories: Antigravity Auto-mode may perform remote Flash-tier safety checks outside local/TEE boundaries, and user/workspace hooks fail open on error/timeout since Antigravity CLI `1.5.25` and cannot serve as the authoritative DLP boundary.

```sh
agy-bridge privacy explain --profile swarm-hybrid --privacy-filter --include-search --json
agy-bridge privacy explain --profile swarm-tee --dlp block
```

### UC16.2 · Dry-run payload DLP without secret echo (`privacy simulate`)

**What the user actually prompts (1–2 lines)**

> Dry-run my DLP policy against this file without echoing any secrets.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`privacy simulate` scans `--text` or `--input-file` locally using Layer A secret detection and selects the target route (`--route` or first primary hop). Raw secret values and matched substrings never appear in stdout, JSON, or error messages. Under `--strict-dlp` (or `--dlp block`), detected secrets return exit code `2`.

```sh
agy-bridge privacy simulate --profile swarm-hybrid --input-file draft.txt --strict-dlp --json
agy-bridge privacy simulate --profile swarm-hybrid --route coding --text "hello world" --dlp redact
```

### UC16.3 · Enforce CI privacy policy gates (`privacy validate`)

**What the user actually prompts (1–2 lines)**

> Fail CI if this profile has external routes without `redact` or `block` DLP.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`privacy validate` checks an offline data-flow report against explicit policy gates and exits `2` on any violation or blocked execution plan.

```sh
agy-bridge privacy validate --profile swarm-tee --require-zero-external --json
agy-bridge privacy validate --profile swarm-hybrid --dlp block --require-dlp-on-external
```

### UC16.4 · Fresh-context delegation with minimal receipts (`pro exec`)

**What the user actually prompts (1–2 lines)**

> Run a fresh-context delegation and return only a minimal receipt.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`--fresh-context` constructs an explicit single-turn `[system, user]` message list with zero ambient conversation history. Combining `--context-file` with `--strict-dlp` fails closed (exit `2`) before any network call if Layer A finds secrets.

`--delegation-receipt` requires `--out <path>`, computes the SHA-256 digest incrementally while streaming bytes into an atomic `0600` file, and prints only a `<= 1024`-byte JSON receipt with 10 allowlisted keys (`schema_version`, `kind`, `status`, `task_class`, `trust`, `artifact_sha256`, `bytes`, `findings_count`, `policy_verdict`, `summary`). It is strictly separate from `--ack-json` (`build_tiny_ack()`) and never includes `artifact`, `path`, `worktree`, `branch`, or `account` fields.

```sh
agy-bridge pro exec \
  --model Qwen/Qwen3.8-27B \
  --fresh-context \
  --context-file sanitized_snippet.py \
  --strict-dlp \
  --out ./out/audit.md \
  --delegation-receipt
```

## Prerequisites

Complete [initial setup](11-onboarding-and-diagnostics.md). `privacy explain`, `privacy simulate`, and `privacy validate` work strictly offline with zero network calls. `pro exec` requires `NEAR_AI_KEY` when dispatch succeeds past local `--strict-dlp` checks.

## Trust, Privacy & Cost

- **Offline guarantee:** `privacy explain`, `privacy simulate`, and `privacy validate` never call the network and never echo raw secret values.
- **TEE accuracy:** Provider-classified TEE routes are labeled `eligibility: "eligible"` with `attestation: "unchecked"` until explicit verification contracts exist (`SECURITY.md`).
- **Fail-open hooks:** User/workspace hooks fail open on error or timeout since Antigravity CLI `1.5.25`; rely on `agy-bridge` Layer A/B DLP and fail-closed `--strict-dlp` instead.
- **Receipt separation:** `UC16` delegation receipts (`--delegation-receipt`) omit filesystem paths, worktrees, branches, and raw prompts; `--ack-json` retains its existing `v2.2` tiny-ack contract.

Antigravity Bridge (`agy-bridge`) is an independent, unofficial, MIT-licensed community project. It has no affiliation with, endorsement from or sponsorship by Google LLC or NEAR AI.

## Troubleshooting

- **`--delegation-receipt requires --out PATH`** — Pass `--out <path>` so the response streams atomically to disk while stdout stays receipt-only.
- **Blocked with exit `2` before dispatch** — Layer A detected secret material in `--context-file` or the assembled prompt under `--strict-dlp`. Remove or redact the secret before retrying.
- **`privacy validate` returns `INVALID` (exit `2`)** — Inspect `violations` for unexpected external routes or `--dlp off|warn` on external hops.

## Related Video Episodes

| Episode | Topic | Status |
|---|---|---|
| 28 | Inspect Every AI Data Hop & Delegate Privately | [Watch Ep 28](https://youtu.be/GfQfr6qDklw) |
