# Episode 17 Review Sheet — Will This Hugging Face Model Fit? (Fit & Mode A)

> **Subtitle:** Check VRAM before spending GPU units, then run a quick Mode A smoke test  
> **Scenes:** 6 · **Spoken Words:** ~374 · **Est. Runtime:** ~2.5 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-hook` (`title` — Size Before You Spin Up a GPU)

**Heading:** Check VRAM Fit Before You Boot a GPU  
**Subheading:** Estimate memory locally for free, then run a bounded Mode A test on Colab.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 17 · HARDWARE FIT & MODE A`
- **Highlight:** Browse Hugging Face from Antigravity
- **Highlight:** Estimate weights + KV cache locally
- **Highlight:** Run a fast Mode A tool-call smoke test

**Spoken Narration:**
> Nothing wastes monthly Colab compute units faster than downloading a multi-gigabyte model only to hit an out-of-memory crash. Before you allocate a cloud GPU, Antigravity Bridge lets you browse Hugging Face right from your workspace, calculate exact weight and KV-cache memory locally without downloading a single weight file, and then run a quick, bounded Mode A smoke test on Colab to verify real speed and tool calling.

---

## Scene 2 · `02-fit-advisor` (`terminal` — Check VRAM Fit Locally)

**Heading:** Check VRAM Fit Before Booting  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Check if Qwen2.5-7B-Instruct fits on a Colab T4, my Mac, or an edge box.”
- **Command:** `agy-bridge colab fit Qwen/Qwen2.5-7B-Instruct --context 16384`
- **Terminal Output:**
  ```text
  Architecture : Qwen2ForCausalLM | ~7.62B params | KV(16k): ~0.88 GiB
  Target         Budget  Verdict  Best Quant  Est. Total
  -----------------------------------------------------------------
  colab-t4      14.5 GiB GO       Q8_0         9.14 GiB
  colab-l4      22.0 GiB GO       FP16        16.48 GiB
  apple-silicon 16.8 GiB TIGHT    FP16        16.48 GiB
  m90n-edge      2.5 GiB NO-GO    -            exceeds (needs >3.5 GiB)
  ```
- **Callout:** Fetches only config.json—zero weights downloaded and zero GPU compute units spent.

**Spoken Narration:**
> First, browse open models with list-hf or ask Antigravity whether a specific Hugging Face repo fits your hardware. Behind the scenes, the fit advisor fetches only the model's lightweight config JSON, computes weight sizes across quantization tiers plus the KV cache at your target context length, and prints clear GO, TIGHT, or NO-GO verdicts across Colab GPUs, Apple Silicon, and an eight-gigabyte edge box—all before spending a single GPU unit.

---

## Scene 3 · `03-mode-a-prompt` (`prompt_vs_tool` — Run a Mode A Smoke Test)

**Heading:** Test Speed & Tool Calls in Mode A  
**Subheading:** Ask for a quick smoke test—the bridge writes a bounded runner for you.

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Run a 4-bit Colab T4 smoke test on Qwen2.5-1.5B-Instruct and check tool calling.”
- **Automated Step:** ✓ Generates a self-contained Mode A runner script locally
- **Automated Step:** ✓ Loads 4-bit weights with a bounded output token limit
- **Automated Step:** ✓ Runs a structured JSON tool-call compatibility probe
- **Automated Step:** ✓ Prints peak VRAM, throughput, and pass/fail JSON metrics
- **Automated Step:** ✓ Releases CUDA memory cleanly when the one-off check ends

**Spoken Narration:**
> Once you know a model fits, ask for a one-off Mode A test. Just type, Run a 4-bit Colab T4 smoke test on Qwen2.5-1.5B-Instruct and check tool calling. Antigravity Bridge generates a self-contained runner that loads 4-bit weights with a bounded output token limit, runs a structured JSON tool-call probe, prints peak VRAM and tokens per second, and frees CUDA memory as soon as the test finishes.

---

## Scene 4 · `04-under-the-hood` (`architecture` — Behind the Scenes)

**Heading:** Behind the Scenes (Optional Peek)  
**Subheading:** Local sizing precedes a short, bounded remote evaluation.

**On-Screen Copy & Visuals:**
- **Flow:** **Antigravity** (Plain-English sizing & test prompt) → **Antigravity Bridge** (list-hf · fit · script-hf generator) → **Google Colab GPU** (One-off Mode A run + JSON metrics)
- **Caption:** Browse repos with list-hf, size locally for free with fit, then verify on GPU only when needed.

**Spoken Narration:**
> Under the hood, the workflow splits into local discovery and remote execution. Antigravity Bridge browses Hugging Face with list-hf, runs the math locally with fit, and generates the Mode A script with script-hf. Only that short test script runs on the Colab GPU, returning structured JSON metrics before the session closes.

---

## Scene 5 · `05-trust-and-hygiene` (`trust_boundary` — Smart Sizing & Compute Habits)

**Heading:** Isolated GPUs & Smart Sizing Habits  
**Subheading:** Dedicated ephemeral GPUs keep your test weights isolated, with a few practical habits.

**On-Screen Copy & Visuals:**
- **✓ Dedicated, isolated ephemeral GPU:** Your own dedicated GPU runs your own model—no shared vendor LLM API sees your prompts, and the VM is wiped and disposed of on teardown.
- **⚠ Keep ultra-sensitive secrets local:** Because Google Cloud still hosts the VM (unlike a hardware-attested TEE), keep private keys and regulated secrets off Colab.
- **⚠ Allow generous download timeouts:** Initial weight downloads can stay quiet; use 180s+ timeouts and remember fit numbers are estimates.
- **✓ Mode A ends cleanly after testing:** Disconnect and release the Colab runtime once your JSON metrics are saved.

**Spoken Narration:**
> Colab runs your Mode A test on a dedicated, isolated GPU that is wiped and disposed of before reuse, so you are never sharing an inference API with other tenants. Just keep private keys and regulated secrets local since Google Cloud hosts the VM. Remember that fit numbers are estimates rather than guarantees, give first-time weight downloads generous timeouts, and disconnect the runtime once metrics return.

---

## Scene 6 · `06-outro` (`outro` — Recap)

**Heading:** Size First, Test Fast, Spend Less  
**Subheading:** Check VRAM locally and run bounded Mode A probes before heavy work.

**On-Screen Copy & Visuals:**
- **Takeaway:** Browse Hugging Face and check weight plus KV-cache fit locally for free
- **Takeaway:** Run bounded Mode A smoke tests to measure real VRAM and tool calling
- **Takeaway:** Disconnect Colab runtimes as soon as the test metrics return
- **Next Episode:** Episode 18 · Shrink an LLM for Your Mac or Edge Computer
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC or NEAR AI.

**Spoken Narration:**
> Checking fit locally turns guesswork into clear numbers before you ever touch a cloud GPU, and Mode A confirms real throughput and tool calling in minutes. Next time, we will use a Colab GPU to shrink and quantize a Hugging Face model so it runs offline on your Mac or eight-gigabyte edge computer.

---
