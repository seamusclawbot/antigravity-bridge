# Episode 20 · Browse Hugging Face & Run Any Model on a Colab GPU

Antigravity Bridge v2.1.0 · UC02.2 & UC02.7

## What This Episode Teaches

Developers don't need to memorize CLI flags, tunnel commands, or GPU memory math to try a newly released Hugging Face model inside Antigravity. Eligible Google AI Pro and Ultra subscribers already receive a monthly allowance of free Google Colab GPU compute units. With Antigravity Bridge, you browse Hugging Face right from Antigravity, pick a model, and launch it on a fitting Colab GPU with one plain-English prompt.

## User Prompts (What You Actually Type)

1. **Browse Hugging Face:**
   > "Show me popular Qwen models on Hugging Face."
2. **Launch on the Right Colab GPU:**
   > "Run `Qwen/Qwen2.5-7B-Instruct` on the Colab GPU that fits it best."
3. **Wrap Up Cleanly:**
   > "Shut down the Colab server and close the GPU runtime."

## Behind the Scenes (Handled Automatically — Optional Context)

- `agy-bridge colab list-hf` queries Hugging Face Hub's public `/api/models` catalog and maps parameter sizes to suggested Colab GPUs (`T4`, `L4`, `A100`).
- `agy-bridge colab fit` checks VRAM + KV cache requirements against Colab GPU profiles before allocating a GPU.
- `agy-bridge colab serve` generates a reproducible Colab serving script (`llama-server` or `vLLM`), creates an ephemeral bearer token (`COLAB_SERVE_TOKEN`), starts a `cloudflared` HTTPS tunnel, and sets a `--max-minutes` auto-shutdown timer (default 60 minutes).
- `agy-bridge local-model run` connects Antigravity CLI, IDE, or Desktop App through local loopback `GatewayProxy` and syncs positive context budgets in `settings.json` and `jetski_state.pbtxt`.

## Trust & Compute-Unit Boundaries

- **Google Colab is an external, non-TEE cloud GPU.** Use only public or sanitized code—never send confidential code, API keys, or secrets.
- **Explicit runtime teardown:** Stopping the serving process does not always delete the Colab VM; verify no active runtime remains so monthly Colab compute units are preserved.
- **Usage tracking:** `GatewayProxy` logs tokens locally (`cost_usd = 0.0` unless the model matches NEAR AI's catalog); Colab GPU compute-unit usage is tracked in Google Colab.
