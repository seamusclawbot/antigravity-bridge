# Escaping Quotas & Provider Outages · UC05

## Developer Problem & Why It Matters

A rate limit on one model can interrupt a working session. Keep a compatible backup ready. If the whole provider is down, start a separate session on a reachable endpoint.

## [Assistant v1.1](14-lightweight-side-pane-ui.md) · Check quota before switching routes

> Can I retry this model, or should I switch providers?

Opening **Usage** makes no quota probe. Click **Refresh quota** for provider-reported limits. Treat `Unavailable` or `Unsupported` as unknown quota. Local ledger spend tells you neither the remaining allowance nor whether a subscription works.

For a temporary limit, use the retry or proxy failover steps below. For a provider outage, start a new session on a reachable alternate endpoint.

## Prompt vs. Automated Work Quick Reference

| What the user actually prompts (1–2 lines) | Everything `agy-bridge` automates behind the scenes (so the user doesn't have to) |
|---|---|
| Keep me working through a rate limit without lowering TEE trust. | Checks the profile’s eligible backups before retrying. |
| Give Ollama a backup model and show me how to switch to OpenRouter during an outage. | Configures backup IDs on one endpoint or launches a separate provider session. |
| Retry a brief interruption twice. If it persists, try a cheaper model. | Bounds retries and selects a model by budget tier. |

Ask Antigravity in plain language. You or an authorized agent can run the corresponding commands.

## Sub-Flows

### UC05.1 · Automatic proxy failover

**What the user actually prompts (1–2 lines)**

> Keep me working through a rate limit without lowering TEE trust.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`GatewayProxy` can switch models on transport failures or HTTP 429, 502, 503 or 504 before the response starts. Its per-model circuit breaker can skip an unhealthy primary. A TEE primary allows only TEE backups. External primaries allow external or TEE backups. Unknown primaries also allow unknown backups. The frontier profile can include external models.

```sh
agy-bridge run frontier --target cli
```

### UC05.2 · Alternate endpoints and explicit fallbacks

**What the user actually prompts (1–2 lines)**

> Give Ollama a backup model and show me how to switch to OpenRouter during an outage.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Choose the preset or custom URL for your server. Replace both example IDs with models it serves. `--fallback` takes comma-separated IDs on that same endpoint. If the endpoint is unavailable, use the third command for a new session with OpenRouter.

```sh
agy-bridge connect ollama --model qwen3:8b --fallback qwen3:4b
agy-bridge local-model run --url http://127.0.0.1:8080/v1 --model primary --fallback backup
agy-bridge connect openrouter --strict-dlp
```

### UC05.3 · Retries and route switching

**What the user actually prompts (1–2 lines)**

> Retry a brief interruption twice. If it persists, try a cheaper model.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`pro exec` backs off exponentially on HTTP 429, 502, 503 and 504. `--max-retries 2` permits two retries after the first attempt. Use the second command separately to select by price tier with retries disabled. `--budget` selects a tier and imposes no spending cap. Check the selected ID because tiers can overlap.

```sh
agy-bridge pro exec --budget balanced --max-retries 2 --prompt 'Suggest a test for an empty queue.'
agy-bridge pro exec --budget cheap --max-retries 0 --prompt 'Suggest a test for an empty queue.'
```

> **`v2.2.0` Tip — Check Quotas & Diff Snapshots (`quota`):** Ask *"What do all of my current quotas look like, and what changed since before this run?"* `agy-bridge quota` probes sanctioned CLIs (`agy`, `colab`, `grok`) under a shared deadline (reporting `null`, never `0`, when unavailable or unsupported) and diffs snapshots safely across quota resets.
> ```sh
> agy-bridge quota --save-snapshot /tmp/quota_before.json
> agy-bridge quota --diff-snapshot /tmp/quota_before.json --json
> ```

## Prerequisites

Complete [initial setup](11-onboarding-and-diagnostics.md) for NEAR AI. Start the local server with both models available or export `OPENROUTER_API_KEY` for OpenRouter.

## Trust, Privacy & Cost

Review each destination before switching. Never send secrets or confidential code to external non-TEE providers. Retries may incur charges. The proxy uses only NEAR AI catalog prices for `cost_usd`. Direct API token records show `cost_usd = 0.0` for unmatched models. Check provider billing.

Antigravity Bridge (`agy-bridge`) is an independent, unofficial, MIT-licensed community project. It has no affiliation with, endorsement from or sponsorship by Google LLC or NEAR AI.

## Troubleshooting

- **No switch** — Keep the proxy enabled. `--direct` bypasses failover. Check the backup’s trust class and availability.
- **Interrupted stream** — Inspect partial output and any completed edits before resubmitting.
- **Both models fail** — Check shared account limits and endpoint health before increasing retries.

## Related Video Episodes

| Episode | Topic | Status |
|---|---|---|
| 08 | Keep Coding Through Model Quotas and Outages | [Watch Ep 08](https://youtu.be/9t818lDwVLc) |
