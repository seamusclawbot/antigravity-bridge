# Episode 33 Review Sheet — PyPI, Provenance & Nemotron 3.5 in v2.8.2–v2.8.5

> **Subtitle:** PyPI agy-bridge install, SHA-pinned Actions, PEP 740 and SLSA provenance, live Nemotron 3.5 NIM routes, ledger TTFT stats, and fail-closed SEV-SNP checks.  
> **Scenes:** 6 · **Spoken Words:** ~355 · **Est. Runtime:** ~2.4 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-title` (`title` — Install cleanly, verify everything)

**Heading:** Install cleanly, verify everything  
**Subheading:** v2.8.2–v2.8.5  ·  PyPI agy-bridge  ·  dependencies = []

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 33`
- **Highlight:** Install from PyPI
- **Highlight:** Verify provenance
- **Highlight:** Run Nemotron 3.5

**Spoken Narration:**
> When you install an open-source tool from PyPI, you should not have to guess how it was built or whether it was tampered with. Across v2.8.2 through v2.8.5, Antigravity Bridge ships as agy-bridge on PyPI, verifies release provenance, refreshes NVIDIA NIM routes to Nemotron 3.5, and polishes local diagnostics—while staying Python 3.10+ standard library only.

---

## Scene 2 · `02-prompt_vs_tool` (`prompt_vs_tool` — Dogfooding polish in v2.8.2)

**Heading:** Dogfooding polish in v2.8.2  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Are my local latency stats, silicon checks, and SEV-SNP evidence honest?”
- **Automated Step:** ✓ local-model silicon · Linux-only /dev/accel & /sys/class/accel
- **Automated Step:** ✓ ledger --window 7d · TTFT p50/p95 & aligned ANSI tables
- **Automated Step:** ✓ attestation/evidence.py · fail-closed AMD SEV-SNP detection

**Spoken Narration:**
> Start with v2.8.2. Offline silicon detection now checks real Linux accelerator device paths instead of guessing Intel NPU from x86, so macOS and Windows return false. The ledger tracks time to first token with nearest-rank p50 and p95 summaries and aligned ANSI tables. And AMD SEV-SNP detection fails closed: bare hints without quote or report bytes never count as present, keeping overall unverified.

---

## Scene 3 · `03-terminal` (`terminal` — Live Nemotron 3.5 routes in v2.8.3)

**Heading:** Live Nemotron 3.5 routes in v2.8.3  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Command:** `agy-bridge eval qualify --candidates nearai:deepseek-ai/DeepSeek-V4.1-Flash-1017,nim:nvidia/nemotron-3.5-super-vl-120b-a12b --task-class agentic --json`
- **Terminal Output:**
  ```text
  profiles/nim.json · 11 shipped profiles · 6 virtual routers
  nim/nemotron-super -> nvidia/nemotron-3.5-super-vl-120b-a12b
  nim/nemotron-lightning -> nvidia/nemotron-3.5-lightning-30b-a3b
  chat HTTP 200 · tool calling HTTP 200 (tool_calls=['ping'])
  ```
- **Callout:** External non-TEE · ~40 RPM · unknown trial pricing · no tee_required fallback

**Spoken Narration:**
> In v2.8.3, retired HTTP 410 Gone models in the NVIDIA NIM profile are replaced with live-verified Nemotron 3.5 routes. nemotron-super maps to the 120B super model with vision and tool calling, falling back to the 30B lightning model. Both stay strictly external, non-TEE prototyping routes at roughly 40 RPM with unknown trial pricing, and they never accept tee_required fallback traffic.

---

## Scene 4 · `04-comparison` (`comparison` — PyPI agy-bridge & OIDC releases)

**Heading:** PyPI agy-bridge & OIDC releases  
**Subheading:** v2.8.4–v2.8.5 · Clean install, zero core dependencies

**On-Screen Copy & Visuals:**
- **Columns:** Release change | Detail
  - PyPI name · pip install agy-bridge · Avoids collision · import agy_bridge unchanged
  - Core deps · dependencies = [] · Optional extras isolated (verifiers, e2ee, sdk, adk, dev)
  - OIDC publish · environment: pypi · Locked exclusively to v* release tags
  - Release zip · bridge-council-v2.8.5.zip · SHA256SUMS.txt verified across jobs
  - Build tools · --no-isolation · Pinned pip, build, twine, setuptools, wheel
  - Actions · 17 uses: pinned to SHAs · Selected-actions allowlist + Dependabot

**Spoken Narration:**
> Versions v2.8.4 and v2.8.5 lock down packaging and release automation. The PyPI distribution is named agy-bridge to avoid a collision, keeping the agy_bridge import package unchanged and dependencies empty. OIDC Trusted Publishing runs from a pypi environment restricted to release tags. Build tools are pinned with --no-isolation, SHA256SUMS.txt is checked across jobs, and all 17 GitHub Actions references are pinned to full commit SHAs with Dependabot active.

---

## Scene 5 · `05-trust_boundary` (`trust_boundary` — Verify provenance before you trust)

**Heading:** Verify provenance before you trust  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **✓ PyPI PEP 740 provenance:** "environment": "pypi" · release.yml · wheel & sdist
- **✓ SLSA v1 attestation:** gh attestation verify bridge-council-v2.8.5.zip
- **⚠ NEAR AI · overall: unverified:** Pending upstream chained model-to-Gateway proof & SEV-SNP verifier
- **⚠ NVIDIA NIM · prototyping only:** External non-TEE · sanitized inputs · use --dlp redact

**Spoken Narration:**
> Every v2.8.5 artifact carries verifiable build provenance. PyPI publishes PEP 740 bundles tied to the pypi environment and release workflow for both wheel and sdist. The Bridge Council zip passes SLSA v1 verification through gh attestation verify. What remains unverified stays clearly labeled: NEAR AI awaits upstream chained proof and an AMD SEV-SNP verifier contract, and NVIDIA NIM stays non-TEE prototyping only.

---

## Scene 6 · `06-outro` (`outro` — Install and verify locally)

**Heading:** Install and verify locally  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Takeaway:** Install agy-bridge with zero core deps
- **Takeaway:** Verify PEP 740, SHA256SUMS, and SLSA
- **Takeaway:** Keep NIM strictly non-TEE prototyping
- **Next Episode:** pip install agy-bridge → agy-bridge --version → gh attestation verify
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC, NEAR AI, or other third-party providers.

**Spoken Narration:**
> Install agy-bridge from PyPI, confirm the version matches the release tag, and check PEP 740, SHA256SUMS.txt, and SLSA attestations before deploying to a team. Run Nemotron 3.5 for fast, sanitized prototyping while keeping confidential work behind TEE routes. Full commands and release notes live in the GitHub repository.

---
