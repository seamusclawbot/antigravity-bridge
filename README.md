# Antigravity Bridge (`agy-bridge`)

> Independent, unofficial MIT-licensed community project — not affiliated with, endorsed by, or sponsored by Google LLC or NEAR AI.

`agy-bridge` connects **Google Antigravity** (CLI, IDE, and Desktop App) to **NEAR AI**, local/LAN OpenAI-compatible servers (`ollama`, `mlx`, `litert`, `lmstudio`, `llama-server`), cloud providers (`openai`, `anthropic`, `openrouter`, `grok`, `gemini`, `nim`), and **Google Colab GPUs**.

It runs as a local `127.0.0.1` loopback proxy and stdio MCP server with **zero required dependencies** (`dependencies = []`, Python 3.10+ standard library only). Optional extras (`[verifiers]`, `[e2ee]`, `[sdk]`, `[adk]`) stay isolated.

> [!IMPORTANT]
> **Trust & Scope:** `agy-bridge` interacts with Antigravity strictly through its standard gateway environment variables, config files, and plugin/MCP interfaces. You are responsible for complying with the terms of service of Google Antigravity, NEAR AI, and any upstream provider you configure.
> - **Attestation is evidence-only:** NEAR AI routes report `overall: unverified` until upstream chained proof and verifier contracts are published. The `private` profile fails closed by default.
> - **Non-TEE external routes:** Google Colab, Grok (xAI), Gemini direct API, and NVIDIA NIM (`~40 RPM`, unknown trial pricing) are external non-TEE services. Do not send secrets or confidential code there; enable `--dlp redact` or `--strict-dlp`.

---

## 60-Second Quick Start

```bash
# Option 1: Install from PyPI (PEP 740 provenance verified; zero core dependencies)
pip install agy-bridge
# Optional extras: pip install "agy-bridge[verifiers]"  or  "agy-bridge[e2ee]"

# Option 2: Clone (includes bin/nearai-* launcher shortcuts)
git clone https://github.com/seamusclawbot/antigravity-bridge.git && cd antigravity-bridge
```

Configure a key (only needed for cloud inference; catalog listing and local servers work without one):

```bash
agy-bridge init          # prompts [y/N] before saving to mode-0600 config.json
# or keep it purely in your shell environment:
export NEAR_AI_KEY="sk-..."

agy-bridge doctor        # verify environment, keys, and local tools
agy-bridge connect ollama  # or: agy-bridge run frontier
```

---

## Common Workflows

| Goal | Command |
| :--- | :--- |
| **Launch Antigravity CLI/IDE/App** with NEAR AI models | `agy-bridge run frontier` *(add `--target ide` or `--isolated .`; place `agy` flags after `--`)* |
| **Keep Gemini + delegate to specialist subagents** *(Method 2)* | `agy-bridge pro setup` then open a new `agy` / IDE chat |
| **Connect local or LAN servers** (`ollama`, `mlx`, `litert`, etc.) | `agy-bridge connect ollama` *(or `connect litert`, `--allow-lan`)* |
| **Multi-model code & diff review** | `agy-bridge diff-review --staged` *(or `council --preset tee-security`)* |
| **Private TEE preflight & routing** *(fails closed by default)* | `./bin/nearai-private-check` then `./bin/nearai-private --allow-unverified` |
| **Hard spend caps, latency ledger & statusline** | `--max-spend-usd 2.0`, `agy-bridge ledger --by-peer --window 30d`, `agy-bridge statusline --snippet` |
| **Expose review, DLP & attestation tools over MCP** | `agy-bridge mcp-serve` *(supports `--allow-tools`, `--caller-role external`)* |
| **Side-pane Assistant UI** *(Desktop App & IDE)* | `agy-bridge ui setup` then invoke `open_agy_bridge_assistant` |

![Antigravity Bridge Assistant Team tab in Antigravity Desktop App (dark theme, Swarm mode with attached context pill)](docs/assets/assistant/app-team.png)

*Reproduce sanitized captures locally with `cd ui && npm run screenshots`.*

---

## Why a Local Loopback Proxy?

Antigravity talks to OpenAI-compatible gateways directly, which creates three practical snags that `127.0.0.1` `GatewayProxy` handles automatically:

- **32-slot model cap:** `AGY_LLM_GATEWAY_MODELS` silently drops entries past 32 (and tier defaults eat into the same pool). Profiles (`profiles/*.json`) separate intent from the live catalog and warn on overflow.
- **Token-budget sync:** `agy` crashes with `ErrNoMessagesFit` when model limits are missing. The bridge writes positive token limits atomically across `settings.json` and `jetski_state.pbtxt`.
- **Per-family request compatibility:** `agy` injects `reasoning_effort` for `anthropic/*` (which NEAR AI rejects with HTTP 400) and varies token-limit keys across providers. `GatewayProxy` strips or normalizes those fields on loopback and handles failover, DLP, and `SpendFuse` accounting.

See [`ArchitectureGuide.md`](ArchitectureGuide.md) for proxy invariants, probe diagnostics, and internals.

---

## Documentation

