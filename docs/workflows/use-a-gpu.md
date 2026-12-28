# Find a GPU that fits your model

Estimate memory requirements before renting hardware. Run a short inference job on Colab or serve an open model to an Antigravity session and measure whether it can replace a hosted route.

**Before you start** — Have Google Antigravity installed, Python 3.10+ and the bridge. Local sizing needs no API key or server. Remote jobs require an authorized compute account. Serving locally requires a compatible inference server.

## Estimate memory before downloading weights

```bash
agy-bridge local-model silicon
```

Check what the bridge detects about your machine. Leave room for the editor and operating system when comparing available memory with a model estimate.

```bash
agy-bridge colab fit Qwen/Qwen2.5-1.5B-Instruct --context 4096 --explain
```

Compare the hardware recommendations at your intended context length. Repeat with a longer context if you plan to review large patches. Attention cache memory grows with input length, so fitting the weights alone tells you little about a long conversation.

## Run one prompt on Google Colab

Run `agy-bridge colab setup --cli` to see the CLI requirements and follow the account setup guidance. Use `agy-bridge colab status` to check which integrations are available.

Run `agy-bridge colab list-hf` to browse public Hugging Face models. This contacts the Hub. Check license terms and access restrictions before choosing a checkpoint.

```bash
agy-bridge colab script-hf Qwen/Qwen2.5-1.5B-Instruct --output trial.py
```

Read the generated script before running it on a GPU notebook. Colab is a non-TEE destination. Use synthetic prompts and sanitized datasets only. Executing the script can consume compute credits. Confirm the notebook returns generated text and record the runtime type.

## Serve the model for interactive use

```bash
agy-bridge colab serve Qwen/Qwen2.5-1.5B-Instruct --backend vllm
```

Inspect the generated serving script and its authentication instructions. Running a tunnel exposes a network endpoint. Keep its temporary credential out of chat and logs. Follow the generated connection instructions once the server reports readiness.

In Antigravity ask “Write a Python assertion that a sorted list starts with its minimum element.” Check for the request in the serving logs. Try the assertion on an empty list to see whether the model considered edge cases.

Use `agy-bridge colab hosted --action sessions` to inspect hosted sessions before disconnecting. Closing an editor can leave compute running.

## Choose a longer-term home

For a portable notebook inspect `agy-bridge kaggle bundle --help`. For an IAM-protected service see `agy-bridge cloudrun --help`. Both send workloads outside your machine and require a separate cost and data review.

Use `agy-bridge colab shrink-hf Qwen/Qwen2.5-1.5B-Instruct` to prepare a smaller export following the [shrinking guide](../guides/llm-shrinking.md). Serve the result and use `agy-bridge graduate run --help` to identify the required model, URL and evaluation suite. Compare pass rate and latency against the original before changing defaults.

**Undo / Reset** — Close Antigravity, stop the tunnel and server, disconnect the GPU runtime and confirm resource shutdown in the provider console.
