# Episode 06 Review Sheet — Get a Multi-Model Code Review Before You Merge

> **Subtitle:** Review a retry patch with independent models and test what they find.  
> **Scenes:** 6 · **Spoken Words:** ~373 · **Est. Runtime:** ~2.5 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-hook` (`title` — Can a Retry Write Twice?)

**Heading:** Can a Retry Write Twice?  
**Subheading:** Review a retry patch with independent models and test what they find.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 06 · CODE REVIEW`
- **Highlight:** Choose a panel
- **Highlight:** Review staged changes
- **Highlight:** Test the findings

**Spoken Narration:**
> Your retry patch passes every test. Then a teammate asks what happens if the server saves the order but the reply gets lost. Will the customer get two orders? Before you merge, give several models the same patch and let them review it independently. We'll follow that question from the design proposal all the way to a test you can run.

---

## Scene 2 · `02-council` (`prompt_vs_tool` — Start With the Proposal)

**Heading:** Start With the Proposal  
**Subheading:** Give every reviewer the same question and files.

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Check my retry design for duplicate orders.”
- **Automated Step:** ✓ Reads the council question and selected files
- **Automated Step:** ✓ Checks the requested panel
- **Automated Step:** ✓ Sends each reviewer the same material
- **Automated Step:** ✓ Groups overlapping findings
- **Automated Step:** ✓ Preserves observations from a single reviewer

**Spoken Narration:**
> Start with council while the design is still easy to change. Put your question first, then attach the proposal and the retry function. Ask where a second write could happen. If you've run pro setup, you can ask the council agent in Gemini to coordinate this review. Each reviewer sees everything you attach, so remove secrets and choose your panel before sending any files.

---

## Scene 3 · `03-presets` (`comparison` — Who Gets the Patch?)

**Heading:** Who Gets the Patch?  
**Subheading:** Pick a panel before you share the code.

**On-Screen Copy & Visuals:**
- **Columns:** Best fit | Panel selection
  - frontier · Default review · --preset frontier
  - fast · Quick pass · --preset fast
  - tee-security · TEE reviewers only · --preset tee-security --tee-only

**Spoken Narration:**
> For a public example, the default frontier panel gives you a starting point. Choose fast for a quick pass. If your proposal requires reviewers classified for a trusted execution environment, pick the security panel and enforce that requirement with the extra check on screen. That check rejects an ineligible member. Remember that each hosted reviewer can add to the cost of the review.

---

## Scene 4 · `04-diff` (`terminal` — Review Exactly What You Staged)

**Heading:** Review Exactly What You Staged  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Review my staged changes and save the findings.”
- **Command:** `agy-bridge diff-review --staged --preset fast -o review.md`
- **Terminal Output:**
  ```text
  # Other inputs — choose one instead
  agy-bridge diff-review --range main...HEAD
  agy-bridge diff-review --diff-file change.patch
  ```
- **Callout:** Open review.md and check for failed reviewers or truncated input.

**Spoken Narration:**
> Now stage the retry fix and its tests. Run diff review with the staged option so the panel sees what you're about to commit. Without an input option, it reads unstaged changes, which could be empty right after staging. For a whole branch, use a range instead. If a teammate sent a patch file, you can review that even outside the repository.

---

## Scene 5 · `05-findings` (`comparison` — Read Both Sides of the Report)

**Heading:** Read Both Sides of the Report  
**Subheading:** An example from the retry patch

**On-Screen Copy & Visuals:**
- **Columns:** Consensus Issues | Unique Catches
  - Who reported it? · At least two reviewers · One reviewer
  - Example · No retry limit · Fresh ID on every attempt
  - Test · Count attempts during an outage · Drop the reply and count orders

**Spoken Narration:**
> Suppose two reviewers spot the missing retry limit. That goes under Consensus Issues. Just one notices that each attempt creates a fresh order identifier. That's a Unique Catch, and it could explain a duplicate order. Check that the other reviewers finished before interpreting their silence. Then simulate a lost reply after a successful save and count how many orders you end up with.

---

## Scene 6 · `06-outro` (`outro` — Recap)

**Heading:** Let the Test Decide  
**Subheading:** Keep the report with the patch and protect both like source code.

**On-Screen Copy & Visuals:**
- **Takeaway:** Use council for proposals and diff-review for patches
- **Takeaway:** Match the panel to the sensitivity of the code
- **Takeaway:** Reproduce high-impact findings from either group
- **Next Episode:** Episode 07 · Break Out of an AI Debugging Loop
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC or NEAR AI.

**Spoken Narration:**
> If the test creates two orders, you've got a concrete reason to hold the merge. Fix the identifier, rerun the test, and start a fresh review of the staged changes. Keep the test around so the next edit can't quietly bring the bug back. Next time, we'll use a second opinion when your coding assistant keeps suggesting the same fix.

---
