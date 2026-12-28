# Ask a specialist while Gemini coordinates

Keep your main conversation with Gemini and give a second model one question to investigate. You can compare the answer before letting anyone edit the project.

[Supported Model Suppliers](../guides/model-suppliers.md) — Compare accounts, costs and privacy.

**Before you start** — Have Google Antigravity installed, Python 3.10+ and the [bridge](../QUICKSTART.md). Configure `NEAR_AI_KEY` for NEAR AI specialists. Subscription integrations need their respective authenticated clients or credentials. No local inference server is required.

Just ask Antigravity to check readiness and guide you through sign-in or secure key setup.

> "Set up Codex CLI so that it will work with Antigravity Bridge."

For the example below, ask instead

> "Set up NEAR AI specialists so Gemini can delegate to nearai-deepseek."

## Optional manual NEAR AI plugin setup

Run `agy-bridge pro setup --dry-run` from your usual shell. Inspect the proposed destination and agent definitions. If the editor runs under another account, resolve that difference before installing.

```bash
agy-bridge pro setup
```

Read the installation summary. Use `agy-bridge pro list` to see the available names. Open a new Antigravity conversation so the host can discover the plugin. Leave Gemini selected as the main model.

Paste this public example into chat.

```python
def duplicates(values):
    return [x for x in values if values.count(x) > 1]
```

Invoking a specialist shares delegated context and may incur provider charges. Keep proprietary files out of the conversation. Ask:

> Ask nearai-deepseek to estimate the worst-case running time of duplicates for a Python list. Explain the repeated work without editing files.

Look for a delegation to the named agent and an explanation of the full scan for each element. Ask Gemini “Does the proposed alternative preserve the order and multiplicity of repeated elements?” For input [3, 2, 3], the original function returns [3, 3]. A set alone loses that behavior.

## Choose another reviewer

```bash
agy-bridge pro recommend "Python performance and algorithm complexity"
```

Read the suggested match. Compare its role with the question you actually want answered. When the issue concerns behavior across releases, a specialist who can design regression tests may be more useful than another performance opinion.

To register a particular model, confirm its current identifier in your catalog first.

```bash
agy-bridge pro add --name complexity --model moonshotai/kimi-k3 --role "Algorithm complexity reviewer"
```

Check the registered name in the output. Start another chat and use that exact name to request a review of the same example. Remove the custom registration with `agy-bridge pro remove complexity` when finished.

## Reuse an existing account

Choose Codex CLI, Claude CLI or Grok Build (`grok` CLI) and inspect its setup summary before opening the next conversation.

| Command | Account to check |
|---|---|
| `agy-bridge codex setup` | Active Codex login |
| `agy-bridge claude setup` | Claude Code account |
| `agy-bridge grok setup` | Configured Grok credentials |

These external paths can be non-TEE. Subscription quotas and provider terms apply when you delegate. Check [data and spend](control-data-and-spend.md) before sending code. In Antigravity ask “Ask Codex to propose three edge cases for duplicates using only the pasted example.” Verify the provider invocation and check that one case covers an empty list.

**Undo / Reset** — Run `agy-bridge pro uninstall`, uninstall any separately added integration with its own `uninstall` command, and reopen chat.
