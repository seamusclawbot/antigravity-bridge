# Executive Brief: Private Agentic Coding with Antigravity Bridge (`agy-bridge`) & NEAR AI

> **"Your coding agent reads your entire repository and executes commands while you are not watching. Route it toward confidential-computing protections, inspect preflight evidence, and keep independent verification requirements explicit before spending a single token."**

---

## Version 2 for developers

- **v2.0** introduced the modular CLI, provider presets, Codex and Claude Code bridges, frontier routing with trust-tier fallback, DLP, Council reviews, a shared ledger and private non-chat utilities.
- **v2.1** exposed bridge workflows to external agents through a stdio MCP server.
- **v2.2** added quota reports, per-session spend caps, worktree accounting, review artifacts, native Swarm integration, Colab leases and virtual routing.
- **v2.3.0** adds the opt-in Antigravity Bridge Assistant. Developers can compare teams, inspect recorded costs and check readiness beside the conversation. Run `agy-bridge ui setup` and invoke `open_agy_bridge_assistant` in the Desktop App or IDE.
- **v2.6.0** consolidates the `v2.4`–`v2.6` milestones: `SpendFuse` parity, canonical trust labels and compiled execution plans, Enterprise Gateway / `privacy` / `drift` / `watchdog` / `sidecar` / `statusline` / `eval` / `kaggle` / `graduate` workflows, `connect grok|gemini|litert|nim`, the `bridge-council` Marketplace plugin, runtime-evidence Council reviews, the full-page `global` Bridge Command Center, and read-only `file` artifact viewers (`pyproject.toml` remains `dependencies = []`).
- **v2.7.0** adds Tracks 1–4: sanitized `compat` snapshots & Jules/Firebase Studio migration guides, DLP-gated async `batch` offload & sanitized `eval decisions`, scale-to-zero IAM-authenticated `cloudrun` GPU vLLM peers, read-only A2A v0.3.0 Agent Cards (`a2a`), zero-overhead optional `[sdk]`/`[adk]` adapters (`adapter`), server-side MCP `--allow-tools`/`--caller-role` scoping, and `Watch`-status opt-in Streamable HTTP MCP (`pyproject.toml` remains `dependencies = []`; optional `[verifiers]`, `[e2ee]`, `[sdk]`, and `[adk]` extras strictly isolated).
- **v2.7.1** adds Track 5 (`B-04`): optional `[verifiers]`-only GCP Confidential Space (H100) OIDC/EAT verifier (`agy-bridge attest gcp-cs`; verifies workload identity + CPU/GPU TEE state, not per-invocation inference receipts) and caller-pinned Intel Trust Authority JWT / TDX measurement pinning (`agy-bridge attest ita`, `--pin-{,model-}{mr-td,mr-config-id,rt-mr3}`, `--ita-policy-id`), keeping NEAR AI `overall: unverified` pending upstream chained model-to-Gateway proof.
- **v2.8.0** ships live dogfooding polish: fixed `agy-bridge --help`, `ledger --window`, accurate non-router `SpendFuse` settlement and actionable `429` diagnostics, atomic `0600` live session spend snapshots for `statusline`, bounded single-retry `max_tokens`/`max_completion_tokens` and `parallel_tool_calls` normalization with `shim_recoverable` probe hints, and `agy usage --json` + opt-in `--show-model` rendering in `statusline`.
- **v2.8.1** adds effort-aware `pro-exec` empty-content reasoning-budget and timeout hints (without silent double-billing) and fixes uninstalled source-checkout CLI `--help` CI parity across Python 3.10–3.13.
- **v2.8.2** fixes false-positive `intel-npu` detection on non-Linux hosts, surfaces nearest-rank `ttft_ms` latency stats with ANSI-aligned tables in `ledger`, adds fail-closed AMD SEV-SNP evidence detection (keeping `overall: unverified` and ignoring hint-only claims), ships byte-identical `nim.json` prototyping router profiles (`11` shipped profiles), and updates Method 2 docs for Gemini 4 and `/voice`.
- **v2.8.3** replaces retired NVIDIA NIM models with live-verified Nemotron 3.5 Super and Lightning routes for non-TEE prototyping, strengthens router tests, and checks isolated E2EE, attestation, and distribution readiness.
- **v2.8.4** renames the PyPI distribution to `agy-bridge`, automates publishing through OIDC Trusted Publishing, and attaches the Bridge Council Marketplace zip and SHA-256 checksums to GitHub Releases.
- **v2.8.5** pins GitHub Actions and release build tools, verifies SHA-256 checksums across jobs, attests Bridge Council zip provenance, and limits PyPI Trusted Publishing to the `pypi` environment.

