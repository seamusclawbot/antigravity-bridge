# Budget Optimization & Cross-Peer Usage Ledger · UC10

## Developer Problem & Why It Matters

A long build log can cost more to process than the design question it raises. Start with a cheap summary, escalate only the hard question and check which costs the bridge can actually see.

## [Assistant v1.1](14-lightweight-side-pane-ui.md) · Compare spend and set a session limit

> Which reviewer cost the most this week, and how much might local calls have saved?

In **Usage**, choose `24h`, `7d` or `30d` and group by `peer` or `model`. Check for missing records, unpriced calls and gaps in provider coverage before interpreting totals. Local savings estimate what comparable paid calls might have cost.

The saved `budget_target_usd` is advisory. For runtime enforcement, set `--max-spend-usd` when launching a supported proxy session. Its `SpendFuse` applies to that session alone.

## Prompt vs. Automated Work Quick Reference

| What the user actually prompts (1–2 lines) | Everything `agy-bridge` automates behind the scenes (so the user doesn't have to) |
|---|---|
| Summarize a large log cheaply and save the frontier model for rollback risks. | Filters by context window and selects a model for each budget tier. |
| Show the last 30 days of tokens, spend and estimated savings by peer. | Groups recorded usage by peer or model and exports a JSON summary. |
| Why does a paid API show zero cost, and where are my subscription calls? | Matches recorded model IDs to NEAR AI catalog prices. |

Ask Antigravity in plain language. You or an authorized agent can run the corresponding commands.

## Sub-Flows

### UC10.1 · Tiered delegation

**What the user actually prompts (1–2 lines)**

> Summarize a large log cheaply and save the frontier model for rollback risks.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Use `cheap` for the sanitized log, `balanced` for routine tests and `frontier` for a narrow design question. `--min-context 1m` screens for capacity. Leave room for instructions and output. For boilerplate on your own machine, use the last command with a running [local server](06-local-and-lan-models.md).

```sh
agy-bridge pro exec --budget cheap --min-context 1m --system 'Summarize distinct failures.' --file sanitized.log
agy-bridge pro exec --budget balanced --prompt 'Draft pytest cases for an empty CSV.'
agy-bridge pro exec --budget frontier --prompt 'How can rollback race with a retried write?'
agy-bridge local-model run --url http://127.0.0.1:8080/v1
```

### UC10.2 · Quotas, snapshot diffs & worktree/session usage

**What the user actually prompts (1–2 lines)**

> What do all of my current quotas and spend look like? Show the last 30 days of tokens, spend and estimated savings by peer or by worktree.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`quota` probes sanctioned CLIs (`agy usage --json`, `colab usage`, `grok usage`) and optional local endpoints under a shared deadline, returning `null` (never `0`) when a probe fails or is unsupported. Snapshot diffs detect quota resets instead of emitting misleading negative usage.

```sh
agy-bridge quota --json
agy-bridge quota --save-snapshot /tmp/quota_before.json
agy-bridge quota --diff-snapshot /tmp/quota_before.json --json
```

Compare prompt and completion tokens by peer or by worktree, or filter to a single session ID. `pro ledger` reads the same records. Use `--since 24h` for a shorter window or `--since all` for the full history. Do **not** combine `--by-peer --by-worktree` in text mode (run them separately, or pass `--json` to get both breakdowns together).

```sh
agy-bridge ledger --since 30d --by-peer
agy-bridge ledger --since 30d --by-worktree
agy-bridge ledger --session <ID> --json
agy-bridge pro ledger --since 30d
agy-bridge ledger --since 30d --json
```

### UC10.3 · Per-session `SpendFuse` hard caps & accounting boundaries

**What the user actually prompts (1–2 lines)**

> Cap this session at `$2` so a runaway loop can't burn my balance—and explain why a paid API can show zero cost.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

In `v2.2.0`, passing `--max-spend-usd <AMOUNT>` to `run`, `connect`, or `local-model run` attaches a reservation-based `Decimal` **`SpendFuse`** to that single `GatewayProxy` session (rejecting further requests with HTTP `429` once the cap would be exceeded). `SpendFuse` is **per-session**, not a global account-wide limit across independent CLI processes.

```sh
agy-bridge run swarm-budget --max-spend-usd 2.0
agy-bridge connect openrouter --max-spend-usd 1.0
```

Compare the peer totals with the provider’s usage report for the same period. The bridge looks up `cost_usd` only in the NEAR AI catalog. Direct external API calls through `connect openai`, `connect anthropic`, `connect openrouter` or `XAI_API_KEY` log tokens with `cost_usd = 0.0` unless the model ID appears in that catalog. A matching price still comes from NEAR AI.

External CLI OAuth subscriptions (`codex`, `claude`, `grok`) and Colab compute units are not metered locally. Check those accounts separately.

```sh
agy-bridge ledger --by-peer --since 30d --json
```

## Prerequisites

Complete [initial setup](11-onboarding-and-diagnostics.md). Prepare a sanitized log. For an economy session use `agy-bridge run lite`. For hybrid delegation, ask `nearai-bulk` to process logs, `nearai-compress` to condense context or `nearai-testgen` to draft tests.

## Trust, Privacy & Cost

Local peers (`ollama`, `mlx`, `lmstudio`, `llama-server`) log $0. `estimated_savings_usd` estimates equivalent hosted spend using catalog prices or fallback rates. It excludes local operating costs. Budget tiers guide selection without imposing a spending limit. Check provider invoices for actual charges.

Antigravity Bridge (`agy-bridge`) is an independent, unofficial, MIT-licensed community project. It has no affiliation with, endorsement from or sponsorship by Google LLC or NEAR AI.

## Troubleshooting

- **No matching model** — Check `agy-bridge pro exec --list-models --min-context 1m`. Split the log before lowering the requirement.
- **Missing rows** — Try `agy-bridge ledger --since all` and confirm the workflow records usage.
- **Reset needed** — Save any reports first. `agy-bridge ledger --clear` clears the entire local ledger.

## Related Video Episodes

| Episode | Topic | Status |
|---|---|---|
| 15 | Spend Less on AI and Understand Your Usage Ledger | [Watch Ep 15](https://youtu.be/X6dFob7Fso8) |
| 23 | Check All Your Quotas & Put a Hard Spending Cap on Any Session | [Watch Ep 23](https://youtu.be/Bqh-hRteHR4) |
| 27 | Supervise Bridge Peers, Hard Spend Caps & Grok From Mobile | [Watch Ep 27](https://youtu.be/40zqcpBztqw) |
