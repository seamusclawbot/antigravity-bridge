# Episode 03 Review Sheet — Run Alternative Models in Antigravity CLI, IDE & App

> **Subtitle:** Launch curated profiles directly across CLI, IDE, and Desktop App with Method 1  
> **Scenes:** 6 · **Spoken Words:** ~330 · **Est. Runtime:** ~2.2 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-hook` (`title` — Method 1: Direct Launch)

**Heading:** Swap the Engine Across CLI, IDE & App  
**Subheading:** Run curated NEAR AI profiles natively inside any Antigravity surface.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 03 · METHOD 1 DIRECT LAUNCH`
- **Highlight:** Five curated profiles out of the box
- **Highlight:** Supports CLI, IDE & Desktop App
- **Highlight:** Side-by-side --isolated GUI windows

**Spoken Narration:**
> Sometimes you want an entire Antigravity session—your terminal CLI, full IDE, or Desktop App—powered directly by NEAR AI models instead of the default backend. Method 1 makes that a clean one-step swap using five curated profiles: frontier, lite, qwen, anthropic, and private, while keeping every surface reliably within Antigravity's model slot limits.

---

## Scene 2 · `02-profiles` (`comparison` — Curated Profiles)

**Heading:** Five Ready-to-Run Profiles  
**Subheading:** Each profile fits Antigravity's 32-model cap and matches a clear workflow.

**On-Screen Copy & Visuals:**
- **Columns:** Focus | Best For
  - frontier · Latest flagship & fast tier models · Day-to-day complex coding
  - lite · Low-cost 1M-context & compact models · High-volume summaries & scripts
  - qwen · Tool-capable Qwen open weights · Open-weight coding & reasoning
  - anthropic · Claude models with effort shimming · Clean architecture & long edits
  - private · TEE-only with fail-closed preflight · Sensitive audits (opt-in unverified)

**Spoken Narration:**
> Antigravity Bridge ships five curated profiles in the repository so you do not have to curate lists by hand. Frontier packs flagship coding models alongside fast tier helpers. Lite prioritizes low-cost workhorses. Qwen focuses on open-weight tool-capable models. Anthropic targets Claude models with automatic parameter shimming, and private enforces fail-closed TEE routing when you want strict privacy boundaries.

---

## Scene 3 · `03-one-prompt` (`prompt_vs_tool` — Launch Across Any Surface)

**Heading:** Launch CLI, IDE, or App Seamlessly  
**Subheading:** Ask for the profile and window mode—the bridge manages the proxy lifecycle.

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Open an isolated IDE window with the frontier profile.”
- **Automated Step:** ✓ Selects up to 32 models and sets flash, pro, and flash_lite tiers
- **Automated Step:** ✓ Syncs context limits to prevent ErrNoMessagesFit errors
- **Automated Step:** ✓ Starts an attached loopback GatewayProxy with a session token
- **Automated Step:** ✓ Launches Antigravity CLI, IDE, or Desktop App in an isolated profile
- **Automated Step:** ✓ Shuts down the local proxy cleanly when your session exits

**Spoken Narration:**
> To switch backends cleanly, tell Antigravity, Open an isolated IDE window with the frontier profile. Antigravity Bridge syncs model token limits to prevent compaction errors, starts an attached loopback GatewayProxy bound to that launch, passes the gateway configuration directly to Antigravity, and tears down the proxy automatically as soon as your window closes.

---

## Scene 4 · `04-under-the-hood` (`architecture` — Behind the Scenes)

**Heading:** Behind the Scenes (Optional Peek)  
**Subheading:** Antigravity speaks native OpenAI protocol directly through the local proxy.

**On-Screen Copy & Visuals:**
- **Flow:** **CLI · IDE · App** (Native OpenAI gateway protocol) → **GatewayProxy** (Session auth · Parameter shims) → **Selected Profile** (Up to 32 curated & synced models)
- **Caption:** No protocol translation overhead—native OpenAI tool schemas pass straight through.

**Spoken Narration:**
> Because Antigravity natively supports OpenAI-compatible gateways, there is no fragile Gemini-to-OpenAI translation layer adding latency or mangling tool schemas. The local GatewayProxy simply authenticates your session with a temporary token, injects your NEAR AI key securely on the loopback hop, strips incompatible parameters when needed, and records usage locally.

---

## Scene 5 · `05-habits` (`trust_boundary` — Method 1 Habits)

**Heading:** Practical Method 1 Habits  
**Subheading:** Keep proxy protections enabled and use isolated mode for side-by-side windows.

**On-Screen Copy & Visuals:**
- **✓ Zero translation proxy overhead:** Antigravity uses its built-in OpenAI-compatible gateway mode directly.
- **✓ Side-by-side GUI windows:** Pass --isolated when running a second IDE or Desktop App alongside your primary session.
- **⚠ Avoid --direct for Anthropic:** Bypassing GatewayProxy disables automatic reasoning_effort stripping and failover.
- **✓ Rebuild bin/ shortcuts anytime:** Run build --all-profiles --all-targets after editing or customizing profiles.

**Spoken Narration:**
> Three quick habits keep Method 1 smooth every day. Keep the default GatewayProxy enabled rather than bypassing it with direct mode, since the proxy fixes parameter incompatibilities and enforces trust-tier fallback boundaries. Use isolated mode when launching a second IDE or Desktop App window alongside an active session, and pick the private profile for strict TEE routing.

---

## Scene 6 · `06-outro` (`outro` — Recap)

**Heading:** Any Profile, Any Antigravity Surface  
**Subheading:** Swap the full session engine whenever a task calls for a different model family.

**On-Screen Copy & Visuals:**
- **Takeaway:** Launch frontier, lite, qwen, anthropic, or private across CLI, IDE, and App
- **Takeaway:** Use --isolated for clean side-by-side GUI windows
- **Takeaway:** Let the attached GatewayProxy manage auth, parameter shims, and clean teardown
- **Next Episode:** Episode 04 · Keep Gemini and Delegate to Specialist AI Agents
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC or NEAR AI.

**Spoken Narration:**
> Method 1 gives you full-session control across CLI, IDE, and Desktop App with zero manual proxy plumbing or broken tool schemas. Switch profiles whenever a task demands a different model family. But what if you want to keep Google Gemini as your primary orchestrator while delegating specific subtasks? Next time in Episode 04, we will set up Method 2 specialist agents.

---
