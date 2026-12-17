# Episode 05 Review Sheet — Choose Better Models with Recommendations & Benchmarks

> **Subtitle:** Match tasks to models, run head-to-head benchmarks, and rely on safe proxy shimming  
> **Scenes:** 6 · **Spoken Words:** ~317 · **Est. Runtime:** ~2.1 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-hook` (`title` — Stop Guessing Which Model Wins)

**Heading:** Pick Models With Evidence, Not Guesswork  
**Subheading:** Get task-matched recommendations, run bounded benchmarks, and rely on automatic proxy shims.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 05 · RECOMMENDATIONS & BENCHMARKS`
- **Highlight:** Intent-based model recommendations
- **Highlight:** Head-to-head task benchmarks
- **Highlight:** Automatic shimming & TEE failover

**Spoken Narration:**
> With dozens of open-weight and frontier models available, picking the right one by hype gets expensive and unreliable fast. Antigravity Bridge lets you ask for task-tailored recommendations, run quick head-to-head benchmarks on real coding or JSON tasks, and count on the local proxy to fix parameter quirks and protect trust tiers automatically.

---

## Scene 2 · `02-recommend` (`terminal` — Task-Matched Recommendations)

**Heading:** Match Any Task to the Right Model  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Recommend the best model and skill for writing pytest regression tests.”
- **Command:** `agy-bridge pro recommend "write pytest regression tests"`
- **Terminal Output:**
  ```text
  Recommended Specialist Routing
    Task domain : test_generation
    Agent/Skill : nearai-testgen (--budget balanced --tee)
    Candidate   : deepseek-ai/DeepSeek-V4.1-Flash-1017
    Runner cmd  : agy-bridge pro exec --budget balanced --tee "..."
  ```
- **Callout:** Scores domains locally with zero API calls before you spend a single token.

**Spoken Narration:**
> Not sure which specialist or skill fits a job? Just ask Antigravity to recommend the best model and skill for writing pytest regression tests. Behind the scenes, Antigravity Bridge scores task keywords locally across security, refactoring, math, bulk work, and testing—spending zero tokens while returning the ideal model, budget tier, and companion skill.

---

## Scene 3 · `03-benchmark-prompt` (`prompt_vs_tool` — Benchmark & Execute)

**Heading:** Run Head-to-Head Task Benchmarks  
**Subheading:** Compare speed, accuracy, and latency on real engineering tasks before committing.

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Benchmark our candidate models on JSON schema and algorithmic math tasks and show latency.”
- **Automated Step:** ✓ Runs bounded tasks across json_schema, algo_math, and refactor checks
- **Automated Step:** ✓ Streams responses safely with configurable timeouts and retries
- **Automated Step:** ✓ Scores pass/fail structure and measures real response latency
- **Automated Step:** ✓ Logs actual catalog-priced usage into your local ledger
- **Automated Step:** ✓ Lets you execute one-shot follow-ups cleanly via pro exec

**Spoken Narration:**
> When choosing between two candidate models, ask Antigravity to benchmark them head to head on JSON schema generation or algorithmic math tasks. Antigravity Bridge runs bounded prompts across security auditing, AST refactoring, math, and JSON checks, streams replies reliably, measures real response latency, and records actual catalog-priced usage into your local ledger.

---

## Scene 4 · `04-under-the-hood` (`architecture` — Behind the Scenes)

**Heading:** Behind the Scenes: Shimming & Failover  
**Subheading:** Why models fail less often through GatewayProxy than raw direct calls.

**On-Screen Copy & Visuals:**
- **Flow:** **reasoning_effort Fix** (Auto-retries 400 errors & caches rule) → **GatewayProxy** (Handles 429 / 502 / 503 / 504) → **Safe Fallback** (TEE stays TEE; external stays external/TEE)
- **Caption:** TEE models can only fail over to other TEE models—never silently downgraded.

**Spoken Narration:**
> Two quiet safeguards keep recommended models working reliably inside Antigravity. First, when Antigravity injects reasoning_effort parameters that an upstream model rejects with HTTP 400, GatewayProxy strips or adjusts them automatically and caches that fix per model. Second, if a model hits a rate limit or 5xx error, circuit-breaker failover never silently downgrades a TEE route to an external endpoint.

---

## Scene 5 · `05-habits` (`trust_boundary` — Benchmarking Habits)

**Heading:** Practical Benchmarking & Routing Habits  
**Subheading:** Compare on your real task shape and verify ledger boundaries.

**On-Screen Copy & Visuals:**
- **✓ Test your actual task shape:** Compare models on JSON schemas, math, or refactors before locking a team default.
- **✓ Automatic 400 parameter recovery:** GatewayProxy dynamically handles reasoning_effort rejections and remembers per-model.
- **✓ Strict TEE failover guard:** Circuit-breaker failover never downgrades a TEE-classified model to an external route.
- **⚠ Check catalog-backed spend:** Benchmark ledger summaries reflect NEAR AI catalog pricing for routed models.

**Spoken Narration:**
> Keep four practical habits in mind as you tune your model defaults. Test models on tasks shaped like your real workload rather than relying on generic leaderboards. Rely on GatewayProxy for automatic reasoning parameter recovery and strict TEE-preserving failover, and remember that benchmark ledger summaries look up dollar spend from the NEAR AI catalog.

---

## Scene 6 · `06-outro` (`outro` — Recap)

**Heading:** Smarter Routing Backed by Real Runs  
**Subheading:** Recommend, benchmark, and run with automatic shimming and trust-preserving failover.

**On-Screen Copy & Visuals:**
- **Takeaway:** Match tasks to models and skills instantly with pro recommend
- **Takeaway:** Compare latency and structured quality with bounded pro benchmark runs
- **Takeaway:** Rely on GatewayProxy for reasoning_effort shimming and TEE-safe failover
- **Next Episode:** Episode 06 · Get a Multi-Model Code Review Before You Merge
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC or NEAR AI.

**Spoken Narration:**
> You now have the full toolkit to discover, launch, delegate, and benchmark models inside Antigravity using real task evidence instead of guesswork. Next time in Episode 06, we will bring multiple independent models together for a concurrent adversarial code review before you merge your next pull request.

---
