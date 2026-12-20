# Episode 24 Review Sheet — Keep Multi-Agent /swarm Runs Clean and Collision-Free

> **Subtitle:** Run pre-flight checks, return compact artifact acks, and coordinate Colab GPUs safely.  
> **Scenes:** 6 · **Spoken Words:** ~357 · **Est. Runtime:** ~2.4 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-hook` (`title` — Don't Let Parallel Agents Step on Each Other)

**Heading:** Don't Let Parallel Agents Step on Each Other  
**Subheading:** Keep native /swarm runs fast, readable, and collision-free.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 24 · CLEAN /SWARM`
- **Highlight:** Read-only doctor --swarm
- **Highlight:** Compact --out --ack-json
- **Highlight:** Advisory Colab GPU leases

**Spoken Narration:**
> Running multiple agents in Antigravity's native swarm is great until three things go wrong: a peer isn't ready when a worker starts, a long security review dumps thousands of lines into the shared message board, or two workers try to share the same Colab GPU. Antigravity Bridge two point two solves all three without replacing native swarm orchestration.

---

## Scene 2 · `02-prompt-vs-tool` (`prompt_vs_tool` — Opt-In With Zero Default Overhead)

**Heading:** Opt-In With Zero Default Overhead  
**Subheading:** Enable swarm helper workflows only when you want them.

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Check if my bridge, peers, and quotas are ready before I start a swarm.”
- **Automated Step:** ✓ Opt in once with: agy-bridge pro setup --with-swarm
- **Automated Step:** ✓ Default pro setup keeps rules/AGENTS.md byte-for-byte unchanged
- **Automated Step:** ✓ Verifies synced custom models, quotas, peers, and local leases
- **Automated Step:** ✓ Never duplicates native /swarm boards, worktrees, or schedulers

**Spoken Narration:**
> All swarm helpers are strictly opt-in. Running default pro setup leaves your existing rules file and skill list byte-for-byte unchanged, so regular sessions pay zero extra prompt overhead. When you're ready for multi-agent work, run pro setup with swarm once to install the agy-swarm skill. After that, plain-English prompts trigger pre-flight checks, compact file outputs, and GPU leases automatically.

---

## Scene 3 · `03-terminal-preflight` (`terminal` — Step 1 · Run a Read-Only Pre-Flight)

**Heading:** Step 1 · Run a Read-Only Pre-Flight  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Verify everything is ready before launching parallel workers.”
- **Command:** `agy-bridge doctor --swarm --offline --json`
- **Terminal Output:**
  ```text
  # Checks without mutating local state:
  # • custom_models_sync (no zero-budget crashes)
  # • quota probes (bounded timeout)
  # • peers & advisory colab_leases
  ```
- **Callout:** Read-only pre-flight—safe to call from coordinators before every /swarm run.

**Spoken Narration:**
> Before spawning workers, run doctor with the swarm flag. It performs a strictly read-only check across custom-model token limits, sanctioned CLI quotas, peer availability, and local Colab leases. Because it never mutates state, it's safe to run from your coordinator agent or a quick shell check right before kicking off a parallel task. Add offline when you want instant local verification.

---

## Scene 4 · `04-terminal-ack` (`terminal` — Step 2 · Save Reports, Post Tiny Acks)

**Heading:** Step 2 · Save Reports, Post Tiny Acks  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Have a security panel review our staged diff, save the report, and just post a short summary.”
- **Command:** `agy-bridge diff-review --staged --preset tee-security --out /tmp/review.md --ack-json`
- **Terminal Output:**
  ```text
  # Full report → streamed atomically (0600) to /tmp/review.md
  # Stdout → exactly one redacted JSON ack (≤ 2 KiB)
  # Also works on pro exec:
  agy-bridge pro exec --budget cheap --out /tmp/summary.md --ack-json --prompt "Summarize failures."
  ```
- **Callout:** --ack-json requires --out (or -o); omitting it exits with code 2 before any API call.

**Spoken Narration:**
> Long diffs and security reviews bloat every agent's context window. Instead, pass out and ack JSON to diff review or pro exec. The bridge streams the full report atomically to disk with restrictive file permissions, rejecting user-created symlinks, and prints one redacted JSON acknowledgment of two kilobytes or less to stdout. If you pass ack JSON without out, it exits immediately before making any network call.

---

## Scene 5 · `05-trust-boundary-lease` (`trust_boundary` — Step 3 · Coordinate Shared Colab GPUs)

**Heading:** Step 3 · Coordinate Shared Colab GPUs  
**Subheading:** Advisory local leases prevent accidental collisions—and never touch remote VMs.

**On-Screen Copy & Visuals:**
- **✓ Serialized Local Locking:** colab lease acquire --runtime colab-t4 --ttl 3600 coordinates local processes via flock and owner tokens.
- **✓ Safe macOS Temp Paths:** fs_safe and ArtifactSink handle OS-level /tmp links while still blocking user-created symlinks and escapes.
- **⚠ No Auto-Deletion of Remote VMs:** Expired leases show up in expired_unverified—they never automatically terminate cloud Colab runtimes.

**Spoken Narration:**
> When one worker is using a Google Colab GPU, acquire an advisory local lease so cooperating processes on your machine know it's busy. Leases live under a locked local state file with unique owner tokens. Just remember the safety boundary: expired leases are surfaced as unverified, and the bridge never automatically deletes remote Colab virtual machines. Tear down cloud GPUs explicitly when your work is done.

---

## Scene 6 · `06-outro` (`outro` — Clean Context, Coordinated Workers)

**Heading:** Clean Context, Coordinated Workers  
**Subheading:** Keep Gemini in the lead while swarm workers stay lean.

**On-Screen Copy & Visuals:**
- **Takeaway:** Enable agy-swarm opt-in with pro setup --with-swarm
- **Takeaway:** Pair --out PATH with --ack-json to keep shared boards tiny
- **Takeaway:** Use colab lease for local coordination; tear down VMs explicitly
- **Next Episode:** Episode 25 · Build a Custom Multi-Provider AI Team in One Session
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC or NEAR AI.

**Spoken Narration:**
> With a quick pre-flight, tiny file-backed acks, and advisory GPU leases, your swarm runs stay fast and readable without changing how you normally use Antigravity. Next time, in Episode twenty-five, we'll bring private TEE models, free local Ollama, and frontier APIs together into one custom multi-provider team.

---
