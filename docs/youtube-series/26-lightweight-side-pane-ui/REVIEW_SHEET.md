# Episode 26 Review Sheet — Choose Your AI Team & Check Usage in Antigravity App & IDE

> **Subtitle:** Pick reviewers for a retry fix, check the cost and inspect the draft before sending.
> **Scenes:** 7 · **Spoken Words:** ~416 · **Est. Runtime:** ~2.8 min (`~150 wpm`)
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

> **Approval Gate: APPROVED (2026-12-21) — Ready for Gate R3b (Cloud TTS & rendering)**
> Human approval recorded for narration, visuals, timing and [metadata drafts](METADATA_REFRESH_DRAFTS.md). Target 2:45. Timings are estimates.

**Thumbnail — YOUR AI TEAM, ONE PANE**

Set two lines of bold white type on dark navy at left, breaking after the comma. Crop the light IDE Council selection large at right. Check legibility at phone size. Use sanitized stills only. Cut between hosts with visible App and IDE labels. Screenshot fields are production cues pending studio support.

---

## Scene 1 · `01-hook` (`title` — Who should review this fix?)

**Target window** 0:00–0:15 · 37 words

- [Desktop App Team in dark mode with Swarm and a context pill](../../assets/assistant/app-team.png) · `docs/assets/assistant/app-team.png` — Reveal Team beside the conversation. Zoom to the pill.

