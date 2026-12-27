# Antigravity Bridge (`agy-bridge`) for Google Antigravity (CLI, IDE & Desktop App)

> *Independent, unofficial community project (MIT) — not affiliated with, endorsed by, or sponsored by Google LLC or NEAR AI.*

Bridge **Google Antigravity CLI (`agy`)**, **Antigravity IDE**, and **Antigravity Desktop App** with **NEAR AI Cloud** (including TEE-classified models, DeepSeek, Qwen, GPT-6.3 Astra, and Anthropic Claude), **local/LAN OpenAI-compatible servers** (`ollama`, `mlx`, `lmstudio`, `llama-server`, `vLLM`), **cloud presets** (`openrouter`, `openai`, `anthropic`), **Google Colab GPUs**, **Grok (xAI)**, **OpenAI Codex**, and **Claude Code**.

Pure Python 3.10+ standard library core (`dependencies = []`; optional `[verifiers]`, `[e2ee]`, `[sdk]`, and `[adk]` extras available). Primary CLI: `agy-bridge` (with backwards-compatible `nearai-agy` and `./nearai_agy.py` shims).

> [!IMPORTANT]
> **Trust Boundary:** This tool routes requests and collects attestation evidence, but does **not** independently prove remote TEE execution end-to-end (`overall: unverified` until upstream verification contracts are published — see [`SECURITY.md`](SECURITY.md)). The `private` profile is **fail-closed** by default. Google Colab and Grok (xAI) are **non-TEE** external services; never send secrets or confidential code there.

---

## Antigravity Bridge Assistant (`v2.3.0`)

The opt-in `agy-bridge-ui` companion puts team selection, usage and readiness checks beside your conversation. Live tests verified the `aux_pane` in Antigravity Desktop App `2.42.0` and IDE `2.8.0`. Use `agy` CLI `1.6.1` for installation, management and terminal workflows.

With the bridge installed, run

```sh
agy-bridge ui setup
agy-bridge ui status --json
```

Invoke `open_agy_bridge_assistant` in the App or IDE. Choose a team and click **Attach** to add context. You send the prompt yourself.

![Antigravity Bridge Assistant Team tab in Antigravity Desktop App (dark theme, Swarm mode with attached context pill)](docs/assets/assistant/app-team.png)

*Reproduce the captures with `cd ui && npm run screenshots` against disposable, sanitized fixtures.*

## Why developers use Antigravity Bridge

**Keep your IDE. Choose your intelligence. Control your costs.**

Antigravity Bridge lets you use cloud, local, and specialist AI models together inside your existing Google Antigravity workflow (or expose its review, DLP, and attestation tools to other IDEs via MCP):

- **Hit a usage limit or provider outage?** Switch to another configured provider, subscription, or local model and keep coding.
- **Stuck in a debugging loop?** Keep Gemini in the driver's seat and pull in Claude, DeepSeek, or Codex for a fresh hypothesis.
- **Don't trust an AI-generated patch?** Run a multi-model `council` or `diff-review --staged` before merging.
- **Burning frontier tokens on routine work?** Delegate log summaries, docstrings, and repetitive edits to cheap 1M-context or local models, and track spend + estimated savings in one ledger.
- **Already own a Mac Studio, Mac mini, or GPU workstation?** Connect Ollama, MLX, LM Studio, or `llama-server` locally or over your LAN (`--allow-lan`), or spin up on-demand Google Colab GPUs.
- **Working with sensitive code?** Inspect keyless TEE attestation evidence before sending tokens, run local-SQLite semantic code search (auto-skipping `.env`/keys), and enforce Two-Layer DLP before non-TEE calls.
- **Evaluating a new model or separating client projects?** Run side-by-side `--isolated` IDE/CLI sessions with live tool-calling probes (`probe --validate-tools`).
- **Using Codex CLI, Claude Code, Cursor, or Zed?** Expose `tee_attestation_preflight`, `privacy_filter`, and `council_review` over standard stdio MCP (`agy-bridge mcp-serve`), plus opt-in `quota_status` and root-jailed `semantic_search` (`--enable-swarm-tools`).
- **Running native Antigravity `/swarm` sessions?** Add pre-flight checks (`doctor --swarm`), snapshot-diffing `quota`, tiny-ack `--out --ack-json` outputs, advisory `colab lease`, or launch a multi-upstream Virtual Router (`swarm-tee`, `swarm-budget`, `swarm-hybrid`) with reservation-based `--max-spend-usd` protection.
- **Graduating shrunk open models safely?** Manage Hosted Colab sessions (`colab hosted`), bundle sanitized Kaggle weekly-quota kernels (`kaggle status|fit|bundle`, non-TEE, `pricing_source="unknown"`), and run held-out local acceptance suites (`graduate init-suite|run`) before registering locally.
- **Evidence-backed reviews & full-page Command Center (`v2.6`):** Attach sanitized runtime logs to `council`/`diff-review` (`--evidence [KIND:]PATH`, or inline `evidence_text` over MCP) with explicit `static_review_only` vs. `runtime_evidence_attached` labeling, open the `global` Bridge Command Center (`open_agy_bridge_command_center`), and inspect `.agy-profile.json`, `.attest.json`, and `.council.json` read-only (`open_agy_bridge_file_viewer`).
- **Snapshots, async batch, Cloud Run GPU & interoperability (`v2.7`):** Check sanitized SHA-256-verified compatibility snapshots (`compat`), run DLP-gated async non-TEE batch offload (`batch`) and sanitized `eval decisions`, plan/probe scale-to-zero IAM-authenticated Cloud Run GPU vLLM peers (`cloudrun`), export A2A v0.3.0 Agent Cards (`a2a`), inspect optional `[sdk]`/`[adk]` adapters (`adapter`), and scope MCP servers with `--allow-tools` / `--caller-role` (plus `Watch`-status opt-in Streamable HTTP MCP).

---

## 60-Second Quick Start

### 1. Clone (recommended for `bin/` forwarders) or install via pip & set your NEAR AI API key

