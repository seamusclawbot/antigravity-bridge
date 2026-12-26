# Episode 28 Review Sheet — Inspect Every AI Data Hop & Delegate Privately

> **Subtitle:** Trace a hybrid review from the first safety check to the final receipt.  
> **Scenes:** 6 · **Spoken Words:** ~396 · **Est. Runtime:** ~2.6 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-title` (`title` — The hidden cost of a fork)

**Heading:** The hidden cost of a fork  
**Subheading:** Trace a hybrid review from the first safety check to the final receipt.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 28`
- **Highlight:** Trace secondary calls
- **Highlight:** Block before dispatch
- **Highlight:** Share a path-free receipt

**Spoken Narration:**
> A teammate asks for a second opinion on six lines of retry logic. Your current conversation also includes a production incident and a customer report. Forking that conversation could carry the entire history into the review. Start by separating the question from the thread. Save only the function you need, then check which services could see it before giving any model the job.

---

## Scene 2 · `02-prompt_vs_tool` (`prompt_vs_tool` — Rehearse with a diff)

**Heading:** Rehearse with a diff  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Review this retry loop using only the snippet I selected.”
- **Automated Step:** ✓ privacy explain · map routes
- **Automated Step:** ✓ privacy simulate · scan the diff
- **Automated Step:** ✓ privacy validate · enforce policy

**Spoken Narration:**
> Run privacy simulate against a saved diff with the input file option. The file option by itself selects a profile instead. Layer A scans locally and reports what the configured data loss prevention rule would do. This is a zero echo test. You can see a detection without printing the secret value. Try a synthetic match first, then clean your actual snippet and scan it again.

---

## Scene 3 · `03-terminal` (`terminal` — Follow the secondary calls)

**Heading:** Follow the secondary calls  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Command:** `agy-bridge privacy explain --file profiles/swarm-hybrid.json --include-search`
- **Terminal Output:**
  ```text
  Check primary and fallback routes
  Auto mode · remote Flash safety checks
  Search · remote embeddings
  ```

**Spoken Narration:**
> Now run privacy explain on the hybrid profile. It enumerates the configured primary and secondary data hops completely offline. Follow the fallback as closely as the first choice. Auto mode can send a safety check to remote Flash even when the main answer comes from a local model. Include search explicitly to reveal the remote embedding request. Your question can leave the machine before retrieval returns a single line.

---

## Scene 4 · `04-comparison` (`comparison` — Read six trust fields)

**Heading:** Read six trust fields  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Columns:** Question | Evidence
  - Location · Where and how? · execution_location · transport
  - Trust · Eligible or verified? · eligibility · attestation
  - Policy · What may leave? · data_policy · routing
  - NEAR AI · Evidence only · overall: unverified

**Spoken Narration:**
> Read the report in pairs. Execution location and transport tell you where the request runs and how it gets there. Eligibility and attestation separate a provider's classification from independently verified evidence. Data policy and routing describe handling and destination choices. For NEAR AI trusted execution environments, the overall result remains unverified. Treat collected evidence as evidence only until upstream verification contracts are published.

---

## Scene 5 · `05-trust_boundary` (`trust_boundary` — Build a clean request)

**Heading:** Build a clean request  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **✓ Single turn:** agy-bridge pro exec --fresh-context --prompt 'Review retries'
- **⚠ Selected input:** --context-file snippet.py --strict-dlp
- **⚠ Receipt:** --delegation-receipt --out audit.md

**Spoken Narration:**
> Make privacy validate a prerequisite for execution. Require zero external hops for restricted work and stop on a failed check. For an approved remote review, give pro exec a focused question and select the model. Fresh context starts a single turn without inherited history. The context file supplies the selected code. Strict scanning blocks detected secrets before dispatch. Keep in mind that a clean scan cannot decide whether the code is confidential.

---

## Scene 6 · `06-outro` (`outro` — What proves the handoff?)

**Heading:** What proves the handoff?  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Takeaway:** Trace secondary calls
- **Takeaway:** Block before dispatch
- **Takeaway:** Receipt vs. path-bearing ack.py tiny-ack
- **Next Episode:** 29 · Validate the team
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC, NEAR AI, or other third-party providers.

**Spoken Narration:**
> Write the answer to the output file and request a delegation receipt. That minimal receipt uses SHA-256 fingerprints and leaves out paths, branch names, worktrees and prompt text. A tiny acknowledgment from the ack module can include a path, so check which record you're forwarding. Give your teammate the receipt and keep the answer under the same access controls as the original snippet.

---