| Document | Contents |
| :--- | :--- |
| [`UserGuide.md`](UserGuide.md) | Step-by-step setup, Method 1 & 2 workflows, mobile/Remote Control notes, troubleshooting |
| [`ArchitectureGuide.md`](ArchitectureGuide.md) | Proxy design, `reasoning_effort` stripping, 32-slot accounting, testing strategy |
| [`SECURITY.md`](SECURITY.md) | Threat model, attestation limits, vulnerability reporting, incident response |
| [`CHANGELOG.md`](CHANGELOG.md) | Full release history and verification notes (latest: `v2.8.5`) |
| [`ExecutiveBrief.md`](ExecutiveBrief.md) | One-page summary of deployment modes and privacy guarantees |
| [`docs/USE_CASE_MATRIX.md`](docs/USE_CASE_MATRIX.md) | Full CLI, profile, plugin, MCP, and use-case coverage matrix |
| [`docs/LLM_SHRINKING_GUIDE.md`](docs/LLM_SHRINKING_GUIDE.md) | Sizing, quantization, `imatrix`, KV cache, LoRA, and edge deployment |
| [📺 34-Episode YouTube Series](https://www.youtube.com/playlist?list=PLJzVZZT1DsoQ) | 2–3 minute prompt-first walkthroughs for all 17 Use Cases (`Ep 00`–`Ep 33`) |

<details>
<summary>Browse all 17 Use-Case Playbooks (<code>docs/use-cases/</code>)</summary>

| Playbook | Focus |
| :--- | :--- |
| [`01-nearai-models-and-routing.md`](docs/use-cases/01-nearai-models-and-routing.md) | NEAR AI catalog discovery, profiles, Method 1 & 2 delegation, benchmarks |
| [`02-colab-hugging-face-lab.md`](docs/use-cases/02-colab-hugging-face-lab.md) | Google Colab GPUs & Hugging Face Lab (`list-hf`, `fit`, `script-hf`, `shrink-hf`, `finetune-hf`, `serve`) |
| [`03-multi-model-council.md`](docs/use-cases/03-multi-model-council.md) | Multi-model adversarial code & diff review (`council`, `diff-review`) |
| [`04-breaking-debugging-loops.md`](docs/use-cases/04-breaking-debugging-loops.md) | Pulling in independent specialist models to break debugging loops |
| [`05-quotas-and-outages.md`](docs/use-cases/05-quotas-and-outages.md) | Automatic trust-preserving proxy failover, retries, and alternate routes |
| [`06-local-and-lan-models.md`](docs/use-cases/06-local-and-lan-models.md) | Local & LAN servers (`ollama`, `mlx`, `lmstudio`, `llama-server`, `litert`, `local-model`) |
| [`07-private-routing-attestation-e2ee.md`](docs/use-cases/07-private-routing-attestation-e2ee.md) | Private TEE routing, abliterated open weights, attestation preflight, and opt-in E2EE |
| [`08-private-non-chat-utilities.md`](docs/use-cases/08-private-non-chat-utilities.md) | Private TEE `vision`, semantic `search` (`--backend tee\|local`), and Whisper `transcribe` |
| [`09-external-subscriptions-and-dlp.md`](docs/use-cases/09-external-subscriptions-and-dlp.md) | Reusing Codex, Claude Code, Grok, and external APIs with Two-Layer DLP |
| [`10-budget-and-ledger.md`](docs/use-cases/10-budget-and-ledger.md) | Cost-tiered delegation (`--budget`), `SpendFuse`, and cross-peer usage ledger |
| [`11-onboarding-and-diagnostics.md`](docs/use-cases/11-onboarding-and-diagnostics.md) | First setup (`init`, `doctor`, `sync-settings`), `--isolated`, `probe`, `smoke-test`, `systems-test` |
| [`12-outbound-mcp-server.md`](docs/use-cases/12-outbound-mcp-server.md) | Exposing `tee_attestation_preflight`, `privacy_filter`, and `council_review` via `mcp-serve` |
| [`13-swarm-and-virtual-router.md`](docs/use-cases/13-swarm-and-virtual-router.md) | Native `/swarm` helpers (`doctor --swarm`, `quota`, `--ack-json`, `colab lease`) & Virtual Router |
| [`14-lightweight-side-pane-ui.md`](docs/use-cases/14-lightweight-side-pane-ui.md) | Opt-in side-pane Assistant UI for team selection, usage, and explicit **Attach** |
| [`16-privacy-preserving-delegation.md`](docs/use-cases/16-privacy-preserving-delegation.md) | Offline data-flow inspection (`privacy explain\|simulate\|validate`) & minimal receipts |
| [`17-scheduled-watchdogs-and-model-drift.md`](docs/use-cases/17-scheduled-watchdogs-and-model-drift.md) | Model drift baselines, zero-LLM watchdogs, Desktop-App sidecars, fail-open hooks |
| [`18-empirical-cross-provider-benchmarking.md`](docs/use-cases/18-empirical-cross-provider-benchmarking.md) | Two-tier model/team evals (`eval`), local eval history & NVIDIA NIM prototyping guard |

</details>

---

## Disclaimer

Antigravity Bridge is an independent, community-maintained MIT project and is not affiliated with, endorsed by, or sponsored by Google LLC or NEAR AI. Users are responsible for complying with the terms of service of Google Antigravity, NEAR AI, and any upstream model providers they connect.
