# Antigravity Bridge (`agy-bridge`) v2.0 — Architecture & Phased Implementation Plan

> **Status:** Approved for execution (Option A: evolve in-place on `v2` branch, preserve `v1` on branch/tag `v1.3.2`, rename GitHub repo to `antigravity-bridge` at `v2.0.0` release).  
> **Primary Audience:** Google Antigravity power users (CLI, IDE, Desktop App) and privacy-first engineering teams.  
> **Core Constraint:** 100% Python 3.10+ standard library runtime core (`dependencies = []`); optional extras remain strictly opt-in (`[verifiers]`, `[e2ee]`).

---

## 1. Strategic Decisions & Naming

1. **Brand & CLI Rename (at `v2.0.0` cutover):**
   - **Repository / Project Name:** `antigravity-bridge` (renamed in-place from `nearai-antigravity` on GitHub so all legacy URLs and `git` remotes auto-redirect).
   - **Primary CLI:** `agy-bridge` (installed via `pyproject.toml` console scripts and `bin/agy-bridge`).
   - **Backwards Compatibility:** `nearai-agy` and `nearai_agy.py` remain supported as thin compatibility shims throughout v2.0 so existing launchers, plugins, and user scripts do not break.
2. **Branching Strategy (Option A):**
   - Preserve `v1.3.2` cleanly on a permanent `v1` branch (and existing `v1.3.2` tag).
   - Keep `main` stable at `v1.3.2` until `v2` is complete, audited, and ready to merge.
   - Do all v2 implementation work on branch `v2`.
3. **Cost & Testing Discipline (< $50/month target):**
   - Zero fixed monthly subscriptions are required to build, test, or use v2.
   - Live frontier testing (`openai/gpt-6.3-astra`, `anthropic/claude-sonnet-5-5`, `anthropic/claude-fable-5-2`, `x-ai/grok-4.7`) runs pay-as-you-go via NEAR AI Cloud (pennies per test; typical hybrid usage `$5–$20/mo`).
   - Optional subscription CLI peers (`codex` CLI / `claude` CLI) are built with offline mock tests + live CLI auto-detection (matching `grok_peer.py`), ready immediately for users who do hold ChatGPT Plus (`$20/mo`) or Claude Pro (`$20/mo`) plans.
4. **DLP / Secret Scanner Initial Posture:**
   - Configurable via `--dlp off|warn|redact|block` and `config.json`.
   - **Initial default:** `warn` on standard non-TEE routes (surfaces real hits and lets us tune false positives like test fixture keys without breaking flows), and `block` (or `redact`) when `--strict-dlp` is passed. Reversible to `redact`/`block` by default once field-tested.

---

## 2. Target v2 Package Architecture

Lift and modularize the battle-tested `v1.3.2` engine (`nearai_agy.py`, `colab_hf.py`, `grok_peer.py`, `attestation_evidence.py`, `verifiers/`) into a clean stdlib-only package so every peer inherits `GatewayProxy` hardening, fallback, DLP, context-budget self-healing, `--isolated` IDE/App launchers, and unified ledger tracking:

```text
src/agy_bridge/
├── __init__.py             # Version (2.0.0-dev), public metadata
├── core/
│   ├── config.py           # Atomic mode-0600 config.json, XDG paths, secret redaction
│   ├── catalog.py          # Unified model catalog, floating aliases (latest:*), probe cache
│   ├── proxy.py            # Hardened loopback GatewayProxy + fallback + DLP middleware
│   ├── privacy.py          # Local regex/entropy secret scanner + TEE privacy-filter + trust tiers
│   ├── settings_sync.py    # Atomic agy settings.json & jetski_state.pbtxt budget sync
│   ├── launchers.py        # CLI/IDE/App launcher execution, single-instance guard, --isolated
│   └── ledger.py           # Unified cross-peer token, spend, and local-savings ledger
├── peers/
│   ├── base.py             # Uniform Peer protocol (status, setup, uninstall, doctor, models)
│   ├── nearai.py           # Peer 1: NEAR AI Cloud (TEE + frontier passthrough + Agy Pro plugin)
│   ├── colab.py            # Peer 2: Google Colab GPU & HF Model Lab (lifted from colab_hf.py)
│   ├── grok.py             # Peer 3: Grok / xAI (lifted from grok_peer.py)
│   ├── local.py            # Mode B + presets: Ollama (/api/tags), MLX/LM Studio, llama-server, OpenRouter, OpenAI, Anthropic
│   ├── codex.py            # Peer 4: OpenAI Codex CLI (BYO subscription / Persistent Mode) & OPENAI_API_KEY
│   └── claude.py           # Peer 5: Claude Code CLI (BYO subscription) & ANTHROPIC_API_KEY
├── workflows/
│   ├── council.py          # Multi-model adversarial review (`council` / `diff-review`) + synthesis
│   ├── vision.py           # Private TEE vision (`Qwen/Qwen3-VL-30B-A3B-Instruct`)
│   ├── search.py           # Private TEE semantic code search (`Qwen3-Embedding` + `Reranker`)
│   └── transcribe.py       # Private TEE voice-to-prompt (`openai/whisper-large-v3`)
├── attestation/
│   ├── evidence.py         # Lifted from attestation_evidence.py
│   └── verifiers/          # Lifted from verifiers/ (TDX DCAP, NRAS, OHTTP, signatures, E2EE v4)
└── cli/
    ├── main.py             # Clean argparse subcommand router (`agy-bridge ...`)
    └── compat.py           # Backwards-compatible `nearai-agy` / `nearai_agy.py` entrypoint
```

