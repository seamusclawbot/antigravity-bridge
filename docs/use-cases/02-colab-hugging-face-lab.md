# Colab & Hugging Face Lab · UC02

## Developer Problem & Why It Matters

When new open weights or a niche domain model haven't reached NEAR AI's catalog, keep NEAR AI for everyday work and try the compatible model directly on a Colab GPU. Mode B gives Antigravity CLI, IDE or Desktop App a live endpoint for a separate session. It doesn't add a model to NEAR AI.

Eligible Google AI Pro and Ultra subscribers can use their monthly allowance of free Colab GPU compute units included with the plan. Check the [plan benefits](https://one.google.com/about/google-ai-plans/) and your Colab balance first. Availability, backend support and memory limit what you can serve.

**Colab is external and non-TEE.** Use only public or sanitized repositories and data. Never send confidential code or secrets, including through tool output.

The same runtime can handle PyTorch tensor experiments or Monte Carlo simulations on synthetic data when your laptop lacks CUDA.

## Prompt vs. Automated Work Quick Reference

| What the user actually prompts (1–2 lines) | Everything `agy-bridge` automates behind the scenes (so the user doesn't have to) |
|---|---|
| Setup and sizing | Integration checks, plugin configuration and memory estimates |
| One-off experiments | Script generation for inference, compression or LoRA |
| Live coding | Serving script, connection instructions, proxy and model budgets |

The prompts below are requests to Antigravity. Commands show the corresponding tools. A user or authorized agent handles execution and runtime teardown.

## Sub-Flows

### UC02.1 · Status and setup

**What the user actually prompts (1–2 lines)**

> Check my Colab tools and preview setup before configuring the missing pieces.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Checks integrations. Default setup registers browser MCP, installs the plugin and prints CLI guidance. Use component flags to limit changes. Review the preview before applying.

```sh
agy-bridge colab status --json
agy-bridge colab setup --dry-run
agy-bridge colab setup --mcp --cli --plugin
```

> **`v2.2.0` Tip — Sharing a GPU Across Workers (`colab lease`):** Ask *"Reserve my Colab GPU while this worker runs."* Advisory local leases prevent cooperating processes from colliding on the same runtime without ever auto-deleting remote VMs (`expired_unverified` surfaces stale leases).
> ```sh
> agy-bridge colab lease acquire --runtime colab-t4 --ttl 3600 --note "worker-a" --json
> agy-bridge colab lease status --json
> ```

### UC02.2 · Browse Hugging Face (`list-hf`) and estimate memory (`fit`)

**What the user actually prompts (1–2 lines)**

> Show me popular Qwen models on Hugging Face, and check if `Qwen2.5-7B-Instruct` fits on a Colab T4.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Queries Hugging Face Hub `/api/models`, filters gated models if requested, maps parameter counts to suggested Colab GPUs (`list-hf`), and estimates exact weight + KV-cache memory across Colab GPUs, Apple Silicon, and edge hardware (`fit`) before allocating any GPU. Use `--config-file` for local metadata. Estimates cannot guarantee a fit.

```sh
agy-bridge colab list-hf Qwen2.5 --open-only --limit 5
agy-bridge colab fit Qwen/Qwen2.5-7B-Instruct --target colab-t4,apple-silicon --context 16384 --explain
```

### UC02.3 · Run a one-off test with `script-hf` (Mode A)

**What the user actually prompts (1–2 lines)**

> Prepare a four-bit smoke test with a tool-call comparison.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Generates an inference script with a bounded response and optional tool-call comparison. Run it separately on Colab. Mode A ends after testing.

```sh
agy-bridge colab script-hf Qwen/Qwen2.5-1.5B-Instruct --quant 4bit --compare-tool-call --max-new-tokens 256 --output /tmp/test.py
```

### UC02.4 · General CUDA and PyTorch compute

**What the user actually prompts (1–2 lines)**

> Run a seeded Monte Carlo simulation on synthetic returns in PyTorch and report the GPU used.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Setup supplies runtime guidance through the plugin. The agent writes the workload and submits it via MCP or the separate CLI. For a reviewed `simulation.py`, run `colab run --gpu T4 --timeout 180 simulation.py`. Check the reported device before interpreting results.

```sh
agy-bridge colab status
agy-bridge colab setup --plugin
```

### UC02.5 · Shrink weights with `shrink-hf`

**What the user actually prompts (1–2 lines)**

> Compare two GGUF sizes against a 2 GiB target and include Mac conversion guidance.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Generates a conversion and benchmarking script with importance-matrix calibration by default. `--mlx` adds MLX guidance. Retrieve the chosen artifact before teardown.

```sh
agy-bridge colab shrink-hf Qwen/Qwen2.5-1.5B-Instruct --quants Q4_K_M,Q3_K_M --target-budget-gb 2 --mlx --output /tmp/shrink.py
```

### UC02.6 · Validate data and prepare LoRA with `finetune-hf`

**What the user actually prompts (1–2 lines)**

> Check my public JSONL locally for schema problems and possible secrets before preparing LoRA training.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

The first command validates locally. Review the data yourself even after a pass. Only then generate the script and stage the sanitized file at `/content/dataset.jsonl` on Colab for training.

```sh
agy-bridge colab finetune-hf --validate-dataset dataset.jsonl --validate-only
agy-bridge colab finetune-hf Qwen/Qwen2.5-1.5B-Instruct --dataset /content/dataset.jsonl --lora-r 16 --epochs 3 --output /tmp/train.py
```

### UC02.7 · Direct Hugging Face Deployment & Live Serving (`colab serve`, Mode B) as a Flexible Adjunct to NEAR AI

Choose Mode B to keep a model available across coding turns. For example, use a public test fixture to check whether a newly released model can explain a failing test and propose a patch.

#### Launch a temporary endpoint

**What the user actually prompts (1–2 lines)**

> Run `Qwen/Qwen2.5-7B-Instruct` on the Colab GPU that fits it best.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

1. Generate a reproducible Python script locally. With `--output`, the bridge writes it with mode 0600 and prints run instructions, a token export, a connection template and a teardown reminder. By default it generates a URL-safe bearer token from 32 random bytes and embeds it in the script. Protect both file and terminal output. Without a file, the script goes to stdout and the token instruction to stderr.
2. **Execution handoff.** A user or authorized agent must run the script on a GPU runtime via `colab-mcp`, the Colab UI or `google-colab-cli`. Only the second command below submits work. Keep that run open.

```sh
agy-bridge colab serve Qwen/Qwen2.5-1.5B-Instruct --context 16384 \
  --max-minutes 30 --target cli --output /tmp/serve.py
colab run --gpu T4 --timeout 600 /tmp/serve.py
```

3. On Colab, the script checks imports and installs missing packages without requesting blanket upgrades. The default `llama-server` path reuses tools or fetches prebuilt Ubuntu x64 llama.cpp binaries. It can use an existing `--gguf-file` on the runtime or convert supported weights and quantize to `Q4_K_M` by default. Alternatively, `--backend vllm` starts the OpenAI-compatible vLLM server with `--quant auto` by default.
4. The backend requires the bearer token on Colab loopback, default `127.0.0.1:18080`. After an authenticated `GET /v1/models` succeeds, the script opens a `cloudflared` HTTPS quick tunnel and prints the live connection command. `parse_serve_info_report` reads the marked `COLAB_SERVE_INFO_JSON` block, including `openai_base_url` and `connect_command`. The token is separate. With `--tunnel none`, the address stays inside Colab.

#### Connect and close the session

**What the user actually prompts (1–2 lines)**

> Connect Antigravity CLI to this model for my public demo repo. When I finish, stop serving and verify the runtime is disconnected.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

The script supplies the command. In a second local shell, privately set the generated token and substitute the reported host. The user or agent launches the bridge. The printed launcher is `./nearai_agy.py`, shown here as the installed CLI.

```sh
export COLAB_SERVE_TOKEN='<ephemeral-token>'
agy-bridge local-model run --url 'https://<trycloudflare-host>/v1' \
  --model Qwen/Qwen2.5-1.5B-Instruct --context 16384 \
  --api-key-env COLAB_SERVE_TOKEN --target cli
```

- **Model and budget.** The `local` peer accepts a local, LAN or tunneled OpenAI-compatible endpoint. Omit `--model` for discovery via GET on the base URL plus `/models` (explicit model required for `--dry-run`). Match the server context, default 4096. The bridge syncs `customModels` in `settings.json` and corresponding entries in `jetski_state.pbtxt`. It caps output at half the context or less. At 16384 the default output limit is 8192, leaving 8192 for input and preventing the zero-budget cause of `ErrNoMessagesFit`.
- **Request path.** The bridge launches `--target cli` by default, or choose `ide` or `app`. Antigravity authenticates to the local loopback `GatewayProxy` with a separate session token. The proxy supplies upstream authorization over HTTPS. On recognized `reasoning_effort` errors it can retry with `low` if `none` is rejected or strip the field and retry.
- **Stop.** `--max-minutes` defaults to 60 (1–360). The deadline starts before setup and is checked in the serving loop. Cleanup stops the backend and tunnel. It does not release the VM. Exit the client, interrupt the active Colab run with Ctrl+C if still running, disconnect and delete the runtime, then verify `colab status` shows no active session. Unset `COLAB_SERVE_TOKEN` and discard the script.
- **Colab FAQ Remote-Proxy Policy Notice (`v2.6`).** Remote-proxy quick tunnels (such as `cloudflared`) may be restricted or disconnected under Google Colab usage policies. `colab serve` embeds `COLAB_REMOTE_PROXY_POLICY_NOTICE` in the generated script docstring, prints a stderr warning, and reports `"proxy_policy_warning"` with `--json`. Prefer Mode A (`script-hf` / `shrink-hf` + local `UC22` graduation) or durable IAM-authenticated serving.

### UC02.8 · Hosted Colab Ownership-Safe Lifecycle, Kaggle Sibling & `UC22` Local Graduation (`v2.6`)

- **Hosted Colab lifecycle (`colab hosted`).** Discover accelerator tiers offline or via allowlisted HTTPS hosts (`--action discover --offline`), inspect tracked sessions (`--action sessions`), check persisted `(session_id, execution_id)` status without blind retry (`--action recover`), close only the Jupyter session while keeping the runtime alive (`--action close`), or delete a Bridge-owned runtime only with matching `--confirm-runtime-id` (`--action delete-runtime`). `watchdog leases` surfaces stale owned sessions read-only.
- **Kaggle weekly free GPU/TPU sibling (`kaggle`).** External, **non-TEE**, with `pricing_source="unknown"` (never `$0.00`). Check auth readiness without leaking keys (`kaggle status`), size HF models across `kaggle-t4x2` / `kaggle-p100` / `kaggle-tpu-v3` (`kaggle fit`), and build private, Layer-A secret-scanned bundles (`kaggle bundle <model> --out-dir ./kbundle`).
- **`UC22` local graduation (`graduate`).** Emit a starter JSONL suite (`graduate init-suite --out suite.jsonl`) and evaluate a shrunk/fine-tuned local endpoint (`graduate run --model <id> --url http://127.0.0.1:8080/v1 --suite suite.jsonl --json`) to obtain a deterministic `GRADUATE`, `HOLD`, or `REJECT` verdict (automatically flagging `non_equivalent_prompt_trim` on mismatched baseline `prompt_profile`) plus a copy-paste `agy-bridge connect` command.

## Prerequisites

Install `agy-bridge` and the intended Antigravity client. Sign in to Colab and select a compatible GPU. Use `uvx` for browser-based `colab-mcp`, or install and authenticate `google-colab-cli` separately for shell runs. `setup --cli` provides guidance only. The `colab-hf` plugin supplies agents and skills. Use `setup --plugin --workspace` for project scope.

## Trust, Privacy & Compute-Unit Boundaries

Treat the tunnel as a public endpoint. Loopback authentication cannot confer TEE protection on Colab. Keep tokens out of commits and logs. Set `--max-minutes` for serving and explicitly release every runtime, including failed jobs.

GatewayProxy records reported token usage locally. `cost_usd = 0.0` unless the model ID matches the NEAR AI catalog. Even a catalog estimate cannot measure GPU usage. Google Colab tracks compute units separately.

## Troubleshooting

- **Quiet downloads** — Try `colab run --gpu T4 --timeout 180 /tmp/test.py` for a short job or 600 for long setup. This timeout is separate from the serving timer.
- **Port busy** — Check Colab port 18080 or regenerate with `--port 18081`. Inspect `/content/serve_backend.log` if readiness fails.
- **Tool prompt too large** — Use `--context 16384` or higher on both commands for full `agy` tool prompts if supported. Check for sync warnings and reduce tools if memory is tight.
- **Connection fails** — Use the latest HTTPS base ending in `/v1`, matching model alias and current token in the launching shell. Colab loopback is unreachable from your laptop. Quit an existing GUI or use `--isolated` on `local-model run`.

See the [shrinking guide](../LLM_SHRINKING_GUIDE.md) for artifact selection.

## Related Video Episodes

| Episode | Topic | Status |
|---|---|---|
| 16 | Browse Hugging Face & run any model on a Colab GPU | [Watch Ep 16](https://youtu.be/XjjyKkjTo3E) |
| 17 | Hardware fit and Mode A | [Watch Ep 17](https://youtu.be/4MtByANA6Rs) |
| 18 | Shrinking for Mac and edge computers | [Watch Ep 18](https://youtu.be/xgPVgNgP9FM) |
| 19 | LoRA with sanitized data | [Watch Ep 19](https://youtu.be/LY5-RQmBxCs) |
| 20 | Colab GPUs for AI, PyTorch and scientific computing | [Watch Ep 20](https://youtu.be/uEIpLA0_4U8) |
| 31 | Graduate Open Models From Hosted Colab to Local & Real Evals | [Watch Ep 31](https://youtu.be/_LYVEO-14q8) |