Preferences stay UI-scoped. Explicit **Attach** adds context without submitting work. Quota and gateway/default attestation probes are manual. TEE evidence alone leaves `overall: unverified` and cannot certify each selected model. The budget target is advisory. Configure `--max-spend-usd` for per-session SpendFuse enforcement.

## 1. The Core Dilemma in Agentic Development

Autonomous coding assistants (like Google Antigravity, Claude Code, and Cursor) represent a fundamental shift in software development:
- **Whole-Repository Ingestion:** Unlike simple autocomplete, agents recursively read source files, environment variables, documentation, and architecture diagrams.
- **Unattended Multi-Step Execution:** Agents execute extended tool-calling loops over dozens of turns.
- **The Exposure Risk:** Routing this workload through standard closed cloud APIs requires trusting terms-of-service promises that your proprietary intellectual property, cryptographic keys, and uncommitted code are not logged, inspected by operators, or used for model training.
- **The On-Premise Alternative:** Self-hosting 70B+ parameter models on enterprise hardware provides isolation, but demands millions in capital expenditure, ongoing cluster ops, and severe compute constraints.

---

## 2. The Solution: Hardware-Attested Private Inference

NEAR AI Cloud provides an unprecedented third path: **Confidential Cloud Inference**.

Instead of relying on contractual terms of service, isolation is enforced physically by hardware:
- **Intel TDX & NVIDIA H200 GPU TEEs:** Virtual machines and GPU memory are hardware-isolated. Data remains **encrypted in use**—during compute, in memory, and over the bus. Neither NEAR AI, the datacenter provider, nor unauthorized system processes can inspect prompts, weights, or responses.
- **Zero Prompt Logging:** The infrastructure retains zero prompt or response telemetry by provider architectural design (reported by provider; not independently verified by this client).
- **Keyless Pre-Flight Attestation:** Clients can retrieve attestation evidence (`GET /v1/attestation/report`) **before sending an API key or prompt data**. This repository does not yet independently verify quote authenticity, collateral, policy, or model execution.

---

## 3. Two Deployment Modalities

This repository provides two turnkey architectures connecting Google Antigravity (`agy`) to NEAR AI Cloud:

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                       METHOD 1: FULL GATEWAY MODE                           │
│                                                                             │
│  User / Terminal ───> agy CLI ───> GatewayProxy ───> NEAR AI TEE Enclave    │
│                                   (Loopback Stdlib)   (Intel TDX / H200)    │
│  • Routes 100% of agent prompts through NEAR AI open-weight models.        │
│  • Curates catalog into 32 working slots (bypassing agy slot cap limits).   │
│  • Self-healing launcher profiles (private, frontier, anthropic, qwen).     │
└─────────────────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────────────────┐
│                 METHOD 2: HYBRID ORCHESTRATOR MODE (AGY PRO)                │
│                                                                             │
│  User ───> Gemini (Primary) ───> Subagent Router ───> NEAR AI / Peer Agents │
│            (Orchestrator)        (Peer Plugins)       (TEE / Cloud / Local) │
│  • Native Gemini manages 1M+ context window, workspace tools & UI          │
│    (primary orchestrator still sees workspace context & delegated results). │
│  • Seamlessly delegates sensitive code audits to hardware TEE subagents.   │
│  • Seamlessly delegates exploit simulations to refusal-free models.        │
│  • Seamlessly delegates math & micro-optimizations to DeepSeek at pennies.  │
│  • Routes across peers (codex, grok, colab-hf, lobster) with Two-Layer DLP.│
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 4. How It Compares

