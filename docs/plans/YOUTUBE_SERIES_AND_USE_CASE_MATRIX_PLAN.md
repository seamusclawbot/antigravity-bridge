# Antigravity Bridge (`agy-bridge`) — YouTube Series & Living Use-Case Matrix Plan

> **Status:** Phases 1–5 Complete (All 12 Playbooks & All 23 Episodes Rendered Locally)  
> **Repository:** `seamusclawbot/antigravity-bridge` (`v2.1.0` baseline)  
> **Primary Authoring Model:** GPT-6.3 Astra (`codex exec -m gpt-6.3-astra`) with full repo access (non-TEE; public/open-source codebase only)  
> **Orchestrator:** Google Gemini (Antigravity)

---

## 1. Purpose & Core Principles

1. **Write Once, Use Twice (Single Source of Truth):**
   - Use **GPT-6.3 Astra** with full repository access to extract and author deep, prompt-first Use Case playbooks once, serving **both**:
     1. Permanent, reader-facing repository documentation (`docs/use-cases/<slug>.md`, linked from `UserGuide.md` and `README.md`), and
     2. Isolated, single-source inputs for video generation (`docs/youtube-series/`).
   - Keeping reader-facing docs separate from video-only production prompts prevents internal generator directives (e.g., slide/badge restrictions) from cluttering GitHub documentation while giving video tools 100% signal and zero background noise.

2. **Prompt-First Focus & "Prompt vs. Automated Work" Clarity:**
   - Because most day-to-day usage of `antigravity-bridge` happens by typing plain-English prompts in Antigravity, every Use Case doc and video centers on:
     - **Why** the Use Case matters in an Antigravity development environment,
     - **How** to trigger and direct the Use Case and its sub-flows (concrete plain-English developer prompts), and
     - **What** `agy-bridge` automates behind the scenes vs. what the user actually has to do (explicitly contrasting *"What You Prompt (1–2 lines)"* against *"Everything `agy-bridge` handles automatically so you don't have to"*).
   - Visuals favor readable prompt cards, clean routing diagrams, and concise CLI snippets rather than dense IDE screen recordings.

3. **Low-Quota Direct-Write Production Pipeline:**
   - **Authoring:** Direct-Write **GPT-6.3 Astra** (`codex exec -m gpt-6.3-astra -s workspace-write`) writes `docs/use-cases/<slug>.md`, `episode_dossier.md`, and `storyboard.json` directly on disk and returns only a concise status summary.
   - **Verification:** **Grok (`grok-4.7`)** performs independent fact/CLI/trust-boundary checking (returning `PASS` or targeted fixes), paired with deterministic Python coverage & secret-hygiene checks.
   - **Video & Narration:** Primary engine is **Remotion v4 + Google Cloud TTS** (`antigravity-bridge-gcp`, Chirp 3 HD / Neural2) for consistent, non-slop developer visuals and uniform voiceover; Episode 20 also runs a 1-episode side-by-side **Isolated-Source NotebookLM** comparison.

4. **Living Governance (`docs/USE_CASE_MATRIX.md`):**
   - Maintaining `docs/USE_CASE_MATRIX.md` is an ongoing project invariant:
     - New features or PRs should either **add a new Use Case**, **embellish an existing Use Case / sub-flow**, or **explicitly classify changes as core plumbing or legacy compatibility**.
     - Tracking **Use Case ↔ Prompts ↔ Commands/Functionality ↔ Docs ↔ Video URL** exposes coverage gaps (undocumented capabilities or new Use Cases) as well as redundant/extraneous commands.
     - As videos are published, `docs/USE_CASE_MATRIX.md` and `docs/use-cases/<slug>.md` link directly to the YouTube playlist/episodes.

---

## 2. Planned Repository Layout

| Path | Audience & Purpose |
| :--- | :--- |
| `docs/plans/YOUTUBE_SERIES_AND_USE_CASE_MATRIX_PLAN.md` | Master plan, accuracy rules, video engine strategy, and phased roadmap (this document). |
| `docs/USE_CASE_MATRIX.md` | Living Coverage Matrix: Master Use-Case table, high-complexity sub-flow breakdowns, full CLI/profile/plugin/skill/MCP reconciliation, video status/URL tracker, and Gap/Overlap Audit. |
| `docs/use-cases/<slug>.md` | Clean, reader-facing GitHub Use Case playbooks (*Why*, *Prompts*, *Sub-Flows*, *What It Does*, *Commands/Plugins*, *Trust & Cost Notes*, `📺 Video Walkthrough` link). |
| `docs/youtube-series/` | Video-only production artifacts: per-episode dossiers (single-source inputs), NotebookLM `source_id` / `focus_prompt` / `video_style_prompt` registry, YouTube titles/descriptions/chapters, and Remotion/TTS pilot configs if adopted. *(Rendered `.mp4`/`.wav` media binaries remain gitignored / out of git.)* |

