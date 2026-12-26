# Antigravity Bridge (`agy-bridge`) — Living Use-Case & Command Coverage Matrix

> **Status:** Living Governance Artifact (`v2.3.0` Baseline)<br>
> **Repository:** `seamusclawbot/antigravity-bridge`  
> **YouTube Series Playlist:** [Complete 27-Episode Walkthrough](https://www.youtube.com/playlist?list=PLJzVZZT1DsoQ)<br>
> **Canonical Entry Point:** `agy-bridge` (source-checkout / legacy compatibility shims: `./nearai_agy.py`, `nearai-agy`)  
> **Governance Rule:** Every new feature, CLI command, profile, peer plugin, skill, or MCP tool added to `antigravity-bridge` must either **add a Use Case**, **expand an existing Use Case / sub-flow**, or **be classified explicitly as Core Setup/Health or Legacy/Compat** here—keeping repository documentation (`docs/use-cases/*.md`) and the YouTube Introduction Series synchronized across releases.

---

## Trust & Accuracy Boundaries (Apply to All Use Cases & Videos)

| Route / Feature | Accurate Classification |
| :--- | :--- |
| **NEAR AI TEE-classified models** | Provider-classified confidential-computing routes. Hardware execution verification remains **evidence-only (`overall: unverified`)** until upstream verification contracts are published (`SECURITY.md`). |
| **NEAR AI external model routes** | External, non-TEE routes (including partner frontier models). |
| **Google Colab / Grok (xAI) / OpenAI / Anthropic / Google AI (Gemini direct API)** | External, **non-TEE** services (`connect gemini`, `profiles/gemini.json`, `pricing_source: unknown`). Never send confidential code or secrets there. |
| **OpenRouter** | External routing service; downstream handling depends on the selected upstream provider. |
| **Localhost / LAN inference** | User-operated local or private-network endpoints (`--allow-lan` expands the network boundary). No inherent hardware attestation. |
| **E2EE (`--e2ee`, v3/v4)** | Optional encrypted inference transport; does not independently prove end-to-end remote enclave execution. |
| **Usage Ledger (`ledger.py`)** | Token counts are recorded across `GatewayProxy` peers and `pro exec`; `cost_usd` is looked up **only** from the NEAR AI catalog (local peers log `$0` + `estimated_savings_usd`; direct external APIs log tokens with `cost_usd = 0.0` unless present in NEAR AI's catalog; external CLI OAuth subscriptions and Colab compute units are not metered locally). |
| **Assistant v1.1 · Attach** | Explicit Attach uses `updateModelContext` with zero automatic `sendMessage` calls or launches. Clear and reattach after edits. |
| **Assistant preferences** | `ui_state.json` schema `1` is UI-scoped. CLI and skill consumption is deferred to Assistant v2. Routing and DLP intent require runtime enforcement. |
| **Assistant usage** | `budget_target_usd` is advisory. Use per-session `--max-spend-usd` for enforcement. Savings are estimates and provider quota refresh is manual. |
| **Assistant checks** | Local auth indicators show configuration or credential presence only. They cannot prove remote authentication, entitlement, balance or inference. Explicit gateway/default attestation preflight and optional crypto checks cannot verify each selected model. |
| **Assistant exposure** | `visibility: ["app"]` is a presentation hint only. Server-side validation is independent of host visibility. Assistant v1.1 does not manage Colab leases. |

---

## Section 1 — Master Use-Case & Sub-Flow Matrix

*(Baseline `v2.3.0` cross-verified against `src/agy_bridge/`.)*

| ID | Use Case & Sub-Flows | Representative User Prompts | Commands, Profiles, Plugins & Skills | Doc File | Video Status & URL | Synced Version |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **UC01** | **NEAR AI Models & Intelligent Routing**<br>*(UC01.1 Catalog Discovery · UC01.2 Curated Profiles & 32-Cap · UC01.3 Frontier Refresh & Custom Builds · UC01.4 Method 1 Direct Launch · UC01.5 Method 2 Hybrid Gemini Orchestrator · UC01.6 Custom Specialists · UC01.7 Recommend, Benchmark & Exec · UC01.8 Proxy Shimming & Trust-Preserving Failover)* | • *"Show me inexpensive tool-capable models that can summarize a large build log."*<br>• *"Keep Gemini as orchestrator, delegate architecture review to Claude, and send bulk tasks to a cheap 1M-context model."*<br>• *"Refresh frontier models and build an economy launcher within Antigravity's model cap."* | `list`, `list-profiles`, `refresh-frontiers`, `pick`, `build`, `run` (`cli\|ide\|app`), `probe`, `pro setup\|list\|add\|remove\|recommend\|benchmark\|exec`<br>Profiles: `frontier`, `lite`, `qwen`, `anthropic`<br>Plugin: `nearai` (`nearai-pro`: `nearai-claude`, `nearai-deepseek`, `nearai-general`, `nearai-frontier`; skills `nearai-delegation`, `nearai-refactor`, `nearai-optimize`, `nearai-review`, `nearai-testgen`, `nearai-compress`, `nearai-bulk`)<br>Helpers: `bin/nearai-agent-runner`, `nearai-models`, `nearai-run-*`, profile launchers | [`docs/use-cases/01-nearai-models-and-routing.md`](use-cases/01-nearai-models-and-routing.md) | [Ep 02](https://youtu.be/heUmmr12Z5k) · [Ep 03](https://youtu.be/-1LcKdANi24) · [Ep 04](https://youtu.be/7FMey60JlLs) · [Ep 05](https://youtu.be/pZe2CSGIRus) | `v2.1.0` |
| **UC02** | **On-Demand Cloud GPUs — Google Colab & Hugging Face Lab**<br>*(UC02.1 Status, Setup & Advisory `colab lease` · UC02.2 Browse HF Catalog (`list-hf`) & `fit` Advisor · UC02.3 `script-hf` Mode A Runner · UC02.4 General CUDA/PyTorch/Financial Compute · UC02.5 `shrink-hf` GGUF/`imatrix`/MLX · UC02.6 `finetune-hf` LoRA & Dataset Hygiene · UC02.7 `serve` Mode B Direct HF Serving)* | • *"Show me popular Qwen models on Hugging Face."*<br>• *"Run Qwen2.5-7B-Instruct on the Colab GPU that fits it best."*<br>• *"Reserve my Colab GPU while this worker runs and check lease status before starting another."*<br>• *"Shrink this model with `imatrix` GGUF for my Mac/edge box, or validate this JSONL dataset and LoRA fine-tune it."* | `colab status`, `colab setup`, `colab uninstall`, `colab list-hf`, `colab fit`, `colab script-hf`, `colab shrink-hf`, `colab finetune-hf`, `colab serve`, `colab lease`, `local-model run`<br>Plugin: `colab-hf` (`colab-gpu`, `colab-hf`; skills `colab-runtime`, `hf-model-lab`, `hf-shrink`, `hf-finetune`)<br>Ref: `docs/LLM_SHRINKING_GUIDE.md` | [`docs/use-cases/02-colab-hugging-face-lab.md`](use-cases/02-colab-hugging-face-lab.md) | [Ep 16](https://youtu.be/XjjyKkjTo3E) · [Ep 17](https://youtu.be/4MtByANA6Rs) · [Ep 18](https://youtu.be/xgPVgNgP9FM) · [Ep 19](https://youtu.be/LY5-RQmBxCs) · [Ep 20](https://youtu.be/uEIpLA0_4U8) | `v2.2.0` |
| **UC03** | **Multi-Model Adversarial Review / Council**<br>*(UC03.1 Proposal/File Review · UC03.2 Staged/Range/Patch Diff Review · UC03.3 Panel & Privacy Selection · UC03.4 Consolidated Consensus/Unique Report & Tiny-Ack Artifact Sink)* | • *"Check this project for completeness, correctness, and security across independent models."*<br>• *"Review my staged Git diff with a fast panel and highlight Consensus Issues vs. Unique Catches."*<br>• *"Have a security panel review our staged diff, save the report, and just return a short summary."* | `council`, `diff-review` (`--preset frontier\|tee-security\|fast`, `--template review\|debug-hypotheses`, `--models`, `--tee-only`, `--staged`, `--range`, `--diff`, `--diff-file`, `--files`, `--local-url`, `--allow-lan`, `--dlp`, `--strict-dlp`, `--privacy-filter`, `--json`, `-o/--output`, `--out`, `--ack-json`, `--artifact-root`), `marketplace build-council\|validate`<br>Plugin skill: `agy-council`, `nearai-review`<br>See UC14 for Council selection | [`docs/use-cases/03-multi-model-council.md`](use-cases/03-multi-model-council.md) | [Ep 06](https://youtu.be/EE_BJokzUrE) | `v2.5.0` |
| **UC04** | **Breaking Debugging Loops**<br>*(UC04.1 Independent Second Opinion · UC04.2 Escalating to Specialist · UC04.3 Diagnosis to Regression Test)* | • *"Gemini is stuck on this retry bug—give the sanitized failure log to another model for three hypotheses."*<br>• *"Ask the algorithm or refactoring specialist why this slows down before rewriting."*<br>• *"Generate a minimal regression test for this failure."* | `pro exec`, `pro recommend`, `council --template debug-hypotheses`, `diff-review`<br>Agents: `nearai-deepseek`, `nearai-claude`, `nearai-frontier`, `codex-astra`, `claude-code`, `grok-live`<br>Skills: `nearai-review`, `nearai-optimize`, `nearai-refactor`, `nearai-testgen`, `nearai-compress`, `grok-second-opinion`<br>Helper: `bin/nearai-run-frontier` | [`docs/use-cases/04-breaking-debugging-loops.md`](use-cases/04-breaking-debugging-loops.md) | [Ep 07](https://youtu.be/DHP19IOBkQs) | `v2.5.0` |
| **UC05** | **Escaping Quotas & Provider Outages**<br>*(UC05.1 Automatic Proxy Failover · UC05.2 Explicit Alternate Endpoints & Fallbacks · UC05.3 Retries, Quota Telemetry & Snapshot Diffing)* | • *"My primary model is rate-limited—keep me working on a compatible fallback model without downgrading TEE trust."*<br>• *"What do all of my current quotas look like, and what changed since the snapshot before this run?"*<br>• *"Configure Ollama with a backup model or switch to OpenRouter while upstream is down."* | `run` (`GatewayProxy` circuit breaker on HTTP `429/502/503/504`), `quota` (`--save-snapshot`, `--diff-snapshot`, `--check-local`, `--offline`, `--json`), `statusline` (`--snippet`), `connect <preset> --fallback`, `local-model run --fallback`, `pro exec --max-retries --budget`<br>Profiles: `frontier`<br>See UC14 for manual quota refresh | [`docs/use-cases/05-quotas-and-outages.md`](use-cases/05-quotas-and-outages.md) | [Ep 08](https://youtu.be/9t818lDwVLc) | `v2.2.0` |
| **UC06** | **Local & LAN Development Servers**<br>*(UC06.1 Preset Local Connections & Silicon Inventory · UC06.2 Custom OpenAI-Compatible Endpoints · UC06.3 LAN Inference & `lobster` Pattern · UC06.4 Deploying Shrunk Colab Artifacts Locally)* | • *"Connect Antigravity to my local Ollama, MLX, LM Studio, or LiteRT-LM server."*<br>• *"Check which local accelerators and inference binaries are available offline."*<br>• *"Connect to my LAN `llama-server` host (`--allow-lan`) and sync context limits."*<br>• *"Take the `imatrix` GGUF or `.litertlm` model we built in Colab and run it locally inside Antigravity."* | `connect ollama`, `connect mlx`, `connect lmstudio`, `connect llama-server` (`--allow-lan`), `connect litert`, `local-model run` (`--url`, `--model`, `--context`, `--max-output`, `--fallback`, `--isolated`, `--dry-run`), `local-model silicon` (`--json`), `colab fit --target apple-ane\|nvidia-rtx-16\|intel-npu`, `colab shrink-hf\|finetune-hf --litertlm`, `ledger`<br>*(Note: `lobster` is a user-configured LAN example using `llama-server --allow-lan`, not a built-in CLI subcommand.)* | [`docs/use-cases/06-local-and-lan-models.md`](use-cases/06-local-and-lan-models.md) | [Ep 09](https://youtu.be/arZMgcjAwjI) | `v2.6` |
| **UC07** | **Private & Uncensored TEE Audits, Attestation & E2EE**<br>*(UC07.1 TEE & Abliterated Selection · UC07.2 Attestation Preflight & Fail-Closed `private` Launch · UC07.3 Evidence Collection & Crypto Checks · UC07.4 Opt-In E2EE v3/v4 · UC07.5 Privacy-Preserving Council/Exec Policy)* | • *"Find TEE-classified, tool-capable models including abliterated variants."*<br>• *"Collect gateway and model attestation evidence and explain why `private` refuses to launch by default."*<br>• *"Run an encrypted E2EE v4 smoke check or a TEE-only diff review."* | `list --tee-only`, `attest-route-check`, `attest-evidence` (`attestation-evidence`), `verify`, `verify-chat`, `run private [--allow-unverified] [--e2ee]`, `smoke-test --e2ee`, `pro exec --tee --e2ee`, `diff-review --tee-only`<br>Profile: `private`<br>Agents/Skills: `nearai-private`, `nearai-uncensored`, `nearai-audit`, `nearai-redteam`<br>Helpers: `bin/nearai-private*`, `nearai-attest`, `nearai-verify-chat`, `nearai-private-check`, `nearai-run-tee`<br>See UC14 for gateway preflight | [`docs/use-cases/07-private-routing-attestation-e2ee.md`](use-cases/07-private-routing-attestation-e2ee.md) | [Ep 12](https://youtu.be/j7Z2LJlBhLg) · [Ep 13](https://youtu.be/f6UszxtrTCw) | `v2.1.0` |
| **UC08** | **Private Non-Chat TEE & Local Utilities**<br>*(UC08.1 Vision & Screenshot Analysis · UC08.2 Semantic Code Indexing, Per-Model Indexes & Retention Purge · UC08.3 Semantic Query & Reranking · UC08.4 Audio Transcription & 30s Gemma 4 Local Audio Budget)* | • *"Read the error in this UI screenshot privately (`Qwen3-VL`)."*<br>• *"Build a local SQLite semantic code index using TEE or local EmbeddingGemma 2 (auto-skipping `.env`/keys), inspect status, and purge stale chunks."*<br>• *"Transcribe these recorded implementation notes with Whisper and copy to clipboard."* | `vision` (`Qwen/Qwen3-VL-30B-A3B-Instruct`), `search index` (`--backend tee\|local`, `--local-url`, `--allow-lan`, `--rebuild`, `--per-model-index`), `search query`, `search status`, `search purge` (`--path-pattern`, `--older-than`, `--all`), `transcribe` (`openai/whisper-large-v3`; `inspect_local_audio_budget()` checks 30s Gemma 4 WAV ceiling)<br>Plugin skill: `agy-vision` *(Note: `search` and `transcribe` are CLI workflows without separate generated skills.)* | [`docs/use-cases/08-private-non-chat-utilities.md`](use-cases/08-private-non-chat-utilities.md) | [Ep 14](https://youtu.be/OKBIONWdFHM) | `v2.6` |
| **UC09** | **Reusing Paid Subscriptions & External APIs with Two-Layer DLP**<br>*(UC09.1 Codex CLI · UC09.2 Claude Code CLI · UC09.3 Grok / Live Web Context · UC09.4 Direct API Presets · UC09.5 Layer A Local Secret Scan · UC09.6 Layer B TEE Semantic Filter)* | • *"Ask my Codex or Claude Code subscription for a read-only review of this public change."*<br>• *"Ask Grok if this public dependency API changed this week."*<br>• *"Connect directly to OpenAI, Anthropic, Gemini, Grok, or OpenRouter with `--strict-dlp --privacy-filter` blocking leaked secrets."* | `codex {status,setup,uninstall,doctor}`, `claude {status,setup,uninstall,doctor}`, `grok {status [--probe],setup,uninstall,doctor}`, `connect openai\|anthropic\|gemini\|openrouter\|grok`, `--dlp off\|warn\|redact\|block`, `--strict-dlp`, `--privacy-filter`<br>Profile: `gemini`<br>Plugins: `codex` (`codex-astra`, `codex-bridge`), `claude-code` (`claude-code`, `claude-code-bridge`), `grok` (`grok-live`, `grok-second-opinion`) | [`docs/use-cases/09-external-subscriptions-and-dlp.md`](use-cases/09-external-subscriptions-and-dlp.md) | [Ep 10](https://youtu.be/Tu2DZnYfDhw) · [Ep 11](https://youtu.be/8F4U1C9Bn80) | `v2.1.0` |
| **UC10** | **Budget Optimization, Quotas & Cross-Peer Usage Ledger**<br>*(UC10.1 Tiered Budget Delegation · UC10.2 Quotas, Snapshot Diffs & Worktree/Session Attribution · UC10.3 Per-Session `SpendFuse` Hard Caps & Accounting Boundaries)* | • *"What do all of my current quotas and spend look like?"*<br>• *"Cap this session at `$2` so a runaway loop can't burn my balance."*<br>• *"Show token usage, catalog-priced spend, and estimated local savings by peer or by worktree over the last 30 days."* | `pro exec --budget cheap\|balanced\|frontier`, `quota` (`--save-snapshot`, `--diff-snapshot`, `--check-local`, `--offline`, `--json`), `statusline` (`--window`, `--cap-usd`, `--snippet`), `ledger` (`--by-peer`, `--by-worktree`, `--session <ID>`, `--since`, `--json`, `--clear`), `run\|connect\|local-model run --max-spend-usd`, `pro ledger`<br>Profile: `lite`, `swarm-budget`<br>Skills: `nearai-compress`, `nearai-bulk`, `nearai-testgen`<br>Helpers: `bin/nearai-run-cheap`, `nearai-run-workhorse`, `nearai-run-tee`<br>See UC14 for usage and targets | [`docs/use-cases/10-budget-and-ledger.md`](use-cases/10-budget-and-ledger.md) | [Ep 15](https://youtu.be/X6dFob7Fso8) · [Ep 23](https://youtu.be/Bqh-hRteHR4) | `v2.2.0` |
| **UC11** | **Onboarding, Isolated Environments, Probing & Diagnostics**<br>*(UC11.1 Init & Doctor · UC11.2 `--isolated` Side-by-Side GUI Sessions · UC11.3 `sync-settings` Budget Sync · UC11.4 `probe` Diagnostics · UC11.5 `smoke-test` · UC11.6 `systems-test`)* | • *"Initialize the bridge, store my key safely (`0600`), and verify Antigravity paths with `doctor`."*<br>• *"Open a side-by-side `--isolated` IDE window for Qwen without disturbing my main session."*<br>• *"Check why a model fails tool calls or context budgets (`sync-settings`, `probe`, `smoke-test`, `systems-test`)."* | `init` (`--save-key`), `doctor` (`--save-cap`, `--swarm`, `--profile`, `--json`), `run --isolated`, `connect --isolated`, `sync-settings` (`sync_settings`), `probe`, `smoke-test`, `systems-test` (`test-systems`), `--version`<br>See UC14 for plugin setup and repair | [`docs/use-cases/11-onboarding-and-diagnostics.md`](use-cases/11-onboarding-and-diagnostics.md) | [Ep 01](https://youtu.be/ESX6BclDKAo) · [Ep 22](https://youtu.be/qQUnILJksKo) | `v2.2.0` |
| **UC12** | **Outbound Stdio MCP Server for External Tools**<br>*(UC12.1 Connecting Codex/Claude/Cursor/Zed · UC12.2 `tee_attestation_preflight` · UC12.3 `privacy_filter` · UC12.4 `council_review` · UC12.5 Opt-in `quota_status` & Root-Jailed `semantic_search` · UC12.6 Audited Annotations, Untrusted-Workspace Guard & Inline Cards)* | • *"Print the MCP config so Codex CLI, Claude Code, Cursor, or Zed can call Antigravity Bridge."*<br>• *"Check my quotas or search a local code index privately from another editor via opt-in MCP tools."*<br>• *"Trigger a multi-model `council_review` on my staged diff from inside another editor."* | `mcp-serve` (`--print-config`, `--gateway`, `--local-url`, `--allow-lan`, `--enable-swarm-tools`, `--search-root`, `--enable-ui`, `--untrusted-workspace`), `marketplace build-council\|validate`<br>MCP Tools: `tee_attestation_preflight`, `privacy_filter`, `council_review` *(opt-in: `quota_status`, `semantic_search`; inline cards when `--enable-ui`)*<br>See UC14 for Assistant via `--enable-ui` | [`docs/use-cases/12-outbound-mcp-server.md`](use-cases/12-outbound-mcp-server.md) | [Ep 21](https://youtu.be/2mnI0_eO3Pw) | `v2.5.0` |
| **UC13** | **Native `/swarm` Integration & Multi-Upstream Virtual Router**<br>*(UC13.1 Swarm Pre-Flight & Advisory Colab Leases · UC13.2 Tiny-Ack Artifact Sink & Opt-In `agy-swarm` Skill · UC13.3 Opt-In Extended MCP Surface · UC13.4 Custom Multi-Provider Virtual Router Profiles · UC13.5 Worktree & Session Ledger Attribution)* | • *"Check if my bridge, peers, and quotas are ready before I start a swarm."*<br>• *"Have a security panel review our staged diff, save the report, and just post a short summary."*<br>• *"Set up a session where security runs on a private TEE model, coding uses free local Ollama, and architecture uses a frontier model—with a `$2` cap and no silent fallback to public APIs."* | `doctor --swarm`, `quota` (`--save-snapshot`, `--diff-snapshot`, `--offline`, `--check-local`), `colab lease`, `pro setup --with-swarm`, `pro exec --out --ack-json`, `council`/`diff-review --out --ack-json`, `mcp-serve --enable-swarm-tools --search-root`, `run --max-spend-usd`, `ledger --by-worktree --session <ID>`<br>Router Profiles: `swarm-tee`, `swarm-budget`, `swarm-hybrid`<br>See UC14 for Swarm preferences | [`docs/use-cases/13-swarm-and-virtual-router.md`](use-cases/13-swarm-and-virtual-router.md) | [Ep 24](https://youtu.be/wcwPQrf-7P0) · [Ep 25](https://youtu.be/mKnWTbjLbBc) | `v2.2.0` |
| **UC14** | **Lightweight Side-Pane Assistant**<br>*(UC14.1 Open · UC14.2 Choose Team · UC14.3 Save & Attach · UC14.4 Usage & Quotas · UC14.5 Checks · UC14.6 Repair & Remove · Mobile/CLI bounded plain-text fallback — candidate `UC15` baseline)* | • *"Choose reviewers, check spend and attach my preferences before I send."* | `ui setup`, `ui status`, `ui uninstall`, `agy-bridge-ui`, `open_agy_bridge_assistant` (UC11, UC12; returns disclosure-safe bounded plain-text summary on mobile/CLI) | [`docs/use-cases/14-lightweight-side-pane-ui.md`](use-cases/14-lightweight-side-pane-ui.md) | [Ep 26](https://youtu.be/UsvspOwGE_Q) | `v2.3.0` |
| **UC16** | **Privacy-Preserving Delegation & Data-Flow Inspection**<br>*(UC16.1 Offline Hop Enumeration · UC16.2 Zero-Echo DLP Simulation · UC16.3 Policy Validation Gates · UC16.4 Fresh-Context Dispatch & Minimal Delegation Receipts)* | • *"Show me every primary and secondary data hop for this profile offline."*<br>• *"Dry-run strict DLP on this file without echoing secrets."*<br>• *"Run a fresh-context delegation and return only a path-free SHA-256 receipt."* | `privacy explain\|simulate\|validate`, `pro exec --fresh-context --context-file --strict-dlp --delegation-receipt --out` | [`docs/use-cases/16-privacy-preserving-delegation.md`](use-cases/16-privacy-preserving-delegation.md) | Candidate (Post-`v2.5`) | `v2.5` |
| **UC17** | **Scheduled Watchdogs, Model Drift & Desktop-App Sidecars**<br>*(UC17.1 Drift Baselines & Observed-Model Aliasing · UC17.2 Zero-LLM Health Digests & Read-Only Lease Watchdogs · UC17.3 Draft-Only Council Audits · UC17.4 Desktop-App Sidecars & Advisory Fail-Open Hooks)* | • *"Alert me if any catalog model retires, drops TEE status, or jumps in price."*<br>• *"Run a deterministic morning digest and check Colab leases without LLM calls."*<br>• *"Generate Desktop-App sidecar configs and an advisory PreToolUse DLP hook."* | `drift snapshot\|check`, `watchdog digest\|leases\|council-audit`, `sidecar list\|install\|uninstall\|hooks-template` | [`docs/use-cases/17-scheduled-watchdogs-and-model-drift.md`](use-cases/17-scheduled-watchdogs-and-model-drift.md) | Candidate (Post-`v2.5`) | `v2.5` |

---

## Section 2 — Detailed Sub-Flow Breakdown (Flagship & High-Complexity Use Cases)

### UC01 — NEAR AI Models & Intelligent Routing (8 Sub-Flows)

| Sub-Flow | Why It Matters in Antigravity | Trigger Prompts / Commands | Under the Hood |
| :--- | :--- | :--- | :--- |
| **UC01.1 Catalog Discovery** | Exposes NEAR AI's full breadth—ultra-cheap 1M-context workhorses (`z-ai/glm-5.3-flash`), fast TEE coding (`deepseek-ai/DeepSeek-V4.1-Flash-1017`), open weights (`Qwen/Qwen3.8-27B`), abliterated variants, and frontier models (`gpt-6.3-astra`, `claude-sonnet-5-5`). | *"Find cheap tool-capable models for large build logs."*<br>`agy-bridge list --sort cheap --tools-only`<br>`agy-bridge list --search abliterated` | Queries cached/live catalog, filters non-chat models offline (`_is_chat_model`), checks tool & TEE flags (`core/catalog.py`). |
| **UC01.2 Curated Profiles & 32-Model Cap** | Keeps Antigravity's model picker within `CAP_FALLBACK = 32` slots across `frontier`, `lite`, `qwen`, `anthropic`, and `private`. | *"Build a Qwen-only launcher without overflowing Antigravity's cap."*<br>`agy-bridge build qwen --strict` | `plan_slots()` ranks curated models + tier defaults (`flash`, `pro`, `flash_lite`) cleanly within cap (`core/launchers.py`). |
| **UC01.3 Frontier Refresh & Custom Builds** | Resolves floating `latest:*` selectors and validates tool-calling models before launching. | *"Refresh frontier models and build an economy launcher."*<br>`agy-bridge refresh-frontiers --json`<br>`agy-bridge pick --name research` | Probes candidates (`probe_cache.json`), ranks versions, writes custom `bin/` launcher (`core/catalog.py`). |
| **UC01.4 Method 1 Direct Launch** | Replaces the session's active Antigravity backend across CLI, IDE, or Desktop App. | *"Open an isolated IDE window with the frontier profile."*<br>`agy-bridge run frontier --target ide --isolated` | Syncs `settings.json` + `jetski_state.pbtxt`, launches loopback `GatewayProxy` (`--direct` bypasses proxy). |
| **UC01.5 Method 2 Hybrid Gemini Orchestrator** | Keeps Gemini's 1M context & workspace UI while delegating specialist sub-tasks. | *"Keep Gemini in charge, ask Claude to review architecture, and use a cheap model for logs."*<br>`agy-bridge pro setup` | Installs `~/.gemini/config/plugins/nearai` (`nearai-pro`: 6 agents, 11 skills, `AGENTS.md` routing rules). |
| **UC01.6 Custom Specialists** | Adds project-specific specialist agents without altering global profiles. | *"Create a dedicated agent to write pytest regression tests."*<br>`agy-bridge pro add --name project-tests --model ...` | Validates agent name and writes/removes agent markdown (`pro add`, `pro list`, `pro remove`). |
| **UC01.7 Recommend, Benchmark & Exec** | Matches task intent to models/skills and runs bounded head-to-head benchmarks or one-shot delegation. | *"Recommend a model for regression tests or benchmark two models on JSON/math."*<br>`agy-bridge pro recommend "..."`<br>`agy-bridge pro benchmark` / `pro exec` | Keyword-scores domains, benchmarks `sec_audit`/`red_team`/`ast_refactor`/`algo_math`/`json_schema`, streams SSE (`peers/nearai.py`). |
| **UC01.8 Proxy Shimming & Trust-Tier Failover** | Fixes `reasoning_effort` HTTP 400 incompatibilities and enforces TEE-only failover boundaries. | *"Test why a model fails in Antigravity when reasoning parameters are sent."*<br>`agy-bridge probe --what-if` / `run anthropic --debug-proxy` | `GatewayProxy` strips `reasoning_effort` dynamically; `is_fallback_allowed()` ensures TEE never falls back to external (`core/proxy.py`, `core/privacy.py`). |

### UC02 — On-Demand Cloud GPUs: Google Colab & Hugging Face Lab (7 Sub-Flows)

> **Compute-Unit Opportunity & Privacy Boundary:** Google AI Pro and Ultra subscribers receive a monthly budget of free Colab GPU compute units—ideal for all sub-flows below as well as general CUDA/PyTorch compute. Google Colab is an **external, non-TEE environment** (use only public, synthetic, or sanitized data).

| Sub-Flow | Why It Matters in Antigravity | Trigger Prompts / Commands | Under the Hood |
| :--- | :--- | :--- | :--- |
| **UC02.1 Status & Setup** | Configures dual Colab bridges (`colab-mcp` browser MCP + `google-colab-cli`) and the `colab-hf` plugin. | *"Check whether Colab MCP and CLI are ready and set up the `colab-hf` plugin."*<br>`agy-bridge colab status --json` / `colab setup` | Atomically updates `mcp_config.json` (`.bak`), installs `colab-hf` plugin (`colab-gpu`, `colab-hf`, 4 skills) (`peers/colab.py`). |
| **UC02.2 `list-hf` & `fit`: Browse HF & Check VRAM** | Lets you search Hugging Face models right from Antigravity, see quick GPU suggestions, and verify exact VRAM fit before allocating a GPU. | *"Show me popular Qwen models on Hugging Face, and check if `Qwen2.5-7B-Instruct` fits on a Colab T4."*<br>`agy-bridge colab list-hf Qwen2.5 --open-only`<br>`agy-bridge colab fit <model> --explain` | Queries HF `/api/models` (`list-hf`) and fetches `config.json` (`fit`) to estimate weights (`FP16`..`Q2_K`) + KV cache + overhead (`GO`/`TIGHT`/`NO-GO`). |
| **UC02.3 `script-hf`: Mode A Runner** | Generates reproducible Python scripts to test HF models and tool-calling on Colab GPUs. | *"Generate a 4-bit Colab smoke script for this model and test tool calling."*<br>`agy-bridge colab script-hf <model> --quant 4bit --compare-tool-call` | Emits self-contained Python runner outputting `COLAB_HF_METRICS_JSON` and freeing CUDA memory. |
| **UC02.4 General CUDA / PyTorch / Financial Compute** | Offloads non-LLM GPU jobs (tensor benchmarks, Monte Carlo simulations) to free monthly Colab GPUs. | *"Run a synthetic Monte Carlo simulation on a Colab T4 GPU and tear down cleanly."*<br>`agy-bridge colab status` + `colab-gpu` / `colab-runtime` | Uses `colab-mcp` or `google-colab-cli` (`colab run`) with explicit timeouts and runtime teardown. *(No dedicated `colab cuda` subcommand; driven via `colab-gpu` agent/skill.)* |
| **UC02.5 `shrink-hf`: GGUF, `imatrix` & MLX** | Compresses HF models to fit Apple Silicon or 8 GB edge mini-PCs (`<2.0 GiB` budgets). | *"Shrink this model with `imatrix` GGUF and MLX for my Mac and edge PC."*<br>`agy-bridge colab shrink-hf <model> --mlx --perplexity` | Emits script fetching prebuilt `llama.cpp` binaries, computing `imatrix.dat`, benchmarking quants, and printing local `llama-cli`/`mlx_lm` commands. |
| **UC02.6 `finetune-hf`: LoRA & Dataset Hygiene** | Adapts small models to structured domain formats while scanning JSONL data for leaked secrets first. | *"Validate this JSONL dataset locally for secrets, then generate a LoRA fine-tuning script."*<br>`agy-bridge colab finetune-hf --validate-dataset ...` | Runs local ChatML/Alpaca schema + regex/entropy secret check before emitting PEFT/TRL `SFTTrainer` + GGUF merge script. |
| **UC02.7 `serve`: Mode B Direct HF Deployment & Live Serving (Adjunct to NEAR AI)** | Serves any newly released or niche HF/GGUF model directly on a Colab GPU (`vLLM`/`llama-server`) as a flexible adjunct to NEAR AI's catalog, connected natively into Antigravity CLI/IDE/App with auto-shutdown. | *"Deploy this Hugging Face model directly on a Colab GPU with vLLM for 30 minutes and connect my Antigravity IDE."*<br>`agy-bridge colab serve <model> --backend vllm --max-minutes 30` | Emits `llama-server`/`vllm` + `cloudflared` tunnel script with ephemeral bearer token + `local-model run` command + `--max-minutes` auto-shutdown timer. |

### UC13 — Native `/swarm` Integration & Multi-Upstream Virtual Router (5 Sub-Flows)

> **Zero-Overhead Default & Trust Boundary:** Default `agy-bridge pro setup` (without `--with-swarm`) leaves `rules/AGENTS.md` byte-for-byte unchanged and omits the `agy-swarm` skill. NEAR AI TEE verification remains **evidence-only** (`overall: unverified`) until upstream verification contracts are published, `SpendFuse` caps apply **per-`GatewayProxy` session**, and advisory Colab leases never auto-delete remote GPU VMs.

| Sub-Flow | Why It Matters in Antigravity | Trigger Prompts / Commands | Under the Hood |
| :--- | :--- | :--- | :--- |
| **UC13.1 Swarm Pre-Flight & Advisory Colab Leases** | Checks custom-model sync, sanctioned CLI quotas (`null` on failure/unsupported), peers, and local Colab leases before launching a swarm, while preventing two workers from colliding on the same GPU VM. | *"Check if my bridge, peers, and quotas are ready before I start a swarm."*<br>*"Reserve my Colab GPU while this worker runs."*<br>`agy-bridge doctor --swarm --offline --json`<br>`agy-bridge colab lease acquire --runtime colab-t4 --ttl 3600 --note "worker-a" --json` | Read-only `_run_doctor_swarm()`, bounded `quota.py` subprocess probes, persistent lockfile + `safe_atomic_write_text()` in `colab_leases.json` (`peers/colab.py`). |
| **UC13.2 Tiny-Ack Artifact Sink & Opt-In `agy-swarm` Skill** | Lets parallel workers write full review/execution reports directly to disk and return only a compact `<= 2 KiB` JSON ack instead of flooding the shared board, backed by an opt-in skill. | *"Have a security panel review our staged diff, save the report, and just post a short summary."*<br>`agy-bridge pro setup --with-swarm`<br>`agy-bridge diff-review --staged --preset tee-security --out /tmp/review.md --ack-json` | `ArtifactSink` streams chunks to `0o600` temp files with atomic `os.replace`, secret redaction, and scalar-only ack caps (`core/ack.py`, `core/fs_safe.py`). |
| **UC13.3 Opt-In Extended MCP Surface** | Exposes read-only quota telemetry and root-jailed local semantic code search to external MCP clients (`Codex`, `Claude Code`, `Cursor`, `Zed`) only when explicitly enabled. | *"Let my external editor check quotas or search my local code index privately."*<br>`agy-bridge mcp-serve --print-config --enable-swarm-tools --search-root .` | Default `mcp-serve` stays at 3 tools; `--enable-swarm-tools` adds `quota_status` and read-only `?mode=ro` `semantic_search` with DB size/chunk caps (`workflows/mcp_server.py`). |
| **UC13.4 Custom Multi-Provider Virtual Router Profiles** | Combines private TEE models, free local Ollama (`qwen2.5-coder:7b`), and frontier APIs behind one Antigravity model picker with strict `tee -> tee` failover and a hard per-session `SpendFuse` cap. | *"Set up a session where security runs on a private TEE model, coding uses free local Ollama, and architecture uses a frontier model—with a `$2` cap and no silent fallback to public APIs."*<br>`agy-bridge run swarm-budget --max-spend-usd 2.0` | `compile_router_profile()` validates schema/origins/`PHYSICAL_ID_RE`, `evaluate_router_fallback_allowed()` enforces trust tiers, and `GatewayProxy` runs flat non-recursive attempts (`core/router.py`, `core/proxy.py`). |
| **UC13.5 Worktree & Session Ledger Attribution** | Attributes token usage, NEAR AI catalog-priced spend, and estimated local savings per worker worktree or session ID (run `--by-peer` and `--by-worktree` separately in text mode, or use `--json`). | *"Show what each worker worktree or session spent over the last 30 days."*<br>`agy-bridge ledger --by-worktree --since 30d`<br>`agy-bridge ledger --session <ID> --json` | Dedicated `LEDGER_PATH.lock` `fcntl.flock` serialization across concurrent processes with lazy cached worktree/branch metadata (`core/ledger.py`). |

### UC14 — Lightweight Side-Pane Assistant (6 Sub-Flows)

| Sub-Flow | Why It Matters in Antigravity | Trigger Prompts / Commands | Under the Hood |
| :--- | :--- | :--- | :--- |
| **UC14.1 Open the Bridge Assistant Beside My Conversation** | The plugin opens Team in the auxiliary pane without remote probes. | *"Open the Bridge Assistant beside my conversation."* | `ui setup`, `ui status --json`, enable/reload and `open_agy_bridge_assistant`. |
| **UC14.2 Choose a Team for Code Review or Swarm Work** | Team searches routes and validates the selection for Swarm or Council. | *"Help me pick two independent reviewers for my staged diff."* | Search by source or provider. Codex is Swarm-only. |
| **UC14.3 Save Preferences and Attach Them to Your Next Prompt** | Validation protects saved defaults. Explicit Attach updates the conversation context. | *"Save these reviewers and let me inspect what my next prompt will include."* | `updateModelContext` updates the pill. Clear and reattach after edits. |
| **UC14.4 Check Spend, Quotas and Advisory Targets** | Usage groups ledger records and requests provider quota only on manual refresh. | *"What did this review cost over the last week, and how much quota is left?"* | Compare 24h/7d/30d by peer or model. Targets are advisory. |
| **UC14.5 Check Readiness and Gateway Attestation Scope** | Checks reports local readiness and leaves network attestation unchecked until requested. | *"Is my setup ready for a private review?"* | Gateway/default preflight cannot verify individual models. |
| **UC14.6 Repair, Override or Remove the Pane Safely** | Forced setup refreshes the pinned interpreter. Uninstall preserves unrelated files and preferences. | *"Repair the pane after I moved my virtual environment. Keep my preferences."* | `ui setup --force` repairs the wrapper. `ui uninstall` retains preferences. |

*(All 16 Use Cases **UC01–UC14, UC16–UC17** are expanded into full reader-facing playbooks under `docs/use-cases/*.md`.)*

---

## Section 3 — Complete Surface Reconciliation Table

Reconciled against `agy_bridge.cli.main` (`39` canonical top-level commands + `4` aliases = `43`), `58` nested subcommands, `10` `connect` presets, `10` profiles (`5` legacy + `5` router), `16` playbooks, `6` repo-generated plugin families and `33` tracked `bin/` scripts (+`1` gitignored).

The six families generate `11` agents and `18` default skills plus the opt-in `agy-swarm` skill. The `agy-bridge-ui` plugin supplies `assets/logo.svg` and MCP server `assistant` with no generated agents or skills. MCP exposes `3` default tools plus `2` opt-in swarm tools and `8` opt-in UI tools (and `3` `ui://` HTML resources when `--enable-ui` is enabled).

### 3.1 Top-Level CLI Commands (43 Total: 39 Canonical + 4 Compatibility Aliases)

| Command | Mapping | Category | Notes |
| :--- | :--- | :--- | :--- |
| `run` | UC01, UC05, UC07, UC11 | Canonical | Launches `cli\|ide\|app` via `GatewayProxy` (`--isolated`, `--direct`, `--allow-unverified`, `--e2ee`, `--dlp`) |
| `refresh-frontiers` | UC01 | Canonical | Refreshes catalog, probes frontiers with tool validation, resolves `latest:*` |
| `list` | UC01, UC07 | Canonical | Catalog inspection with `--sort`, `--search`, `--tee-only`, `--tools-only`, `--agy-only` |
| `probe` | UC01, UC11 | Canonical | Live compatibility & tool-calling probe (`--validate-tools`/`--tools`, `--what-if`/`--strip-effort`, `--retry-transient`) |
| `pick` | UC01 | Canonical | Interactive model picker & custom launcher builder |
| `build` | UC01 | Canonical | Builds `bin/` launchers from profiles or filters (`--all-profiles`, `--all-targets`, `--strict`) |
| `smoke-test` | UC07, UC11 | Canonical | Focused live end-to-end checks (budget, SSE, tools, `--e2ee`) |
| `verify` | UC07 | Canonical (Overlap candidate) | Quick gateway & model attestation evidence display |
| `attest-route-check` | UC07 | Canonical | Fail-closed preflight policy check (`--verify-crypto`, `--allow-out-of-date-tcb`) |
| `attest-evidence` | UC07 | Canonical | Nonce/TLS-bound evidence collection (`--verify-crypto`, `--json`) |
| `attestation-evidence` | Legacy / Compat Alias | Alias | Alias for `attest-evidence` |
| `verify-chat` | UC07 | Canonical | Signed `/chat/completions` + `/signature/{chat_id}` check |
| `doctor` | Core Setup / Health, UC11 | Canonical | Environment, binary, cap (`--save-cap`), peer, and ledger health check |
| `init` | Core Setup / Health, UC11 | Canonical | API key setup (`--save-key` gated), config `0600`, profile seeding |
| `sync-settings` | UC11 | Canonical | Syncs model token limits into `settings.json` / `jetski_state.pbtxt` |
| `sync_settings` | Legacy / Compat Alias | Alias | Alias for `sync-settings` |
| `list-profiles` | UC01, UC11 | Canonical | Lists available profile JSONs |
| `profiles` | Legacy / Compat Alias | Alias | Alias for `list-profiles` |
| `systems-test` | UC11 | Canonical | Multi-worker full catalog/profile proxy compatibility matrix |
| `test-systems` | Legacy / Compat Alias | Alias | Alias for `systems-test` |
| `pro` | UC01, UC04, UC07, UC10 | Canonical (Nested: 9) | Hybrid orchestrator plugin & specialist runner suite |
| `ledger` | UC10 | Canonical | Unified cross-peer token, catalog-cost & local-savings ledger (`--by-peer`, `--by-worktree`, `--session`) |
| `quota` | UC05, UC10 | Canonical | Live sanctioned CLI quota telemetry (`agy`, `colab`, `grok`), ledger summary & snapshot diffing |
| `council` | UC03 | Canonical | Concurrent 2–4 model adversarial review + consensus synthesis |
| `diff-review` | UC03 | Canonical | Git diff (`--staged`, `--diff`, `--range`, `--diff-file`) council entry point |
| `ui` | UC14 (see UC11, UC12) | Canonical (Nested: 3) | Manage the assistant side pane with `status`, `setup`, and `uninstall` |
| `mcp-serve` | UC12 (see UC14) | Canonical | Stdlib JSON-RPC 2.0 stdio MCP server (`--print-config`, `--enable-ui`) |
| `vision` | UC08 | Canonical | TEE screenshot/image analysis (`Qwen/Qwen3-VL-30B-A3B-Instruct`) |
| `search` | UC08 | Canonical (Nested: 4) | Local SQLite vector index + TEE or local EmbeddingGemma 2 embeddings, retention purge & status |
| `transcribe` | UC08 | Canonical | TEE audio transcription (`openai/whisper-large-v3`) + offline 30s Gemma 4 WAV budget helper |
| `colab` | UC02 | Canonical (Nested: 10) | Colab GPU & HF Model Lab suite |
| `local-model` | UC02, UC06 | Canonical (Nested: 2) | Generic OpenAI-compatible server bridge & offline silicon inventory |
| `connect` | UC05, UC06, UC09 | Canonical (10 presets) | Named local & external API presets with DLP & failover |
| `grok` | UC04, UC09 | Canonical (Nested: 4) | Grok (xAI) peer plugin & dual-auth diagnostics |
| `codex` | UC04, UC09 | Canonical (Nested: 4) | OpenAI Codex peer plugin & dual-auth diagnostics |
| `claude` | UC04, UC09 | Canonical (Nested: 4) | Claude Code peer plugin & dual-auth diagnostics |
| `gateway` | UC01, UC11 | Canonical (Nested: 4) | Enterprise Gateway inspection, `admin_settings.json` fragment generation, validation & surface diagnostics |
| `privacy` | UC09, UC16 | Canonical (Nested: 3) | Offline data-flow inspector (`explain`, `simulate`, `validate`) with zero secret echo |
| `statusline` | UC05, UC10 | Canonical | Zero-network live CLI `statusLine` widget (context %, quota/reset, trust tag, spend vs. cap, Colab leases, guidance) |
| `drift` | UC17 | Canonical (Nested: 2) | Catalog baseline snapshots & drift checks (retirements, TEE downgrades, context drops, pricing shifts) |
| `watchdog` | UC17 | Canonical (Nested: 3) | Zero-LLM health digests, read-only Colab lease watchdogs, and draft-only overnight council audits |
| `sidecar` | UC17 | Canonical (Nested: 4) | Desktop-App `sidecar.json` templates and advisory fail-open `hooks.json` generator |
| `marketplace` | UC03, UC12 | Canonical (Nested: 2) | Package and validate self-contained `Bridge Council` Marketplace plugin bundles |

### 3.2 Nested Subcommands (58) & `connect` Presets (10)

- **`marketplace` (2):** `build-council` (UC03/UC12), `validate` (UC03/UC12)
- **`drift` (2):** `snapshot` (UC17), `check` (UC17)
- **`watchdog` (3):** `digest` (UC17), `leases` (UC17), `council-audit` (UC17)
- **`sidecar` (4):** `list` (UC17), `install` (UC17), `uninstall` (UC17), `hooks-template` (UC17)
- **`privacy` (3):** `explain` (UC16), `simulate` (UC09/UC16), `validate` (UC16)
- **`gateway` (4):** `inspect` (UC01/UC11), `generate` (UC01/UC11), `validate` (UC11), `capabilities` (UC11)

- **`ui` (3):** `status`, `setup`, `uninstall` (UC14, see UC11 and UC12)
- **`pro` (9):** `setup` (UC01), `list` (UC01), `exec` (UC01/04/05/07/10), `uninstall` (Core Setup / Health), `benchmark` (UC01), `recommend` (UC01), `add` (UC01), `remove` (UC01), `ledger` (UC10 / Alias of `ledger`)
- **`colab` (10):** `status` (UC02.1), `setup` (UC02.1), `uninstall` (Core Setup / Health), `list-hf` (UC02.2), `fit` (UC02.2), `script-hf` (UC02.3), `shrink-hf` (UC02.5), `finetune-hf` (UC02.6), `serve` (UC02.7), `lease` (UC02.1)
- **`grok` (4):** `status` (UC09.3), `setup` (UC09.3), `uninstall` (Core Setup / Health), `doctor` (UC09.3 / Health)
- **`codex` (4):** `status` (UC09.1), `setup` (UC09.1), `uninstall` (Core Setup / Health), `doctor` (UC09.1 / Health)
- **`claude` (4):** `status` (UC09.2), `setup` (UC09.2), `uninstall` (Core Setup / Health), `doctor` (UC09.2 / Health)
- **`search` (4):** `index` (UC08.2), `query` (UC08.3), `purge` (UC08.2), `status` (UC08.2)
- **`local-model` (2):** `run` (UC02.7, UC06.2, UC06.3), `silicon` (UC06.1)
- **`connect` positional presets (10):** `ollama` (UC06.1), `mlx` (UC06.1), `lmstudio` (UC06.1), `llama-server` (UC06.1/UC06.3), `litert` (UC06.1), `openrouter` (UC05.2/UC09.4), `openai` (UC09.4), `anthropic` (UC09.4), `grok` (UC09.3/UC09.4), `gemini` (UC09.4)

### 3.3 Profiles, Generated Plugins, `bin/` Scripts & MCP Tools

- **Profiles (`profiles/*.json`, 10):**
  - Legacy (5): `frontier.json` (UC01/UC05), `lite.json` (UC01/UC10), `qwen.json` (UC01), `anthropic.json` (UC01 — `strip_effort: true`), `private.json` (UC07 — `attestation_required: true`, fail-closed).
  - Virtual Router (`schema_version: 1, kind: "router"`, 5): `swarm-tee.json` (UC07/UC13 — 100% NEAR AI TEE, `attestation_required: true`, fail-closed), `swarm-budget.json` (UC10/UC13 — low-cost NEAR AI TEE + optional local Ollama, `max_spend_usd: 2.0`), `swarm-hybrid.json` (UC13 — NEAR AI TEE + frontier/cheap + optional Ollama, OpenAI, and Grok), `grok.json` (UC09.3/UC09.4 — direct Grok / xAI API, external non-TEE, pricing unknown), `gemini.json` (UC09.4 — direct Google AI / Gemini API, external non-TEE, pricing unknown).
- **Generated Plugin Agents (11 across 6 repo-generated plugin families):**
  - `agy-bridge-ui` (UC14) ships `assets/logo.svg` and MCP server `assistant` with no generated agents or skills.
  - `nearai` / `nearai-pro` (6): `nearai-private` (UC07), `nearai-uncensored` (UC07), `nearai-claude` (UC01/04), `nearai-deepseek` (UC01/04), `nearai-general` (UC01/10), `nearai-frontier` (UC01/04). *(Plus user-defined agents via `pro add`.)*
  - `colab-hf` (2): `colab-gpu` (UC02.1/02.4), `colab-hf` (UC02.2–02.7).
  - `grok` (1): `grok-live` (UC04/09.3).
  - `codex` (1): `codex-astra` (UC04/09.1).
  - `claude-code` (1): `claude-code` (UC04/09.2).
  - *Note:* `lobster` (`~/.gemini/config/plugins/lobster`) is a user-specific local LAN example using `connect llama-server --allow-lan` / `local-model run`, not a repo-generated CLI plugin command.
- **Generated Plugin Skills (18 default + 1 opt-in):**
  - `nearai-pro` (11 default + 1 opt-in): `nearai-delegation` (UC01), `nearai-compress` (UC04/10), `nearai-testgen` (UC04/10), `nearai-review` (UC03/04), `nearai-bulk` (UC10), `nearai-audit` (UC07), `nearai-redteam` (UC07), `nearai-refactor` (UC01/04), `nearai-optimize` (UC01/04), `agy-council` (UC03), `agy-vision` (UC08), plus opt-in `agy-swarm` (UC13 — installed only via `pro setup --with-swarm`).
  - `colab-hf` (4): `colab-runtime` (UC02), `hf-model-lab` (UC02), `hf-shrink` (UC02), `hf-finetune` (UC02).
  - `grok` (1): `grok-second-opinion` (UC04/09).
  - `codex` (1): `codex-bridge` (UC09).
  - `claude-code` (1): `claude-code-bridge` (UC09).
- **`bin/` Scripts (33 git-tracked + 1 gitignored):**
  - *15 Legacy Profile Launchers:* `nearai-{anthropic,frontier,lite,private,qwen}` (CLI), `nearai-ide-*` (IDE), `nearai-app-*` (App) → UC01/UC05/UC07/UC10.
  - *9 Virtual Router Profile Launchers:* `nearai-{swarm-tee,swarm-budget,swarm-hybrid}` (CLI), `nearai-ide-swarm-*` (IDE), `nearai-app-swarm-*` (App) → UC07/UC10/UC13.
  - *6 Delegation Helpers:* `nearai-agent-runner`, `nearai-models`, `nearai-run-{cheap,frontier,tee,workhorse}` → UC01/UC04/UC07/UC10.
  - *3 Attestation Helpers:* `nearai-attest`, `nearai-verify-chat`, `nearai-private-check` → UC07.
  - *1 Gitignored Local Script:* `bin/nearai-custom` (in `.gitignore`; targets user `custom` profile — not part of shipped profiles).
- **Outbound MCP Tools (`workflows/mcp_server.py`, 3 default + 2 optional swarm + 8 optional UI):**
  - Default (3): `tee_attestation_preflight` (UC07, UC12), `privacy_filter` (UC09, UC12), `council_review` (UC03, UC12 — supports `template: "review" | "debug-hypotheses"` and `--untrusted-workspace` / `AGY_WORKSPACE_TRUSTED=false`).
  - Opt-in (`--enable-swarm-tools`, 2): `quota_status` (UC10, UC12), `semantic_search` (UC08, UC12 — read-only, root-jailed to `--search-root`).
  - All MCP tools declare audited `annotations` (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`).
  - UC14 owns the opener and all seven app tools. With `mcp-serve --enable-ui`, `open_agy_bridge_assistant` opens `ui://agy-bridge/assistant.html` in the auxiliary pane, and inline cards are attached to `council_review` (`ui://agy-bridge/council-card.html`) and `privacy_filter` (`ui://agy-bridge/privacy-card.html`) with strict SHA-256 CSP and explicit **Attach** only.
  - The same flag enables seven app-only tools. Use `ui_team_state`, `ui_team_validate`, and `ui_team_save` for team defaults, `ui_usage_summary` for spend and savings, and `ui_quota_refresh` for quota checks. `ui_readiness` reports TEE eligibility and leaves attestation unchecked until an explicit `ui_attestation_check`. The pane can refresh quotas independently of `--enable-swarm-tools`.
  - UC12 covers MCP exposure, resource access and protocol boundaries. The four combinations expose 3 tools by default, 5 with `--enable-swarm-tools`, 11 with `--enable-ui` and 13 with both. All three UI resources (`ui://agy-bridge/assistant.html`, `ui://agy-bridge/council-card.html`, `ui://agy-bridge/privacy-card.html`) require `--enable-ui`.

---

## Section 4 — Gap, Overlap & Extraneous Functionality Audit

### A. Discovered Gaps (vs. Earlier 11-Item Summary & `v2.1.0` Source)

| Priority | Gap / Buried Capability | Source Evidence | Phase 2 Action |
| :---: | :--- | :--- | :--- |
| **P0** | **NEAR AI Models & Intelligent Routing** was fragmented across other items rather than treated as a flagship Use Case (missing catalog breadth across cheap/open-source/1M-context/abliterated/frontier, 32-model `plan_slots`, `refresh-frontiers`, `pick`, `build`, Method 1 vs. Method 2, `pro add/recommend/benchmark`, and trust-preserving failover). | `core/catalog.py`, `core/launchers.py`, `peers/nearai.py`, `profiles/*.json` | Elevated to **UC01 (Flagship)**. |
| **P0** | **Colab & Hugging Face sub-flow granularity** (`fit`, `script-hf`, `shrink-hf`, `finetune-hf`, `serve`, Google AI Pro/Ultra free monthly GPU compute units, general PyTorch/Monte Carlo compute, and script-generation vs. remote-execution boundary). | `peers/colab.py`, `docs/LLM_SHRINKING_GUIDE.md` | Broken out into **7 explicit sub-flows (UC02.1–UC02.7)**; chosen as **Phase 3 Pilot**. |
| **P0** | **Exact ledger & DLP boundaries** (`cost_usd` NEAR AI catalog dependency, un-metered external CLI subscriptions, proxy-enforced DLP vs. direct CLI sanitization instructions). | `core/ledger.py`, `core/privacy.py`, `core/proxy.py` | Documented explicitly in **UC09** and **UC10**. |
| **P1** | **Onboarding, `--isolated` GUI sessions, `sync-settings`, and diagnostic test ladder** (`init`, `doctor --save-cap`, `probe --what-if`, `smoke-test --e2ee`, `systems-test`) were missing from the 11-item summary. | `cli/main.py`, `core/settings_sync.py`, `core/launchers.py` | Consolidated as **UC11**. |
| **P1** | **Claude Code (`claude`) peer plugin & `connect openai\|anthropic\|openrouter` API presets** were omitted or blurred together in earlier summaries. | `peers/claude.py`, `peers/local.py` | Separated cleanly in **UC09.1–UC09.4**. |
| **P2** | **No generated skills for `search` and `transcribe`** (`agy-vision` exists, but `search` and `transcribe` are CLI-only). | `peers/nearai.py`, `workflows/{search,transcribe}.py` | Note clearly in **UC08**; optional future enhancement. |

### B. Overlapping, Redundant & Legacy Surfaces (Decisions for Phase 2)

| Surface Group | Actual Distinction | Recommendation |
| :--- | :--- | :--- |
| `local-model run` vs. `connect <preset>` | Generic explicit-`--url` bridge vs. 7 named presets sharing `_run_bridge_session()` | **Keep & Highlight** (`connect` for presets, `local-model run` for custom/Colab `serve`) |
| `pro ledger` vs. `ledger` | Legacy subcommand vs. canonical cross-peer ledger | **Keep as Alias / De-emphasize in Videos** (teach `ledger`) |
| `verify` vs. `attest-evidence` / `attest-route-check` / `verify-chat` | Quick summary (`verify`) vs. fail-closed policy (`attest-route-check`), nonce/TLS evidence (`attest-evidence`), and signed chat (`verify-chat`) | **Candidate to Deprecate/Consolidate Later** (`verify` overlaps with `attest-evidence`; keep `attest-route-check`, `attest-evidence`, `verify-chat` prominent) |
| `attestation-evidence`, `sync_settings`, `profiles`, `test-systems`, `nearai-agy`, `nearai_agy.py` | Backwards-compatibility command/entrypoint aliases | **Keep as Alias / De-emphasize in Videos** (reference appendix only) |
| `probe` vs. `smoke-test` vs. `systems-test` | Model tool/shim compatibility (`probe`), quick E2EE/stream check (`smoke-test`), multi-worker matrix (`systems-test`) | **Keep & Highlight** as a 3-step troubleshooting ladder in **UC11** |
| `bin/nearai-*` forwarders (`33` tracked) | Shell convenience shortcuts around `run <profile> --target ...`; note existing tracked scripts still carry `2.0.0` generator headers | **Keep as Alias / De-emphasize in Videos** (show 1 example; refresh headers on next release build) |
| `nearai-private-check` | Sequential `attest-evidence` + `verify-chat` wrapper | **Keep as Alias / De-emphasize in Videos** (teach explicit commands for clarity) |
| `claude` peer vs. `connect anthropic` vs. `anthropic` profile | Local `claude` CLI OAuth vs. direct Anthropic API vs. NEAR AI hosted Claude | **Keep & Highlight** (clarify via 3-route diagram in **UC09**) |
| `--tee-only` vs. `--private-only`; `probe --tools` vs. `--validate-tools`; `probe --strip-effort` vs. `--what-if`; `--direct` vs. `--no-proxy` | Flag aliases | **Keep as Alias / De-emphasize in Videos** (use canonical `--tee-only`, `--validate-tools`, `--what-if`, `--direct`) |

### C. Locked 27-Episode Series Blueprint (`v2.3.0`)

Locked at **27 total videos** (`00` introduction + `26` instructional episodes). Ep 00 will receive an evergreen title refresh in Gate R3.

| Ep | Episode Title | Coverage | Status |
| :---: | :--- | :--- | :--- |
| **00** | What Is Antigravity Bridge? (Overview & All 13 Use Cases) | Hub / Intro (`UC01`–`UC13`) | [Watch Ep 00](https://youtu.be/trCqh86R9NE) |
| **01** | Your First Antigravity Bridge Setup | `UC11.1`–`UC11.3` | [Watch Ep 01](https://youtu.be/ESX6BclDKAo) |
| **02** | Discover Cheap, Open-Weight & Frontier NEAR AI Models | `UC01.1`–`UC01.3` | [Watch Ep 02](https://youtu.be/heUmmr12Z5k) |
| **03** | Run Alternative Models in Antigravity CLI, IDE & App | `UC01.2`–`UC01.4` | [Watch Ep 03](https://youtu.be/-1LcKdANi24) |
| **04** | Keep Gemini and Delegate to Specialist AI Agents | `UC01.5`–`UC01.6` | [Watch Ep 04](https://youtu.be/7FMey60JlLs) |
| **05** | Choose Better Models with Recommendations & Benchmarks | `UC01.7`–`UC01.8` | [Watch Ep 05](https://youtu.be/pZe2CSGIRus) |
| **06** | Get a Multi-Model Code Review Before You Merge | `UC03` | [Watch Ep 06](https://youtu.be/EE_BJokzUrE) |
| **07** | Break Out of an AI Debugging Loop | `UC04` | [Watch Ep 07](https://youtu.be/DHP19IOBkQs) |
| **08** | Keep Coding Through Model Quotas and Outages | `UC05` | [Watch Ep 08](https://youtu.be/9t818lDwVLc) |
| **09** | Connect Ollama, MLX, LM Studio & Your LAN Server | `UC06` | [Watch Ep 09](https://youtu.be/arZMgcjAwjI) |
| **10** | Reuse Codex, Claude Code & Grok Subscriptions | `UC09.1`–`UC09.4` | [Watch Ep 10](https://youtu.be/Tu2DZnYfDhw) |
| **11** | Protect Your Prompts with Two-Layer DLP | `UC09.5`–`UC09.6` | [Watch Ep 11](https://youtu.be/8F4U1C9Bn80) |
| **12** | Private Model Routing and Abliterated Open Weights | `UC07.1`–`UC07.2`, `UC07.5` | [Watch Ep 12](https://youtu.be/j7Z2LJlBhLg) |
| **13** | What Attestation and E2EE Actually Prove | `UC07.3`–`UC07.4` | [Watch Ep 13](https://youtu.be/f6UszxtrTCw) |
| **14** | Analyze Screenshots, Search Code & Transcribe Audio | `UC08` | [Watch Ep 14](https://youtu.be/OKBIONWdFHM) |
| **15** | Spend Less on AI and Understand Your Usage Ledger | `UC10` | [Watch Ep 15](https://youtu.be/X6dFob7Fso8) |
| **16** | **Browse Hugging Face & Run Any Model on a Colab GPU** | `UC02.2`, `UC02.7` | [Watch Ep 16](https://youtu.be/XjjyKkjTo3E) |
| **17** | Will This Hugging Face Model Fit? (Fit & Mode A) | `UC02.2`–`UC02.3` | [Watch Ep 17](https://youtu.be/4MtByANA6Rs) |
| **18** | Shrink an LLM for Your Mac or Edge Computer | `UC02.5`, `UC06.4` | [Watch Ep 18](https://youtu.be/xgPVgNgP9FM) |
| **19** | Fine-Tune an LLM with LoRA and Sanitized Data | `UC02.6` | [Watch Ep 19](https://youtu.be/LY5-RQmBxCs) |
| **20** | Use Colab GPUs for AI, PyTorch & Scientific Computing | `UC02.1`, `UC02.4` | [Watch Ep 20](https://youtu.be/uEIpLA0_4U8) |
| **21** | Use Antigravity Bridge from Other MCP Clients | `UC12` | [Watch Ep 21](https://youtu.be/2mnI0_eO3Pw) |
| **22** | Diagnose Model Failures with Probes and Systems Tests | `UC11.4`–`UC11.6` | [Watch Ep 22](https://youtu.be/qQUnILJksKo) |
| **23** | Check All Your Quotas & Put a Hard Spending Cap on Any Session | `UC10.2`–`UC10.3`, `UC05.3` | [Watch Ep 23](https://youtu.be/Bqh-hRteHR4) |
| **24** | Keep Multi-Agent `/swarm` Runs Clean and Collision-Free | `UC13.1`–`UC13.2`, `UC13.5` | [Watch Ep 24](https://youtu.be/wcwPQrf-7P0) |
| **25** | Build a Custom Multi-Provider AI Team in One Session | `UC13.4` | [Watch Ep 25](https://youtu.be/mKnWTbjLbBc) |
| **26** | Choose Your AI Team & Check Usage in Antigravity App & IDE | `UC14` | [Watch Ep 26](https://youtu.be/UsvspOwGE_Q) |
