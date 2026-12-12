# Architecture & Multi-Phase Plan: Colab GPU, Hugging Face Model Lab, Edge Shrinking & Multi-Peer Providers

**Status:** Planned (Ready for Phase 10)  
**Repository:** `nearai-antigravity`  
**Baseline:** `v1.1.1` (Phases 1–9 complete, 74/74 offline tests passing, CI green across Python `3.10–3.13`)

---

## 1. Vision & Strategic Goals

Extend `nearai-antigravity` from a single-backend NEAR AI bridge into a cohesive **Antigravity-centered multi-peer platform** while keeping the core Python 3.9+ stdlib-only and 100% backwards-compatible with existing `nearai` workflows:

1. **Dual Google Colab GPU Integration:** Support **both** official Google Colab paths:
   - **`googlecolab/colab-mcp`** (local `stdio` MCP bridge via `uvx`, hooked into an active signed-in browser Colab session — zero API keys/tunnels).
   - **`googlecolab/google-colab-cli`** (CLI + Antigravity plugin for runtime provisioning, file sync, and headless workflows).
2. **Any Hugging Face Model in Antigravity / Gemini:**
   - **Mode A first (Phase 11):** Zero-tunnel, in-session execution on Colab GPUs via `colab-mcp` / `colab-cli`.
   - **Mode B second (Phase 13):** Live OpenAI-compatible serving bridge (`vLLM` / `llama-server` / `mlx_lm.server`) routed through the hardened `GatewayProxy` so Colab-hosted **or** locally hosted models work natively in `agy`, IDE, Desktop App, and subagents.
3. **Hands-On LLM Learning & Shrinking Lab for Apple & Constrained Edge Hardware:**
   - Designed as an **inspectable, educational workshop** for learning how to evaluate, fine-tune (LoRA/distillation), and shrink LLMs.
   - Built around real target hardware profiles:
     - **Colab GPUs:** `T4` (16 GB VRAM), `L4` (24 GB), `A100` (40/80 GB), `H100` (80 GB).
     - **Apple Silicon Mac:** Fast local dev/test (`MLX` & `GGUF`).
     - **Edge / `lobster` → Lenovo ThinkCentre M90n-1 Nano IoT (Type 11AM):** Fanless industrial mini PC, **Intel Core i3 (8th-Gen), 8 GB RAM, 256 GB SSD, CPU-only**. Target LLM RAM budget: **~1.0–2.5 GB** (`0.5B–3B` `imatrix`-quantized GGUF via `llama.cpp`) so it can power offline AI in the [`OutageManagement`](../../OutageManagement/README.md) Local Outage Cockpit during grid + internet outages without starving Ubuntu, SQLite, or `pypowerwall-server`.
4. **Future-Proof Multi-Peer Plugin Architecture (Grok Ready):**
   - Establish a clean **Peer-Plugin Contract** under `~/.gemini/config/plugins/` so `nearai` (Peer 1), `colab-hf` (Peer 2), and `grok` (Peer 3, deferred to Phase 14) work together seamlessly under Gemini/Antigravity orchestration.

---

## 2. Architecture: Antigravity as Nexus Over Peer Plugins

```
                      ┌─────────────────────────────────────┐
                      │     Antigravity (Gemini + agy)      │
                      │   Unified Orchestrator & Routing    │
                      └────┬────────────┬──────────────┬────┘
                           │            │              │
                 ┌─────────▼───┐  ┌─────▼───────┐  ┌───▼────────────┐
                 │   nearai    │  │  colab-hf   │  │ grok (Phase 14)│
                 │  (Peer 1)   │  │  (Peer 2)   │  │   (Peer 3)     │
                 ├─────────────┤  ├─────────────┤  ├────────────────┤
                 │• TEE/Private│  │• colab-mcp  │  │• xAI OAuth /   │
                 │• Cheap bulk │  │• colab-cli  │  │  grok-cli /    │
                 │• Frontier   │  │• HF Fit Lab │  │  XAI_API_KEY   │
                 │• E2EE v4    │  │• Shrink/GGUF│  │• Live X / Web  │
                 │• Gateway    │  │• LoRA/Distil│  │• 2nd opinions  │
                 │  Proxy      │  │• Mode B     │  │                │
                 └─────────────┘  └──────┬──────┘  └────────────────┘
                                         │ Export GGUF / MLX
                                         ▼
                           Apple Silicon & Lenovo M90n-1
                           (Optional Mode B back to agy)
```

