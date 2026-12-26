# Episode 31 Review Sheet — Graduate Open Models From Hosted Colab to Local & Real Evals

> **Subtitle:** Decide whether a smaller checkpoint earns a place on your team.  
> **Scenes:** 6 · **Spoken Words:** ~401 · **Est. Runtime:** ~2.7 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-title` (`title` — Would you ship the smaller model?)

**Heading:** Would you ship the smaller model?  
**Subheading:** Decide whether a smaller checkpoint earns a place on your team.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 31`
- **Highlight:** Check for prompt trimming
- **Highlight:** Scan before eval export-harbor
- **Highlight:** Use measured outcomes

**Spoken Narration:**
> A smaller checkpoint fits your laptop and answers twice before the original finishes loading. Does it still fix the bug? Give both versions the same failing upload test and require them to preserve the retry limit. We'll follow the checkpoint from a hosted experiment to a local acceptance decision, then compare it with a team using the cost of getting a working fix.

---

## Scene 2 · `02-prompt_vs_tool` (`prompt_vs_tool` — Set the passing test first)

**Heading:** Set the passing test first  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Check whether the smaller model still fixes our upload bug.”
- **Automated Step:** ✓ graduate init-suite --out suite.jsonl
- **Automated Step:** ✓ graduate run · held-out tasks
- **Automated Step:** ✓ GRADUATE / HOLD / REJECT

**Spoken Narration:**
> Generate a starter suite with graduate init suite. Replace the examples with held out cases that never entered training. Run graduate locally against the candidate before registering a shrunk or fine tuned model. Read the graduate, hold or reject verdict alongside the individual failures. Watch for the non equivalent prompt trim signal. If one model lost the retry requirement to truncation, rerun with equivalent inputs before declaring a winner.

---

## Scene 3 · `03-terminal` (`terminal` — Recover a disconnected lab)

**Heading:** Recover a disconnected lab  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Command:** `agy-bridge colab hosted --action sessions --json`
- **Terminal Output:**
  ```text
  Check Bridge ownership before recovery
  Confirm teardown explicitly
  colab serve · FAQ remote-proxy notice
  ```

**Spoken Narration:**
> If the hosted notebook disconnects, check the session list and identify the runtime Bridge owns. Avoid blind retries and confirm teardown explicitly. Read the Colab FAQ policy notice about remote proxies before using Colab serve. A dedicated, ephemeral single-tenant host VM is wiped before reuse, which helps isolation compared with shared APIs—yet Colab remains external and non-TEE. Use sanitized examples throughout the experiment.

---

## Scene 4 · `04-comparison` (`comparison` — Count successful tasks)

**Heading:** Count successful tasks  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Columns:** Decision | Evidence
  - Tier 1 · eval qualify · Transport and tools
  - Tier 2 · eval run / rank · Cost per successful task
  - Import · eval ingest-otel · OpenTelemetry spans
  - Feedback · eval history · pro recommend

**Spoken Narration:**
> Tier one qualifies transport and tool support. A successful connection tells you very little about the patch. In tier two, run the same tasks across models or teams and rank recorded outcomes. Divide total known cost, including failed attempts, by the number of successes. If no task passes, there's no meaningful cost per success. Leave missing prices unknown so an unpriced provider cannot win by default.

---

## Scene 5 · `05-trust_boundary` (`trust_boundary` — Where can the test run?)

**Heading:** Where can the test run?  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **⚠ Kaggle:** kaggle status / fit / bundle · pricing_source: unknown
- **⚠ NVIDIA NIM:** connect nim · prototyping_only · ~40 RPM
- **⚠ Trial pricing:** unknown_rate_limited_trial

**Spoken Narration:**
> Kaggle offers a free-tier weekly GPU or TPU quota. Check readiness, estimate fit and build a notebook bundle. This external service has no trusted execution guarantee and its pricing source remains unknown—never value it at zero dollars. NVIDIA NIM is for prototyping only, with roughly forty requests per minute and unknown trial pricing. It's excluded from automatic production defaults. Keep secrets, private keys and regulated data off Colab, Kaggle and NVIDIA NIM.

---

## Scene 6 · `06-outro` (`outro` — Close the feedback loop)

**Heading:** Close the feedback loop  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Takeaway:** Check for prompt trimming
- **Takeaway:** Scan before eval export-harbor
- **Takeaway:** Use measured outcomes
- **Next Episode:** Continue with your own held-out suite
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC, NEAR AI, or other third-party providers.

**Spoken Narration:**
> Bring in OpenTelemetry spans to compare observed runs. For a Harbor export, the secret scan fails closed. Read the Google Cloud Storage disclosure before sharing a bundle and review its contents yourself. Inspect evaluation history and use pro recommend to bring measured outcomes back into selection. For our upload fix, register the local candidate only after it passes the held out test with the full retry requirement intact.

---