---

## 3. Mandatory Accuracy & Trust-Boundary Rules

Every generated Use Case doc, dossier, script, slide, and video must adhere to these repository invariants:

1. **No Unexplained `"Use Case N"` References:**
   - Never refer to `"Use Case 4"` or similar bare numbers unless the full Use Case list is displayed on screen.
   - Episode `00` (Introduction / Hub) explicitly displays and briefly summarizes **every finalized Use Case** and explains why each matters in Antigravity before pointing viewers to individual episodes.
2. **Ledger Accuracy (`src/agy_bridge/core/ledger.py`):**
   - Token counts are recorded across `GatewayProxy` peers.
   - Dollar cost (`cost_usd`) is **only** looked up from the NEAR AI catalog:
     - Local peers (`ollama`, `mlx`, `lmstudio`, `llama-server`) log `$0` cost plus `estimated_savings_usd` (clearly labeled as estimates).
     - Direct external pay-as-you-go APIs (`connect openai`, `connect anthropic`, `connect openrouter`, `XAI_API_KEY`) log tokens with `cost_usd = 0.0` unless the model ID appears in NEAR AI's catalog.
     - External CLI OAuth subscriptions (`codex` CLI, `claude` CLI, `grok` CLI) are not metered in the local ledger.
   - **Never** invent or render fabricated dollar figures on slides or in examples.
3. **NEAR AI Catalog Breadth:**
   - Explicitly highlight NEAR AI's full catalog breadth: very inexpensive models, open-source/open-weight models (Qwen, DeepSeek, GLM), 1M-context workhorses, abliterated/uncensored variants, and frontier models — elevated as its own major flagship Use Case with sub-flows.
4. **Google Colab & Hugging Face Value (Including Direct HF Deployment as an Adjunct to NEAR AI):**
   - Explicitly highlight that **Google AI Pro and Ultra subscribers receive a monthly budget of free Colab GPU compute units** — making Colab compelling for `fit`, `script-hf`, `shrink-hf` (`imatrix` GGUF/MLX for Mac/edge), `finetune-hf`, `serve`, and general CUDA/PyTorch/scientific/financial workloads (such as **Monte Carlo simulations**).
   - Frame **`colab serve` + `local-model run`** prominently as **Direct Hugging Face Deployment & Live Serving as a Flexible Adjunct to NEAR AI**: whenever a newly released or niche Hugging Face model isn't hosted on NEAR AI yet, developers can deploy it directly on a Colab GPU via `llama-server` or `vLLM` and code with it natively inside Antigravity.
5. **Strict TEE & Trust-Boundary Discipline:**
   - Hardware attestation is currently **evidence-only** (`overall: unverified` until upstream verification contracts are published). The `private` profile fails closed by default (`--allow-unverified` opt-in).
   - Restrict `overall: unverified` and attestation callouts strictly to TEE/attestation contexts — never place them on unrelated workflows (e.g., debugging loops or `--isolated`), and never show green `"Verified"` / `"TEE Status: OK"` badges implying proven remote enclave execution.
   - Explicitly identify Grok (xAI), OpenAI/Codex, Anthropic/Claude, and Google Colab as external services without hardware-attested TEEs—never send credentials, private keys, or regulated secrets there.
   - **Balanced Colab privacy framing:** Whenever discussing Google Colab privacy, explain Colab's genuine isolation benefits (a dedicated, single-tenant ephemeral GPU VM running your own model, wiped and disposed of before reuse—far safer than sending prompts to a shared vendor-hosted LLM API) alongside the factual host-VM boundary (not a hardware-attested TEE, so keep credentials, private keys, and regulated secrets local).
6. **Independence Disclaimer:**
   - Antigravity Bridge (`agy-bridge`) is an independent, unofficial, MIT-licensed community project and is not affiliated with, endorsed by, or sponsored by Google LLC or NEAR AI.

---

## 4. Video Generation Options & Pilot Strategy

### Candidate Production Pipelines
- **Option A — Isolated Single-Source NotebookLM Video (+ `ffmpeg` trim):**
  - Upload one self-contained Episode Dossier per video into NotebookLM and invoke `studio_create(artifact_type="video", source_ids=[dossier_id], ...)` with strict `focus_prompt` and `video_style_prompt`.
  - Prevents cross-source drift and internal phase confusion. Requires `ffmpeg` (not yet installed locally) to trim occasional NotebookLM intro audio dropouts.
- **Option B — Hybrid (Isolated NotebookLM + Minimal Terminal/Prompt Splices):**
  - Option A backbone supplemented with concise recorded CLI/prompt clips on hero episodes.
- **Option C — Programmatic Video with Remotion (`node`/`npx`) + Consistent TTS Voiceover:**
  - Build a reusable React/Remotion series template (clean prompt cards, routing diagrams, dark-mode CLI output) paired with a consistent TTS voice API.
  - Guarantees 100% factual/visual accuracy, uniform voice/branding, and trivial single-line edits when `v2.2+` ships, at the cost of upfront template setup.