### 2.1 Shared Peer-Plugin Contract
Every peer plugin installed into `~/.gemini/config/plugins/<peer>/` (or workspace `.agents/plugins/<peer>/`) follows the same tested invariants from Phases 1–9:
- `plugin.json` — Plugin metadata, version, and entrypoints.
- `agents/*.md` — Specialist subagents using **only** the canonical Antigravity tool frontmatter (`view_file`, `write_to_file`, `replace_file_content`, `grep_search`, `find_by_name`, `list_dir`, `run_command`) to avoid tool-name alias collisions.
- `skills/<skill>/SKILL.md` — Focused, composable workflows (including educational explanations where appropriate).
- `rules/AGENTS.md` — Cost, compute-unit, and privacy routing rules.
- `bin/` — Thin helper scripts/wrappers.

### 2.2 Non-Negotiable Engineering & Security Invariants
1. **Zero-Dependency Core:** All new Python modules (`colab_hf.py`, etc.) use Python 3.9+ stdlib only. External tools (`uv`/`uvx`, `google-colab-cli`, `llama.cpp`, `unsloth`, `vllm`) are invoked externally or inside Colab runtimes, never imported as hard local dependencies.
2. **Strict Privacy Boundary (TEE vs. Non-TEE):**
   - Google Colab runtimes are **NOT** hardware-attested TEEs.
   - Plugin rules (`rules/AGENTS.md`) and skills MUST prohibit sending confidential secrets, private keys, or regulated/proprietary code destined for `nearai-private` to Colab runtimes.
   - Synthetic or sanitized datasets only when fine-tuning or evaluating on Colab.
3. **Colab Compute-Unit Hygiene:**
   - Always check/reuse existing runtimes (`list_runtimes`) before spawning new ones.
   - Enforce explicit execution timeouts and automatic/guided teardown (`delete_session` / stop) so idle VMs never silently drain monthly Google AI Pro/Ultra Colab compute units.
4. **Atomic Config & Secret Hygiene:**
   - Any edits to `~/.gemini/config/mcp_config.json`, `settings.json`, or `jetski_state.pbtxt` use atomic `NamedTemporaryFile` + `fsync` + `os.replace` with `.bak` safety backups and secret redaction.
5. **100% Offline-Testable:**
   - Every phase adds offline unit tests (no live network/GPU required in CI) so `./.venv/bin/pytest -v` and GitHub Actions CI (`Python 3.10–3.13`) stay green.

---

## 3. Multi-Phase Roadmap (Phases 10–14)

Each phase is scoped for a dedicated session. At the end of each phase, update `ResumeWork.md` with completed work, verification results, and the exact resume prompt for the next phase.

---

### Phase 10 — Foundation: Peer-Plugin Contract & Dual Colab Bridge (`colab-hf`)
**Goal:** Establish the `colab-hf` module, CLI subcommands, peer plugin skeleton, and dual Colab bridge (`colab-mcp` + `google-colab-cli`) with health diagnostics and privacy/compute guardrails.

**Deliverables:**
- New stdlib module [`colab_hf.py`](../../colab_hf.py) wired into [`nearai_agy.py`](../../nearai_agy.py) via `./nearai_agy.py colab <subcommand>`:
  - `colab status` — Inspect `uv`/`uvx`, `colab-mcp` entry in `~/.gemini/config/mcp_config.json`, `google-colab-cli` binary/plugin, and `~/.gemini/config/plugins/colab-hf/` install state.
  - `colab setup [--mcp] [--cli] [--plugin] [--workspace] [--dry-run] [--force]` — Atomically configure `colab-mcp` in `mcp_config.json` (with `.bak`), guide/install `google-colab-cli` plugin, and install the `colab-hf` peer plugin.
  - `colab uninstall [--mcp] [--plugin]` — Cleanly remove plugin and/or `colab-mcp` config entry.
