# LLM Shrinking, Quantization & Tailoring Guide

A practical, plain-English reference for sizing, shrinking, and fine-tuning Hugging Face language models on **Google Colab GPUs** so they run fast and offline on **Apple Silicon Macs** and constrained edge hardware like the **8 GB CPU-only Lenovo ThinkCentre M90n-1 Nano IoT (`m90n-edge`)**.

Every concept below maps directly to a runnable command in [`nearai_agy.py`](../nearai_agy.py).

> [!IMPORTANT]
> **Strict Privacy Boundary (TEE vs. Non-TEE):**
> Google Colab VMs are **not** hardware-attested Trusted Execution Environments (TEEs). Never send API keys, private credentials, or confidential/regulated code to Colab. Use **synthetic or sanitized datasets** for Colab shrinking and LoRA runs, and route confidential workloads to `nearai-private` (`--tee`).

---

## 1. Parameters & Precision: Why Models Need So Much RAM

An LLM is a collection of numbers called **parameters** (weights) organized into:
- **Embeddings & LM Head** (mapping tokens to vectors and back)
- **Attention layers** (deciding which earlier tokens matter)
- **MLP / Feed-Forward layers** (storing factual & reasoning patterns)

Memory for weights is roughly:
$$\text{Weight RAM (bytes)} \approx \text{Parameters} \times \text{Bytes per Parameter}$$

| Format | Bits / Weight | Bytes / Param | 1.5B Model Size | Best Used For |
| :--- | :---: | :---: | :---: | :--- |
| **`FP16` / `BF16`** | 16.0 | ~2.00 | ~2.88 GiB | Cloud GPU baseline & LoRA training |
| **`FP8`** | 8.0 | ~1.00 | ~1.44 GiB | Native Ada/Hopper GPUs (`L4`, `H100`) |
| **`Q8_0`** | 8.5 | ~1.06 | ~1.52 GiB | Near-lossless GGUF (~0.01 PPL delta) |
| **`Q4_K_M`** | 4.8 | ~0.60 | ~0.86 GiB | **Sweet spot** for Apple Silicon & `m90n-edge` |
| **`Q3_K_S`** | 3.5 | ~0.44 | ~0.63 GiB | Tight RAM budgets (use `imatrix`!) |
| **`Q2_K`** | 2.7 | ~0.34 | ~0.49 GiB | Ultra-compact edge (requires `imatrix`) |

### Check Fit Before Downloading Anything

```bash
./nearai_agy.py colab fit Qwen/Qwen2.5-1.5B-Instruct --context 4096 --explain
```

Focus on a specific target (e.g., the 8 GB Lenovo M90n-1 Nano IoT with a conservative 2.0–2.5 GiB LLM cap so Ubuntu, SQLite, and `pypowerwall-server` never starve):

```bash
./nearai_agy.py colab fit Qwen/Qwen2.5-1.5B-Instruct --target colab-t4,apple-silicon,m90n-edge --explain
```

---

## 2. KV Cache & Context Length

Weights are only part of RAM. As you chat, the model stores **Key (K)** and **Value (V)** tensors for every token in the conversation window (**KV Cache**) so it does not recompute past tokens:

$$\text{KV Cache (bytes)} = 2 \times \text{layers} \times \text{kv\_heads} \times \text{head\_dim} \times \text{context\_length} \times \text{bytes\_per\_elem}$$

- **Doubling context length doubles KV cache RAM.**
- Models with **Grouped-Query Attention (GQA)** (fewer KV heads than Q heads, e.g., Qwen2.5-1.5B has 2 KV heads vs. 12 Q heads) keep KV cache dramatically smaller than older Multi-Head Attention (MHA) models.
- On `m90n-edge`, prefer `-c 2048` (or `4096` for small 0.5B–1.5B models) to keep RAM predictable.

---

## 3. Quantization & Importance Matrices (`imatrix`)

**Quantization** rounds 16-bit floating-point weights into smaller integer buckets (8-bit, 4-bit, 3-bit, or 2-bit).

At `Q4_K_M`, naive quantization already preserves most quality. Below 4-bit (`Q3_K_S`, `Q2_K`), naive quantization treats every weight equally, which can damage critical outlier channels and cause gibberish output.

An **Importance Matrix (`imatrix`)** fixes this by:
1. Running a small, representative public calibration text through the FP16 GGUF (`llama-imatrix`).
2. Measuring which weights have the largest activations on real text.
3. Giving `llama-quantize --imatrix imatrix.dat` a map of which weights to protect most carefully when compressing to `Q3_K_S` or `Q2_K`.

### Run the Shrinking Workshop on Colab GPU

Generate a reproducible Colab script that downloads the HF model, builds `llama.cpp`, converts to FP16 GGUF, generates `imatrix.dat`, quantizes multiple tiers, benchmarks size/RAM/completions, and prints copy-paste local run commands:

```bash
./nearai_agy.py colab shrink-hf Qwen/Qwen2.5-1.5B-Instruct \
  --quants Q8_0,Q4_K_M,Q3_K_S,Q2_K \
  --target-budget-gb 2.0 \
  --mlx \
  --output /tmp/shrink_qwen.py
```

