# Episode 01 Review Sheet — Your First Antigravity Bridge Setup

> **Subtitle:** Set up from transparent source with one prompt, store your key safely, and sync budgets  
> **Scenes:** 6 · **Spoken Words:** ~326 · **Est. Runtime:** ~2.2 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-hook` (`title` — Clean Setup in Two Minutes)

**Heading:** First Setup Without Footguns  
**Subheading:** Deployed in transparent Python source—set up with a single prompt to Antigravity.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 01 · FIRST SETUP & DIAGNOSTICS`
- **Highlight:** One prompt sets up the bridge
- **Highlight:** Transparent Python stdlib source
- **Highlight:** 0600 keys & synced budgets

**Spoken Narration:**
> Setting up a new model gateway often breaks in frustrating, hidden ways: opaque binaries you cannot inspect, API keys saved in loose dotfiles, or missing token limits triggering context-budget crashes. Antigravity Bridge deploys in clean, readable Python source so every developer and every AI tool can see exactly what it does—and a single prompt to Antigravity sets it up for you.

---

## Scene 2 · `02-init-and-doctor` (`terminal` — Initialize & Verify Health)

**Heading:** One Prompt Sets Up & Verifies  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Set up antigravity-bridge from source, store my key safely, and verify paths with doctor.”
- **Command:** `agy-bridge init --save-key && agy-bridge doctor`
- **Terminal Output:**
  ```text
  Config saved: ~/.config/nearai-agy/config.json (mode 0600)
  Antigravity Bridge Doctor
    agy binary    : ok (~/.local/bin/agy)
    model cap     : 32 slots (synced to settings.json & jetski_state.pbtxt)
    peer plugins  : nearai-pro, colab-hf, grok, codex
    usage ledger  : ok (0 corrupt / 0 dropped entries)
  ```
- **Callout:** Deployed as readable Python stdlib source—zero opaque binaries or hidden runtime magic.

**Spoken Narration:**
> Simply prompt Antigravity to set up antigravity-bridge from source, store your key safely, and run doctor. By default, init avoids silently writing environment keys to disk unless you opt in with save-key, giving saved configs strict owner-only 0600 permissions. Next, doctor verifies your Antigravity binaries, model slot cap, peer plugins, and ledger health in one clear report.

---

## Scene 3 · `03-sync-and-isolated` (`prompt_vs_tool` — Budgets & Side-by-Side Windows)

**Heading:** Prevent Context Crashes & Run Side-by-Side  
**Subheading:** Sync token budgets automatically and launch isolated GUI windows without conflicts.

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Open a side-by-side isolated IDE window for Qwen without disturbing my main session.”
- **Automated Step:** ✓ Clamps maxOutputTokens safely below maxTokens to avoid zero-budget crashes
- **Automated Step:** ✓ Atomically updates settings.json and jetski_state.pbtxt with rollback safety
- **Automated Step:** ✓ Trims profiles cleanly to Antigravity's 32-model slot limit
- **Automated Step:** ✓ Creates an isolated GUI user-data directory so your main IDE stays open
- **Automated Step:** ✓ Starts and tears down a dedicated loopback GatewayProxy automatically

**Spoken Narration:**
> Two hidden snags trip up manual setups: missing model token limits cause ErrNoMessagesFit compaction crashes, and Electron blocks opening a second IDE window on a different profile. Just ask Antigravity to sync your model budgets or open an isolated side-by-side window, and Antigravity Bridge updates both settings files atomically, starts a dedicated loopback proxy, and launches a clean isolated profile.

---

## Scene 4 · `04-under-the-hood` (`architecture` — Behind the Scenes)

**Heading:** Behind the Scenes (Optional Peek)  
**Subheading:** Readable stdlib source keeps Antigravity's CLI, IDE, and Desktop App in agreement.

**On-Screen Copy & Visuals:**
- **Flow:** **init & doctor** (0600 config · binary & cap checks) → **sync-settings** (settings.json + jetski_state.pbtxt) → **Antigravity Session** (Default or --isolated CLI · IDE · App)
- **Caption:** Deployed in readable Python stdlib source so every developer and every tool can inspect it.

**Spoken Narration:**
> Because everything runs in open Python standard-library source, both you and Antigravity's agents can inspect every line before running it. Under the hood, Antigravity Bridge acquires a file lock, stages settings JSON and jetski state protobuf text, clamps malformed limits, and rolls back automatically if a write fails—before launching your session.

---

## Scene 5 · `05-habits` (`trust_boundary` — Setup Hygiene)

**Heading:** Good Setup Habits From Day One  
**Subheading:** Transparent source, protected credentials, and clean side-by-side testing.

**On-Screen Copy & Visuals:**
- **✓ Transparent source deployment:** Pure Python 3.10+ stdlib source lets every developer and every AI tool inspect what the bridge does.
- **⚠ Protect config permissions:** Environment keys persist only with --save-key (mode 0600); doctor warns if permissions widen.
- **✓ Side-by-side testing with --isolated:** Try experimental models in a separate GUI window without disturbing your active workspace.
- **✓ Self-healing context budgets:** sync-settings keeps input compaction headroom positive across custom models.

**Spoken Narration:**
> Four simple habits keep your installation trouble-free. Rely on the readable source layout whenever you or a tool want to audit behavior. Keep saved API keys under strict 0600 permissions and never commit config folders. Run doctor whenever you upgrade Antigravity, and use isolated sessions to test profiles beside your main IDE.

---

## Scene 6 · `06-outro` (`outro` — Recap)

**Heading:** Ready to Route Models Cleanly  
**Subheading:** Transparent source, verified paths, model cap, and synced context budgets.

**On-Screen Copy & Visuals:**
- **Takeaway:** Prompt Antigravity to set up the bridge from readable Python stdlib source
- **Takeaway:** Store keys safely with --save-key (0600) and verify health with doctor
- **Takeaway:** Use sync-settings and --isolated for crash-free, side-by-side sessions
- **Next Episode:** Episode 02 · Discover Cheap, Open-Weight & Frontier NEAR AI Models
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC or NEAR AI.

**Spoken Narration:**
> With a single prompt to Antigravity, transparent source deployment, and atomic budget syncing, your workspace is ready for any model backend—without leaked keys or context crashes. Next time in Episode 02, we will explore NEAR AI's full catalog, including uncensored security-review models and cost-aware planning.

---