- Peer plugin generated at `~/.gemini/config/plugins/colab-hf/`:
  - `plugin.json`
  - `rules/AGENTS.md` — 3-tier routing (NEAR AI TEE vs. Cloud APIs vs. Colab GPU), strict non-TEE privacy boundary, and Colab compute-unit lifecycle hygiene.
  - `agents/colab-gpu.md` — General Colab GPU operator subagent (canonical tool frontmatter, `flash_lite` wrapper-friendly).
  - `skills/colab-runtime/SKILL.md` — Runtime discovery, GPU selection (`T4`/`L4`/`A100`), safe execution, artifact download, and teardown.
- Extend `./nearai_agy.py doctor` with a non-fatal **Colab GPU / HF Lab** section.
- Offline unit tests in `tests/test_colab_hf.py` covering atomic `mcp_config.json` merge/uninstall, plugin generation, canonical tool-frontmatter validation, and `doctor` integration.
- **Live Verification (on this Mac):** Install `uv`, run `colab setup`, verify `colab-mcp` and/or `google-colab-cli` connect cleanly and detect a Colab GPU (`torch.cuda.is_available()`).

**Exit Criteria:**
- All existing 74+ tests + new `tests/test_colab_hf.py` pass offline.
- `./nearai_agy.py doctor` and `./nearai_agy.py colab status` report green.
- Live Colab GPU smoke check succeeds (or cleanly documents any browser-auth step).

---

### Phase 11 — Hugging Face Model Lab (Mode A: Hardware Fit Advisor & In-Session Runner)
**Goal:** Enable inspecting *any* Hugging Face model, understanding whether it fits Colab / Apple / Lenovo M90n-1 hardware, and running/evaluating it on a Colab GPU (Mode A — zero tunneling).

**Deliverables:**
- **Hardware Profile Registry** in `colab_hf.py`:
  - `colab-t4` (16 GB VRAM), `colab-l4` (24 GB VRAM), `colab-a100-40` (40 GB VRAM), `colab-a100-80` (80 GB VRAM), `colab-h100` (80 GB VRAM).
  - `apple-silicon` (configurable unified memory, e.g., 16/24/32/64 GB).
  - `m90n-edge` (Lenovo ThinkCentre M90n-1 Nano IoT: 8 GB RAM, CPU-only, fanless, conservative 2.0–2.5 GB LLM RAM budget).
- **Educational VRAM & Hardware Fit Advisor** (`./nearai_agy.py colab fit <hf-model-id> [--target all|m90n-edge|...] [--context 4096] [--explain]`):
  - Fetches HF `config.json` (or accepts offline JSON/mock in tests).
  - Computes and *explains in plain English*: parameter count, weight footprint across `FP16`, `FP8`, `Q8_0`, `Q4_K_M`, `Q3_K_S`, `Q2_K`, KV-cache memory at chosen context length, overhead margin, recommended runtime (`vLLM`, `llama.cpp`, `MLX`), and go/no-go verdict per hardware target.
- **Mode A HF Runner & Comparator:**
  - `skills/hf-model-lab/SKILL.md` & `agents/colab-hf.md` — Guided workflow to load any HF model on Colab GPU, run prompt/tool-calling tests, and compare quality & latency side-by-side against Gemini and NEAR AI models.
  - Reusable Colab Python snippet generator (`./nearai_agy.py colab script-hf <hf-model-id> ...`) for reproducible execution via either `colab-mcp` or `google-colab-cli`.
- Offline unit tests for parameter/VRAM/KV-cache math, hardware-profile verdicts, and script generation.

**Exit Criteria:**
- `./nearai_agy.py colab fit Qwen/Qwen2.5-1.5B-Instruct --explain` produces accurate, beginner-friendly sizing for Colab, Apple Silicon, and `m90n-edge`.
- Live Mode A run loads an HF model on Colab GPU and returns evaluated output + metrics.

---

### Phase 12 — Model Shrinking & Tailoring Workshop (Apple Silicon & Lenovo M90n-1)
**Goal:** Build an interactive, educational workshop for shrinking (`GGUF` + `imatrix` + `MLX`) and tailoring (LoRA fine-tuning & distillation) small models on Colab GPUs, then running them locally on Apple Silicon and the Lenovo M90n-1.

