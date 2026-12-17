# Episode 00 Review Sheet — What Is Antigravity Bridge? (Overview & All 12 Use Cases)

> **Subtitle:** Keep your Antigravity workflow—unlock any model, peer CLI, local server, or Colab GPU  
> **Scenes:** 6 · **Spoken Words:** ~348 · **Est. Runtime:** ~2.3 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-hook` (`title` — Why Antigravity Bridge?)

**Heading:** One Workspace, Every AI Model & GPU  
**Subheading:** Talk to Antigravity in plain English—let the bridge handle routing, privacy guards, and limits.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 00 · SERIES OVERVIEW`
- **Highlight:** 12 real-world developer workflows
- **Highlight:** Plain-English prompts inside Antigravity
- **Highlight:** NEAR AI, local servers, peer CLIs & Colab

**Spoken Narration:**
> You already enjoy coding inside Google Antigravity, yet different engineering tasks call for very different AI engines: ultra-cheap one-million-context models for scanning huge build logs, open-weight or TEE-classified models for sensitive code, your existing Codex or Claude Code subscription, local Ollama servers, or on-demand Colab GPUs. Antigravity Bridge connects all of them cleanly across CLI, IDE, and Desktop App without manual proxy hacks or broken context windows.

---

## Scene 2 · `02-use-cases-part-1` (`comparison` — Use Cases: Routing, Review & Peers)

**Heading:** All 12 Use Cases (Part 1: Models & Peers)  
**Subheading:** From NEAR AI catalog routing and multi-model reviews to local servers and subscriptions.

**On-Screen Copy & Visuals:**
- **Columns:** What It Solves | Episodes
  - NEAR AI Routing · Discover cheap, open-weight & frontier models; launch direct or delegate · Ep 02–05
  - Multi-Model Review · Run concurrent 2–4 model council & git diff reviews for consensus issues · Ep 06
  - Debugging Loops · Escalate stuck bugs for independent second opinions & regression tests · Ep 07
  - Quotas & Outages · Fail over automatically on rate limits or 5xx errors without downgrading TEE · Ep 08
  - Local & LAN Servers · Connect Ollama, MLX, LM Studio, or LAN llama-server with synced budgets · Ep 09
  - Subscriptions & DLP · Reuse Codex, Claude Code & Grok; scan or block secrets with two-layer DLP · Ep 10–11

**Spoken Narration:**
> Here are the first six core workflows covered in this series. Episodes two through five unlock NEAR AI's full catalog, profiles, specialist subagents, and benchmarks. Episodes six through eight add multi-model adversarial code reviews, loop-breaking second opinions, and outage failover. Episodes nine through eleven connect local or LAN servers and reuse Codex, Claude Code, and Grok subscriptions with two-layer secret scanning.

---

## Scene 3 · `03-use-cases-part-2` (`comparison` — Use Cases: Privacy, GPUs & Ecosystem)

**Heading:** All 12 Use Cases (Part 2: Privacy, GPUs & Tools)  
**Subheading:** Private non-chat tools, spend tracking, Colab & Hugging Face, MCP, and diagnostics.

**On-Screen Copy & Visuals:**
- **Columns:** What It Solves | Episodes
  - Private TEE & E2EE · Route abliterated or TEE-classified models, inspect attestation & E2EE v4 · Ep 12–13
  - Vision, Search & Audio · Private image analysis, local SQLite code search & Whisper transcription · Ep 14
  - Budget & Ledger · Delegate cheap 1M-context tasks and track tokens, catalog cost & savings · Ep 15
  - Colab & HF Lab · Serve Hugging Face live, check VRAM fit, shrink GGUFs, LoRA & PyTorch · Ep 16–20
  - Outbound MCP Server · Expose attestation, privacy filter & council review to Codex, Cursor & Zed · Ep 21
  - Setup & Diagnostics · Safe 0600 init, side-by-side --isolated windows, probe & systems tests · Ep 01, 22

**Spoken Narration:**
> The remaining six workflows cover privacy, cloud GPUs, and ecosystem plumbing. Episodes twelve through fifteen explain TEE routing, E2EE, private vision, semantic code search, Whisper transcription, and the usage ledger. Episodes sixteen through twenty bring Hugging Face models, shrinking, and LoRA to Colab GPUs. Episode twenty-one exposes an outbound MCP server, while episodes one and twenty-two cover setup, isolation, and diagnostics.

---

## Scene 4 · `04-prompt-first` (`prompt_vs_tool` — Prompt-First Workflow)

**Heading:** Ask in Plain English, Not Flag Soup  
**Subheading:** You describe the outcome—Antigravity Bridge handles every backend detail.

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Keep Gemini as orchestrator, delegate architecture review to Claude, and send build logs to a cheap 1M-context model.”
- **Automated Step:** ✓ Picks the right NEAR AI, local, peer CLI, or Colab backend
- **Automated Step:** ✓ Syncs context and output token budgets to prevent compaction crashes
- **Automated Step:** ✓ Applies DLP secret checks and preserves TEE trust boundaries
- **Automated Step:** ✓ Strips incompatible parameters like reasoning_effort dynamically
- **Automated Step:** ✓ Logs tokens and catalog-priced spend in your local usage ledger

**Spoken Narration:**
> Day to day, you do not have to memorize thirty subcommands or complicated flags. Just tell Antigravity what outcome you want—for example, keeping Gemini in charge while delegating architecture review to Claude and build logs to a fast, inexpensive model. Behind the scenes, Antigravity Bridge picks the right peer plugin, enforces privacy guardrails, syncs context budgets, and tracks token usage automatically.

---

## Scene 5 · `05-architecture` (`architecture` — Behind the Scenes)

**Heading:** How the Pieces Connect  
**Subheading:** A lightweight local bridge with zero third-party Python runtime dependencies.

**On-Screen Copy & Visuals:**
- **Flow:** **Antigravity** (CLI · IDE · Desktop App) → **Antigravity Bridge** (GatewayProxy · DLP · Budget Sync) → **Any Model or GPU** (NEAR AI · Local · Peer CLIs · Colab)
- **Caption:** Built on Python 3.10+ stdlib only—fast to audit, install, and extend.

**Spoken Narration:**
> Under the hood, Antigravity Bridge is a pure Python standard-library package sitting between your Antigravity client and every backend. Its local loopback GatewayProxy handles authentication, parameter shimming, DLP scanning, and trust-tier failover across NEAR AI Cloud, local servers, peer CLIs, and on-demand Colab GPUs.

---

## Scene 6 · `06-outro` (`outro` — Start the Series)

**Heading:** Pick Any Episode or Start at Episode 01  
**Subheading:** Full prompt playbooks and exact CLI flags live in docs/use-cases/.

**On-Screen Copy & Visuals:**
- **Takeaway:** 12 modular workflows spanning NEAR AI, local LLMs, peer CLIs, and Colab
- **Takeaway:** Prompt-first design with automatic context-budget sync and DLP guardrails
- **Takeaway:** Every episode links to a matching playbook in docs/use-cases/
- **Next Episode:** Episode 01 · Your First Antigravity Bridge Setup
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC or NEAR AI.

**Spoken Narration:**
> Whether you want private TEE routing, lower AI bills, multi-model code reviews, or free monthly Colab GPUs, jump straight to the episode you need or follow along from the beginning. Next up in Episode 01, we will run your first safe setup and see how Antigravity Bridge prevents context-budget errors out of the box.

---
