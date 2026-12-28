# Connect a model to Antigravity

Just ask Antigravity.

> "Connect my local Ollama server to Antigravity Bridge."

Antigravity checks readiness and guides any sign-in or key setup. Manual commands are optional.

**Before you start** — Have Google Antigravity installed, Python 3.10+ and the [bridge CLI](../QUICKSTART.md). Preview without credentials. Live local inference needs a running server with weights loaded. Hosted inference needs the corresponding provider key.

## Why attach outside models to Antigravity?

- Keep sensitive work local. NEAR AI offers `--tee-only` hardware enclaves, but local proof verification reports `overall: unverified`. Keep the private profile’s fail-closed default. Colab tears down VMs between sessions, yet its non-TEE host still sees inputs. Use public or sanitized data there.
- Save Antigravity quota by delegating reviews to a subscription CLI. Give two models the same diff independently and compare the tests they propose.
- For defensive security audits, uncensored (abliterated) weights can reduce false refusals. Choose NEAR AI enclaves or Hugging Face weights on local GPUs or Colab.
- A cheaper model can cut bulk processing costs by 30×–60× depending on rates and token mix. Compare a sample first, then cap spending with `agy-bridge run lite --max-spend-usd 2`. Test a second approved supplier for outage failover.

## Three ways to attach a supplier

### 1. $0 offline coding with [local and LAN servers](../guides/model-suppliers.md#local-and-lan-servers)

<!-- acceptance: workflow-connect-preview -->
```bash
agy-bridge connect ollama --model qwen2.5-coder:7b --dry-run --json
```

Look for `default_model` set to `qwen2.5-coder:7b` and `upstream_url` pointing to loopback on port 11434. The preview cannot confirm memory fit or server readiness.

Start Ollama if necessary with `ollama serve`. Wait for the listening address. In another terminal run `ollama pull qwen2.5-coder:7b` to download the weights.

```bash
agy-bridge connect ollama --model qwen2.5-coder:7b
```

Antigravity opens with the selected model. Ask “Write a Python function that doubles an integer. Return only the function.” Check the answer and confirm a request appeared in the local server log. A model's description of itself is unreliable evidence of routing.

**Match an existing server**

Choose the preset for the server already running. Use its advertised model identifier in place of MODEL.

| Command | Check before launch |
|---|---|
| `agy-bridge connect mlx --model MODEL` | MLX has loaded the requested weights |
| `agy-bridge connect lmstudio --model MODEL` | The LM Studio server is enabled |
| `agy-bridge connect llama-server --model MODEL` | The server exposes the expected model alias |
| `agy-bridge connect litert --model MODEL` | The device endpoint accepts compatible requests |

Override the base address with `--url` if necessary. For another computer on a private network, inspect the address before adding `--allow-lan`. That machine receives prompts and code. Plain HTTP exposes traffic along the network path. Use only a trusted network and approved examples.

For a custom endpoint use `agy-bridge local-model run --url http://127.0.0.1:8000/v1 --model MODEL`.

### 2. Existing monthly subscriptions via external CLIs

Sign in with your subscription. Developer API keys incur separate metered charges. Install only the integration you need.

- [OpenAI Codex CLI](../guides/model-suppliers.md#openai-and-codex-cli) — `agy-bridge codex setup`
- [Claude CLI](../guides/model-suppliers.md#anthropic-and-claude-cli) — `agy-bridge claude setup`
- [xAI Grok Build](../guides/model-suppliers.md#xai-and-grok-build) — `agy-bridge grok setup`

In a fresh Antigravity chat ask Gemini to delegate the doubling example to the specialist. Verify its name in the invocation. External calls consume subscription quota without a separate per-token bill.

### 3. Cloud gateways and metered API keys

Configure [NEAR AI](../guides/model-suppliers.md#near-ai-models) with `agy-bridge init` (owner-only `0600` config). Check the resulting profile list with `agy-bridge list-profiles`. Live requests send conversation context to the selected service and may be billed. Start a clean chat with public input.

- `agy-bridge run frontier` opens the frontier selection.
- `agy-bridge run lite` gives you a lighter comparison.
- `agy-bridge run qwen` focuses on Qwen models.
- `agy-bridge run anthropic` uses the NEAR AI profile for that family.

[Load provider environment variables](../guides/model-suppliers.md#saving-api-keys-securely) from a `chmod 600` file or macOS Keychain. Choose `agy-bridge connect openrouter --dlp redact`, `agy-bridge connect openai --dlp redact`, `agy-bridge connect anthropic --dlp redact`, `agy-bridge connect grok --dlp redact`, `agy-bridge connect nim --dlp redact` or `agy-bridge connect gemini --dlp redact`. Check the destination and authentication status with the same preview flags first.

## Keep your normal window open

Run `agy-bridge connect ollama --target ide --isolated` for a separate IDE instance. Use `--target app --isolated` for the Desktop App. Open the model picker in the new window and repeat the doubling prompt. Compare both outputs on a negative integer.

**Undo / Reset** — Close the isolated window or exit the CLI, then stop any server you started. Remove the corresponding plugin with `agy-bridge codex uninstall`, `agy-bridge claude uninstall` or `agy-bridge grok uninstall` and reopen chat.
