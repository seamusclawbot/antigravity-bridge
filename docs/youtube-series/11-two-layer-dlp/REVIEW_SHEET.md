# Episode 11 Review Sheet — Protect Your Prompts with Two-Layer DLP

> **Subtitle:** Screen a bug report before it reaches an external model.  
> **Scenes:** 6 · **Spoken Words:** ~371 · **Est. Runtime:** ~2.5 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-hook` (`title` — What’s Hiding in the Bug Report?)

**Heading:** What’s Hiding in the Bug Report?  
**Subheading:** Screen a bug report before it reaches an external model.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 11 · PROMPT PRIVACY`
- **Highlight:** Spot likely secrets
- **Highlight:** Check sensitive context
- **Highlight:** Choose what leaves

**Spoken Narration:**
> You want help explaining a login error. You copy the last few lines of a support ticket, and tucked between two timestamps is a token. A sentence further down names a customer who's about to launch a product. Those are two different ways a prompt can leak information. Let's see how the bridge handles each one with two layers of data loss prevention, or DLP.

---

## Scene 2 · `02-workflow` (`prompt_vs_tool` — Layer A Starts on Your Machine)

**Heading:** Layer A Starts on Your Machine  
**Subheading:** Local scanning for non-TEE proxy requests

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Check this report for likely credentials before sending it.”
- **Automated Step:** ✓ Identify the destination
- **Automated Step:** ✓ Check known patterns with regex
- **Automated Step:** ✓ Look for high entropy strings
- **Automated Step:** ✓ Apply the chosen DLP mode

**Spoken Narration:**
> Imagine replacing that token with a made up example. How would the scanner recognize it? Regular expressions look for familiar credential formats. An entropy check can also flag strings that look unusually random. Both checks run locally on proxy requests headed to a destination outside a trusted execution environment, or TEE. What happens when there's a match depends on the mode you picked.

---

## Scene 3 · `03-compare` (`comparison` — What Happens on a Match?)

**Heading:** What Happens on a Match?  
**Subheading:** Choose one local mode when starting the session.

**On-Screen Copy & Visuals:**
- **Columns:** Local action | What goes forward
  - --dlp off · Skip Layer A · Original text
  - --dlp warn · Warn by default · Original text
  - --dlp redact · Mask matches · Edited text
  - --dlp block · Reject on a match · Nothing on a match

**Spoken Narration:**
> The default is warn. You'll see a warning, but the original text still goes through. Choose redact if the example makes sense with the matching string masked. If you'd want to inspect the entire report before anything goes out, choose block. Strict DLP is a shortcut for that setting. Turning the scan off skips this layer altogether.

---

## Scene 4 · `04-terminal-connect` (`terminal` — Layer B Reads for Meaning)

**Heading:** Layer B Reads for Meaning  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Block likely secrets and check the report for sensitive details.”
- **Command:** `agy-bridge connect openrouter --strict-dlp --privacy-filter`
- **Terminal Output:**
  ```text
  # --strict-dlp = --dlp block
  # Layer B via NEAR AI → openai/privacy-filter
  # Semantic pre-flight limit → 32,768 characters
  ```
- **Callout:** Layer B sends text off your machine and can incur charges.

**Spoken Narration:**
> Now consider the sentence about the customer. Every word looks ordinary on its own. With the privacy filter enabled, a request that clears strict local screening gets a second look before OpenRouter receives it. The proxy sends up to thirty two thousand seven hundred sixty eight characters of extracted text to a TEE model through NEAR AI. A sensitive verdict or a filter error stops forwarding.

---

## Scene 5 · `05-limits` (`trust_boundary` — Who Sees the Original Text?)

**Heading:** Who Sees the Original Text?  
**Subheading:** Check both the sample and the destination.

**On-Screen Copy & Visuals:**
- **⚠ Partial coverage:** Text beyond the sample can escape semantic review.
- **✓ Approved TEE audits:** nearai-private can inspect original values.
- **⚠ External requests:** Share only material cleared for public use.

**Spoken Narration:**
> That character limit matters. A customer name buried at the end of a long report could fall outside the sample. And the destination matters too. Routes classified as TEE bypass redaction so the private specialist can examine actual secrets during an approved audit. If you expected a masked copy, check the route and remove the sensitive values yourself before sending.

---

## Scene 6 · `06-outro` (`outro` — Keep Just the Login Error)

**Heading:** Keep Just the Login Error  
**Subheading:** Start with a public example.

**On-Screen Copy & Visuals:**
- **Takeaway:** Block matches with --strict-dlp
- **Takeaway:** Add --privacy-filter for context
- **Takeaway:** Check the route before relying on masking
- **Next Episode:** Episode 12 · Private Model Routing and Abliterated Open Weights
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC or NEAR AI.

**Spoken Narration:**
> Back at the ticket, write a fresh example with the error message and a fictional account. Read it once yourself. If the proxy blocks the request, check what triggered it and trim the example again. Now you've got a small report you can reuse safely. Next time we'll look at how to choose a private route for an approved review.

---
