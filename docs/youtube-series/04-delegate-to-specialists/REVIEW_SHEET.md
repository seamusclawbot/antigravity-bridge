# Episode 04 Review Sheet — Keep Gemini and Delegate to Specialist AI Agents

> **Subtitle:** Use Method 2 hybrid orchestration to keep Gemini in charge and delegate specialist subtasks  
> **Scenes:** 6 · **Spoken Words:** ~327 · **Est. Runtime:** ~2.2 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-hook` (`title` — Method 2: Hybrid Orchestrator)

**Heading:** Keep Gemini, Delegate to Specialists  
**Subheading:** Use Antigravity's native plugin subagents to route subtasks to the best engine.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 04 · METHOD 2 HYBRID AGENTS`
- **Highlight:** Keep Gemini as your main orchestrator
- **Highlight:** Six built-in NEAR AI specialist agents
- **Highlight:** Create custom project agents anytime

**Spoken Narration:**
> You do not have to give up Google Gemini's massive context window and native Antigravity tools just to tap NEAR AI specialists. With Method 2 hybrid orchestration, Gemini stays in charge of your workspace and coordinates the big picture while delegating targeted subtasks—like Claude architecture reviews, DeepSeek math optimization, private TEE audits, or cheap bulk summaries—to built-in specialist subagents.

---

## Scene 2 · `02-setup-plugin` (`terminal` — Install & Inspect Agents)

**Heading:** Install the Native Specialist Plugin Once  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Set up the native NEAR AI specialist plugin so Gemini can delegate subtasks.”
- **Command:** `agy-bridge pro setup && agy-bridge pro list`
- **Terminal Output:**
  ```text
  Installed plugin: ~/.gemini/config/plugins/nearai
    nearai-private    : Qwen/Qwen3.8-27B (TEE audits & secrets)
    nearai-uncensored : Qwen/Qwen3.8-27B-abliterated (defensive security)
    nearai-claude     : anthropic/claude-sonnet-5-5 (multi-file refactors)
    nearai-deepseek   : deepseek-ai/DeepSeek-V4.1-Flash-1017 (math & speed)
    nearai-general    : z-ai/glm-5.3-flash (cheap logs & bulk work)
    nearai-frontier   : openai/gpt-6.3-astra (hard trade-offs)
  ```
- **Callout:** Start a fresh Antigravity chat after setup so new subagents register cleanly.

**Spoken Narration:**
> Start by asking Antigravity to install the native NEAR AI specialist plugin. Once configured, six specialist subagents and eleven companion skills appear natively right inside your Antigravity environment. Always open a fresh chat after setup so Antigravity loads the new plugin definitions cleanly, and check your installed agents anytime with a quick list.

---

## Scene 3 · `03-delegate-prompt` (`prompt_vs_tool` — Delegate in Plain English)

**Heading:** Delegate Subtasks & Add Custom Agents  
**Subheading:** Tell Gemini who should handle what, or add your own project-specific specialist.

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Ask Claude to review this refactoring plan, summarize the build log with a cheap model, and add a dedicated test agent.”
- **Automated Step:** ✓ Routes each subtask to its matching specialist subagent
- **Automated Step:** ✓ Keeps Gemini wrapper lightweight using flash_lite delegation
- **Automated Step:** ✓ Streams SSE chunks so reasoning models never stall mid-thought
- **Automated Step:** ✓ Generates custom agent markdown with clean pro add definitions
- **Automated Step:** ✓ Logs token usage and catalog cost automatically per call

**Spoken Narration:**
> Once installed, you simply direct Gemini in plain English—for example, Ask Claude to review this refactoring plan, summarize the build log with a cheap model, and add a dedicated test agent. Antigravity Bridge wires the lightweight delegation wrapper, streams reasoning responses safely without timeouts, builds custom project agents on demand, and records every call in your ledger.

---

## Scene 4 · `04-under-the-hood` (`architecture` — Behind the Scenes)

**Heading:** Behind the Scenes (Optional Peek)  
**Subheading:** Gemini orchestrates locally while nearai-agent-runner invokes specialists directly.

**On-Screen Copy & Visuals:**
- **Flow:** **Google Gemini** (Workspace UI · 1M context · Tools) → **nearai-pro** (AGENTS.md rules · nearai-agent-runner) → **6+ Specialist Models** (Claude · DeepSeek · Qwen TEE · GPT)
- **Caption:** Direct CLI runner skips subagent overhead on single-shot tasks; subagents handle multi-step work.

**Spoken Narration:**
> Under the hood, the nearai-pro plugin gives Gemini clear routing rules and eleven task skills. For single-shot tasks like log compression, commit drafts, or docstrings, Gemini can invoke nearai-agent-runner directly with zero double-hop subagent overhead, while multi-step tasks launch isolated specialist subagents in their own conversation context.

---

## Scene 5 · `05-habits` (`trust_boundary` — Delegation Hygiene)

**Heading:** Smart Hybrid Delegation Habits  
**Subheading:** Route sensitive code to TEE specialists and avoid stale plugin sessions.

**On-Screen Copy & Visuals:**
- **✓ Keep Gemini in the driver's seat:** No need to leave your main IDE session just to get a specialist perspective.
- **⚠ Respect TEE vs. external boundaries:** Keep secrets and regulated code on nearai-private; sanitize snippets for external specialists.
- **✓ Custom agents via pro add:** Add or remove project-tailored agents cleanly without editing global profiles.
- **✓ Stream reasoning responses:** pro exec streams SSE chunks by default so long chain-of-thought answers stay alive.

**Spoken Narration:**
> Keep four simple habits in mind for smooth hybrid orchestration. Keep Gemini orchestrating your main IDE session instead of context-switching between tools. Always route sensitive keys, crypto audits, or regulated logic to nearai-private rather than external partner agents. Use streaming mode for reasoning models, and open a fresh chat after running setup or adding custom agents.

---

## Scene 6 · `06-outro` (`outro` — Recap)

**Heading:** Best of Both Worlds in One Chat  
**Subheading:** Keep Gemini's workspace mastery and delegate specialized coding, math, or audits.

**On-Screen Copy & Visuals:**
- **Takeaway:** Install nearai-pro once to unlock 6 specialists and 11 companion skills
- **Takeaway:** Keep Gemini orchestrating while delegating architecture, math, bulk, or TEE audits
- **Takeaway:** Add project-specific specialist agents anytime with pro add
- **Next Episode:** Episode 05 · Choose Better Models with Recommendations & Benchmarks
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC or NEAR AI.

**Spoken Narration:**
> Method 2 turns Antigravity into a multi-specialist team controlled from a single chat—keeping Gemini's workspace mastery while routing specialized coding, math, or private audits to the right engine. Next time in Episode 05, we will see how Antigravity Bridge recommends models for your task, runs head-to-head benchmarks, and protects requests with automatic shimming and failover.

---
