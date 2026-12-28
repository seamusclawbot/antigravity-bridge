# 3-Minute Quick Start

Get your first specialist answer alongside Gemini or start a local Antigravity coding session.

**Before you start** — Have Google Antigravity installed and Python 3.10+ on your path. Choose a NEAR AI key (`https://cloud.near.ai`) for Option A or a local Ollama server (`https://ollama.com`) for Option B.

## 1. Install and verify

```bash
pip install agy-bridge
```

The installer adds the bridge command to your environment.

<!-- acceptance: quickstart-doctor -->
```bash
agy-bridge doctor
```

Find the Antigravity executable in the report. Resolve missing installation checks before continuing.

## 2. Pick one first win in under three minutes

### Option A — Keep Gemini and add specialist subagents

Set `NEAR_AI_KEY` with `export` in your shell or use `agy-bridge init` for guided setup. Keeping Gemini costs nothing extra through the bridge until you invoke a specialist.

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

Preview without installing Ollama.

<!-- acceptance: quickstart-local-preview -->
```bash
agy-bridge connect ollama --model qwen2.5-coder:7b --dry-run --json
```

Confirm `"default_model": "qwen2.5-coder:7b"` in the JSON output. For live use, start Ollama with `ollama serve` if needed. In another terminal, run `ollama pull qwen2.5-coder:7b` and wait for success.

```bash
agy-bridge connect ollama
```

In the launched Antigravity CLI select the pulled model if prompted. Ask “Reply with LOCAL READY.” Confirm the reply and matching server activity.

**Undo / Reset** — Exit Antigravity and stop any server you started with Ctrl+C.

Explore [workflows](workflows/README.md), open the [Assistant](guides/assistant.md), or [troubleshoot setup](guides/troubleshooting.md).
