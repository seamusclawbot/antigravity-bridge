# Episode 27 Review Sheet — Supervise Bridge Peers, Hard Spend Caps & Grok From Mobile

> **Subtitle:** Check a running review from your phone and put a ceiling on priced work.  
> **Scenes:** 6 · **Spoken Words:** ~425 · **Est. Runtime:** ~2.8 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-title` (`title` — The review is still running)

**Heading:** The review is still running  
**Subheading:** Check a running review from your phone and put a ceiling on priced work.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 27`
- **Highlight:** Use Method 2 on mobile
- **Highlight:** Cap priced routes
- **Highlight:** Screen external prompts

**Spoken Narration:**
> You started a code review at your desk. Halfway to the train, you remember that the patch contains customer references. Can you check progress without pasting the diff into another chat? Set up Method 2 with Bridge tools on the host. Antigravity Remote Control carries the session over encrypted WebRTC—transport encryption, not hardware attestation. This works end to end on verified Android hardware. The iOS and iPadOS spot check is still pending.

---

## Scene 2 · `02-prompt_vs_tool` (`prompt_vs_tool` — What reaches the phone?)

**Heading:** What reaches the phone?  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Show me the review status without sharing my patch.”
- **Automated Step:** ✓ Method 2 · Remote Control
- **Automated Step:** ✓ open_agy_bridge_assistant
- **Automated Step:** ✓ No aux_pane · bounded plain text

**Spoken Narration:**
> Ask for a status update. On desktop, the assistant can open a side pane and let you explicitly Attach selected information. Mobile lacks that auxiliary pane. When the assistant tool runs there, Bridge returns a bounded plain text summary built from an allowlist. Raw file paths, worktree labels, account IDs and raw prompts stay out. That preserves the choice you make with Attach, even on a much smaller screen.

---

## Scene 3 · `03-terminal` (`terminal` — Test the refusal first)

**Heading:** Test the refusal first  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Command:** `agy-bridge connect grok --model demo --dry-run --max-spend-usd 2.0`
- **Terminal Output:**
  ```text
  With XAI_API_KEY set · expected exit 2
  Same guard on local-model run
  Priced run <profile> · reserve → settle
  ```

**Spoken Narration:**
> Set a dummy API key for this dry run and name a model to skip discovery. Try a deliberately unsupported cap before you leave. Connect Grok exits with code two because it lacks a pricing table. Local model run rejects the same flag with exit two. Unknown pricing never counts as free. On a priced run profile, including priced router routes, SpendFuse reserves budget before dispatch, refuses work that would exceed the cap and settles against actual usage. Bridge reconciles the settlement cost with the ledger.

---

## Scene 4 · `04-comparison` (`comparison` — Which Grok login counts?)

**Heading:** Which Grok login counts?  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Columns:** Authentication | Action
  - connect grok · XAI_API_KEY · Exclude grok-imagine-*
  - grok CLI · OAuth · Subscription session
  - agy-bridge grok status · Local checks · --probe tests API key
  - External · pricing_source: unknown · --dlp redact or --strict-dlp

**Spoken Narration:**
> A working Grok subscription can still leave your API connection without credentials. The Grok command line client uses OAuth. Bridge connects directly with the xAI API key and filters Grok Imagine models out of chat defaults. Bridge Grok status checks local readiness. Adding probe makes a live model catalog request using the key. Treat this route as external, outside a trusted execution environment, with unknown pricing.

---

## Scene 5 · `05-trust_boundary` (`trust_boundary` — Where does the agent run?)

**Heading:** Where does the agent run?  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **✓ Desktop Attach:** Choose what enters chat
- **⚠ Method 1:** agy remote-control serve excludes custom gateways
- **⚠ Remote Agents:** Cloud VM · non-TEE

**Spoken Narration:**
> There's another distinction when you change screens. The shared remote control daemon excludes Method 1 custom gateway sessions. Remote Agents run in separate cloud virtual machines without a trusted execution environment. Their loopback address points back to that cloud machine. They cannot reach your desktop proxy, private network servers or local standard input and output tool servers. Check where the tools actually live before assigning the review.

---

## Scene 6 · `06-outro` (`outro` — Before you step away)

**Heading:** Before you step away  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Takeaway:** Use Method 2 on mobile
- **Takeaway:** Cap priced routes
- **Takeaway:** Screen external prompts
- **Next Episode:** 28 · Inspect every data hop
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC, NEAR AI, or other third-party providers.

**Spoken Narration:**
> Here's my handoff routine. I launch the priced profile with a hard cap, check the session from my phone and leave the patch on the host. If I want a second opinion from Grok, I prepare a sanitized example first. Choose redaction to mask detected values or strict data loss prevention to block the request. Next we'll trace where even a short example can travel.

---
