# Supported Model Suppliers & How to Connect Them

**You do not need to memorize `agy-bridge` flags or run multi-step terminal checklists.** In Google Antigravity, just name the supplier or CLI you want.

> *"Set up Codex CLI so that it will work with Antigravity Bridge."*

Antigravity checks what’s installed with `agy-bridge doctor` and supplier status commands. It guides you through sign-in, billing or key creation if needed, runs setup and confirms when you’re ready.

**Never paste secret API keys directly into chat.** [Save keys securely](#saving-api-keys-securely) in your terminal with `agy-bridge init` for NEAR AI, a `chmod 600` environment file or macOS Keychain.

| Start here | When to use it |
|---|---|
| [NEAR AI](#near-ai-models) | Compare model families on one balance |
| [OpenAI](#openai-and-codex-cli) | Ask Codex for an independent review |
| [Anthropic](#anthropic-and-claude-cli) | Delegate a refactoring plan |
| [xAI](#xai-and-grok-build) | Check live ecosystem changes |
| [Google](#google-gemini-and-colab-gpu-quotas) | Check Gemini and GPU allowances |
| [Hugging Face and cloud GPUs](#hugging-face-and-cloud-gpus) | Serve or shrink open weights |
| [OpenRouter](#openrouter) | Explore hosted models |
| [NVIDIA NIM](#nvidia-nim) | Prototype with Nemotron |
| [Local and LAN](#local-and-lan-servers) | Code offline without an account |

## NEAR AI Models

**Just ask Antigravity**

> "Set up NEAR AI with Antigravity Bridge so Gemini can delegate to private TEE and low-cost specialist models, and guide me if I need an API key."

**Setup notes**

- Create a [NEAR AI Cloud account](https://cloud.near.ai). The [dashboard](https://cloud.near.ai/dashboard) has **Credits / Billing** for prepaid credits and **API Keys** for generating `NEAR_AI_KEY`.
- Compare [models and pricing](https://near.ai/models) and [usage statistics](https://near.ai/stats). Try `z-ai/glm-5.3-flash` for bulk work or `Qwen/Qwen3.8-27B-abliterated` for uncensored defensive reviews.
- Only the `--tee-only` subset targets confidential hardware enclaves. Treat other routes as external passthrough. Local verification reports `overall: unverified`. Keep the [private profile](private-routing-and-attestation.md) fail-closed.

**Optional CLI**

```bash
agy-bridge pro setup
```

<a id="openai-and-codex-cli"></a>

## OpenAI & Codex CLI

**Just ask Antigravity**

**Subscription**

> "Set up Codex CLI so that it will work with Antigravity Bridge."

**Direct API**

> "Help me connect my OpenAI API key to Antigravity Bridge with secret redaction enabled."

**Setup notes**

- Sign into Codex with ChatGPT OAuth for $0 extra API billing within plan limits. In a fresh chat, ask Gemini to delegate a public example to `codex-astra` if available.
- ChatGPT Plus, Pro and Team exclude API credits. Prepay through [organization billing](https://platform.openai.com/settings/organization/billing/overview) and create a [project key](https://platform.openai.com/api-keys) for `OPENAI_API_KEY`.

**Optional CLI (choose one)**

```bash
agy-bridge codex setup
agy-bridge connect openai --model gpt-5.4 --dlp redact
```

<a id="anthropic-and-claude-cli"></a>

## Anthropic & Claude CLI

**Just ask Antigravity**

**Subscription**

> "Set up Claude CLI so that it will work with Antigravity Bridge."

**Direct API**

> "Connect my Anthropic API key to Antigravity Bridge."

**Setup notes**

- Sign into Claude Code with Claude Pro or Max. Ask Gemini to delegate a refactoring plan to `claude-code` using your subscription allowance.
- Direct API calls draw on separate prepaid [Console credits](https://console.anthropic.com/settings/billing). Create a [workspace key](https://console.anthropic.com/settings/keys) for `ANTHROPIC_API_KEY`.

**Optional CLI (choose one)**

```bash
agy-bridge claude setup
agy-bridge connect anthropic --dlp redact
```

<a id="xai-and-grok-build"></a>

## xAI & Grok Build

**Just ask Antigravity**

**Subscription**

> "Set up Grok Build so that it will work with Antigravity Bridge."

**Direct API**

> "Connect my xAI API key to Antigravity Bridge so I can run Grok."

**Setup notes**

- For eligible SuperGrok or X Premium plans, sign into Grok Build through xAI OAuth. Ask `grok-live` to check release dates and include sources.
- Developer API usage is billed separately. Buy prepaid credits and generate `XAI_API_KEY` in the [xAI Console](https://console.x.ai).

**Optional CLI (choose one)**

```bash
agy-bridge grok setup
agy-bridge connect grok --model grok-4 --dlp redact
```

<a id="google-gemini-and-colab-gpu-quotas"></a>

## Google Gemini & Colab GPU Quotas

**Just ask Antigravity**

> "Check my live CLI quotas and Bridge usage, and show me how to check my Google Colab GPU compute units."

**Setup notes**

- Gemini comes with Antigravity. Bridge reports supported CLI quotas and local spend. For Google AI Pro or Ultra compute units, open [Colab](https://colab.research.google.com/) with your plan account and choose **Resource Monitor → View resources**.
- Standalone Gemini API sessions use a [Google AI Studio key](https://aistudio.google.com/apikey) saved as `GEMINI_API_KEY`. Treat these as external non-TEE calls.

**Optional CLI**

```bash
agy-bridge quota
```

<a id="hugging-face-and-cloud-gpus"></a>

## Hugging Face, Google Colab, Kaggle & Cloud Run GPUs

**Just ask Antigravity**

> "Set up Google Colab GPUs with Antigravity Bridge, check whether Qwen/Qwen2.5-7B-Instruct fits on a Colab GPU, and walk me through serving or shrinking it."

**Setup notes**

- [Public weights](https://huggingface.co/models) need no key. For gated weights, accept the license on the [model page](https://huggingface.co) and obtain approval before creating a [read-only token](https://huggingface.co/settings/tokens) for `HF_TOKEN`.
- Sign into [Colab](https://colab.research.google.com/) to serve weights or [shrink them for offline use](llm-shrinking.md). [Kaggle credentials](https://www.kaggle.com/settings) unlock weekly GPU or TPU allowances. Both services use ephemeral non-TEE VMs. Use public or sanitized inputs only.
- Cloud Run GPUs can serve IAM-authenticated vLLM in your Google Cloud project and scale to zero.

**Optional CLI**

```bash
agy-bridge colab setup
agy-bridge colab fit Qwen/Qwen2.5-7B-Instruct --explain
```

## OpenRouter

**Just ask Antigravity**

> "Connect OpenRouter to Antigravity Bridge and walk me through setting OPENROUTER_API_KEY safely."

**Setup notes**

- Compare [model rates](https://openrouter.ai/models) before you [add credits](https://openrouter.ai/settings/credits). One balance covers multiple hosted models.
- [Generate a key](https://openrouter.ai/settings/keys) for `OPENROUTER_API_KEY`. Check which external provider receives your prompts before sharing code.

**Optional CLI**

```bash
agy-bridge connect openrouter --model qwen/qwen3-coder --dlp redact
```

<a id="nvidia-nim"></a>

## NVIDIA NIM (Developer Prototyping)

**Just ask Antigravity**

> "Walk me through getting a free NVIDIA Developer NIM API key and connecting Nemotron prototyping to Antigravity Bridge."

**Setup notes**

- Choose **Sign In / Join** on [NVIDIA Build](https://build.nvidia.com) for a free Developer account. Try Nemotron in the [model playgrounds](https://build.nvidia.com/explore/discover).
- Generate an `nvapi-...` key under [API keys](https://build.nvidia.com/settings/api-keys) for `NVIDIA_API_KEY`. Expect roughly 40 requests per minute on trial keys. Confirm your limits and costs before scaling.
- Use public or sanitized examples on these external non-TEE servers.

**Optional CLI**

```bash
agy-bridge connect nim --dlp redact
```

<a id="local-and-lan-servers"></a>

## Local & LAN Model Servers ($0, No Account Required)

**Just ask Antigravity**

> "Check my local hardware accelerators and connect my local Ollama (or MLX / LM Studio / llama-server) model to Antigravity Bridge."

**Setup notes**

- Local inference costs $0 per token. Match available memory to your weights and check the server’s model name. [Ollama](https://ollama.com) defaults to port 11434, [LM Studio](https://lmstudio.ai) to 1234 and MLX or llama.cpp to 8080. LiteRT-LM supports Gemma on port 8090.
- Loopback keeps inference local. Verify the destination before using `--allow-lan`. The other computer receives your prompts and HTTP traffic is unencrypted.

**Direct CLI (optional)**

<!-- acceptance: suppliers-local-silicon -->
```bash
agy-bridge local-model silicon --json
```

For a running Ollama server, use `agy-bridge connect ollama`.

## Saving API Keys Securely

Keep secrets outside your repository. Disable shell tracing. The first two methods store plaintext.

- **NEAR AI** — Enter the key at the `agy-bridge init` prompt. It saves `NEAR_AI_KEY` in `~/.config/nearai-agy/config.json` (mode `0600`).
- **Environment file** — Create an owner-only file before adding secrets.

   ```bash
   mkdir -p ~/.config/nearai-agy
   (umask 077 && touch ~/.config/nearai-agy/keys.env)
   chmod 600 ~/.config/nearai-agy/keys.env
   ```

   Edit it to include `export OPENAI_API_KEY="<YOUR_KEY>"` using your provider’s variable and key. Run `source ~/.config/nearai-agy/keys.env` before launch. Only source trusted files.
- **macOS Keychain** — Store once, then export in each new shell.

   ```bash
   security add-generic-password -a "$USER" -s "OPENAI_API_KEY" -w
   export OPENAI_API_KEY="$(security find-generic-password -a "$USER" -s "OPENAI_API_KEY" -w)"
   ```

Subscription CLIs are external non-TEE routes. Use a shell without provider keys and verify billing mode. Gemini still consumes Antigravity quota.

## Undo / Reset

> "Disconnect or uninstall the Codex CLI bridge plugin."

Exit sessions and stop local servers with Ctrl+C. To remove a plugin manually, choose one command and reopen chat.

```bash
agy-bridge pro uninstall
agy-bridge codex uninstall
agy-bridge claude uninstall
agy-bridge grok uninstall
agy-bridge colab uninstall
```

Remove unwanted keys from your config, environment file or Keychain. Revoke them with the provider.