- **Option D — NotebookLM `slide_deck` (`studio_revise`) + TTS Audio:**
  - Per-slide revision capability (`studio_revise`) paired with external TTS narration.

*Local tooling baseline verified:* `codex` (`gpt-6.3-astra`), `grok`, `node`/`npx`, and `notebooklm` MCP are ready; `ffmpeg` / `ffprobe` are not currently installed.

### Approved Remotion v4 + Google Cloud TTS Studio Formula (Locked in Phase 3)
- **Production Engine:** Reusable **Remotion v4** studio (`docs/youtube-series/studio/`, configured with system `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome` in `remotion.config.ts`) + **Google Cloud TTS** (`antigravity-bridge-gcp`, voice `en-US-Chirp3-HD-Charon`; global `gcloud` default `homestead-energy-intel` remains untouched).
- **Content & Pacing Rules (Validated on Episode 20 Pilot):**
  1. **One topic per episode:** Do not mix NEAR AI catalog comparisons into Colab/Hugging Face episodes.
  2. **Prompt-first visual hierarchy & simple 1-sentence prompts:** Show what the user actually types (no flag soup or CLI mechanics in the prompt card). The user's plain-English prompt must be the largest, highest-contrast focal element (`38–40px` bold hero card), with any automated CLI command/output clearly secondary (`18–20px`).
  3. **6 concise scenes (~2.5–4 min):** Balance *What it can do* + *Optional high-level Behind-the-Scenes peek* + *GitHub docs (`docs/use-cases/*.md`) for deep CLI/flag details*.
- **Two-Pass Authoring & Mandatory Script Approval Gate:**
  - **Pass 1 (Technical Reference):** Direct-Write GPT-6.3 Astra writes the full technical Use Case playbook (`docs/use-cases/*.md`).
  - **Pass 2 (Educator Storyboard + Review Sheet):** Draft conversational `storyboard.json` and generate `REVIEW_SHEET.md` via `docs/youtube-series/scripts/render_review_sheet.py`.
  - **Mandatory Human Approval Gate:** Batch 3–4 scripts per review cycle and **stop for user approval of every `REVIEW_SHEET.md` before running `synthesize_tts.py` or `npx remotion render`**.

---

## 5. Phased Roadmap

1. **Phase 1 — Full-Repo Coverage Audit & Master Matrix *(COMPLETED)*:**
   - Ran GPT-6.3 Astra across `v2.1.0`, verified 100% CLI/profile/MCP/subagent coverage, and published `docs/USE_CASE_MATRIX.md`.
2. **Phase 2 — Blueprint Lock & Cleanup Decisions *(COMPLETED)*:**
   - Locked the **23-episode blueprint** (`00` Intro + `01`–`22` instructional episodes), elevated **Direct HF Deployment in Colab (`UC02.7` / Ep 20)**, adopted **Google Cloud TTS (`antigravity-bridge-gcp`) + Remotion v4**, and switched to **Direct-Write Astra**.
3. **Phase 3 — Episode 20 Pilot & `colab list-hf` *(COMPLETED — Pilot Approved)*:**
   - Provisioned `antigravity-bridge-gcp` + `texttospeech.googleapis.com` (`en-US-Chirp3-HD-Charon`), added stdlib `agy-bridge colab list-hf` Hugging Face Hub catalog browsing, authored `docs/use-cases/02-colab-hugging-face-lab.md`, ran the Remotion + Cloud TTS vs. Isolated-Source NotebookLM bake-off, and refined Episode 20 into the approved 6-scene educator format (`2m 23s`, `8.8M`).
4. **Phase 4 — Batch Use-Case Docs & Playlist Production *(COMPLETED)*:**
   - Authored all 12 `docs/use-cases/*.md` playbooks (Direct-Write Astra, parser-validated against `agy_bridge.cli.main`), drafted all 23 `storyboard.json` + `REVIEW_SHEET.md` files, synthesized Cloud TTS (`en-US-Chirp3-HD-Charon` on `antigravity-bridge-gcp`), and rendered all 23 H.264 MP4s (`Episode00`–`Episode22`) locally via `docs/youtube-series/scripts/render_pending.sh`.
5. **Phase 5 — Repo Integration & Living Governance *(COMPLETED)*:**
   - Linked `docs/USE_CASE_MATRIX.md` and all 12 `docs/use-cases/*.md` playbooks from `README.md` and `UserGuide.md`, added Living Matrix maintenance rules to `CONTRIBUTING.md`, added a pytest CLI-coverage drift test (`tests/test_use_case_matrix_coverage.py`), and generated YouTube upload metadata & scene chapters (`docs/youtube-series/scripts/export_youtube_metadata.py` → `docs/youtube-series/YOUTUBE_METADATA.md`).