### Non-Negotiable v1.3.2 Invariants Carried into v2
1. **32-Model Slot Cap & Tier Ordering:** Preserve `plan_slots()` $O((N + T) \cdot S)$ semantics and `TIER_APPEND_ORDER = ("flash", "pro", "flash_lite")`.
2. **Context Budget Self-Healing:** Always keep `customModels` as `map[string]CustomModelConfig` with clamped positive `MaxTokens - MaxOutputTokens` in `settings.json` and `jetski_state.pbtxt`.
3. **Hardened `GatewayProxy`:** Loopback-only, pre-auth `hmac.compare_digest`, bounded request/upstream reads, no 3xx redirects, `_BoundedThreadingHTTPServer`, `read1()` SSE streaming, recursive `reasoning_effort` stripping/retry.
4. **Strict TEE Privacy Boundary:** Fail-closed attestation on `attestation_required` profiles; **TEE models may never silently fail over to non-TEE (`ext`) providers**.
5. **Antigravity 2.x Plugin Hygiene:** Emit only canonical tool frontmatter (`view_file`, `write_to_file`, `replace_file_content`, `grep_search`, `find_by_name`, `list_dir`, `run_command`) to prevent alias collisions; validate all generated plugins with `agy plugin validate --strict`.

---

## 3. Session-Per-Phase Baton Workflow (`ResumeWork.md`)

Each phase below is sized to execute cleanly in **one dedicated chat session** using [`ResumeWork.md`](../maintainers/ResumeWork.md) as the baton between sessions:

1. **Start of Session:** Agent reads `ResumeWork.md` + the target phase in this plan, verifies git branch (`v2`) and baseline `pytest`, and executes only that phase.
2. **End of Session (Mandatory Exit Gate):**
   - Run `py_compile`, `./.venv/bin/pytest -v`, and any phase-specific smoke/plugin checks.
   - Commit clean, atomic work to branch `v2`.
   - Update [`ResumeWork.md`](../maintainers/ResumeWork.md) with: (a) what was completed and verified, (b) any new technical invariants or gotchas discovered, and (c) the updated **Ideal Prompt to Resume Work** pointing directly to the *next* phase.

---

## 4. Phased Implementation Roadmap

### Phase V2.0 — Branching, Package Skeleton & Compatibility Lift
**Goal:** Establish the clean `src/agy_bridge/` package on branch `v2` with zero regressions.
- Cut permanent `v1` branch from `main` (`v1.3.2`), then create and switch to `v2`.
- Configure `pyproject.toml` for `src/` layout with `agy-bridge` and `nearai-agy` console scripts (`dependencies = []`, `[verifiers]`, `[e2ee]`).
- Modularize `nearai_agy.py`, `colab_hf.py`, `grok_peer.py`, `attestation_evidence.py`, and `verifiers/` into `src/agy_bridge/{core,peers,attestation,cli}/`.
- Keep top-level `nearai_agy.py` as a thin compatibility wrapper forwarding to `agy_bridge.cli.compat:main`.
- **Exit Gate:** All **126+ existing tests** pass unchanged (`./.venv/bin/pytest -v`), `agy-bridge --version` and `./nearai_agy.py doctor --offline` both green.

