# 3-Minute Quick Start

Try a specialist or code locally.

**Before you start** — Have Google Antigravity and Python 3.10+ on your path. Option A needs a NEAR AI Cloud API key with credits; Option B needs Ollama installed.

## 1. Install and verify

```bash
pip install agy-bridge
```

Bridge installs in your active environment.

<!-- acceptance: quickstart-doctor -->
```bash
agy-bridge doctor
```

Once installed, you can ask Antigravity in plain English to set up any supplier below and it will guide you through CLI sign-in or API key setup.

Check that doctor finds Antigravity.

## Supported model suppliers at a glance

| Supplier | Access | Privacy | Guide |
|---|---|---|---|
| Local & LAN (Ollama, MLX, LM Studio, llama-server, LiteRT-LM) | $0, no account or key | Your hardware | [Setup](guides/model-suppliers.md#local-and-lan-servers) |
| Codex CLI, Claude CLI & Grok Build | ChatGPT, Claude or xAI subscription ($0 extra API bill) | External non-TEE | [Codex](guides/model-suppliers.md#openai-and-codex-cli) · [Claude](guides/model-suppliers.md#anthropic-and-claude-cli) · [Grok Build](guides/model-suppliers.md#xai-and-grok-build) |
| NEAR AI Cloud | `NEAR_AI_KEY` (`agy-bridge init`) | `--tee-only` enclave subset including uncensored models, plus cheap/frontier routes | [Setup](guides/model-suppliers.md#near-ai-models) |
| Hugging Face on Colab, Kaggle & Cloud Run GPUs | Pro/Ultra Colab quota or free Kaggle (`HF_TOKEN` for gated weights only) | Ephemeral non-TEE VMs, sanitized data | [Setup](guides/model-suppliers.md#hugging-face-and-cloud-gpus) |
| Direct APIs (OpenRouter, OpenAI, Anthropic, xAI, Gemini, NVIDIA NIM) | Provider `*_API_KEY` | External non-TEE (`--dlp redact`) | [All Provider Cards](guides/model-suppliers.md) |

## 2. Pick one first win in under three minutes

### Option A — Keep Gemini and add specialist subagents

**Just ask Antigravity**

> "Set up NEAR AI specialists alongside Gemini."

For manual setup, save `NEAR_AI_KEY` with `agy-bridge init`.

<!-- acceptance: quickstart-pro-preview -->
```bash
agy-bridge pro setup --dry-run
```

Review the proposed plugin files.

```bash
agy-bridge pro setup
```

Check the installation summary. Open a **new** Antigravity chat and paste a short public function. Delegation sends context to NEAR AI and may incur token charges. Ask:

> Ask nearai-deepseek to analyze the algorithmic complexity of the last function we discussed without editing files.

Look for the named delegation and a complexity estimate.

**Undo / Reset** — Run `agy-bridge pro uninstall` and start a fresh chat.

### Option B — Connect a local model for $0 (no cloud account)

**Just ask Antigravity**

> "Connect local Ollama with qwen2.5-coder:7b to Antigravity Bridge."

Optional preview.

<!-- acceptance: quickstart-local-preview -->
```bash
agy-bridge connect ollama --model qwen2.5-coder:7b --dry-run --json
```

Confirm `"default_model": "qwen2.5-coder:7b"` in the JSON output. Start `ollama serve` if not already running, then run `ollama pull qwen2.5-coder:7b`.

```bash
agy-bridge connect ollama
```

In the launched Antigravity CLI select the pulled model if prompted. Ask “Reply with LOCAL READY.” Confirm the reply and matching server activity.

**Undo / Reset** — Exit Antigravity and stop any server you started with Ctrl+C.

Explore [workflows](workflows/README.md), open the [Assistant](guides/assistant.md), or [troubleshoot setup](guides/troubleshooting.md).