**Deliverables:**
- **Quantization & Shrinking Skill (`skills/hf-shrink/SKILL.md`):**
  - Guided Colab workflow using `llama.cpp` (and `mlx-lm` for Apple Silicon):
    1. Download a small base model (0.5B–3B, e.g., Qwen / Gemma / SmolLM / Llama-3.2).
    2. Generate an **importance matrix (`imatrix`)** using a calibration text sample (dramatically improves quality at `Q3`/`Q2` sizes!).
    3. Quantize into multiple tiers (`Q8_0`, `Q4_K_M`, `Q3_K_S`, `Q2_K`) and benchmark size (MB), RAM footprint, perplexity, and sample answers.
    4. Pull the winning `.gguf` (and optional MLX folder) back locally with copy-paste commands to run on Apple Silicon and the Lenovo M90n-1.
- **Guided LoRA Fine-Tuning & Distillation Skill (`skills/hf-finetune/SKILL.md`):**
  - Cross-peer workflow combining **NEAR AI + Colab GPU**:
    1. Use `nearai-general` (`--budget cheap`) or `nearai-frontier` to synthesize a small, clean, sanitized JSONL instruction dataset (e.g., offline `OutageManagement` outage-runway & cockpit Q&A).
    2. Run Unsloth / TRL LoRA fine-tuning on Colab GPU with live loss monitoring and plain-English checkpoints explaining epochs, learning rate, LoRA rank (`r`), and overfitting.
    3. Merge LoRA → quantize to GGUF → run side-by-side **Base vs. Fine-Tuned vs. Quantized** evaluation.
- **Beginner-Friendly Reference Guide:** [`docs/LLM_SHRINKING_GUIDE.md`](../LLM_SHRINKING_GUIDE.md) explaining parameters, precision, quantization, `imatrix`, KV cache, LoRA, and distillation tied directly to the repo's commands.
- Offline unit tests for dataset schema validation, script/notebook templates, and benchmark report parsing.

**Exit Criteria:**
- End-to-end shrinking run produces a verified `<2 GB` GGUF model tested locally on Apple Silicon (and ready to deploy to the Lenovo M90n-1).
- Guided LoRA run demonstrates measurable before/after improvement on a narrow domain task.

---

### Phase 13 — Mode B Live Serving Bridge (Colab HF & Local Edge → Native Antigravity)
**Goal:** Allow any OpenAI-compatible model served from **Colab GPU** (`vLLM` / `llama-server` over authenticated tunnel/proxy) **or** **locally on Apple Silicon / Lenovo M90n-1** (`llama-server` / `ollama` / `mlx_lm.server`) to run natively inside Antigravity (`agy`, IDE, Desktop App, or subagent).

**Deliverables:**
- Generalize `GatewayProxy` and `sync_custom_models()` / `sync_jetski_state()` in `nearai_agy.py` so custom local/remote OpenAI-compatible endpoints get the same `ErrNoMessagesFit` token-budget protection and hardened loopback proxying.
- CLI commands:
  - `./nearai_agy.py colab serve <hf-model-id> [--quant ...] [--target cli|ide|app]` — Spin up Mode B serving + attach Antigravity.
  - `./nearai_agy.py local-model run --url http://127.0.0.1:8080/v1 --model <name> [--target cli|ide|app]` — Connect a local Apple Silicon or LAN Lenovo M90n-1 `llama-server` directly to Antigravity.
- Security guardrails: strict URL validation (loopback / explicit LAN opt-in / HTTPS), ephemeral bearer token for Colab tunnels, clean teardown on exit.
- Offline unit tests for custom endpoint proxying, URL validation, and `settings.json` budget sync.

**Exit Criteria:**
- Antigravity (`agy`) successfully chats and executes a basic tool call against a local `llama-server` (shrunk GGUF model) and/or a Colab-served HF model.

---

### Phase 14 — Grok (`xai`) Peer Plugin (Deferred Seam)
**Goal:** Bring your monthly Grok subscription / xAI access into Antigravity as **Peer 3** using the shared Peer-Plugin Contract from Phase 10.

