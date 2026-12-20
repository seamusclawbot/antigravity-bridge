# Episode 25 Review Sheet — Build a Custom Multi-Provider AI Team in One Session

> **Subtitle:** Mix NEAR AI TEE, free local Ollama, and frontier APIs behind one strict trust policy and cap.  
> **Scenes:** 6 · **Spoken Words:** ~362 · **Est. Runtime:** ~2.4 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-hook` (`title` — One Picker, Multiple Providers)

**Heading:** One Picker, Multiple Providers  
**Subheading:** Route security, coding, and architecture to the right model—with zero silent downgrades.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 25 · VIRTUAL ROUTER`
- **Highlight:** Custom kind: "router" profiles
- **Highlight:** Strict tee → tee trust policy
- **Highlight:** Per-session SpendFuse cap

**Spoken Narration:**
> Imagine launching one Antigravity session where your security checks stay on a private TEE model, routine coding runs on free local Ollama, and tough architecture questions hit a frontier API—all with a two-dollar cap and no silent fallback to public clouds. That's exactly what Antigravity Bridge's new virtual router profiles do.

---

## Scene 2 · `02-prompt-vs-tool` (`prompt_vs_tool` — Describe the Team You Want)

**Heading:** Describe the Team You Want  
**Subheading:** The router compiler turns a declarative JSON profile into safe virtual routes.

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Route security to private TEE, coding to free local Ollama, and architecture to a frontier model—with a $2 cap.”
- **Automated Step:** ✓ Compiles kind: "router" JSON and rejects duplicate keys or literal api_key fields
- **Automated Step:** ✓ Syncs virtual model token limits into settings.json and jetski_state.pbtxt
- **Automated Step:** ✓ Scrubs upstream API key env vars from launched child processes
- **Automated Step:** ✓ Applies per-upstream semaphores, circuit breakers, and SpendFuse per attempt

**Spoken Narration:**
> Start by describing the split you want in plain language, or pick one of the three shipped router profiles. Behind the scenes, the compiler validates strict JSON, rejects literal API keys, binds credentials to trusted origins, and scrubs upstream secrets from child processes. Then GatewayProxy handles per-upstream concurrency, circuit breakers, DLP screening, and SpendFuse accounting on every single request.

---

## Scene 3 · `03-comparison-profiles` (`comparison` — Three Shipped Router Profiles)

**Heading:** Three Shipped Router Profiles  
**Subheading:** Pick a ready-made starting point or customize your own kind: "router" JSON.

**On-Screen Copy & Visuals:**
- **Columns:** Mix & Default Cap | Key Behavior
  - swarm-tee · NEAR AI TEE · $5.00 cap · attestation_required: true (fails closed)
  - swarm-budget · Cheap TEE + local Ollama · $2.00 cap · qwen2.5-coder:7b free: true; prunes if offline
  - swarm-hybrid · TEE + frontier + Ollama · $5.00 cap · Optional OpenAI/Grok activate via env keys

**Spoken Narration:**
> Three router profiles ship out of the box. Swarm TEE groups private NEAR AI models and sets attestation required to true, so it fails closed until upstream verification contracts are published. Swarm Budget pairs cheap TEE open-weight models with optional loopback Ollama using qwen two point five coder seven B, capped at two dollars. Swarm Hybrid adds optional frontier presets whenever those API keys are set.

---

## Scene 4 · `04-terminal-launch` (`terminal` — Validate and Launch Your Team)

**Heading:** Validate and Launch Your Team  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Validate my multi-provider profiles and launch swarm-budget with a $2 session cap.”
- **Command:** `agy-bridge run swarm-budget --max-spend-usd 2.0`
- **Terminal Output:**
  ```text
  # Inspect & validate (including custom kind: "router" profiles)
  agy-bridge list-profiles
  agy-bridge build --all-profiles --dry-run
  # Side-by-side IDE window with multi-upstream template
  agy-bridge run swarm-hybrid --max-spend-usd 5.0 --target ide --isolated
  ```
- **Callout:** Local-only router profiles launch even without NEAR_AI_KEY set.

**Spoken Narration:**
> Use list profiles to spot router profiles, and run build dry run to validate every route before launching. Then start swarm budget with a two-dollar cap—or pass target IDE and isolated for a separate side-by-side window running swarm hybrid. Want your own mix? Copy a shipped profile into your profiles folder, adjust its virtual routes, and validate it with the exact same build command.

---

## Scene 5 · `05-trust-boundary-policy` (`trust_boundary` — No Silent Trust Downgrades)

**Heading:** No Silent Trust Downgrades  
**Subheading:** Honest routing boundaries enforced on every attempt and fallback.

**On-Screen Copy & Visuals:**
- **✓ Strict Fallback Hierarchy:** tee → tee only; local → local or tee (unless allow_local_to_external: true); unknown fails closed.
- **⚠ Evidence-Only Attestation (Fail Closed):** swarm-tee sets attestation_required: true and refuses to launch—rejecting --allow-unverified.
- **⚠ Explicit LAN Access Only:** Private RFC1918 or .local hosts require --allow-lan or trusted_lan_hosts in user config.

**Spoken Narration:**
> Fallback rules strictly protect your trust tier. A TEE route can only fall back to another TEE route—never to a public API. Local routes stay local or TEE unless you explicitly opt in, and unknown trust always fails closed. Remember that swarm TEE currently refuses to launch because NEAR AI attestation remains evidence-only until upstream verification contracts ship. And private LAN hosts always require explicit opt-in.

---

## Scene 6 · `06-outro` (`outro` — One Team, Your Rules)

**Heading:** One Team, Your Rules  
**Subheading:** Check Playbook 13 for full router schemas and troubleshooting.

**On-Screen Copy & Visuals:**
- **Takeaway:** Start with swarm-budget or swarm-hybrid for live router sessions
- **Takeaway:** Copy and customize kind: "router" JSON; validate with build --dry-run
- **Takeaway:** TEE routes never downgrade silently; swarm-tee fails closed today
- **Next Episode:** Series Complete · Read docs/use-cases/13-swarm-and-virtual-router.md
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC or NEAR AI.

**Spoken Narration:**
> That wraps up our twenty-six-episode Antigravity Bridge guide. You can now mix private TEE models, free local servers, and frontier subscriptions in one session while keeping strict trust boundaries and clear spending limits. Open Playbook thirteen in docs slash use cases for custom router templates, or run doctor anytime to verify your setup. Thanks for watching!

---
