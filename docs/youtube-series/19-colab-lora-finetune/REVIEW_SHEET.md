# Episode 19 Review Sheet — Fine-Tune an LLM with LoRA and Sanitized Data

> **Subtitle:** Validate datasets locally for secrets, train a LoRA adapter, and export GGUF  
> **Scenes:** 6 · **Spoken Words:** ~354 · **Est. Runtime:** ~2.4 min (`~150 wpm`)  
> **Approval Gate:** Review on-screen copy and narration below before running `synthesize_tts.py` or `remotion render`.

---

## Scene 1 · `01-hook` (`title` — Teach a Small Model Your Format)

**Heading:** Guided LoRA Fine-Tuning With Safety First  
**Subheading:** Scan datasets locally for secrets, train a lightweight adapter on Colab, and export GGUF.

**On-Screen Copy & Visuals:**
- **Badge:** `EPISODE 19 · GUIDED LORA FINE-TUNING`
- **Highlight:** Local secret & schema gate first
- **Highlight:** Train lightweight LoRA on Colab
- **Highlight:** Compare Base vs. Fine-Tuned vs. GGUF

**Spoken Narration:**
> Sometimes a compact model fits your laptop or edge RAM budget, yet still misses your strict JSON output schema or domain phrasing. LoRA fine-tuning adapts the model quickly on Colab by training small adapter layers instead of every weight. Before any training file ever leaves your machine, Antigravity Bridge runs a local schema and secret scan to help keep sensitive data off external cloud GPUs.

---

## Scene 2 · `02-validate-locally` (`terminal` — Local Secret & Schema Gate)

**Heading:** Validate Your Dataset Locally First  
**Subheading:** 

**On-Screen Copy & Visuals:**
- **Hero Prompt:** “Check my training dataset locally for format errors and accidental secrets.”
- **Command:** `agy-bridge colab finetune-hf --validate-dataset dataset.jsonl --validate-only`
- **Terminal Output:**
  ```text
  Dataset validation (dataset.jsonl): VALID (60/60 valid records; chatml=60, alpaca=0)
    Schema check : passed (ChatML / Alpaca formats supported)
    Secret scan  : 0 credential or private-key patterns matched
    Next step    : stage sanitized file at /content/dataset.jsonl on Colab
  ```
- **Callout:** Automated secret scans help catch slips—always review public training data yourself too.

**Spoken Narration:**
> Start by validating your training JSONL file locally. Just ask Antigravity, Check my training dataset locally for format errors and accidental secrets. Antigravity Bridge verifies ChatML or Alpaca formatting and scans every record for common API keys and private-key patterns before anything is staged for Colab. Automated scans help catch accidental slips, so always review your dataset yourself as well.

---

## Scene 3 · `03-lora-prompt` (`prompt_vs_tool` — Prepare LoRA Training in One Prompt)

**Heading:** Generate Your LoRA Training Run  
**Subheading:** Ask for LoRA fine-tuning—the bridge wires safe defaults and side-by-side eval.

**On-Screen Copy & Visuals:**
- **On-Screen Prompt:** “Fine-tune Qwen2.5-1.5B-Instruct on my sanitized dataset with LoRA and export a compact GGUF.”
- **Automated Step:** ✓ Re-validates JSONL schema and secret hygiene locally first
- **Automated Step:** ✓ Builds a PEFT and TRL trainer script with T4-safe fp16 precision
- **Automated Step:** ✓ Applies clear LoRA defaults: rank 16, alpha 32, 3 epochs
- **Automated Step:** ✓ Runs a side-by-side Base vs. Fine-Tuned prompt evaluation
- **Automated Step:** ✓ Merges the adapter and prepares quantized Q4_K_M GGUF export

**Spoken Narration:**
> Once your dataset passes validation, just type, Fine-tune Qwen2.5-1.5B-Instruct on my sanitized dataset with LoRA and export a compact GGUF. Antigravity Bridge re-checks the file locally, generates a PEFT and TRL training script with T4-safe precision, sets clear LoRA defaults, runs a Base versus Fine-Tuned check, and prepares your GGUF export.

---

## Scene 4 · `04-under-the-hood` (`architecture` — Behind the Scenes)

**Heading:** Behind the Scenes (Optional Peek)  
**Subheading:** Local validation guards the boundary before Colab trains the adapter.

**On-Screen Copy & Visuals:**
- **Flow:** **Antigravity** (Public / synthetic JSONL dataset) → **Antigravity Bridge** (Local secret & schema gate + script) → **Google Colab GPU** (LoRA train · Base vs. Tuned eval · GGUF)
- **Caption:** Local validation runs first; only your reviewed file is staged at /content/dataset.jsonl on Colab.

**Spoken Narration:**
> Here is how the safety boundary works behind the scenes. Your sanitized JSONL stays on your machine while Antigravity Bridge validates record schemas and secret patterns locally. Only after validation passes do you stage the reviewed file at /content/dataset.jsonl in Colab, where the GPU trains the LoRA adapter, compares Base against Fine-Tuned replies, and merges your export.

---

## Scene 5 · `05-trust-and-hygiene` (`trust_boundary` — Safe Fine-Tuning Habits)

**Heading:** Isolated LoRA Runs & Quality Checks  
**Subheading:** Colab trains your adapter on a dedicated ephemeral GPU—pair that isolation with local secret checks.

**On-Screen Copy & Visuals:**
- **✓ Dedicated, isolated ephemeral GPU:** Your own dedicated GPU runs your own model—no shared vendor LLM API sees your prompts, and the VM is wiped and disposed of on teardown.
- **⚠ Keep ultra-sensitive secrets local:** Because Google Cloud still hosts the VM (unlike a hardware-attested TEE), keep private keys and regulated secrets off Colab.
- **⚠ Watch for small-data overfitting:** Loss near zero on ~50 rows signals memorization—use 200+ varied pairs or a lower learning rate.
- **✓ Compare Base vs. Tuned & save:** Test held-out prompts across Base, Fine-Tuned, and GGUF, download your export, and close the runtime.

**Spoken Narration:**
> Training on Colab runs on your own dedicated, isolated GPU that is wiped and disposed of before reuse, giving you far stronger isolation than sending examples to a shared vendor LLM API. Even so, keep private keys and regulated secrets local since Google Cloud hosts the VM. Watch for overfitting when loss nears zero on ~50 rows, compare Base against Fine-Tuned and GGUF replies, and save your export before closing.

---

## Scene 6 · `06-outro` (`outro` — Recap)

**Heading:** Tailored Models Without Secret Leaks  
**Subheading:** Validate locally, train LoRA cleanly on Colab, and evaluate every export.

**On-Screen Copy & Visuals:**
- **Takeaway:** Always run local schema and secret checks before staging training data
- **Takeaway:** Use Base vs. Fine-Tuned vs. GGUF checks to catch small-dataset overfitting
- **Takeaway:** Save your merged GGUF artifact and disconnect Colab when training completes
- **Next Episode:** Episode 20 · Use Colab GPUs for AI, PyTorch & Scientific Computing
- **Disclaimer:** Independent MIT community project. Unaffiliated with Google LLC or NEAR AI.

**Spoken Narration:**
> That wraps up guided LoRA fine-tuning: validate your dataset locally first, train a lightweight adapter on Colab, and verify your merged GGUF on held-out examples before deploying. Next time, in Episode 20, we will check your Colab setup and run general PyTorch and Monte Carlo workloads on your monthly Colab GPUs.

---
