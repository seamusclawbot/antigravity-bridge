# Episode 12 Review Sheet — Private Model Routing and Abliterated Open Weights

> **Subtitle:** Choose eligible reviewers for a staged logging change.  
> **Scenes:** 6 · **Spoken Words:** ~359 · **Est. Runtime:** ~2.4 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-hook` (`title` — Who Gets to Read the Patch?)

**Heading:** Who Gets to Read the Patch?  
**Subheading:** Choose eligible reviewers for a staged logging change.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 12 · PRIVATE ROUTING`
- **Highlight:** Filter the catalog
- **Highlight:** Check launch policy
- **Highlight:** Restrict the panel

**Spoken Narration:**
> Your team has changed what appears in a support log. Before you merge, you want a second opinion on whether the new wording reveals too much. The team only allows reviewers on routes the provider classifies for trusted execution environments, or TEEs. How do you keep that rule in place when you move from one model to a whole review panel?

---

## Scene 2 · `02-terminal-list` (`terminal` — Start With the Provider’s Classification)

**Heading:** Start With the Provider’s Classification  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Show me tool-capable TEE models and highlight abliterated options.”
- **Command:** `agy-bridge list --tee-only`
- **Terminal Output:**
  ```text
  # Narrow the list
  agy-bridge list --tee-only --tools-only --search abliterated
  # Example ID → Qwen/Qwen3.8-27B-abliterated
  ```
- **Callout:** The provider supplies the TEE classification.

**Spoken Narration:**
> First, filter the catalog to TEE routes. If your assistant needs to call tools, narrow that list again to models with tool support. The last search on screen looks for abliterated releases within that group. Here's an example from the Qwen family. Check the live listing before choosing it, because the models available to you can change over time.

---

## Scene 3 · `03-compare` (`comparison` — What Does Abliterated Mean?)

**Heading:** What Does Abliterated Mean?  
**Subheading:** Separate the review task from the hosting decision.

**On-Screen Copy & Visuals:**
- **Columns:** Specialist focus | Example assignment
  - nearai-private · Private review · Check logging policy
  - nearai-uncensored · Reduced refusals · Revisit a declined example
  - nearai-audit · Defensive audit · Review data handling
  - nearai-redteam · Authorized red team · Challenge assumptions

**Spoken Narration:**
> Suppose a model declines to discuss a perfectly legitimate example of sensitive logging. An abliterated open weight model has been modified to reduce refusals. That describes how it tends to answer. It tells you nothing about where this particular copy runs. Choose a specialist for the question you have, then check the route separately, even when you recognize the model name.

---

## Scene 4 · `04-terminal-run` (`terminal` — Why the Private Session Stops)

**Heading:** Why the Private Session Stops  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Start a private session only if the evidence meets the default policy.”
- **Command:** `agy-bridge run private`
- **Terminal Output:**
  ```text
  # Current attestation result
  overall: unverified
  # Explicit exception if policy permits
  agy-bridge run private --allow-unverified
  ```
- **Callout:** The exception retains TEE filtering and relaxes the launch check.

**Spoken Narration:**
> Try launching the private profile. It checks attestation before starting the session and fails closed. Today attestation is evidence only, and the overall result remains unverified. That's why the launch can stop even when every model passed the catalog filter. If your team requires proof of enclave execution, leave the session closed and keep the patch on your machine.

---

## Scene 5 · `05-terminal-diff-review` (`terminal` — Apply the Rule to Every Reviewer)

**Heading:** Apply the Rule to Every Reviewer  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Review my staged changes using only TEE-classified reviewers.”
- **Command:** `agy-bridge diff-review --staged --preset tee-security --tee-only`
- **Terminal Output:**
  ```text
  # Input → staged changes
  # Eligibility → every panel member
  ```
- **Callout:** Each hosted reviewer receives the patch and can incur charges.

**Spoken Narration:**
> For a public practice patch, your policy might allow the explicit launch exception we just saw. That choice applies to the session. A separate diff review needs its own restriction. Stage only the approved changes, choose the security panel, and require TEE classification for every member. If even one reviewer falls outside that group, the bridge rejects the panel.

---

## Scene 6 · `06-outro` (`outro` — Decide Before Sharing)

**Heading:** Decide Before Sharing  
**Subheading:** Read the policy before using a launch exception.

**On-Screen Copy & Visuals:**
- **Takeaway:** Filter routes independently of model behavior
- **Takeaway:** Keep the default stop when proof is required
- **Takeaway:** Enforce --tee-only on the review panel
- **Next Episode:** Episode 13 · What Attestation and E2EE Actually Prove
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC or NEAR AI.

**Spoken Narration:**
> For the logging change, ask your team which requirement applies. If provider classification is enough, enforce it on the panel. If the team needs hardware proof, a different model name or a more willing reviewer won't close that gap. Next time we'll open the evidence report and see what you can learn from a signed reply and an encrypted request.

---
