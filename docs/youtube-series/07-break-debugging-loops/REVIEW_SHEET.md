# Episode 07 Review Sheet — Break Out of an AI Debugging Loop

> **Subtitle:** Turn a repeated failure into a question another model can answer.  
> **Scenes:** 6 · **Spoken Words:** ~372 · **Est. Runtime:** ~2.5 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-hook` (`title` — Why Is There a Fourth Call?)

**Heading:** Why Is There a Fourth Call?  
**Subheading:** Turn a repeated failure into a question another model can answer.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 07 · DEBUGGING`
- **Highlight:** Isolate the failure
- **Highlight:** Ask a specialist
- **Highlight:** Prove the fix

**Spoken Narration:**
> You asked Gemini to fix a failing retry test. It doubled the delay, then added a little randomness, then doubled the delay again. The test still expects three calls and gets four. Before you let it change another line, ask yourself what the test actually measures. It's counting calls. Let's give another model that evidence and see what it predicts.

---

## Scene 2 · `02-trace` (`architecture` — Give the Next Model a Clean Trace)

**Heading:** Give the Next Model a Clean Trace  
**Subheading:** Leave the proposed fix out of failure.txt.

**On-Screen Copy & Visuals:**
- **Flow:** **Three calls** (Include the first attempt) → **Four calls** (Each call timed out) → **failure.txt** (Rule, function and trace)
- **Caption:** Use nearai-compress for long logs and check the attempt numbers.

**Spoken Narration:**
> Write down the rule in plain English. The first call counts toward a total of three attempts. Include the smallest function that shows the problem and a short trace with all four call numbers. Remove private details. If you need help shortening a long log, check that the compressed version still shows when the counter changes and which call caused the failure.

---

## Scene 3 · `03-opinion` (`terminal` — Ask for Competing Explanations)

**Heading:** Ask for Competing Explanations  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Give me three possible causes and a check for each.”
- **Command:** `agy-bridge pro exec --model Qwen/Qwen3.8-27B \`
- **Terminal Output:**
  ```text
    --system 'Give three causes and a check for each.' \
    --file failure.txt
  ```
- **Callout:** Check available model IDs with agy-bridge list.

**Spoken Narration:**
> Choose a model different from the one that tried those delay changes. Check its name in the model list first. Here, pro exec sends the trace to Qwen in a separate request. Ask for three explanations and a way to tell them apart. For instance, a counter that starts over would leave a different trace from a loop that simply runs one extra time.

---

## Scene 4 · `04-specialists` (`comparison` — Choose a Specialist by Question)

**Heading:** Choose a Specialist by Question  
**Subheading:** Run agy-bridge pro setup for Gemini specialists.

**On-Screen Copy & Visuals:**
- **Columns:** Agent | Question
  - Complexity · nearai-deepseek · Does each retry scan the queue?
  - Structure · nearai-claude · Who owns the counter?
  - Public review · codex-astra · Is the loop bound correct?
  - Public research · grok-live · Did a default change?

**Spoken Narration:**
> If the queue also slows down as it grows, separate that question from the extra call. Use pro recommend to find a specialist. DeepSeek can trace how much work each retry adds. Claude can examine which part of the code owns the counter. For public examples, Codex can review the loop, or Grok can check whether a library recently changed its retry defaults.

---

## Scene 5 · `05-test` (`prompt_vs_tool` — Make the Fourth Call Fail the Test)

**Heading:** Make the Fourth Call Fail the Test  
**Subheading:** Use a fake clock to remove timing noise.

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Write a test that fails if the client makes a fourth call.”
- **Automated Step:** ✓ Passes the reproduction to nearai-testgen
- **Automated Step:** ✓ Drafts a client that always times out
- **Automated Step:** ✓ Uses a fake clock for delays
- **Automated Step:** ✓ Asserts exactly three calls in total

**Spoken Narration:**
> Let's say the trace shows a single counter moving from zero through three. That suggests the code allows three retries after the initial call. Ask the test specialist to draft a small test with a fake clock and a client that always times out. Run it on the original code first. If it passes, check that your fake client actually recorded the initial call.

---

## Scene 6 · `06-outro` (`outro` — Recap)

**Heading:** Keep the Evidence With the Fix  
**Subheading:** Run the same test before and after the change.

**On-Screen Copy & Visuals:**
- **Takeaway:** Use pro recommend to find a specialist
- **Takeaway:** Send a clean trace with pro exec
- **Takeaway:** Keep confidential code off external services
- **Next Episode:** Episode 08 · Keep Coding Through Model Quotas and Outages
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC or NEAR AI.

**Spoken Narration:**
> Once you see the fourth call, adjust the limit and run the identical test again. You want three calls, even when every attempt times out. Stage the test alongside the fix so a reviewer can see exactly which behavior changed. Next time we'll look at a different interruption, when your model hits a quota or the provider goes offline.

---
