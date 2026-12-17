# Episode 13 Review Sheet — What Attestation and E2EE Actually Prove

> **Subtitle:** Follow one short reply from route evidence to encrypted transport.  
> **Scenes:** 6 · **Spoken Words:** ~368 · **Est. Runtime:** ~2.5 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-hook` (`title` — Where Did That Reply Come From?)

**Heading:** Where Did That Reply Come From?  
**Subheading:** Follow one short reply from route evidence to encrypted transport.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 13 · ATTESTATION & E2EE`
- **Highlight:** Inspect evidence
- **Highlight:** Check a signature
- **Highlight:** Test encryption

**Spoken Narration:**
> Ask a model to reply with just two letters, O K. You get the answer you expected. Now imagine someone asks you to prove that a particular machine produced those letters inside a protected enclave. What would you show them? Let's take a harmless prompt through three checks and see how much of that question each one can answer.

---

## Scene 2 · `02-terminal-attest-route-check` (`terminal` — Ask for Fresh Evidence)

**Heading:** Ask for Fresh Evidence  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Check this route and collect fresh evidence for the model.”
- **Command:** `agy-bridge attest-route-check Qwen/Qwen3.8-27B`
- **Terminal Output:**
  ```text
  agy-bridge attest-evidence Qwen/Qwen3.8-27B --verify-crypto --json
  # Current report summary
  overall: unverified
  ```
- **Callout:** Install the verifiers extra for optional cryptographic checks.

**Spoken Narration:**
> Start with a route check for the model you plan to use. Then collect evidence from the gateway and model. The bridge sends a fresh random challenge called a nonce. Think of it as asking someone to include a number you just picked in their response. Where available, the bridge also checks how the evidence ties back to the connection's TLS fingerprint.

---

## Scene 3 · `03-compare` (`comparison` — Read Each Check Separately)

**Heading:** Read Each Check Separately  
**Subheading:** --verify-crypto checks available artifacts individually.

**On-Screen Copy & Visuals:**
- **Columns:** Evidence | Question
  - Intel TDX · CPU quote · Does the quote pass its checks?
  - NVIDIA NRAS · GPU evidence · What does the GPU verifier report?
  - OHTTP · Signed material · Does the signature check pass?

**Spoken Narration:**
> With the optional verifiers installed, you can ask for cryptographic checks on available evidence. Look for the Intel quote, the NVIDIA graphics processor report, and the signature on the Oblivious HTTP material. Read the result beside each item. Seeing a quote in the report means the service returned something to examine. You still need to know which checks ran and what they established.

---

## Scene 4 · `04-terminal-verify-chat` (`terminal` — Check the Signature on One Chat)

**Heading:** Check the Signature on One Chat  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Ask for a short reply and check its signature.”
- **Command:** `agy-bridge verify-chat Qwen/Qwen3.8-27B --prompt 'Reply with OK.' --json`
- **Terminal Output:**
  ```text
  # Match the signature to the chat ID
  # Read hardware evidence separately
  ```
- **Callout:** A signed exchange alone cannot establish where inference ran.

**Spoken Narration:**
> Now send that short prompt. Verify chat makes a live request, so it can incur a charge. The bridge uses the chat identifier to retrieve the signature for that exchange. A valid signature links the exchange to a signer. To conclude that the signer represents the enclave you intended to reach, you'd need a complete chain connecting the key to that hardware.

---

## Scene 5 · `05-terminal-smoke-test` (`terminal` — Turn On Encrypted Transport)

**Heading:** Turn On Encrypted Transport  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Test encrypted inference through the proxy.”
- **Command:** `agy-bridge smoke-test --e2ee --e2ee-version 4 --models Qwen/Qwen3.8-27B`
- **Terminal Output:**
  ```text
  # Other examples with the e2ee extra
  agy-bridge pro exec --e2ee --budget balanced --prompt 'Reply with OK.'
  agy-bridge run private --e2ee --e2ee-version 3
  ```
- **Callout:** Avoid --direct because it bypasses the proxy.

**Spoken Narration:**
> End to end encryption is a separate choice. Install the encryption extra and keep the proxy enabled. Try a smoke test with version four, or select version three if your route supports it. You can also request encryption for a single specialist call or a private session. The private profile still checks attestation before launch, even when you request encryption.

---

## Scene 6 · `06-outro` (`outro` — What Can You Claim?)

**Heading:** What Can You Claim?  
**Subheading:** Keep the evidence report separate from the transport setting.

**On-Screen Copy & Visuals:**
- **Takeaway:** Attestation remains overall: unverified
- **Takeaway:** A valid signature ties an exchange to a signer
- **Takeaway:** E2EE v3 and v4 encrypt inference traffic
- **Next Episode:** Episode 14 · Analyze Screenshots, Search Code & Transcribe Audio
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC or NEAR AI.

**Spoken Narration:**
> You can describe which evidence arrived, which signatures checked out, and whether you used encrypted transport. Encryption protects the exchange in transit. It can't independently prove remote enclave execution. Until upstream verification contracts are published, attestation remains evidence only and the overall result stays unverified. Next time we'll use a screenshot, a code search, and a voice memo to document a bug.

---
