# Connect a model to Antigravity

Try a coding model on your own machine or compare a hosted model in a separate editor window. You can inspect the launch plan before opening either session.

**Before you start** — Have Google Antigravity installed, Python 3.10+ and the [bridge CLI](../QUICKSTART.md). Preview without credentials. Live local inference needs a running server with weights loaded. Hosted inference needs the corresponding provider key.

## Inspect a local route

<!-- acceptance: workflow-connect-preview -->
```bash
agy-bridge connect ollama --model qwen2.5-coder:7b --dry-run --json
```

Look for `default_model` set to `qwen2.5-coder:7b` and `upstream_url` pointing to loopback on port 11434. Check that the target is the CLI and the fallback list is empty. This is a plan. It cannot tell you whether the model fits in memory or whether the server is listening.

Start Ollama if necessary with `ollama serve`. Wait for the listening address. In another terminal run `ollama pull qwen2.5-coder:7b` to download the weights. Check available disk space first.

```bash
agy-bridge connect ollama --model qwen2.5-coder:7b
```

Antigravity opens with the selected model. Ask “Write a Python function that doubles an integer. Return only the function.” Check the answer and confirm a request appeared in the local server log. A model's description of itself is unreliable evidence of routing.

## Match an existing server

Choose the preset for the server already running. Use its advertised model identifier in place of MODEL.

| Command | Check before launch |
|---|---|
| `agy-bridge connect mlx --model MODEL` | MLX has loaded the requested weights |
| `agy-bridge connect lmstudio --model MODEL` | The LM Studio server is enabled |
| `agy-bridge connect llama-server --model MODEL` | The server exposes the expected model alias |
| `agy-bridge connect litert --model MODEL` | The device endpoint accepts compatible requests |

Override the base address with `--url` if necessary. For another computer on a private network, inspect the address before adding `--allow-lan`. That machine receives prompts and code. Plain HTTP exposes traffic along the network path. Use only a trusted network and approved examples.

## Compare a hosted model

Configure NEAR AI with `agy-bridge init`. Check the resulting profile list with `agy-bridge list-profiles`. Live requests send conversation context to the selected service and may be billed. Start a clean chat with public input.

- `agy-bridge run frontier` opens the frontier selection.
- `agy-bridge run lite` gives you a lighter comparison.
- `agy-bridge run qwen` focuses on Qwen models.
- `agy-bridge run anthropic` uses the NEAR AI profile for that family.

For direct provider accounts choose `agy-bridge connect openrouter`, `agy-bridge connect openai`, `agy-bridge connect anthropic` or `agy-bridge connect gemini`. Check the destination and authentication status with the same preview flags first.

## Keep your normal window open

Run `agy-bridge connect ollama --target ide --isolated` for a separate IDE instance. Use `--target app --isolated` for the Desktop App. Open the model picker in the new window and repeat the doubling prompt. Compare both outputs on a negative integer.

**Undo / Reset** — Close the isolated window or exit the CLI, then stop any server you started.