**Deliverables:**
- New stdlib module `grok_peer.py` + `./nearai_agy.py grok {setup,status,doctor,uninstall}`.
- Auth adapter supporting:
  - Official xAI OAuth ("Bring Your Own Subscription") / `grok-cli` bridge (preferred for monthly consumer subscription usage), **and/or**
  - Standard `XAI_API_KEY` (`https://api.x.ai/v1`, OpenAI-compatible).
- Peer plugin `~/.gemini/config/plugins/grok/`:
  - `agents/grok-live.md` (real-time X/web context & independent second opinions).
  - `skills/grok-second-opinion/SKILL.md` and routing rules in `rules/AGENTS.md` alongside `nearai` and `colab-hf`.
- Offline unit tests & `doctor` integration.

---

## 4. Comprehensive Use-Case Catalog & Modular Skill Backlog

To ensure none of the ideas from our initial design & brainstorming session are lost, the table below maps **every** discussed use case to either its core phase (Phases 10–14) or an opt-in modular skill pack that plugs cleanly into the `colab-hf` peer plugin once the foundation is in place:

| Category | Use Case | Cross-Peer Workflow (Gemini + NEAR AI + Colab + Edge) | Target Phase / Backlog |
| :--- | :--- | :--- | :--- |
| **HF LLMs (Mode A)** | Zero-day / niche / newly released HF models & custom checkpoints | Load on Colab GPU via `colab-mcp`/`colab-cli`, inspect VRAM fit, test prompts & tool-calling | **Phase 11** |
| **HF Arena & Eval** | Cross-provider Model Arena (Gemini vs. NEAR AI vs. Colab HF vs. Local GGUF) | Extend `probe` / `pro benchmark` to compare quality, tool-calling pass rate, latency, VRAM, and cost | **Phase 11–12** |
| **Shrinking & Quantization** | Shrink 0.5B–3B models for Apple Silicon (`MLX`/`GGUF`) & Lenovo M90n-1 (`GGUF` + `imatrix`) | Build importance matrix (`imatrix`) on Colab GPU → quantize (`Q8_0`, `Q4_K_M`, `Q3_K_S`, `Q2_K`) → compare size/RAM/speed/perplexity → export locally | **Phase 12** |
| **Fine-Tuning & Distillation** | Repo/domain-specialized LoRA Factory (e.g., offline `OutageManagement` Local Outage Cockpit AI) | `nearai-general` (`--budget cheap`) or `nearai-frontier` generates sanitized Q&A / reasoning traces → Colab GPU runs Unsloth/TRL LoRA → merge & quantize to GGUF → test before vs. after | **Phase 12** |
| **Native Serving (Mode B)** | Chat/code directly in `agy` / IDE / App against a Colab-hosted HF model **or** a local Apple/M90n-1 `llama-server` | Route `vLLM` / `llama-server` / `ollama` / `mlx_lm.server` through hardened `GatewayProxy` + automatic `settings.json` context-budget sync | **Phase 13** |
| **Grok Integration** | Real-time X/web search & independent second opinions using monthly Grok subscription | Peer 3 (`grok`) via official xAI OAuth ("Bring Your Own Subscription") / `grok-cli` bridge (note: consumer SuperGrok/X Premium does *not* include free xAI Console API credits; `XAI_API_KEY` remains optional fallback) | **Phase 14** |
| **Multimodal HF Specialists** | Vision/OCR (`Qwen-VL`, `Docling`, `olmOCR`) & Audio (`whisper-large-v3`, `Kokoro` / `F5-TTS` voiceovers e.g. for `docs/VIDEO_SCRIPT.md`) | Colab GPU parses PDFs/tables/screenshots into Markdown or transcribes/synthesizes audio; results return to Gemini | **Opt-in Skill Pack** (`hf-multimodal`) |
| **Embeddings & Local RAG** | High-throughput codebase/doc indexing (`BGE-M3`, `Qwen3-Embedding`, `Jina`, `Nomic`) | Batch-embed 100k+ chunks on Colab GPU in seconds → pull compact `FAISS` / `LanceDB` / `SQLite-vec` index back locally for Antigravity | **Opt-in Skill Pack** (`hf-rag-index`) |
| **CUDA / Kernel Optimization** | PyTorch / Triton / CUDA / JAX kernel dev & profiling loop | `nearai-deepseek` writes/optimizes kernels → Colab GPU compiles, runs & profiles (`torch.profiler`) → `nearai-compress` summarizes verbose logs back to Gemini | **Opt-in Skill Pack** (`colab-gpu-bench`) |
| **Data Science & Simulation** | GPU DataFrames (`cuDF`/RAPIDS), XGBoost/LightGBM, Optuna sweeps, Monte Carlo & backtesting | Offload heavy tabular/simulation runs from lightweight local machines to Colab GPUs with artifact pull-back | **Opt-in Skill Pack** (`colab-datasci`) |
| **Creative, Media & 3D** | ComfyUI / `diffusers` (Flux, Wan, LTX-Video, SDXL) for mockups/assets/synthetic test data; Blender Cycles/OptiX 3D rendering; `Trellis`/`TripoSR`/3DGS | Highlighted in source video (`zgUVAMLCWGk`); orchestrate heavy media/3D pipelines remotely on Colab GPUs | **Opt-in Skill Pack** (`colab-media-3d`) |
| **Advanced Shrinking** | Structured pruning & vocabulary trimming experiments | Next-level learning exercises after mastering `imatrix` quantization & LoRA distillation | **Opt-in Learning Lab** (Post-Phase 12) |
| **Unified Cost & Routing** | Extend `pro recommend` & `pro ledger` across NEAR AI USD spend, Colab compute units, and Grok quota | Policy-aware routing across Trust Tier 1 (NEAR AI TEE), Tier 2 (Gemini/NEAR AI/Grok APIs), and Tier 3 (Colab Ephemeral GPU) | **Cross-Cutting** (Phases 10–14) |

