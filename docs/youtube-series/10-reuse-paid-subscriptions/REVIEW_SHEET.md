# Episode 10 Review Sheet — Reuse Codex, Claude Code & Grok Subscriptions

> **Subtitle:** Choose a signed-in CLI, a direct API key or a NEAR AI profile.  
> **Scenes:** 6 · **Spoken Words:** ~378 · **Est. Runtime:** ~2.5 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-hook` (`title` — Which Account Answers Your Prompt?)

**Heading:** Which Account Answers Your Prompt?  
**Subheading:** Choose a signed-in CLI, a direct API key or a NEAR AI profile.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 10 · SUBSCRIPTIONS`
- **Highlight:** Codex CLI
- **Highlight:** Claude Code
- **Highlight:** Grok

**Spoken Narration:**
> You already pay for a coding assistant and want a second opinion on a public patch. Before you reach for an API key, check whether your subscription covers the vendor's command line tool. We'll use Codex for a review, ask Grok about a dependency, and compare three ways to reach Claude. Each route uses different credentials, even when the model name looks familiar.

---

## Scene 2 · `02-codex` (`terminal` — Ask Codex for a Read-Only Review)

**Heading:** Ask Codex for a Read-Only Review  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Ask Codex to review this public patch without editing files.”
- **Command:** `agy-bridge codex status`
- **Terminal Output:**
  ```text
  agy-bridge codex setup
  agy-bridge codex doctor
  # Plugin components
  # codex-astra  ·  codex-bridge
  ```
- **Callout:** Confirm CLI sign-in separately from API key detection.

**Spoken Narration:**
> Install the Codex command line tool and sign in with the account that has subscription access. From the shell you'll use to launch Antigravity, check status, run setup, then run doctor. Setup installs the Codex plugin and its delegation guidance. Open a clean workspace containing only the public patch. Ask the agent to report what it finds and leave the files unchanged.

---

## Scene 3 · `03-grok` (`prompt_vs_tool` — Check a Dependency With Grok)

**Heading:** Check a Dependency With Grok  
**Subheading:** Sign in to the Grok CLI and run agy-bridge grok setup.

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Ask Grok what changed between these releases and cite dated notes.”
- **Automated Step:** ✓ Installs grok-live through grok setup
- **Automated Step:** ✓ Adds grok-second-opinion guidance
- **Automated Step:** ✓ Checks authentication with grok status
- **Automated Step:** ✓ Runs integration checks with grok doctor

**Spoken Narration:**
> Say the patch works on your machine but fails with the latest public release of a library. Give Grok the package name and both versions. Ask for dated release notes so you can check whether the behavior changed between them. Open the cited notes yourself and compare the dates. For subscription access, check the command line sign-in separately from any developer key.

---

## Scene 4 · `04-claude` (`comparison` — Three Ways to Reach Claude)

**Heading:** Three Ways to Reach Claude  
**Subheading:** Choose the account before sharing the design.

**On-Screen Copy & Visuals:**
- **Columns:** Bridge command | Access
  - Claude Code · agy-bridge claude setup · CLI OAuth via claude-code
  - Direct API · agy-bridge connect anthropic · ANTHROPIC_API_KEY
  - NEAR AI profile · agy-bridge run anthropic · NEAR_AI_KEY

**Spoken Narration:**
> For a Claude Code subscription, sign in to the vendor tool, run Claude setup, and delegate to the Claude Code agent. The connect command goes directly to Anthropic using its developer key. The run command opens the Anthropic profile through Near A I using your Near account. Claude remains an external service on all three paths, including the one through that profile.

---

## Scene 5 · `05-api` (`terminal` — Open a Direct API Session)

**Heading:** Open a Direct API Session  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Open a direct OpenAI session for this public example.”
- **Command:** `agy-bridge connect openai --strict-dlp`
- **Terminal Output:**
  ```text
  # OPENAI_API_KEY for OpenAI
  # Other choices with their own keys
  agy-bridge connect anthropic --strict-dlp   # ANTHROPIC_API_KEY
  agy-bridge connect openrouter --strict-dlp  # OPENROUTER_API_KEY
  ```
- **Callout:** Direct API billing is separate from CLI subscription access.

**Spoken Narration:**
> For direct access, set the chosen provider's key in the shell that launches the bridge. Pick one preset and let it discover models, or supply a specific model name. These requests can generate separate provider charges. The bridge can record token usage without finding a matching catalog price, so check your provider's billing page. It also doesn't meter subscription usage through signed-in command line tools.

---

## Scene 6 · `06-outro` (`outro` — Recap)

**Heading:** Keep External Reviews Public  
**Subheading:** Codex, Claude, Grok and OpenRouter are external non-TEE destinations.

**On-Screen Copy & Visuals:**
- **Takeaway:** Verify subscription sign-in with status and doctor
- **Takeaway:** Check the key and billing account for API sessions
- **Takeaway:** Share only public material with external services
- **Next Episode:** Episode 11 · Protect Your Prompts with Two-Layer DLP
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC or NEAR AI.

**Spoken Narration:**
> Before handing off a task, check which account will answer and what files the tool can see. None of these routes gives you a trusted execution environment. Direct command line delegation also sits outside the bridge proxy's screening, so keep secrets and confidential code out of the workspace. Next time we'll explore how two layers of data loss prevention screen prompts on proxy routes.

---
