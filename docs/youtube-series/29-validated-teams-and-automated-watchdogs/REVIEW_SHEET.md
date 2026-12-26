# Episode 29 Review Sheet — Build Validated Multi-Provider Teams & Automated Watchdogs

> **Subtitle:** Check picker limits, watch model changes and schedule a morning review.  
> **Scenes:** 6 · **Spoken Words:** ~394 · **Est. Runtime:** ~2.6 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-title` (`title` — Did your team change overnight?)

**Heading:** Did your team change overnight?  
**Subheading:** Check picker limits, watch model changes and schedule a morning review.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 29`
- **Highlight:** Validate the picker
- **Highlight:** Compare catalog snapshots
- **Highlight:** Keep DLP in Bridge

**Spoken Narration:**
> Yesterday your coding model could read the entire module. Today it drops the last file. Before rewriting the prompt, check whether the provider changed the context window or redirected an alias. We'll build a team whose configuration you can inspect before rollout, then arrange a morning report that helps you tell a provider change from a regression in your code.

---

## Scene 2 · `02-prompt_vs_tool` (`prompt_vs_tool` — Give each check a job)

**Heading:** Give each check a job  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Tell me what changed on my coding team overnight.”
- **Automated Step:** ✓ drift snapshot → drift check
- **Automated Step:** ✓ watchdog digest · morning summary
- **Automated Step:** ✓ watchdog leases · read only
- **Automated Step:** ✓ watchdog council-audit · draft only

**Spoken Narration:**
> Save a catalog baseline with drift snapshot. Run drift check against it to catch retirements, trusted execution downgrades, context drops and pricing shifts. Compare observed model identities for unexpected aliases too. Watchdog digest gives you a deterministic morning summary with zero model calls. The leases check flags Colab sessions for manual review without terminating them. An overnight council audit produces a draft for you to read before acting.

---

## Scene 3 · `03-terminal` (`terminal` — Pick a compatible client)

**Heading:** Pick a compatible client  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Command:** `agy-bridge gateway capabilities`
- **Terminal Output:**
  ```text
  ACP · genai only
  Method 1 · pass -- before --hub
  Hub excludes background sidecars
  ```

**Spoken Narration:**
> Start with gateway capabilities. An editor using the Agent Client Protocol needs the genai wire protocol. An OpenAI compatible gateway won't connect there. For Method 1 with the Antigravity hub, put the double dash separator before the hub flag. Hub treats opened workspaces as trusted, excludes print and shared server options, and skips background sidecars. Schedule the morning job in the Desktop App instead.

---

## Scene 4 · `04-comparison` (`comparison` — Validate before rollout)

**Heading:** Validate before rollout  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Columns:** Command | Check
  - Gateway · gateway inspect · 32 picker slots
  - Fragment · gateway generate · admin_settings.json · models.list
  - Preflight · gateway validate --file team.json · Fragment validity
  - Gemini · connect gemini · pricing_source: unknown

**Spoken Narration:**
> Inspect the team profile and count picker entries against the limit of thirty two. Generate an Enterprise Gateway fragment containing the model list and validate the saved file before an administrator deploys it. For direct Gemini access, use connect gemini. The Gemini router in the profiles directory illustrates that external route. It has no trusted execution guarantee and pricing is unknown. Mark that explicitly in your review.

---

## Scene 5 · `05-trust_boundary` (`trust_boundary` — Schedule on the desktop)

**Heading:** Schedule on the desktop  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **✓ Desktop sidecar.json:** sidecar list / install / uninstall
- **⚠ Advisory hooks:** sidecar hooks-template → hooks.json
- **⚠ CLI 1.5.25+:** User and workspace hooks fail OPEN

**Spoken Narration:**
> List the available sidecar templates, preview the schedule and install the selected entry in the desktop sidecar configuration. Uninstall removes the entry when the trial ends. Hooks template generates advisory hooks for another layer of defense. Since Antigravity CLI version one point five point twenty five, user and workspace hooks fail open on errors or timeouts. Keep authoritative data loss prevention in Bridge even when a hook appears to work.

---

## Scene 6 · `06-outro` (`outro` — Read the morning signal)

**Heading:** Read the morning signal  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Takeaway:** Validate the picker
- **Takeaway:** Compare catalog snapshots
- **Takeaway:** Keep DLP in Bridge
- **Next Episode:** 30 · Offline local search
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC, NEAR AI, or other third-party providers.

**Spoken Narration:**
> During a session, the status line reads local state with zero network calls. Use the snippet option to print the settings entry. Look for context percentage, quota and reset time, active route and trust tag, spend against the cap and Colab leases where available. When context looks unexpectedly tight, compare the morning drift report with the route you actually used before replacing a team member.

---
