# Budget Optimization & Cross-Peer Usage Ledger · UC10

## Developer Problem & Why It Matters

A long build log can cost more to process than the design question it raises. Start with a cheap summary, escalate only the hard question and check which costs the bridge can actually see.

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

### UC10.2 · Usage and estimated savings

**What the user actually prompts (1–2 lines)**

> Show the last 30 days of tokens, spend and estimated savings by peer.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Compare prompt and completion tokens by peer, then use the model breakdown to find expensive tasks. `pro ledger` reads the same records. Use `--since 24h` for a shorter window or `--since all` for the full history.

```sh
agy-bridge ledger --since 30d --by-peer
agy-bridge pro ledger --since 30d
agy-bridge ledger --since 30d --json
```

### UC10.3 · Accounting boundaries

**What the user actually prompts (1–2 lines)**

> Why does a paid API show zero cost, and where are my subscription calls?

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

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
