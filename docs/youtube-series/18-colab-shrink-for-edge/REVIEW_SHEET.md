# Episode 18 Review Sheet — Shrink an LLM for Your Mac or Edge Computer

> **Subtitle:** Quantize Hugging Face models on Colab with imatrix GGUF and MLX  
> **Scenes:** 6 · **Spoken Words:** ~350 · **Est. Runtime:** ~2.3 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-hook` (`title` — Big Models, Small Hardware)

**Heading:** Shrink Models for Mac & 8 GB Edge PCs  
**Subheading:** Borrow a Colab GPU for minutes to build compact imatrix GGUF and MLX models.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 18 · MODEL SHRINKING WORKSHOP`
- **Highlight:** Quantize on Colab with imatrix GGUF
- **Highlight:** Target Apple Silicon & 8 GB edge PCs
- **Highlight:** Run offline inside Antigravity

**Spoken Narration:**
> A full 16-bit language model is often too large for an eight-gigabyte edge computer and leaves little memory headroom on a laptop. With Antigravity Bridge, you can borrow a Colab GPU for just a few minutes to quantize a Hugging Face model with an importance matrix, benchmark every size tier against your RAM budget, and run the winner offline inside Antigravity on Apple Silicon or a compact Linux mini-PC.

---

## Scene 2 · `02-quant-comparison` (`comparison` — How Quantization & imatrix Work)

**Heading:** Precision Tiers at a Glance (1.5B Model)  
**Subheading:** Lower bits shrink RAM fast—imatrix protects the weights that matter most.

**On-Screen Copy & Visuals:**
- **Columns:** Model Size | Best Use Case
  - FP16 (16-bit) · ~2.9 GiB · Cloud GPU baseline & calibration source
  - Q8_0 (8-bit) · ~1.5 GiB · Near-lossless quality on roomy Macs
  - Q4_K_M (4-bit) · ~0.9 GiB · Sweet spot for Apple Silicon & 8 GB edge
  - Q3_K_S / Q2_K · ~0.5–0.7 GiB · Ultra-tight RAM—use imatrix calibration

**Spoken Narration:**
> Quantization rounds 16-bit model weights into smaller integer buckets so they need far less memory. Dropping from FP16 to Q4_K_M shrinks a 1.5-billion-parameter model from roughly 2.9 gibibytes down to under one gibibyte. Below four bits, naive rounding can degrade answers, so an importance matrix—imatrix—runs sample text through the model first, spots which weights fire hardest, and protects them carefully during compression.

---

## Scene 3 · `03-shrink-prompt` (`prompt_vs_tool` — One Prompt Builds & Benchmarks Tiers)

**Heading:** Build & Benchmark Tiers in One Prompt  
**Subheading:** Ask for the target RAM budget—the bridge generates the full workshop script.

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Shrink Qwen2.5-1.5B-Instruct to fit under 2 GB for my Mac and edge mini-PC.”
- **Automated Step:** ✓ Generates a shrink-hf script using prebuilt llama.cpp binaries
- **Automated Step:** ✓ Exports FP16 GGUF and computes imatrix calibration weights
- **Automated Step:** ✓ Quantizes each tier and checks estimated RAM against 2 GiB
- **Automated Step:** ✓ Emits a JSON benchmark report plus Apple Silicon MLX steps
- **Automated Step:** ✓ Prints copy-paste local server and Antigravity commands

**Spoken Narration:**
> To build and compare those tiers, just tell Antigravity, Shrink Qwen2.5-1.5B-Instruct to fit under 2 GB for my Mac and edge mini-PC. You do not have to remember any command-line flags. Antigravity Bridge creates a Colab script that fetches prebuilt llama.cpp tools, computes imatrix calibration weights, checks each tier against your budget, and prints ready-to-run local commands.

---

## Scene 4 · `04-run-locally` (`terminal` — Download & Connect Locally)

**Heading:** Connect Antigravity to Your Shrunk Model  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Connect Antigravity to the shrunk model running on my local server.”
- **Command:** `agy-bridge connect llama-server --url http://192.168.12.113:8080/v1 --allow-lan`
- **Terminal Output:**
  ```text
  # On your Mac or edge box:
  $ llama-server -m Qwen2.5-1.5B-Instruct-Q4_K_M.gguf -c 4096 --port 8080
  
  # Connected via Antigravity Bridge:
    Target: cli | Context synced: 4096 | Upstream: LAN llama-server
    Local usage ledger tracks tokens with $0 API cost.
  ```
- **Callout:** Zero API fees once downloaded—see docs/LLM_SHRINKING_GUIDE.md for details.

**Spoken Narration:**
> After downloading your GGUF file and starting llama-server on your Mac or mini-PC, you just tell Antigravity, Connect Antigravity to the shrunk model running on my local server. Behind the scenes, Antigravity Bridge wires up the local server preset, syncs your context budget automatically, and tracks token usage at zero API cost.

---

## Scene 5 · `05-trust-and-hygiene` (`trust_boundary` — Edge Shrinking Habits)

**Heading:** Isolated Shrinking & Edge Habits  
**Subheading:** Colab runs your compression job in an isolated ephemeral VM—grab your GGUF and verify edge behavior.

**On-Screen Copy & Visuals:**
- **✓ Dedicated, isolated ephemeral GPU:** Your own dedicated GPU runs your own model—no shared vendor LLM API sees your prompts, and the VM is wiped and disposed of on teardown.
- **⚠ Keep ultra-sensitive secrets local:** Because Google Cloud still hosts the VM (unlike a hardware-attested TEE), keep private keys and regulated secrets off Colab.
- **⚠ Download before teardown:** Colab disk storage is ephemeral—copy your winning GGUF off before closing the runtime.
- **✓ Test counterfactual pairs locally:** Check flip-and-hold prompts on your Mac or LAN server to verify quality after quantization.

**Spoken Narration:**
> Shrinking runs on your own dedicated, isolated Colab GPU that is wiped and disposed of when the session ends—nothing like sending data to a shared vendor LLM API. Still, keep private keys and regulated secrets local since Google Cloud hosts the VM. Download your GGUF before teardown, test counterfactual prompt pairs for quality drift, and use allow-lan only on trusted networks.

---

## Scene 6 · `06-outro` (`outro` — Recap)

**Heading:** Cloud-Shrunk, Local-First  
**Subheading:** Compress once on Colab and run offline on Mac or edge hardware.

**On-Screen Copy & Visuals:**
- **Takeaway:** Use imatrix calibration to protect quality in 4-bit and 3-bit GGUFs
- **Takeaway:** Benchmark every quant tier against your target RAM budget before downloading
- **Takeaway:** Connect your local or LAN llama-server directly back into Antigravity
- **Next Episode:** Episode 19 · Fine-Tune an LLM with LoRA and Sanitized Data
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC or NEAR AI.

**Spoken Narration:**
> With importance-matrix quantization and Antigravity Bridge, you can turn a Colab T4 session into a compact, offline model sized for your Mac or eight-gigabyte mini-PC. Next time, we will see how to validate a sanitized JSONL dataset locally and run guided LoRA fine-tuning on Colab before exporting to GGUF.

---