---

### Phase V2.1 — Model Freshness, Automatic Fallback & Two-Layer DLP Guardrail
**Goal:** Surface `gpt-6.3-astra` / `claude-fable-5-2` / `glm-5.3` (Tinfoil TEE) dynamically, add trust-tier-safe failover, and enforce outbound secret protection on non-TEE routes.
- **Dynamic Frontier Refresh (`core/catalog.py`):**
  - Support floating model selectors (`latest:openai/gpt-*-astra`, `latest:anthropic/claude-fable-*`, `latest:z-ai/glm-*`) and `agy-bridge refresh-frontiers` that auto-probes new models with `--validate-tools` so upstream `no-tools` metadata no longer hides `openai/gpt-6.3-astra`.
  - Refresh [profiles/frontier.json](../../profiles/frontier.json) and `nearai-frontier` defaults (`gpt-6.3-astra`, `claude-fable-5-2`, `claude-sonnet-5-5`).
- **Trust-Tier-Preserving Fallback (`core/proxy.py`):**
  - Add ordered fallback chains + lightweight in-memory circuit breaker on HTTP `429`/`502`/`503`/`504` and connect/read timeouts.
  - Enforce hard invariant: TEE (`vllm`/`chutes`/`tinfoil`) may only fail over to another TEE model; `ext` may fail over to `ext` or TEE.
- **Two-Layer Privacy Guardrail (`core/privacy.py` + `core/proxy.py`):**
  - **Layer A (Local, zero-latency):** Deterministic secret scanner (OpenAI/Anthropic/AWS/GCP/GitHub tokens, PEM private keys, JWTs, high-entropy assignments) with `--dlp off|warn|redact|block` (default `warn`; `--strict-dlp` sets `block`).
  - **Layer B (TEE semantic gate):** Opt-in `--privacy-filter` pre-flight check using NEAR AI's TEE `openai/privacy-filter` (`$0.01/Mtok`) before forwarding prompts/diffs to any non-TEE peer.
- **Exit Gate:** Offline unit tests covering floating selectors, TEE-strict fallback refusal, circuit breaker recovery, and all 4 DLP modes (`off`/`warn`/`redact`/`block`) + mocked `privacy-filter`; live probe of `openai/gpt-6.3-astra`.

---

### Phase V2.2 — Multi-Model Adversarial Review (`council`) & Unified Cross-Peer Ledger
**Goal:** Turn the multi-peer fleet into a one-command adversarial review engine with unified cost visibility.
- **`agy-bridge council` & `agy-bridge diff-review` (`workflows/council.py`):**
  - Fan out a prompt, file set, or `git diff` (staged/unstaged/commit range) across 2–4 models concurrently using `concurrent.futures.ThreadPoolExecutor`.
  - Built-in presets: `--preset frontier` (`gpt-6.3-astra` + `claude-sonnet-5-5` + `grok-4.7`), `--preset tee-security` (`Qwen/Qwen3.8-27B` + `Qwen/Qwen3.8-27B-abliterated` + `DeepSeek-V4.1-Flash-1017` — 100% TEE), `--preset fast` (cheap workhorses).
  - Structured synthesis pass deduplicating findings into **Consensus Issues** (2+ models agree) vs. **Unique Catches**, with `--json` and Markdown output.
  - Respects `--dlp` / `--privacy-filter` automatically whenever a non-TEE model is in the panel.
  - Generate Antigravity skill `agy-council` so Gemini can invoke it pre-PR/pre-release.
- **Unified Cross-Peer Ledger (`core/ledger.py`):**
  - Extend `usage_ledger.jsonl` schema (backwards-compatible with v1 entries) with `peer` (`nearai`, `grok`, `local`, `openrouter`, `openai`, `anthropic`) and estimated zero-cost local savings (`lobster`/Ollama).
  - `agy-bridge ledger [--by-peer] [--since 30d]` summary table.
- **Exit Gate:** Offline unit tests for parallel fan-out, partial-failure resilience, synthesis formatting, TEE-only enforcement on `--preset tee-security`, and ledger aggregation; live smoke run on a small diff.

---

