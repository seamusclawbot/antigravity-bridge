# Episode 32 Review Sheet — Scale, Interoperate & Verify With Antigravity Bridge v2.7–v2.8

> **Subtitle:** Compatibility snapshots, async batch, Cloud Run GPUs, A2A/MCP auth, hardware verifiers, and live dogfooding polish.  
> **Scenes:** 6 · **Spoken Words:** ~445 · **Est. Runtime:** ~3.0 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-title` (`title` — Can this job leave your laptop?)

**Heading:** Can this job leave your laptop?  
**Subheading:** v2.7.0–v2.8.1  ·  Python 3.10+  ·  dependencies = []

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 32`
- **Highlight:** Check compatibility
- **Highlight:** Scale to zero
- **Highlight:** Verify hardware

**Spoken Narration:**
> Your team has a thousand bug reports to classify by morning. Can you send them in one batch? Should you spin up a GPU? And what evidence would you need before sending a private report? From v2.7.0 through v2.8.1, Antigravity Bridge gives you ways to answer those questions. The core still runs on Python 3.10 or newer with just the standard library.

---

## Scene 2 · `02-prompt_vs_tool` (`prompt_vs_tool` — Check the snapshot first)

**Heading:** Check the snapshot first  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Will our tools still work after migration?”
- **Automated Step:** ✓ agy-bridge compat {export, check, diff}
- **Automated Step:** ✓ docs/migrations/jules-sunset.md · Dec 31, 2026
- **Automated Step:** ✓ docs/migrations/firebase-studio.md · Mar 22, 2027

**Spoken Narration:**
> Run agy-bridge compat check. Inspect the SHA-256 integrity result and look for staleness warnings before trusting the model list. Layer A strips secrets, paths and email addresses on export. Use compat diff to see what changed between snapshots. Planning a migration? Start with the written guides. Jules retires December thirty first, twenty twenty six. Firebase Studio retires March twenty second, twenty twenty seven.

---

## Scene 3 · `03-terminal` (`terminal` — Batch or a dedicated peer?)

**Heading:** Batch or a dedicated peer?  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Command:** `agy-bridge cloudrun plan --project demo-project --model demo-model --json`
- **Terminal Output:**
  ```text
  resources_created: 0 (plan only)   scale_to_zero: true
  cloudrun {deploy, probe, retire}
  IAM · unauthenticated probe → 401 / 403
  batch {submit, status, fetch, cancel}
  batch submit --dlp block|redact · mode 0o600
  ```
- **Callout:** Pricing unknown · --max-instances sets no hard USD cap

**Spoken Narration:**
> For overnight work, batch submit runs mandatory Layer A DLP before upload. Choose block or redact. Job manifests use mode 0o600. Check status, then fetch the results or cancel a pending job. Batch billing stays separate from SpendFuse. For interactive requests, plan a Cloud Run GPU peer running vLLM. Planning creates zero resources. Deploy and retire require confirmation. Probe without credentials and expect IAM to return 401 or 403. The service scales to zero. Pricing stays unknown. Limiting instances still leaves your dollar spend uncapped.

---

## Scene 4 · `04-comparison` (`comparison` — Who can call which tools?)

**Heading:** Who can call which tools?  
**Subheading:** v2.8.0–v2.8.1 · Live spend and retry diagnostics

**On-Screen Copy & Visuals:**
- **Columns:** Command or setting | Effect
  - A2A · a2a export / validate · Read-only agent card
  - [sdk] / [adk] · adapter status / snippet · Optional adapters
  - mcp-serve · --allow-tools · --caller-role external
  - HTTP · Watch · --transport http --allow-http-mcp · Refuses --enable-ui
  - Live spend · AGY_BRIDGE_SPEND_FILE · statusline --show-model
  - History · ledger --window 24h · Last 24 hours
  - pro exec · --reasoning-effort low · Effort-aware empty / timeout hints

**Spoken Narration:**
> Export and validate an A2A agent card. Check adapter status before generating a snippet for the optional SDK or ADK. On the MCP server, restrict tools and mark outside callers external. The Watch-status HTTP transport requires explicit opt-in and refuses the UI. Live testing also improved accounting. SpendFuse settles non-router pre-response errors at zero while keeping reservations without usage. The statusline shows live session spend alongside the model. For known HTTP 400 token-key or parallel-tool mismatches, Bridge adjusts once and retries. After a timeout, pro exec tailors advice to reasoning effort without silently billing another attempt.

---

## Scene 5 · `05-trust_boundary` (`trust_boundary` — What did the verifier prove?)

**Heading:** What did the verifier prove?  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **✓ attest gcp-cs · H100:** workload_identity_and_tee_state · inference_receipt_verified: false
- **✓ attest ita · Intel Trust Authority:** JWT · --policy-id (repeatable) · TDX pins
- **⚠ NEAR AI · overall: unverified:** Missing model-to-Gateway chain and production ITA_POLICY_IDS
- **⚠ Non-TEE:** Batch · eval decisions · Cloud Run GPU. Keep Layer-B TEE privacy-filter.

**Spoken Narration:**
> Install the optional verifiers. On H100 Confidential Space, attest gcp-cs checks OIDC and EAT claims about workload identity and TEE state. That leaves a question open. Did this workload actually process your report? You still lack an inference receipt. With attest ita, pin Intel Trust Authority policy IDs and TDX measurements when checking the JWT. NEAR AI remains unverified pending upstream publication of chained model-to-Gateway proof and production policy IDs. Batch, eval decisions and Cloud Run GPU are non-TEE. Never substitute eval decisions for the Layer B TEE privacy filter.

---

## Scene 6 · `06-outro` (`outro` — Try one synthetic report)

**Heading:** Try one synthetic report  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Takeaway:** Check snapshot freshness
- **Takeaway:** Review billing before upload
- **Takeaway:** Match proof to the request
- **Next Episode:** compat check → cloudrun plan → a2a export
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC, NEAR AI, or other third-party providers.

**Spoken Narration:**
> Take one invented bug report and walk through the checks offline. Run compat check, inspect the Cloud Run plan for zero resources, then export the agent card. Before sending real data, decide which fields can leave your machine, who can call the tools and what proof your team requires.

---
