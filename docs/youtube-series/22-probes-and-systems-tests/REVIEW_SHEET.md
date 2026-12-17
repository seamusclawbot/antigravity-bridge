# Episode 22 Review Sheet — Diagnose Model Failures with Probes and Systems Tests

> **Subtitle:** Separate reachability, streaming, and structured tool calls.  
> **Scenes:** 6 · **Spoken Words:** ~386 · **Est. Runtime:** ~2.6 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-hook` (`title` — Why Didn’t the Tool Run?)

**Heading:** Why Didn’t the Tool Run?  
**Subheading:** A model can answer a prompt and still miss a tool call.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 22 · DIAGNOSTICS`
- **Highlight:** Probe one model
- **Highlight:** Test one route
- **Highlight:** Compare a profile

**Spoken Narration:**
> You ask your assistant to list the files in a project. It replies, “I'll check that for you,” and then nothing happens. The model clearly answered. Did it send a structured request that your client could act on? We'll start with one model, test the route through the bridge, and then compare a small group to see how far the problem spreads.

---

## Scene 2 · `02-probe` (`terminal` — Step 1 · Check for a Tool Call)

**Heading:** Step 1 · Check for a Tool Call  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Can Claude return a tool call my client can use?”
- **Command:** `agy-bridge probe --search claude-sonnet-5-5 --validate-tools`
- **Terminal Output:**
  ```text
  # Ping → Is the model reachable?
  # tool_calls → Did it return a structured call?
  ```
- **Callout:** Compare the same check on a model you know works.

**Spoken Narration:**
> Start with a probe. The search matches part of a model ID, so check how many names match before you run it. Live checks can cost money. Here we're looking for Claude Sonnet. Turn on tool validation and read the result separately from the ping. If the ping passes, look for a structured tool call. A sentence describing what the model plans to do won't trigger the action.

---

## Scene 3 · `03-experiment` (`comparison` — Change One Setting at a Time)

**Heading:** Change One Setting at a Time  
**Subheading:** Keep the same Claude search for each probe.

**On-Screen Copy & Visuals:**
- **Columns:** Probe options | What to inspect
  - Baseline · --validate-tools · Structured tool calls
  - Experiment · --validate-tools --what-if · Effect of omitting reasoning_effort
  - Retry · --retry-transient · Unknown or transient results

**Spoken Narration:**
> Suppose Claude responds but fails the tool check. Repeat that same validation with the what if option. For Anthropic, the bridge removes the reasoning effort setting and leaves the default probe cache alone. If the call now works, you've found a setting worth investigating. If the first attempt timed out instead, use the transient retry option to revisit only unknown or temporary results.

---

## Scene 4 · `04-smoke` (`terminal` — Step 2 · Test One Route Through the Proxy)

**Heading:** Step 2 · Test One Route Through the Proxy  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Can my everyday model stream and call tools through the bridge?”
- **Command:** `agy-bridge smoke-test --profile lite`
- **Terminal Output:**
  ```text
  # Inspect budget · stream · tools
  # Isolate streaming
  agy-bridge smoke-test --profile lite --skip-tools
  # Select a specific model with --models <exact-id>
  ```
- **Callout:** Check which model the profile selects before comparing results.

**Spoken Narration:**
> Now follow a request through the bridge's gateway proxy. This example tests the default model in the lite profile. To follow the same model you just probed, select its exact ID with the models option. Read budget, stream, and tools separately. Streaming needs valid server sent event chunks. If the stream fails, repeat the test with tools skipped and inspect the reported error before testing more models.

---

## Scene 5 · `05-systems` (`terminal` — Step 3 · Compare Three Routes)

**Heading:** Step 3 · Compare Three Routes  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Compare three Qwen routes and save the results for review.”
- **Command:** `agy-bridge systems-test --profile qwen --limit 3 --workers 2 --json qwen-results.json`
- **Terminal Output:**
  ```text
  # --limit 3 → up to three models
  # --workers 2 → two concurrent workers
  # --json → save the report to qwen-results.json
  ```
- **Callout:** Add --update-cache only when you want to record probe verdicts.

**Spoken Narration:**
> Once you know which check is failing, see whether other routes share the symptom. Here's a small comparison using the Qwen profile. Limit the run to three models and use two workers so at most two run at once. The bridge pings each model and tests tool calls on reachable ones. Open the saved report and look for routes that passed the ping but failed the tool check.

---

## Scene 6 · `06-outro` (`outro` — Find the First Failed Check)

**Heading:** Find the First Failed Check  
**Subheading:** Save the evidence before widening the test.

**On-Screen Copy & Visuals:**
- **Takeaway:** Probe for structured calls
- **Takeaway:** Isolate streaming with a smoke test
- **Takeaway:** Compare the saved profile results
- **Next Episode:** Series Complete · Explore docs/use-cases/ on GitHub
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC or NEAR AI.

**Spoken Narration:**
> Back to that missing file list. If the model only returned prose, you now know why the client had nothing to run. Keep the exact model ID and the failing check with your report. Leave your key out. That wraps up the series. For more examples, open the use cases folder under docs in the project's GitHub repository.

---