**Heading:** Who should review this fix?
**Subheading:** Antigravity Desktop App & IDE

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 26 · BRIDGE ASSISTANT`
- **Highlight:** Team
- **Highlight:** Usage
- **Highlight:** Checks

**Spoken Narration:**
> Which models should review this change, and what have I spent? I’ve just fixed a retry loop. Before I send the diff anywhere, let’s open the Bridge Assistant right beside the conversation. My draft stays in view.

---

## Scene 2 · `02-open` (`terminal` — Open the side pane)

**Target window** 0:15–0:35 · 49 words

- [Desktop App Team in dark mode with Swarm and a context pill](../../assets/assistant/app-team.png) · `docs/assets/assistant/app-team.png` — Reveal Team beside the conversation. Zoom to the pill.
- [Light IDE Team pane with Council reviewers selected](../../assets/assistant/ide-team.png) · `docs/assets/assistant/ide-team.png` — Hold on the Council selection and source labels.

**Heading:** Open the side pane
**Subheading:** Opt in with agy-bridge-ui

**On-Screen Copy & Visuals:**
- **Command:** `agy-bridge ui setup`
- **Terminal Output:**
  ```text
  agy-bridge ui status --json
  Enable agy-bridge-ui → reload host
  “Open the Bridge Assistant beside my conversation.”
  ```
- **Callout:** open_agy_bridge_assistant → aux_pane

**Spoken Narration:**
> Open the Bridge Assistant beside my conversation. To make that prompt work, install the optional plugin from your bridge environment with the setup command here. Check its status, enable the plugin in the Desktop App or the I D E, then reload and ask again. Team opens by default.

---

## Scene 3 · `03-team` (`prompt_vs_tool` — Choose two reviewers)

**Target window** 0:35–1:05 · 73 words

- [Light IDE Team pane with Council reviewers selected](../../assets/assistant/ide-team.png) · `docs/assets/assistant/ide-team.png` — Hold on the Council selection and source labels.

**Heading:** Choose two reviewers
**Subheading:** Swarm delegates work · Council compares independent reviews

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Help me pick two reviewers for my staged diff.”
- **Automated Step:** ✓ Search by model, provider, host or source
- **Automated Step:** ✓ Compare TEE-hosted, cloud proxy and local routes
- **Automated Step:** ✓ Council requires 2–4 distinct callable models
- **Automated Step:** ✓ Remove Swarm-only Codex before validating

**Spoken Narration:**
> Help me pick two reviewers for my staged diff. Swarm lets me suggest peers to split up work. I want independent opinions, so I’ll switch to Council. Search by provider or model and check the source. Is this a local server or a cloud route? Key set means the bridge found a credential locally. It can’t tell me whether the provider will accept it. I’ll select two distinct models and validate the pair.

---

## Scene 4 · `04-attach` (`architecture` — What will my prompt include?)

**Target window** 1:05–1:30 · 60 words

- [Light IDE Team pane with Council reviewers selected](../../assets/assistant/ide-team.png) · `docs/assets/assistant/ide-team.png` — Start with Council. Cut to the state diagram and end on an unsent draft.

**Heading:** What will my prompt include?
**Subheading:** Current selection · Saved defaults · Attached context

**On-Screen Copy & Visuals:**
- **Flow:** **Save** (ui_state.json · schema 1 · separate UI defaults) → **Attach** (updateModelContext → inspect pill) → **Edit** (Current B · Saved A · Attached A) → **Validate + Save** (Current B · Saved B · Attached A (stale)) → **Clear → Reattach** (Inspect B · leave draft unsent)
- **Caption:** Attach never calls sendMessage, submits a prompt, starts Council or launches Swarm.

**Spoken Narration:**
> Save remembers this pair in the pane. Now I click Attach and inspect the context pill. Watch what happens when I swap a reviewer. The selection changes, but the pill still lists the old team. Even saving again leaves it stale. I’ll validate, save, clear the old attachment and reattach. The new pair appears. My review request is still unsent.

---

## Scene 5 · `05-usage` (`comparison` — What did I spend this week?)

**Target window** 1:30–1:55 · 68 words

- [Desktop App recorded spend and estimated local savings](../../assets/assistant/app-usage.png) · `docs/assets/assistant/app-usage.png` — Keep pricing caveats visible alongside totals.
- [IDE usage breakdown and quota controls](../../assets/assistant/ide-usage.png) · `docs/assets/assistant/ide-usage.png` — Highlight manual Refresh quota separately from spend.

**Heading:** What did I spend this week?
**Subheading:** Usage · 7d · Group by model

**On-Screen Copy & Visuals:**
- **Columns:** Measure | How to read it
  - Ledger · Keep missing records, unpriced calls and coverage gaps visible
  - Local savings · Estimated paid alternative
  - Refresh quota · Provider limits only · subscription availability unknown
  - budget_target_usd · Advisory target
  - SpendFuse · agy-bridge run swarm-budget --max-spend-usd 2

**Spoken Narration:**
> What did I spend this week? Group seven days of ledger entries by model. Missing records, gaps in provider coverage and unavailable prices can hide costs. Local savings estimate what paid calls might have cost. A zero may mean the price was missing. Click Refresh quota for provider limits. The budget target is advisory. For a hard session cap, configure Spend Fuse when launching through the gateway proxy.

---

## Scene 6 · `06-checks` (`trust_boundary` — Ready for a private review?)

**Target window** 1:55–2:20 · 65 words

- [Desktop App readiness and TEE eligibility](../../assets/assistant/app-checks.png) · `docs/assets/assistant/app-checks.png` — Begin with local checks before any network action.
- [IDE gateway preflight controls](../../assets/assistant/ide-checks.png) · `docs/assets/assistant/ide-checks.png` — Separate fetching evidence from verifying it.

**Heading:** Ready for a private review?
**Subheading:** Local readiness first · Network check on demand

**On-Screen Copy & Visuals:**
- **⚠ Saved or attached DLP:** Intent only. Check runtime enforcement on the chosen path.
- **⚠ ui_attestation_check:** Explicit gateway/default evidence retrieval · optional verify_crypto
- **⚠ Failed or unavailable:** Unresolved · no per-model or per-request proof

**Spoken Narration:**
> Is my setup ready for a private review? Check for missing credentials first. A trusted execution environment label tells me which routes qualify. I have to request a network check to fetch evidence for the default gateway. Cryptographic verification is optional. Even a valid gateway result can’t verify each reviewer or prove where this particular request ran. Failed or unavailable checks leave that question open.

---

## Scene 7 · `07-outro` (`outro` — Try the retry review)

**Target window** 2:20–2:45 · 64 words

- [Light IDE Team pane with Council reviewers selected](../../assets/assistant/ide-team.png) · `docs/assets/assistant/ide-team.png` — Return to the selected pair. Hold the unsent question, then show installation and UC14 links.

**Heading:** Try the retry review
**Subheading:** UC14 · Installation and walkthrough in the description

**On-Screen Copy & Visuals:**
- **Takeaway:** Install · README → 60-Second Quick Start
- **Takeaway:** UC14 · docs/use-cases/14-lightweight-side-pane-ui.md
- **Takeaway:** CLI and skill use of saved defaults deferred to Assistant v2
- **Takeaway:** Colab leases stay in CLI and swarm workflows
- **Next Episode:** Explore Ep 06 · Council and Ep 23 · SpendFuse
- **Disclaimer:** Independent MIT community project. No Google or NEAR AI affiliation.

**Spoken Narration:**
> Back at the prompt, I’ll ask, “Could these retries charge a customer twice?” I decide when to send it. The graphical pane needs a compatible host. Working in a terminal? Manage the plugin there and run reviews directly. The pane keeps its own preferences. Follow the installation link and playbook fourteen below, then try episode six for code review or twenty-three for spending caps.

---

## Product Truth Table compliance checklist

Checked against §2 for script and production direction. Human approval remains pending.

- [x] 1–2, 7 · Compatible Desktop App and IDE host the auxiliary pane. CLI handles installation, management and terminal workflows.
- [x] 2 · Opt in with agy-bridge-ui, enable, reload and invoke open_agy_bridge_assistant.
- [x] 2 · Runtime uses standard-library Python and prebuilt self-contained HTML. Node, TypeScript, Vite and Chromium are development or test tools.
- [x] 2 · MCP `visibility: ['app']` controls presentation only. Server validation and security boundaries remain independent.
- [x] 3 · Local credential presence proves neither remote authentication nor entitlement, balance or successful inference.
- [x] 4 · Explicit Attach uses updateModelContext. Zero sendMessage calls, automatic submissions, councils or swarms.
- [x] 4 · Distinguish current, saved and attached teams. Show stale warning, Clear and Reattach. Leave draft unsent.
- [x] 4, 7 · ui_state.json schema 1 holds separate UI-only Swarm and Council defaults. CLI and skill consumption deferred to Assistant v2.
- [x] 5 · Keep missing records, unavailable prices and partial provider coverage visible. Qualify estimated spend and savings.
- [x] 5 · Manual quota refresh reports provider limits separately from local spend, estimated cost and subscription availability.
- [x] 5 · Advisory budget_target_usd differs from per-session GatewayProxy SpendFuse enforcement via --max-spend-usd.
- [x] 6 · Saved or attached DLP expresses intent. Runtime path determines enforcement.
- [x] 6 · Explicit network evidence retrieval and optional cryptographic verification are separate. Failed or unavailable results remain unresolved.
- [x] 6 · TEE hosting or eligibility cannot prove per-request execution. Gateway/default preflight cannot verify individual models.
- [x] 7 · Colab lease management stays with CLI and swarm workflows.
