# Episode 15 Review Sheet — Spend Less on AI and Understand Your Usage Ledger

> **Subtitle:** Split a long build log into smaller tasks and check the recorded costs.  
> **Scenes:** 6 · **Spoken Words:** ~367 · **Est. Runtime:** ~2.4 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-hook` (`title` — How Many Times Did You Send That Log?)

**Heading:** How Many Times Did You Send That Log?  
**Subheading:** Split a long build log into smaller tasks and check the recorded costs.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 15 · BUDGET & USAGE`
- **Highlight:** Pick a tier
- **Highlight:** Delegate routine work
- **Highlight:** Read peer totals

**Spoken Narration:**
> Your build failed overnight. The log contains thousands of lines, but most of them repeat the same warning. You need a summary, a few tests, and an answer to one tricky question about rollback. If you send the whole log with every question, you're paying to process those warnings over and over. Let's split up the work and see what the ledger records.

---

## Scene 2 · `02-terminal-pro` (`terminal` — Start With a Cheap Summary)

**Heading:** Start With a Cheap Summary  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Summarize the distinct failures in my cleaned build log cheaply.”
- **Command:** `agy-bridge pro exec --budget cheap --min-context 1m --system 'Summarize failures.' --file sanitized.log`
- **Terminal Output:**
  ```text
  # Economy session
  agy-bridge run lite
  ```
- **Callout:** Budget tiers guide model selection without setting a spending cap.

**Spoken Narration:**
> For an economy session, launch the lite profile. For a single task, use pro exec and choose a budget tier. Here we're asking for a cheap model with room for a million tokens. That filter checks capacity. Leave space for your instructions and the answer too. If nothing qualifies, split the sanitized log into smaller pieces and adjust the context requirement.

---

## Scene 3 · `03-compare` (`comparison` — Send Each Task Just What It Needs)

**Heading:** Send Each Task Just What It Needs  
**Subheading:** Choose a tier for each pro exec request.

**On-Screen Copy & Visuals:**
- **Columns:** Selection | Input
  - Summary · --budget cheap · Sanitized build log
  - Test draft · --budget balanced · One retry example
  - Rollback analysis · --budget frontier · Timeline and relevant code

**Spoken Narration:**
> Read the summary and pull out one failure. Say a write was retried while the deployment was rolling back. Give the balanced tier a small example and ask for a regression test. If the order of events is still unclear, send the timeline and the relevant code to a frontier model. Now the hardest question gets the shortest, most focused input.

---

## Scene 4 · `04-compare` (`comparison` — Delegate the Repetitive Parts)

**Heading:** Delegate the Repetitive Parts  
**Subheading:** Give each specialist a concrete deliverable.

**On-Screen Copy & Visuals:**
- **Columns:** Task | Check the result
  - nearai-bulk · Group recurring errors · Compare failure counts
  - nearai-compress · Condense context · Preserve timestamps
  - nearai-testgen · Draft regression tests · Check the final write count

**Spoken Narration:**
> If you're working through Antigravity, you can ask the bulk specialist to group repeated errors. Ask the compression specialist to condense the conversation before handing it off. Keep the original timestamps beside the summary so you can check the sequence. Then give the test generation specialist the expected behavior, including how many writes should survive a rollback.

---

## Scene 5 · `05-terminal-ledger` (`terminal` — Why Can a Paid Call Show Zero?)

**Heading:** Why Can a Paid Call Show Zero?  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Show my last thirty days of usage and estimated savings by peer.”
- **Command:** `agy-bridge ledger --by-peer --since 30d`
- **Terminal Output:**
  ```text
  # Local peers → $0 plus estimated_savings_usd
  # Savings use catalog prices or fallback rates
  # Direct API outside the NEAR AI catalog → cost_usd = 0.0
  agy-bridge ledger --by-peer --since 30d --json
  ```
- **Callout:** Only NEAR AI catalog prices contribute to cost_usd.

**Spoken Narration:**
> Group the last thirty days by peer and compare input and output tokens. The bridge prices calls only from the NEAR AI catalog. A direct external API can log tokens with zero cost if the model ID is missing there. Even a match uses the catalog price. Local peers record zero, with estimated savings based on equivalent hosted usage, excluding local operating costs.

---

## Scene 6 · `06-outro` (`outro` — Check the Bill for the Same Dates)

**Heading:** Check the Bill for the Same Dates  
**Subheading:** Use provider records for actual charges.

**On-Screen Copy & Visuals:**
- **Takeaway:** Choose the tier for each task
- **Takeaway:** Treat local savings as estimates
- **Takeaway:** Check CLI OAuth subscriptions and Colab separately
- **Next Episode:** Episode 16 · Browse Hugging Face & Run Any Model on a Colab GPU
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC or NEAR AI.

**Spoken Narration:**
> Compare those totals with the provider's usage report for the same dates. The local ledger doesn't meter command line subscriptions signed in through OAuth or Colab compute units. Check those accounts separately. For the next build, watch the prompt token count to see whether reusing the summary helped. Next time we'll browse Hugging Face and run a model on a Colab GPU.

---