| Feature / Guarantee | NEAR AI Cloud (TEE) | Closed Vendors (OpenAI / Anthropic) | Self-Hosted On-Prem |
| :--- | :---: | :---: | :---: |
| **Encrypted In Use (Hardware TEE)** | **Documented by provider; locally unverified** | No | Only if built |
| **No Prompt / Code Logging** | **Reported by provider; locally unverified** | Policy Promise Only | Yes |
| **Verifiable Attestation** | **Evidence available; verification contract incomplete** | No | Manual Setup |
| **Refusal-Free Open Weights** | **Yes (Abliterated Variants)** | No (Strict Filters) | Yes |
| **Drop-in OpenAI API** | **Yes** | Standard | Custom Infra |
| **Setup Overhead & Cost** | **Zero Infra / Pay-Per-Token** | Zero Infra / Pay-Per-Token | High CapEx ($$$$) |
| **No Trust Required in Cloud Host** | **Hardware TEE goal; evidence-only until verified** | No (Blind Trust) | Yes |

---

## 5. Engineering Safeguards, Stdlib Core & v2 Workflows

The modular integration engine (`src/agy_bridge/`, with `agy-bridge` as the primary CLI and `nearai_agy.py` / `nearai-agy` preserved as compatibility shims) focuses on predictable, offline-tested behavior:
- **Zero Third-Party Core Dependencies:** 100% Python standard library (Python 3.10+, `dependencies = []`; optional `[verifiers]` and `[e2ee]` extras).
- **Automated Context Window Safeguard:** Synchronizes positive model context budgets in Antigravity settings with atomic `.bak` backups and rollback protection to prevent the `ErrNoMessagesFit` compaction crash.
- **Trust-Tier Failover & Two-Layer DLP:** `GatewayProxy` enforces circuit-breaker failover that never downgrades a TEE model to a non-TEE provider, paired with Layer A deterministic secret scanning (`--dlp warn|redact|block`) and opt-in Layer B TEE semantic classification (`--privacy-filter`).
- **Multi-Model Council & Private TEE Utilities:** Concurrent adversarial review (`agy-bridge council` / `diff-review`), private TEE `vision`, semantic `search`, and `transcribe`, universal provider presets (`agy-bridge connect <preset>`), and an outbound stdio MCP server (`agy-bridge mcp-serve`).
- **Live Tool-Calling Probes & Unified Ledger:** Includes `probe --validate-tools` for structured `tool_calls` verification and `agy-bridge ledger --by-peer` for cross-peer spend/savings tracking.
- **Offline CI Suite:** 178 offline unit and security-hygiene tests (168 core stdlib + 10 optional verifier/E2EE) passing across Python 3.10–3.13, plus isolated wheel `dist-test`.

---

## 6. Quickstart: 60 Seconds to First Launch

```bash
# 1. Clone, Install CLI & Configure (asks [y/N] before saving key to mode-0600 config.json)
git clone https://github.com/seamusclawbot/antigravity-bridge.git && cd antigravity-bridge
python3 -m venv .venv && ./.venv/bin/pip install --no-deps -e .
agy-bridge init

# 2. Collect keyless attestation evidence before sending credentials
agy-bridge verify Qwen/Qwen3.8-27B

# 3. Launch immediately (CLI, IDE, or Desktop App)
./bin/nearai-frontier                      # CLI (32 frontier models incl. Claude)
./bin/nearai-ide-frontier --isolated .     # Antigravity IDE side-by-side
./bin/nearai-private-check                 # Cryptographic TDX/GPU/signature preflight
./bin/nearai-private --allow-unverified    # Opt-in TEE-only profile

# 4. Or Enable Hybrid Multi-Peer Orchestration, Council & MCP
agy-bridge pro setup
agy-bridge council --preset tee-security --staged
agy-bridge connect ollama                  # Also: mlx, lmstudio, openrouter, openai, anthropic
agy-bridge mcp-serve --print-config        # Outbound stdio MCP for Codex/Claude Code/Cursor
```

---

*For technical specifications, refer to [ArchitectureGuide.md](ArchitectureGuide.md). For detailed user options and benchmark metrics, refer to [UserGuide.md](UserGuide.md).*
