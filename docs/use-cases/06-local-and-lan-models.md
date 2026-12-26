# Local & LAN Development Servers · UC06

## Developer Problem & Why It Matters

A model already running on your laptop or a spare workstation can handle development tasks. Connect Antigravity to the server and match the client’s token limits to the loaded model.

> Look for `Local / Self-hosted ($0)` in **Team** and **Usage** in [Assistant v1.1](14-lightweight-side-pane-ui.md).
> This group includes LAN servers. Selecting a model grants no network access. Explicitly pass `--allow-lan` for LAN routing.

## Prompt vs. Automated Work Quick Reference

| What the user actually prompts (1–2 lines) | Everything `agy-bridge` automates behind the scenes (so the user doesn't have to) |
|---|---|
| Connect to the model running in Ollama, MLX or LM Studio. | Selects the server address and discovers available models. |
| Preview my server settings, then open an isolated IDE with a backup model. | Validates the plan and syncs context limits on launch. |
| Use the llama-server on my workstation and sync its context limits. | Accepts a private LAN address with explicit permission and sets token budgets. |
| Run my imatrix GGUF from Colab on this Mac and check local usage. | Routes the session to the loaded model and summarizes recorded usage. |

Ask Antigravity in plain language. You or an authorized agent can run the corresponding commands.

## Sub-Flows

### UC06.1 · Local connection presets

**What the user actually prompts (1–2 lines)**

> Connect to the model running in Ollama, MLX or LM Studio.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Start the server and choose one command. Ollama normally uses port 11434, MLX and llama-server use 8080, LiteRT-LM (`.litertlm` / Gemma 4) defaults to 8090, and LM Studio uses 1234. Add `--model` with the server’s exact ID to skip discovery. Run `local-model silicon` for an offline, read-only accelerator and runtime binary inventory.

```sh
agy-bridge connect ollama
agy-bridge connect mlx
agy-bridge connect lmstudio
agy-bridge connect llama-server
agy-bridge connect litert
agy-bridge local-model silicon --json
```

Use `colab fit <model> --target apple-ane,nvidia-rtx-16,intel-npu` to size local NPU and desktop GPU targets offline before downloading weights.

### UC06.2 · Custom OpenAI-compatible endpoints

**What the user actually prompts (1–2 lines)**

> Preview my server settings, then open an isolated IDE with a backup model.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Use the API base URL. Replace the model aliases and budgets with values both models support. `--dry-run` requires `--model` and skips launch. The live command limits output to at most half the context. `--fallback` uses the same server. `--isolated` opens the IDE with separate user data.

```sh
agy-bridge local-model run --url http://127.0.0.1:9000/v1 --model coder --fallback small --context 8192 --max-output 2048 --dry-run
agy-bridge local-model run --url http://127.0.0.1:9000/v1 --model coder --fallback small --context 8192 --max-output 2048 --target ide --isolated
```

### UC06.3 · LAN inference with `lobster`

**What the user actually prompts (1–2 lines)**

> Use the llama-server on my workstation and sync its context limits.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`lobster` is a user-configured LAN example, not a built-in CLI subcommand. Use `connect llama-server --allow-lan` with your own private address or `.local` hostname. This example assumes the server advertises `coder`.

```sh
agy-bridge connect llama-server --allow-lan --url http://lobster.local:8080/v1 --model coder --context 8192 --max-output 2048
```

### UC06.4 · Deploy a shrunk Colab artifact locally

**What the user actually prompts (1–2 lines)**

> Run my imatrix GGUF from Colab on this Mac and check local usage.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Download the finished GGUF from the [Colab lab](02-colab-hugging-face-lab.md). Load it in a compatible local llama-server on port 8080 with the alias `coder` and an 8192-token context. Optionally pass `--litertlm` to `colab shrink-hf` or `colab finetune-hf` to attempt an isolated `.litertlm` export (gracefully marked `skipped_unsupported` when `ai_edge_torch`/`litert_torch` or checkpoint support is unavailable in Colab). The bridge connects to the running server. After a short session, inspect the ledger.

```sh
agy-bridge local-model run --url http://127.0.0.1:8080/v1 --model coder --context 8192 --max-output 2048
agy-bridge ledger
```

## Prerequisites

Install `agy-bridge`, Antigravity and a compatible inference server. Confirm the model fits in memory and the server supports the tool calls your task needs.

## Trust, Privacy & Cost

Loopback keeps the inference request on this machine. LAN traffic reaches another host and plain HTTP is unencrypted. Google Colab is an external non-TEE service. Never upload secrets or confidential code. Local peers log $0 and `estimated_savings_usd`. Savings are estimates and exclude hardware and power costs.

Antigravity Bridge (`agy-bridge`) is an independent, unofficial, MIT-licensed community project. It has no affiliation with, endorsement from or sponsorship by Google LLC or NEAR AI.

## Troubleshooting

- **Discovery fails** — Check the port and API base path, then specify `--model` explicitly.
- **LAN refused** — Confirm the private address resolves and the server accepts connections from your machine.
- **No room for messages** — Reduce `--max-output` or shorten the input within the loaded context.

## Related Video Episodes

| Episode | Topic | Status |
|---|---|---|
| 09 | Connect Ollama, MLX, LM Studio & Your LAN Server | [Watch Ep 09](https://youtu.be/arZMgcjAwjI) |
| 30 | Go 100% Offline With Gemma 4, LiteRT-LM & Local Search | [Watch Ep 30](https://youtu.be/l_Ual7H8vNY) |