Execute on a Colab Tesla T4 GPU:

```bash
colab run --gpu T4 --timeout 600 /tmp/shrink_qwen.py
```

Inspect the structured `--- COLAB_SHRINK_REPORT_JSON ---` block for each tier's `size_mb`, `est_edge_ram_gib`, `fits_target_budget`, and `local_commands`.

---

## 4. LoRA Fine-Tuning & Cross-Peer Distillation

Sometimes a small 0.5B–3B model fits your edge RAM budget, but does not know your specific domain vocabulary or strict JSON output format (for example, an offline `OutageManagement` Local Outage Cockpit assistant).

**Distillation + LoRA** solves this in three steps:
1. **Synthesize a Sanitized Dataset (NEAR AI Teacher):** Use a larger model (`nearai-general --budget cheap` or `nearai-frontier`) to generate 30–200 clean, synthetic Q&A examples in ChatML (`{"messages": [...]}`) or Alpaca (`{"instruction": ..., "output": ...}`) JSONL format.
2. **Validate Schema & Secret Hygiene Locally:** Before anything touches Colab, validate the JSONL locally (this blocks accidental API keys or private keys from leaking to a non-TEE VM):
   ```bash
   ./nearai_agy.py colab finetune-hf Qwen/Qwen2.5-1.5B-Instruct \
     --validate-dataset ./dataset.jsonl \
     --lora-r 16 --lora-alpha 32 --epochs 3 --lr 2e-4 \
     --quant-gguf Q4_K_M \
     --output /tmp/finetune_qwen.py
   ```
3. **Train LoRA on Colab GPU, Merge & Quantize:**
   ```bash
   colab run --gpu T4 --timeout 600 /tmp/finetune_qwen.py
   ```

### Plain-English Guide to LoRA Hyperparameters

| Parameter | Typical Default | What It Controls | Watch Out For |
| :--- | :---: | :--- | :--- |
| **LoRA Rank (`r`)** | `8` or `16` | Capacity of the small low-rank adapter matrices added to attention/MLP layers | Too high (`64+`) on tiny datasets memorizes instead of generalizing |
| **LoRA Alpha (`alpha`)** | `2 × r` (`32`) | Scaling strength of adapter updates (`alpha / r` ratio) | Keeping `alpha = 2 * r` is a reliable default |
| **Learning Rate (`lr`)** | `2e-4` | Size of each gradient update step | If loss spikes or outputs repeat, lower to `1e-4` or `5e-5` |
| **Epochs** | `1–3` | Full passes through the dataset | Training loss dropping near `0.0` on `<50` rows signals **overfitting** |

Always compare the **Base** vs. **Fine-Tuned** vs. **Quantized GGUF** replies on a held-out prompt before deploying!

---

## 5. Running Your Shrunk Model Locally

### Apple Silicon Mac (`llama.cpp` Metal or `MLX`)

```bash
# GGUF with full Metal GPU offload (-ngl 99)
llama-cli -m ./Qwen2.5-1.5B-Instruct-Q4_K_M.gguf -ngl 99 -c 4096 -p "Explain KV cache simply."

# Or start a local OpenAI-compatible server (ready for Phase 13 Mode B!)
llama-server -m ./Qwen2.5-1.5B-Instruct-Q4_K_M.gguf -ngl 99 -c 4096 --host 127.0.0.1 --port 8080

# Optional native Apple Silicon MLX 4-bit conversion
python3 -m mlx_lm.convert --hf-path Qwen/Qwen2.5-1.5B-Instruct -q --q-bits 4 --mlx-path ./qwen-1.5b-mlx-4bit
python3 -m mlx_lm.generate --model ./qwen-1.5b-mlx-4bit --prompt "Explain KV cache simply."
```

### Lenovo ThinkCentre M90n-1 Nano IoT (`m90n-edge`, 8 GB RAM, CPU-only)

```bash
# Pin to 4 CPU threads and 2048 context to keep total RAM under 2.0 GiB
llama-cli -m ./Qwen2.5-1.5B-Instruct-Q4_K_M.gguf -t 4 -c 2048 -p "Battery is at 18% during an outage. What should I do?"

# Local OpenAI-compatible server for offline OutageManagement cockpit
llama-server -m ./Qwen2.5-1.5B-Instruct-Q4_K_M.gguf -t 4 -c 2048 --host 127.0.0.1 --port 8080
```

---

## 6. Colab Compute-Unit Hygiene Checklist

1. **Right-size the GPU:** Use `T4` for 0.5B–3B shrinking and LoRA runs; reserve `L4`/`A100` for 7B+ models.
2. **Use explicit timeouts:** Pass `--timeout 600` to `colab run` for download + build + quantization jobs so idle-output timeouts do not interrupt weight downloads.
3. **Pull artifacts & tear down:** Copy your winning `.gguf` locally and verify `colab status` reports no lingering active sessions so monthly Google AI Pro/Ultra compute units are never wasted.
