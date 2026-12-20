# Episode 23 Review Sheet — Check All Your Quotas & Put a Hard Spending Cap on Any Session

> **Subtitle:** See remaining usage across CLIs, group spend by worktree, and enforce a per-session SpendFuse cap.  
> **Scenes:** 6 · **Spoken Words:** ~380 · **Est. Runtime:** ~2.5 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-hook` (`title` — Know Before You Burn Your Balance)

**Heading:** Know Before You Burn Your Balance  
**Subheading:** Check quotas across every tool and cap any session before a loop runs wild.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 23 · QUOTAS & SPENDFUSE`
- **Highlight:** Unified quota checks
- **Highlight:** Worktree & session ledger
- **Highlight:** Per-session SpendFuse cap

**Spoken Narration:**
> Back in Episode fifteen, we noted two important gaps: budget tiers don't set a hard spending cap, and external subscriptions or Colab compute units live outside the local ledger. With Antigravity Bridge two point two, you can check sanctioned CLI quotas in one place, track spend by git worktree or session, and attach a hard dollar cap directly to any session.

---

## Scene 2 · `02-prompt-vs-tool` (`prompt_vs_tool` — Ask Once, See Everything)

**Heading:** Ask Once, See Everything  
**Subheading:** Describe what you want to know instead of juggling three CLI dashboards.

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “What do all of my current quotas and spend look like—and cap this session at $2?”
- **Automated Step:** ✓ Probes agy, colab, and grok usage under a shared monotonic deadline
- **Automated Step:** ✓ Returns null (never 0) for unsupported or failed probes
- **Automated Step:** ✓ Detects quota resets safely when diffing saved snapshots
- **Automated Step:** ✓ Attaches a Decimal SpendFuse cap to the active GatewayProxy session

**Spoken Narration:**
> You don't need to remember separate status commands for every provider. Just ask Antigravity what your current quotas and spend look like, or tell it to cap this session at two dollars. Behind the scenes, the bridge probes supported CLIs under one deadline, saves reset-aware snapshots, groups your local ledger cleanly, and enforces a reservation-based fuse inside the proxy.

---

## Scene 3 · `03-terminal-quota` (`terminal` — Take Reset-Aware Quota Snapshots)

**Heading:** Take Reset-Aware Quota Snapshots  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Capture my quotas before and after this run and show what changed.”
- **Command:** `agy-bridge quota --save-snapshot /tmp/quota_before.json`
- **Terminal Output:**
  ```text
  # Live check across sanctioned CLIs
  agy-bridge quota --json
  # Compare after your run (handles window resets safely)
  agy-bridge quota --diff-snapshot /tmp/quota_before.json --json
  ```
- **Callout:** Failed or unsupported probes report null with an explicit status—never 0.

**Spoken Narration:**
> Start with quota to see what each sanctioned CLI reports right now. Before a heavy run, save a snapshot to disk. Afterward, run diff snapshot to see what actually changed. If a provider's billing window rolled over during your work, the bridge flags the reset instead of printing confusing negative usage. Unsupported plans honestly return null, never a misleading zero.

---

## Scene 4 · `04-terminal-ledger` (`terminal` — Track Spend by Worktree or Session)

**Heading:** Track Spend by Worktree or Session  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Show my spend and estimated local savings grouped by git worktree.”
- **Command:** `agy-bridge ledger --since 30d --by-worktree`
- **Terminal Output:**
  ```text
  # Group by peer separately (do not combine with --by-worktree in text mode)
  agy-bridge ledger --since 30d --by-peer
  # Filter to one session, or get both groupings in JSON
  agy-bridge ledger --session <ID> --json
  agy-bridge ledger --since 30d --json
  ```
- **Callout:** Never combine --by-peer and --by-worktree in text mode—use separate runs or --json.

**Spoken Narration:**
> When you're juggling multiple branches, you can group the last thirty days of tokens and spend by git worktree, or filter to a single session ID. Ledger writes use a sidecar lockfile so parallel processes never corrupt your history. One quick CLI tip: don't combine by peer and by worktree in plain text mode—run them separately, or pass JSON to get both breakdowns together.

---

## Scene 5 · `05-terminal-spendfuse` (`terminal` — Put a Hard Cap on Any Session)

**Heading:** Put a Hard Cap on Any Session  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Cap this session at $2 so a runaway loop can't burn my balance.”
- **Command:** `agy-bridge run swarm-budget --max-spend-usd 2.0`
- **Terminal Output:**
  ```text
  # Also works with connect presets & local-model run
  agy-bridge connect openrouter --max-spend-usd 1.0
  # Over budget → HTTP 429 "Session spend fuse exceeded"
  ```
- **Callout:** Best-effort per-session SpendFuse—not an exact or global account-wide cap.

**Spoken Narration:**
> To guard against a runaway retry loop, pass max spend USD to run, connect, or local model run. That attaches a reservation-based SpendFuse to that single GatewayProxy session. Before forwarding a request, the bridge reserves an estimated cost from available pricing and returns HTTP four twenty-nine if it would break your cap. Keep in mind, this protects one session at a time—not your whole account globally.

---

## Scene 6 · `06-outro` (`outro` — A Helpful Guide, Not Exact Accounting)

**Heading:** A Helpful Guide, Not Exact Accounting  
**Subheading:** Always check real provider invoices alongside your local ledger.

**On-Screen Copy & Visuals:**
- **Takeaway:** Snapshot quotas before heavy runs to detect resets cleanly
- **Takeaway:** Use --by-peer and --by-worktree separately (or --json for both)
- **Takeaway:** Treat SpendFuse and local totals as best-effort—verify with provider bills
- **Next Episode:** Episode 24 · Keep Multi-Agent /swarm Runs Clean and Collision-Free
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC or NEAR AI.

**Spoken Narration:**
> We do our best to help answer spending questions, but this is a work in progress. It's a dynamic area that will likely need more polish, and for many reasons local totals may not be an exact accounting. Always compare them with provider bills for the same dates, especially since external OAuth subscriptions aren't metered locally. Next up in Episode twenty-four, we'll keep multi-agent swarm runs clean, compact, and collision-free.

---