```bash
# Mode A: Git clone (recommended — includes all bin/nearai-* forwarders & IDE/App launchers)
git clone https://github.com/seamusclawbot/antigravity-bridge.git && cd antigravity-bridge

# Mode B: Optional pip install (puts `agy-bridge` and `nearai-agy` CLIs on PATH)
pip install agy-bridge
# pip install "agy-bridge[verifiers]"
# pip install "agy-bridge[e2ee]"

# Editable installs from the cloned repository
# pip install -e .                 # stdlib-only core (run `agy-bridge run frontier`, `agy-bridge connect ollama`, etc.)
# pip install -e ".[verifiers]"    # include optional TDX/NRAS/OHTTP/signature verifiers
# pip install -e ".[e2ee]"         # include optional E2EE v4 transport (Python 3.12+)

# Option A: Interactive setup (asks [y/N] before saving to mode-0600 config.json)
agy-bridge init   # or ./nearai_agy.py init

# Option B: Keep your key purely in the shell environment (never written to disk)
export NEAR_AI_KEY="sk-..."
```

> Verify everything is ready at any time with `agy-bridge doctor` (or `./nearai_agy.py doctor`).

### 2. Pick how you want to use NEAR AI in Antigravity

| Goal | Command |
| :--- | :--- |
| **Launch Antigravity CLI** with top frontier models (OpenAI, Claude, Gemini, etc.) | `./bin/nearai-frontier` |
| **Launch Antigravity CLI** with Qwen open-weight models | `./bin/nearai-qwen` |
| **Launch Antigravity IDE** side-by-side with your existing IDE window | `./bin/nearai-ide-frontier --isolated .` |
| **Launch Antigravity Desktop App** side-by-side | `./bin/nearai-app-qwen --isolated` |
| **Use TEE-only (`private`) models** *(checks attestation first; fails closed by default)* | `./bin/nearai-private-check` then `./bin/nearai-private --allow-unverified` |
| **Keep Gemini as main agent + add NEAR AI specialist subagents** *(Method 2)* | `agy-bridge pro setup` then open a new `agy` / IDE chat |
| **Connect any local/cloud provider preset** (`ollama`, `mlx`, `litert`, `openrouter`, `openai`, `anthropic`, `grok`, `gemini`) | `agy-bridge connect ollama` *(or `connect litert` / `connect gemini --dlp redact`)* |
| **Live CLI `statusLine` widget** *(zero-network context %, quota, trust, spend, Colab leases)* | `agy-bridge statusline --snippet` |
| **Run multi-model adversarial review** (`frontier`, `tee-security`, `fast`, `--template debug-hypotheses`) | `agy-bridge diff-review --staged` |
| **Package & validate `Bridge Council` Marketplace plugin** | `agy-bridge marketplace build-council --out ./dist/bridge-council` or download `bridge-council-vX.Y.Z.zip` attached to [GitHub Releases](https://github.com/seamusclawbot/antigravity-bridge/releases). |
| **Refresh floating `latest:*` frontier selectors** | `agy-bridge refresh-frontiers` |
| **Private TEE vision / semantic search / voice transcription** | `agy-bridge vision`, `agy-bridge search`, `agy-bridge transcribe` |
| **Unified cross-peer spend & local-savings ledger** | `agy-bridge ledger --by-peer --since 30d` |
| **Async non-TEE batch offload with mandatory Layer-A DLP** | `agy-bridge batch submit --input jobs.jsonl --dry-run` |
| **Plan a scale-to-zero IAM-authenticated Cloud Run GPU vLLM peer** *(dry-run, non-TEE)* | `agy-bridge cloudrun plan --project <proj> --model <hf-model>` |
| **Expose TEE preflight, `privacy_filter`, and `council_review` via stdio MCP** | `agy-bridge mcp-serve` *(add `--enable-ui` for inline cards, `--untrusted-workspace` to block git diff, `--allow-tools`/`--caller-role external` for server-side scoping; `--transport http --allow-http-mcp` is Watch-status opt-in only)* |
| **Export read-only A2A Agent Card or inspect optional SDK/ADK adapters** | `agy-bridge a2a export` / `agy-bridge adapter status --json` *(optional extras: `[sdk]`, `[adk]`)* |

---

## Why this tool exists

NEAR AI currently lists ~65 models and updates its catalog frequently, while Antigravity:
1. **Hard-caps `AGY_LLM_GATEWAY_MODELS` at 32 entries** (silently discarding extras, with tier slots consuming from the same pool).
2. **Requires positive token limits in `settings.json` / `jetski_state.pbtxt`** (without them, `agy` computes a negative context budget and crashes with `ErrNoMessagesFit`).
3. **Injects `reasoning_effort` for `anthropic/*`**, which NEAR AI rejects with HTTP 400 unless stripped by a local loopback proxy.

`nearai_agy.py` solves all three automatically — separating **intent** (`profiles/*.json`) from **snapshot**, syncing token budgets atomically, running a hardened loopback proxy (`127.0.0.1`), and shipping ready-to-run forwarders in `bin/`.

| Piece | Lives in | Changes |
|---|---|---|
| Intent ("all Qwen models with tools, capped at 12") | `profiles/*.json` (committed) | rarely |
| Live catalog | NEAR AI API, cached 1h | constantly |
| Generated launcher | `bin/nearai-<name>` | 19-line clean forwarder |

---

## Documentation

| Document | Read it when you want… |
|---|---|
| [`UserGuide.md`](UserGuide.md) | step-by-step onboarding, CLI/IDE/App workflows, Method 2 subagents, and troubleshooting |
| [📺 33-Episode YouTube Series](https://www.youtube.com/playlist?list=PLJzVZZT1DsoQ) | 2–3 minute prompt-first walkthroughs for all 17 Use Cases (`Ep 00`–`Ep 32`) |
| [`docs/USE_CASE_MATRIX.md`](docs/USE_CASE_MATRIX.md) | living Use-Case & Command Coverage Matrix (`UC01`–`UC14`, `UC16`–`UC18`, full CLI/profile/plugin/MCP reconciliation, 32-episode series tracker) |
| [`docs/use-cases/`](docs/use-cases/) | 17 prompt-first Use Case playbooks (`01`–`14`, `16`–`18`) with concrete developer prompts, commands, and trust/cost boundaries |
| [`ExecutiveBrief.md`](ExecutiveBrief.md) | a one-page overview of private TEE coding, guarantees, and deployment modes |
| [`SECURITY.md`](SECURITY.md) | security boundary, vulnerability reporting, incident response, and attestation policy |
| [`ArchitectureGuide.md`](ArchitectureGuide.md) | internals, engineering invariants, proxy hardening, and testing strategy |
| [`docs/gateway-capability-matrix.md`](docs/gateway-capability-matrix.md) | confirmed Gateway endpoints, evidence semantics, and verification limits |
| [`docs/verification-contract-answers.md`](docs/verification-contract-answers.md) | researched cryptographic verification specifications (TDX, NRAS, OHTTP, signatures) |
| [`docs/verification-contract-questions.md`](docs/verification-contract-questions.md) | remaining upstream verification contract questions for NEAR AI |
| [NEAR AI Stats](https://near.ai/stats) | live NEAR AI model uptime, latency, and throughput dashboard |
| [`docs/LLM_SHRINKING_GUIDE.md`](docs/LLM_SHRINKING_GUIDE.md) | beginner-friendly guide to LLM sizing, quantization, `imatrix`, KV cache, LoRA, and edge shrinking |
| [`docs/plans/COLAB_HF_MULTI_PEER_PLAN.md`](docs/plans/COLAB_HF_MULTI_PEER_PLAN.md) | multi-peer architecture & roadmap across NEAR AI, Colab/HF, local edge, and Grok |
| [`docs/plans/V2_ANTIGRAVITY_BRIDGE_PLAN.md`](docs/plans/V2_ANTIGRAVITY_BRIDGE_PLAN.md) | v2.0 (`antigravity-bridge` / `agy-bridge`) clean-sheet architecture, fallback, DLP, council & peer roadmap |
| [`examples/`](examples/) | runnable walkthrough scripts (`sample_nearai_agy.sh` for Method 1, `sample_nearai_agyPro_agents.sh` for Method 2) |
| [`docs/VIDEO_SCRIPT.md`](docs/VIDEO_SCRIPT.md) | voiceover script and screen-recording guide for a 4.5-minute walkthrough |

### Use-Case Playbooks (`docs/use-cases/`)

Each playbook pairs plain-English Antigravity prompts with what `agy-bridge` automates behind the scenes, exact CLI commands, and trust/cost boundaries (tracked in [`docs/USE_CASE_MATRIX.md`](docs/USE_CASE_MATRIX.md)):

| Playbook | Focus |
| :--- | :--- |
| [`01-nearai-models-and-routing.md`](docs/use-cases/01-nearai-models-and-routing.md) | NEAR AI catalog discovery, profiles, Method 1 & Method 2 delegation, recommendations & benchmarks |
| [`02-colab-hugging-face-lab.md`](docs/use-cases/02-colab-hugging-face-lab.md) | Google Colab GPUs & Hugging Face Lab (`list-hf`, `fit`, `script-hf`, `shrink-hf`, `finetune-hf`, `serve`) |
| [`03-multi-model-council.md`](docs/use-cases/03-multi-model-council.md) | Multi-model adversarial code & diff review (`council`, `diff-review`) |
| [`04-breaking-debugging-loops.md`](docs/use-cases/04-breaking-debugging-loops.md) | Pulling in independent specialist models to break debugging loops |
| [`05-quotas-and-outages.md`](docs/use-cases/05-quotas-and-outages.md) | Automatic trust-preserving proxy failover, retries, and alternate routes |
| [`06-local-and-lan-models.md`](docs/use-cases/06-local-and-lan-models.md) | Local & LAN OpenAI-compatible servers (`ollama`, `mlx`, `lmstudio`, `llama-server`, `litert`, `local-model run\|silicon`) |
| [`07-private-routing-attestation-e2ee.md`](docs/use-cases/07-private-routing-attestation-e2ee.md) | Private TEE routing, abliterated open weights, attestation preflight, and opt-in E2EE |
| [`08-private-non-chat-utilities.md`](docs/use-cases/08-private-non-chat-utilities.md) | Private TEE `vision`, semantic `search` (`--backend tee\|local`, `status`, `purge`), and Whisper `transcribe` (plus 30s Gemma 4 WAV budget helper) |
| [`09-external-subscriptions-and-dlp.md`](docs/use-cases/09-external-subscriptions-and-dlp.md) | Reusing Codex, Claude Code, Grok, and external APIs with Two-Layer DLP |
| [`10-budget-and-ledger.md`](docs/use-cases/10-budget-and-ledger.md) | Cost-tiered delegation (`--budget`) and the unified cross-peer usage ledger |
| [`11-onboarding-and-diagnostics.md`](docs/use-cases/11-onboarding-and-diagnostics.md) | First setup (`init`, `doctor`, `sync-settings`), `--isolated` sessions, `probe`, `smoke-test`, `systems-test` |
| [`12-outbound-mcp-server.md`](docs/use-cases/12-outbound-mcp-server.md) | Exposing `tee_attestation_preflight`, `privacy_filter`, and `council_review` via `mcp-serve` |
| [`13-swarm-and-virtual-router.md`](docs/use-cases/13-swarm-and-virtual-router.md) | Native `/swarm` integration (`doctor --swarm`, `quota`, `--ack-json`, `colab lease`) & multi-upstream Virtual Router (`swarm-tee`, `swarm-budget`, `swarm-hybrid`) |
| [`14-lightweight-side-pane-ui.md`](docs/use-cases/14-lightweight-side-pane-ui.md) | Choose a team, review usage and checks, then attach preferences. |
| [`16-privacy-preserving-delegation.md`](docs/use-cases/16-privacy-preserving-delegation.md) | Offline data-flow inspection (`privacy explain\|simulate\|validate`), fresh-context dispatch & minimal `UC16` receipts |
| [`17-scheduled-watchdogs-and-model-drift.md`](docs/use-cases/17-scheduled-watchdogs-and-model-drift.md) | Model drift baselines (`drift`), zero-LLM watchdogs & draft-only audits (`watchdog`), Desktop-App sidecars & advisory fail-open hooks (`sidecar`) |
| [`18-empirical-cross-provider-benchmarking.md`](docs/use-cases/18-empirical-cross-provider-benchmarking.md) | Two-tier model/team benchmarking (`eval qualify\|run\|rank\|export-harbor\|ingest-otel\|history`), local eval history & NVIDIA NIM prototyping tier (`connect nim`) |

---

## Key Concepts & Privacy Guardrails

> [!WARNING]
> **Not every NEAR AI model is private.** Roughly **17 models run inside a TEE** (`providerType` of `vllm`, `chutes`, or `tinfoil`) while the rest are plain passthrough to external vendors. The bundled `frontier` profile sorts by price and selects mostly non-TEE models.
>
> If privacy is your goal, use the bundled `private` profile (`./bin/nearai-private`) or pass `--tee-only` (`--private-only`). You can inspect keyless hardware attestation evidence anytime with `./nearai_agy.py verify Qwen/Qwen3.8-27B` or run full cryptographic checks with `./bin/nearai-private-check`.

Profiles may set `"attestation_required": true` (enabled in [`profiles/private.json`](profiles/private.json)). When launching an `attestation_required` profile, `nearai_agy.py run` enforces a **fail-closed attestation preflight** before starting Antigravity. Because end-to-end upstream verification contracts remain partially open (`overall: unverified`), `./bin/nearai-private` will refuse to launch by default and direct you to run `./bin/nearai-private-check` (to inspect live TDX/GPU/signature evidence) or pass `--allow-unverified` to launch explicitly with TEE-only provider filtering.

---

## Command Reference



### Run (CLI, IDE, and Desktop App)

```bash
# Antigravity CLI (default — place Bridge flags BEFORE `--`, agy flags AFTER `--`)
./nearai_agy.py run qwen                                      # launch agy using profiles/qwen.json
./nearai_agy.py run frontier --max-spend-usd 2.0 -- --print hi # enforce SpendFuse on standard or router profiles
./nearai_agy.py run frontier --isolated --dlp block -- --target custom # flags after `--` pass untouched to agy
./nearai_agy.py run anthropic --model ...                     # override default model

# Antigravity Web Hub (Method 1 — requires `--` before `--hub` / `--hub-port`)
./nearai_agy.py run frontier -- --hub --hub-port 8090
./nearai_agy.py run --offline frontier -- --hub --hub-port 8090

# Antigravity IDE (Antigravity IDE.app)
./nearai_agy.py run qwen --target ide               # launch Antigravity IDE with NEAR AI models
./nearai_agy.py run qwen --target ide --isolated .  # run side-by-side with an already-open IDE window

# Antigravity Desktop App (Antigravity.app)
./nearai_agy.py run qwen --target app
./nearai_agy.py run private --target app --isolated
```

> [!NOTE]
> **IDE / Desktop App Lifecycle & `--isolated`:**
> Both Antigravity IDE and Antigravity Desktop App are single-instance Electron apps.
> - Launchers stay attached in your terminal while the GUI app is open so the local
>   `GatewayProxy` (which strips `reasoning_effort` for `anthropic/*` models) stays alive
>   and tears down cleanly when you quit the app.
> - If Antigravity IDE or Desktop App is already running, launching without `--isolated`
>   exits with a reminder to either quit the existing instance or pass `--isolated`
>   (which uses an isolated `--user-data-dir` under `~/.config/nearai-agy/<target>-profiles/<profile>`
>   so you can run a NEAR AI session side-by-side with a standard Google session).
> - Custom install paths can be configured with `AGY_IDE_APP` / `AGY_IDE_BIN` and
>   `AGY_DESKTOP_APP` / `AGY_DESKTOP_BIN`.
> - **Flag grammar & `--max-spend-usd`:** Put Bridge flags (`--isolated`, `--dlp`, `--target`, `--direct`, `--max-spend-usd`, etc.) **before** `--`; everything **after** `--` is forwarded untouched to `agy`. `--max-spend-usd` is enforced on standard `run <profile>` and virtual router profiles (failing closed with HTTP `503` on missing pricing and HTTP `429` on budget exhaustion). `connect` and `local-model run` exit with code `2` if `--max-spend-usd` is passed without a pricing table.

### Inspect

```bash
./nearai_agy.py list                      # all chat models, catalog order
./nearai_agy.py list --tools-only         # only models that advertise tools
./nearai_agy.py list --tools-verified     # only models verified to execute function calls
./nearai_agy.py list --tee-only           # only hardware-attested TEE models (vllm/chutes/tinfoil)
./nearai_agy.py list --ready-only         # only is_ready = true (advisory)
./nearai_agy.py list --family qwen        # by id prefix (case-insensitive)
./nearai_agy.py list --provider anthropic # by owner
./nearai_agy.py list --search sonnet
./nearai_agy.py list --tools-only --sort cheap   # cheapest first
./nearai_agy.py list --refresh            # bypass the 1h cache
./nearai_agy.py list --include-all-kinds  # show image/embedding/rerank/systemone models too
./nearai_agy.py list --probe --agy-only   # only models agy can actually use
```

Sort keys: `catalog` (default, = truncation order), `cheap`, `expensive`,
`price_prompt`, `price_completion`, `context`, `name`.

The `tee` column shows the conservative provider trust class: `vllm`, `chutes`, and `tinfoil` are recognized TEE provider classes; `ext` is an external provider; `?` is unknown or legacy infrastructure. Unknown and external providers are never admitted by `--tee-only`, even when advisory attestation metadata is present. This incident-aware classification is not itself cryptographic verification.

```bash
./nearai_agy.py probe                     # live-test every model through agy's own request shape
./nearai_agy.py probe --validate-tools    # verify structured tool_calls (read_file schema)
./nearai_agy.py probe --tools-only        # the models that matter for a coding agent
./nearai_agy.py probe --what-if           # test with reasoning_effort stripped for anthropic/*
./nearai_agy.py probe --retry-transient   # re-probe only transient/unknown models
./nearai_agy.py systems-test              # full live systems test against gateway
./nearai_agy.py systems-test --profile qwen
./nearai_agy.py systems-test --all-catalog --workers 4 --update-cache --json reports/systems_test_report.json
./nearai_agy.py verify                    # verify gateway TEE attestation & measurement pins
./nearai_agy.py verify Qwen/Qwen3.8-27B   # verify gateway + model TEE attestation
./nearai_agy.py attest-evidence             # collect evidence-only nonce/TLS/OHTTP signals
./nearai_agy.py attest-evidence --verify-crypto  # also run TDX/GPU cryptographic verifiers
./nearai_agy.py attest-route-check Qwen/Qwen3.8-27B  # fail-closed opt-in preflight
```

`verify` and `attest-evidence` report evidence and narrowly scoped checks; `--verify-crypto` enables TDX (`dcap-qvl`), NVIDIA NRAS GPU, and OHTTP cryptographic verification when optional dependencies in [`requirements-verifier.txt`](requirements-verifier.txt) are installed (`--allow-out-of-date-tcb` optionally permits `OutOfDate` TCB advisories). Because end-to-end chained proof and ITA policy pinning remain open, `overall` stays `unverified`. See [`SECURITY.md`](SECURITY.md) for incident response, and run `python3 tools/check_gateway_openapi.py` only when an explicit live contract check is desired. Statuses such as `present_unverified` mean an artifact was returned but its trust contract is unresolved. `verified` is reserved for a specific local check whose inputs and semantics are fully defined. The opt-in `private` profile requires a fail-closed attestation preflight and may therefore refuse to launch.

### Select & Build

```bash
./nearai_agy.py pick                      # interactive multi-select → build
./nearai_agy.py build --first 32          # "just take the first 32"
./nearai_agy.py build --last 32           # "just take the last 32"
./nearai_agy.py build --first 12 --tools-only --name small
./nearai_agy.py build private             # from profiles/private.json (TEE models only)
./nearai_agy.py build qwen                # from profiles/qwen.json
./nearai_agy.py build --family anthropic --tools-only --strip-effort --name claude
./nearai_agy.py build --all-profiles                 # refresh every CLI launcher at once
./nearai_agy.py build qwen --target ide              # write bin/nearai-ide-qwen
./nearai_agy.py build qwen --target app              # write bin/nearai-app-qwen
./nearai_agy.py build --all-profiles --all-targets   # refresh CLI, IDE, and App launchers
./bin/nearai-ide-qwen --isolated .                   # launch IDE side-by-side on current repo
```

`pick` uses a curses UI on a TTY and a numbered prompt otherwise:

| Key | Action |
|---|---|
| `↑` / `↓` (or `k` / `j`) | move |
| `space` | toggle |
| `enter` | build with the current selection |
| `a` / `n` | select-visible / select-none |
| `/` | search mode (`enter` to accept, `esc` to clear) |
| `q` / `esc` | quit |

The status bar tracks `selected / usable slots`, reserving room for tiers, so you
see the 32-cap before you commit. In the numbered prompt, `f` = first N,
`l` = last N, `a` = all.

### Maintain & Health

```bash
./nearai_agy.py doctor            # versions, key, cache age, launcher staleness, settings sync, pro plugin
./nearai_agy.py doctor --save-cap # persist the detected model cap
./nearai_agy.py sync-settings     # sync model token limits into agy settings.json
./nearai_agy.py sync-settings --all-catalog # sync all catalog chat models
./nearai_agy.py sync-settings --check       # read-only audit: verify all models configured
./nearai_agy.py sync-settings --dry-run     # preview model limits without writing
./nearai_agy.py list-profiles
./nearai_agy.py build qwen --verify   # diff intended vs. agy-registered
./nearai_agy.py build qwen --dry-run  # print the script, write nothing
./nearai_agy.py build --strict ...    # exit 2 instead of warning on overflow
./nearai_agy.py build lite --probe    # warn about models agy cannot use
./nearai_agy.py build lite --drop-probe-failures  # swap them for working ones
```

### Agy Pro Plugin & External Subagents (Method 2)

Enable Hybrid Orchestrator Mode where Google Gemini acts as the main orchestrator in `agy`, delegating specialized tasks to NEAR AI subagents without relying on MCP servers:

```bash
./nearai_agy.py pro setup         # install plugin to ~/.gemini/config/plugins/nearai
./nearai_agy.py pro setup --workspace # or install to workspace (.agents/plugins/nearai)
./nearai_agy.py pro setup --dry-run   # preview generated files and model sync
./nearai_agy.py pro list          # list installed subagents, models, limits & TEE status
./nearai_agy.py pro add --name nearai-kimi --model moonshotai/kimi-k3 --role "Long Context Research"
./nearai_agy.py pro remove nearai-kimi # delete a subagent
./nearai_agy.py pro ledger        # view accumulated token usage and dollar spend across subagents
./nearai_agy.py pro exec --model Qwen/Qwen3.8-27B --prompt "Audit this token auth flow"
cat code.py | ./nearai_agy.py pro exec --model deepseek/deepseek-v4.1-flash-1017 # pipe code via stdin
./nearai_agy.py pro benchmark     # run empirical skill benchmarks across tasks & measure token cost
./nearai_agy.py pro recommend "audit cryptographic timing leaks" # dynamic model-to-skill routing
./nearai_agy.py pro uninstall     # cleanly remove plugin and bridge
```

### Multi-Peer Extensions: Colab GPU / HF Lab, Local Edge Models & Grok (`v1.3.0`)

Beyond NEAR AI Cloud (Peer 1), `nearai_agy.py` ships two optional stdlib-only peer plugins and a generalized OpenAI-compatible serving bridge:

```bash
# Peer 2: Google Colab GPU & Hugging Face Model Lab (colab-hf)
./nearai_agy.py colab setup       # register colab-mcp + install ~/.gemini/config/plugins/colab-hf
./nearai_agy.py colab status      # inspect uv/uvx, colab-mcp, google-colab-cli, and plugin state
./nearai_agy.py colab fit Qwen/Qwen2.5-1.5B-Instruct --explain  # size across Colab, Apple Silicon & m90n-edge
./nearai_agy.py colab script-hf Qwen/Qwen2.5-1.5B-Instruct --compare-tool-call --output /tmp/run_hf.py
./nearai_agy.py colab shrink-hf Qwen/Qwen2.5-1.5B-Instruct --quants Q8_0,Q4_K_M,Q3_K_S --litertlm --output /tmp/shrink.py
./nearai_agy.py colab finetune-hf Qwen/Qwen2.5-1.5B-Instruct --validate-dataset ./data.jsonl --litertlm --output /tmp/ft.py
./nearai_agy.py colab serve Qwen/Qwen2.5-1.5B-Instruct --backend llama-server --output /tmp/serve.py

# Mode B Live Serving Bridge & Local Silicon Inventory (Apple Silicon/ANE, RTX, Intel NPU, LAN M90n-1, Colab tunnel)
./nearai_agy.py local-model silicon --json
./nearai_agy.py connect litert --model gemma-4
./nearai_agy.py local-model run --url http://127.0.0.1:8080/v1 --model qwen2.5-1.5b-q4 --target cli
./nearai_agy.py local-model run --url http://m90n.local:8080/v1 --allow-lan --target ide --isolated

# Peer 3: Grok (xAI) Live Context & Second Opinions (grok)
./nearai_agy.py grok setup        # install ~/.gemini/config/plugins/grok + print dual auth guidance
./nearai_agy.py grok status       # detect xAI OAuth/grok-cli and/or XAI_API_KEY readiness
./nearai_agy.py local-model run --url https://api.x.ai/v1 --model grok-4 --context 131072 --api-key-env XAI_API_KEY
```

> [!WARNING]
> **Privacy Boundary:** Neither Google Colab runtimes nor Grok (xAI) are hardware-attested TEEs. Always route secrets, private keys, and confidential/regulated source code to NEAR AI TEE models (`private` profile or `nearai-private` subagent).

> [!NOTE]
> **Context Window & Token Budget Self-Healing.** `agy` calculates its internal
> pre-invocation context compaction budget from `MaxTokens - MaxOutputTokens`.
> Gateway models passed only via environment variables default to `MaxTokens = 0`,
> creating a negative budget that crashes conversations with `no messages fit within the context token budget`.
> `nearai_agy.py` automatically registers model context lengths and output limits in
> `~/.gemini/antigravity-cli/settings.json` and `jetski_state.pbtxt` under `customModels`.
> Runtime execution performs read-only validation at startup, only updating atomically
> with `.bak` safety copies if an active limit is missing.

## Profiles

`profiles/<name>.json` is hand-editable and only describes *what you want*:

```json
{
  "description": "Qwen family, mirrors the original setupQwen.sh",
  "select": { "family": ["qwen"], "chat_only": true },
  "include": ["Qwen/Qwen3.8-27B", "Qwen/Qwen3-VL-30B-A3B-Instruct"],
  "tiers": {
    "pro": "qwen/qwen3.7-max",
    "flash": "Qwen/Qwen3.8-27B",
    "flash_lite": "Qwen/Qwen3.6-35B-A3B-FP8"
  },
  "launch": { "model": "Qwen/Qwen3.8-27B" }
}
```

| Key | Meaning |
|---|---|
| `select.family` / `select.provider` | filters (lists, case-insensitive) |
| `select.tools_only` / `tee_only` / `ready_only` / `chat_only` | booleans |
| `select.exclude` | exact ids to drop |
| `include` | exact ids forced to the **front**, in order |
| `count` | take the first N after filtering |
| `take.first` / `take.last` | slice after filtering |
| `tiers.pro` / `flash` / `flash_lite` | mapped onto the three tier variables |
| `launch.model` | default `--model` (skipped for `agy` subcommands and explicit `--model`) |
`launch.strip_effort` | embed local `reasoning_effort` stripper shim to unlock `anthropic/*` |
| `attestation_required` | explicit opt-in guard; requires `tee_only`/`private_only` and fail-closed attestation preflight |
| `sort` | order before slicing: `cheap`, `expensive`, `context`, `name`, ... |
| `probe.drop_failures` | live-test each candidate and swap out the ones agy cannot use |

Command-line flags override profile values.

Ships with `private`, `frontier`, `anthropic`, `qwen`, and `lite`. All five enable
`probe.drop_failures`, because catalog membership does **not** imply that `agy`
can talk to a model (see below). Both `frontier` and `anthropic` also enable
`launch.strip_effort`, so all 12 tool-capable Anthropic Claude models work out of
the box.


## Attestation, Evidence & Incident Response

The active implementation uses the live OpenAPI contract for documented report-data, GPU-challenge, OHTTP, ITA-shape, and response-signature correlations. Complete TDX/GPU quote, ITA JWT, signing-key, and canonical-hash verification remains blocked on official trust roots and verifier policy.


The attestation collector is intentionally evidence-only. It validates documented request/TLS bindings and can report OHTTP signature status, but it does **not** claim TDX/GPU quote validity, certificate-chain validity, ITA JWT validity, or model execution authenticity. `overall` therefore remains `unverified` until NEAR AI publishes authoritative verifier semantics.

- **Rotate credentials:** revoke and replace `NEAR_AI_KEY` after any suspected exposure; prefer environment/config injection over committed files.
- **Review local state:** inspect `~/.config/nearai-agy`, generated launchers, model/probe caches, and shell history after an incident. Do not persist raw JWTs, quotes, certificates, or keys.
- **Trust classes:** only recognized `vllm`, `chutes`, and `tinfoil` providers are eligible for `--tee-only`; `unknown`/legacy and external providers remain excluded.
- **Emergency disable:** remove or rename private launchers, unset gateway credentials, and disable profiles marked `attestation_required` until evidence review is complete.
- **Opt-in enforcement:** profiles with `"attestation_required": true` must select `tee_only`/`private_only`; run `./nearai_agy.py attest-route-check MODEL` immediately before private execution. The check fails closed on unavailable, stale, mismatched, or unverified evidence. Ordinary profiles retain existing routing behavior.

> [!WARNING]
> Metadata fields, quote presence, token presence, and successful HTTP responses are not proof of confidential execution. Do not weaken the fail-closed policy without an official NEAR AI verification contract.


## Why Some Models Fail (`reasoning_effort`)

This is the most important thing this tool knows.

`agy` decides per model whether to send a `reasoning_effort` field. NEAR AI
rejects that field on some provider paths, so those models fail at request time
with:

```
400 Provider failed for model 'anthropic/claude-fable-5':
    reasoning_effort: Extra inputs are not permitted
```

The rule was derived by pointing `agy` at a local logging gateway and recording
the actual request bodies, then confirmed by end-to-end launches:

| Model family | `reasoning_effort` agy sends | Works on NEAR AI? |
|---|---|---|
| `anthropic/*` | `medium` | **no through `agy`** — all 13 rejected |
| `google/*` | `medium` | yes |
| `openai/o3*`, `openai/o4*` | `low` | yes (`o3-mini`/`o4-mini` were returning 502) |
| everything else | *not sent* | yes |

Measured on the 64-model catalog: **41 usable, 20 unusable, 3 transient.** Of the
49 tool-capable models, 34 work, 12 do not and 3 were unreachable.

> [!IMPORTANT]
> **The 13 Anthropic models are not broken — `agy` is.** They work fine if the
> field is absent. Verified on all 13 `anthropic/*` models (`probe --what-if --family anthropic`):
> without `reasoning_effort`, all 13 return HTTP 200, and end-to-end `agy`
> launches succeed through a local stripper shim (`build --strip-effort`).
>
> It is *still* correct for the default probe to report them unusable, because
> the default probe reproduces `agy`'s exact unmodified body. Pass
> `probe --what-if` to test with stripping enabled, or `build --strip-effort` to
> embed the local loopback shim in a generated launcher. See
> [`ArchitectureGuide.md`](ArchitectureGuide.md).

Nothing in the catalog metadata predicts this — `is_ready`, `supported_features`,
and `supported_sampling_parameters` all fail to distinguish working models from
broken ones. Only a real request tells you. Because `agy` does not expose a CLI
flag or environment variable to suppress per-family `reasoning_effort` injection,
`nearai_agy.py` handles it cleanly via its local loopback proxy (`GatewayProxy`).

Hence `probe`. It replays the exact body `agy` would send — same
`reasoning_effort` decision, same `max_completion_tokens` — so its verdict
matches a real launch. A full 64-model sweep takes about 30 seconds and a few
hundred tokens:

```
$ ./nearai_agy.py probe --search anthropic
summary
  ok   0 usable by agy
  fail 13 rejected agy's request shape

  13 model(s): agy sends reasoning_effort; the gateway rejects that field
      Not fixable from the launcher: agy adds the field for this model family
      and NEAR AI answers 400.
      anthropic/claude-fable-5                 reasoning_effort: Extra inputs are not permitted
      ...
```

Casualties are grouped by **why** they failed, not dumped as a flat list of
names — the four classes currently seen are `reasoning_effort` rejection,
no-upstream-route (404), wrong-endpoint (`/v1/systemone`), and transient 502.
`build` prints the same breakdown for whatever it drops, and repeats the count
on the `skipped` line of its summary so it is not scrolled past.

For the full inventory, the error taxonomy, and resolution details, see
[`ArchitectureGuide.md`](ArchitectureGuide.md).

`--drop-probe-failures` (or `"probe": {"drop_failures": true}` in a profile)
removes those models **before** the 32-slot slice, so the freed slots go to
models that work instead of being wasted. That is why `frontier` fills all 32
slots with 32 usable models rather than 32 entries of which 12 are dead.

## The 32-slot budget

Verified against `agy` 1.5.3:

- `AGY_LLM_GATEWAY_MODELS` keeps the **first 32** entries; extras are dropped
  silently.
- Tier models that are not already in the list are **appended**, consuming slots,
  in the order `flash`, `pro`, `flash_lite`.
- A tier already present in the list costs **no** extra slot.
- An **empty or unset** `AGY_LLM_GATEWAY_MODELS` makes `agy` auto-discover the
  whole catalog and truncate at 32 — the launcher treats that as a bug and
  refuses to launch rather than silently substituting different models.

The builder replicates this accounting and warns with the exact list of models
that will not be registered:

```
warning: 35 models requested but agy only keeps 32; these will NOT be registered:
         - openai/gpt-5
         - openai/gpt-5.1
         - openai/gpt-5.2
```

Use `--strict` to make that a hard error (exit 2) in scripts.

## Files

```
antigravity-bridge/
├── nearai_agy.py                main CLI & execution engine (stdlib only)
├── attestation_evidence.py      fail-closed attestation evidence collector
├── colab_hf.py                  Colab GPU, HF Model Lab & shrinking workshop peer plugin
├── grok_peer.py                 Grok (xAI) dual-auth peer plugin
├── verifiers/                   optional cryptographic verifiers (TDX, NRAS, OHTTP, signatures, E2EE v4)
├── profiles/*.json              intent profiles (committed)
├── bin/nearai-*                 lightweight bash forwarders + attestation helpers
├── tests/                       offline unit & security-hygiene test suite (126 tests, pytest -v)
├── reports/                     empirical benchmark & systems-test snapshots
├── examples/                    runnable Method 1 & Method 2 sample scripts
└── tools/                       OpenAPI drift checker & local SSE mock gateway
```

Generated launchers are written next to the tool so they are easy to find — and
easy to delete.

## State

| Path | Purpose |
|---|---|
| `~/.config/nearai-agy/config.json` | API key (mode 600), gateway, cap, cache TTL |
| `~/.cache/nearai-agy/models.json` | full catalog for `list` (TTL, default 1h) |
| `~/.cache/nearai-agy/alive.json` | id-only list used by launchers |
| `~/.cache/nearai-agy/probe.json` | per-model agy usability verdicts (TTL 24h) |

The key is resolved as `$NEAR_AI_KEY` → config file → interactive prompt. It is
never written into a generated launcher.

## Notes

- The catalog endpoint is **public** — `GET /v1/models` returns HTTP 200 even with
  no `Authorization` header, so `list` works without a key. A key is only needed
  for actual inference.
- `is_ready` is **advisory**. `is_ready:false` models still served requests when
  tested (17 of them), and 3 models marked `is_ready:true` were broken, so the
  builder never filters on it automatically (`--ready-only` opts in). Use
  `probe` instead — it is the only reliable health check.
- Model ids are **case-sensitive** (`Qwen/Qwen3.8-27B` ≠ `qwen/qwen3.8-27b`) and
  the catalog contains both, so ids are passed through verbatim.
- **Platform & Security Boundaries (Dec 2026):**
  - **Lifecycle hooks (`hooks.json`):** User and workspace hooks **fail open** on errors since Antigravity CLI `1.5.25` (Dec 5, 2026); only org-required `PreToolUse` hooks fail closed. Mandatory DLP enforcement remains inside `GatewayProxy`.
  - **Mobile & Remote Control:** **Method 2** works end-to-end over encrypted WebRTC Remote Control (Android hardware-verified; iOS/iPadOS unverified), and `aux_pane` UIs fall back to plain text on mobile. **Method 1** custom-gateway sessions are excluded from the shared CLI server (`agy remote-control serve`). **Remote Agents** cloud VMs are non-TEE and isolated from `127.0.0.1` loopback proxies, private LAN servers, and local `stdio` MCP servers.
  - **ACP (`agy acp`) & `agy --hub`:** ACP supports the **`genai` wire protocol only** (OpenAI-gateway configs fail to connect, with separate config precedence). `agy --hub` works with Method 1 via `nearai_agy.py run [--offline] <profile> -- --hub [--hub-port <port>]` (requiring `--` before `--hub` / `--hub-port`), but does not start scheduled/background sidecars, treats opened workspaces as trusted, and excludes `--print` and shared-server flags.
  - **Direct Gemini Peer (`connect gemini`, `profiles/gemini.json`):** Connects Google AI / Gemini's OpenAI-compatible API (`GEMINI_API_KEY`, `https://generativelanguage.googleapis.com/v1beta/openai`) as an **external, non-TEE** route with `pricing_source: "unknown"` (never coerced to `$0.00` and never eligible as fallback from `tee_required` routes). Use `agy-bridge connect gemini --dlp redact` to apply Layer A secret redaction before outbound requests.
  - **Live CLI `statusLine` (`agy-bridge statusline`):** Zero-network, crash-proof TUI status renderer combining Antigravity's `statusLine` stdin JSON (context %, quota %, reset countdown) with local ledger spend, trust tag (`[TEE]`/`[LOCAL]`/`[EXT]`), active Colab leases, and wait/local/failover guidance. Run `agy-bridge statusline --snippet` (or `--stack-with-default`) to emit the `settings.json` snippet.
  - **Gateway Fragments (`admin_settings.json` vs `settings_sync.py`):** `agy 1.6.4` `--settings` rejects `models` and `customModels`; local Method 1 launches continue to use `settings_sync.py` (`customModels` + `jetski_state.pbtxt`). `agy-bridge gateway inspect|generate|validate|capabilities` emits Enterprise Gateway `admin_settings.json` (`models.list` / `models.listSource`) fragments to stdout or an explicit `--out` path (`0600`) only — never writing MDM paths or user `settings.json` — and `GatewayProxy` serves `GET /v1/models?format=antigravity` opt-in while keeping default `GET /v1/models` OpenAI-compatible.
  - **Compatibility Snapshots & Sunset Migration Guides (`v2.7.0`):** Check sanitized, SHA-256-hashed model-hardware compatibility snapshots with `agy-bridge compat {export,check,diff}` (flags stale versions and local regressions; zero paths, prompts, or secrets). Migration guides: [Jules sunset (Dec 31, 2026)](docs/migrations/jules-sunset.md) and [Firebase Studio sunset (Mar 22, 2027)](docs/migrations/firebase-studio.md).
  - **Hardware-Attested Verification Contracts (`v2.7.1`, `[verifiers]` extra):** Standalone `agy-bridge attest gcp-cs` verifies GCP Confidential Space (H100) `RS256` OIDC/EAT tokens against allowlisted Google JWKS, `eat_nonce`, `aud`, `exp`/`nbf`, `hwmodel`, `dbgstat == "disabled-since-boot"`, pinned `submods.container.image_digest`, `submods.nvidia_gpu.cc_mode == "ON"`, and GPU `hwmodel == "GCP_NVIDIA_H100"` (proves workload identity + CPU/GPU TEE state only, not per-invocation inference receipts). `agy-bridge attest ita` and `--pin-{,model-}{mr-td,mr-config-id,rt-mr3}` / `--ita-policy-id` verify caller-pinned `PS384`/`RS256` ITA JWTs from `portal[.eu].trustauthority.intel.com/certs` and TDX measurement registers while preserving NEAR AI `overall: unverified` pending upstream chained model-to-Gateway proof.
  - **Live Dogfooding Polish (`v2.8.0`):** Fixes `agy-bridge --help` formatting, adds `ledger --window` alias and `build_parser()`, settles `$0` on non-router pre-response `SpendFuse` rejections while retaining conservative reservations when usage is missing, emits actionable HTTP `429` diagnostics and `0600` live session spend files for `statusline` (`AGY_BRIDGE_SPEND_FILE`, symlink-guarded), adds bounded single-retry `400` normalization (`max_tokens` ↔ `max_completion_tokens`, `parallel_tool_calls`) plus `shim_recoverable` probe hints, and supports piped `agy usage --json` groups and opt-in `--show-model` in `statusline`.
  - **Effort-Aware `pro-exec` Hints & CI Parity (`v2.8.1`):** Makes `cmd_pro_exec` empty-content reasoning-budget and timeout hints effort-aware (no silent double-billing), adds uninstalled source-checkout fallback to `test_all_help_and_alias`, and verifies installed `agy-bridge --help` in CI.
  - **Dogfooding Polish (`v2.8.2`):** Fixes false-positive `intel-npu` silicon detection on non-Linux hosts, adds nearest-rank `ttft_ms` telemetry and ANSI-aligned tables to `ledger`, adds fail-closed AMD SEV-SNP evidence detection (hint-only claims rejected, `overall: unverified`), ships byte-identical `profiles/nim.json` (`11` shipped profiles), and refreshes Method 2 docs for Gemini 4 and `/voice`.
  - **NVIDIA NIM Router Refresh (`v2.8.3`):** Routes `nim/nemotron-super` and `nim/nemotron-lightning` to live-verified Nemotron 3.5 models, preserves non-TEE prototyping settings, and adds explicit model, fallback, and tier assertions.
  - **PyPI and Marketplace Releases (`v2.8.4`):** Publishes `agy-bridge` to PyPI via OIDC Trusted Publishing and attaches `bridge-council-vX.Y.Z.zip` and `SHA256SUMS.txt` to each GitHub Release.
  - **Release Supply Chain Security (`v2.8.5`):** Pins GitHub Actions by commit SHA and build tools by version, verifies `SHA256SUMS.txt` across jobs, attests provenance for `bridge-council-vX.Y.Z.zip`, and restricts PyPI Trusted Publishing to `environment: pypi`.
- Only Python's standard library is used, and the core package targets Python 3.10+.
- The generated bash avoids `"${arr[@]}"` on empty arrays because bash 3.2 (the
  macOS default) treats that as an unbound-variable error under `set -u`.

## Disclaimer

This is an independent, community-maintained open-source project and is not affiliated with, endorsed by, or sponsored by Google LLC or NEAR AI. It interacts with Antigravity exclusively through its standard gateway environment variables, configuration files, and plugin interfaces using your own NEAR AI API key. Users are responsible for complying with the Google Antigravity Terms of Service, NEAR AI Terms of Service, and the terms of any upstream model providers they choose to use.