### Phase V2.3 — Universal Provider Presets & Peer Bridges (`local`, `codex`, `claude`)
**Goal:** Make `agy-bridge` the universal Antigravity control plane for any OpenAI-compatible provider plus optional Codex/Claude CLI subscriptions.
- **Universal Provider Presets (`peers/local.py`):**
  - `agy-bridge connect <preset>` (aliasing/extending `local-model run`):
    - `ollama` (auto-discovers installed models via `http://127.0.0.1:11434/api/tags`),
    - `mlx` / `lmstudio` / `llama-server` (including LAN `--allow-lan` like `lobster`),
    - `openrouter` (`https://openrouter.ai/api/v1`, `OPENROUTER_API_KEY`),
    - `openai` (`https://api.openai.com/v1`, `OPENAI_API_KEY`),
    - `anthropic` (via compatible gateway/key).
  - All presets automatically inherit `GatewayProxy` fallback, DLP, context-budget self-healing, and `--target cli|ide|app --isolated`.
- **Peer 4 — OpenAI Codex Bridge (`peers/codex.py`):**
  - Dual-auth detection: Path A (`codex` CLI OAuth / BYO ChatGPT subscription, supporting GPT-6.3 Astra Persistent Mode) and Path B (`OPENAI_API_KEY` via `GatewayProxy`).
  - Optional plugin `~/.gemini/config/plugins/codex/` (`codex-astra` subagent + skill + non-TEE privacy rules).
- **Peer 5 — Claude Code Bridge (`peers/claude.py`):**
  - Dual-auth detection: Path A (`claude` CLI OAuth / BYO Claude subscription) and Path B (`ANTHROPIC_API_KEY`).
  - Optional plugin `~/.gemini/config/plugins/claude-code/` (`claude-code` subagent + skill + non-TEE privacy rules).
- **Exit Gate:** Offline unit tests (mocked Ollama `/api/tags`, OpenRouter/OpenAI presets, mocked `codex`/`claude` CLI detection & strict plugin validation via `agy plugin validate --strict`).

---

### Phase V2.4 — Private Non-Chat TEE Utilities (Privacy Moat)
**Goal:** Unlock NEAR AI's unused `$0.01–$0.15/Mtok` TEE models as clean developer utilities and Antigravity skills.
- **Private Vision (`workflows/vision.py`):** `agy-bridge vision <image> --prompt "..."` using `Qwen/Qwen3-VL-30B-A3B-Instruct` (TEE `vllm`), with size/MIME validation and `agy-vision` skill.
- **Private Semantic Code Search (`workflows/search.py`):** `agy-bridge search index <dir>` + `agy-bridge search query "..."` using `Qwen/Qwen3-Embedding-0.6B` and `Qwen/Qwen3-Reranker-0.6B` (TEE `vllm`), storing a lightweight local SQLite/JSON index (`.gitignore`-aware, secret-file excluding).
- **Private Voice-to-Prompt (`workflows/transcribe.py`):** `agy-bridge transcribe <audio>` using `openai/whisper-large-v3` (TEE `vllm`) with optional `--copy` / pipe-to-prompt output.
- **Exit Gate:** Offline unit tests (mocked multipart/embedding/rerank/vision payloads, `.gitignore` + secret-file exclusion tests, strict TEE-only routing check); live smoke test on at least one TEE utility.

---

### Phase V2.5 — `v2.0.0` Release Polish, Dual-Peer Audit, Docs & Repo Rename Cutover
**Goal:** Audit, polish, and ship `antigravity-bridge v2.0.0`.
- Dogfood `agy-bridge council --preset tee-security` + `grok-4.7` audit across the new `src/agy_bridge/` modules and remediate any High/Medium findings.
- Update all documentation (`README.md`, `UserGuide.md`, `ArchitectureGuide.md`, `ExecutiveBrief.md`, `SECURITY.md`, `CHANGELOG.md`) and `.github/workflows/ci.yml` for Python 3.10–3.13.
- Verify `agy-bridge doctor`, `nearai-agy doctor` compat shim, all plugins (`agy plugin validate --strict`), and full test suite.
- Merge `v2 → main`, tag `v2.0.0`, and execute the GitHub repository rename (`nearai-antigravity` → `antigravity-bridge`).

---

### Phase V2.6 (Deferred / Post-`v2.0.0`) — Outbound MCP Server
- Optional `agy-bridge mcp-serve` (stdio MCP server) exposing TEE attestation preflight, `privacy-filter`, and `council` to external coding tools (Codex CLI, Claude Code, Cursor, Zed).