---

## 5. Origin & Ecosystem Research Notes

- **Inspiration Video:** *"Google Colab MCP Setup: Free NVIDIA GPUs for AI Agents"* (`https://www.youtube.com/watch?v=zgUVAMLCWGk`) — demonstrates using monthly Google Colab compute units bundled in Google AI Pro/Ultra plans (plus free-tier T4s) via MCP to give AI agents (Antigravity, Cursor, Claude Code) cloud NVIDIA GPUs for ComfyUI, Blender MCP, Ollama, and ML workflows.
- **Colab Integration Options Researched:**
  1. `googlecolab/colab-mcp` — Local `stdio` MCP server via `uvx git+https://github.com/googlecolab/colab-mcp`, authenticating via an active signed-in browser Colab tab (no API keys, OAuth JSON, or tunnels).
  2. `googlecolab/google-colab-cli` — Official CLI & Antigravity plugin (`agy plugin install https://github.com/googlecolab/google-colab-cli`) for runtime provisioning, file sync, and headless automation.
  3. `colaboratory.googleapis.com/mcp` — Hosted Google Cloud MCP endpoint using OAuth 2.0 / GCP IAM (`roles/mcp.toolUser`) for managed cloud setups (kept as a documented future option).
- **Local Edge Hardware Context:** `lobster` (older Ubuntu Mac mini) is being replaced by a **Lenovo ThinkCentre M90n-1 Nano IoT (Type 11AM)** — fanless ruggedized chassis, Intel Core i3 (8th-Gen), 8 GB RAM, 256 GB SSD, integrated Intel UHD Graphics (CPU-only). Used in [`../OutageManagement`](../../OutageManagement/README.md) as the Local Thin Edge + Standalone Local Outage Cockpit.

---

## 6. Session Workflow Convention

1. Start each phase in a **fresh Antigravity session** using the copy-paste prompt in [`ResumeWork.md`](../../ResumeWork.md).
2. Complete deliverables + offline unit tests + live verification for that phase.
3. Update `ResumeWork.md` at the end of the session with:
   - What shipped (files, commits, test counts, live verification notes).
   - Any newly discovered invariants or hardware lessons.
   - The updated copy-paste prompt for the next phase.
