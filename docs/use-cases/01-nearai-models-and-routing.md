# NEAR AI Models & Routing · UC01

## Developer Problem & Why It Matters

A long build log and an architecture review call for different models. Use Method 1 to switch the whole Antigravity session. Use Method 2 to keep Gemini in charge and send a specialist just the relevant excerpt.

> In **Team**, browse cached NEAR AI models by source in [Assistant v1.1](14-lightweight-side-pane-ui.md).
> Distinguish `NEAR AI · TEE-hosted` from `NEAR AI · Cloud proxy` before routing. The label alone cannot verify a request.

## Prompt vs. Automated Work Quick Reference

| What the user actually prompts (1–2 lines) | Everything `agy-bridge` automates behind the scenes (so the user doesn't have to) |
|---|---|
| Find inexpensive tool models for a million-token log and compare them with frontier options. | Sorts prices and filters by capability or context. |
| Build a Qwen launcher only if every selection fits. | Checks selections and tier defaults against the cap. |
| Refresh frontier choices, build an economy launcher and let me pick a research set. | Resolves versions, checks compatibility and writes launchers. |
| Start a frontier session in my preferred Antigravity client. | Routes the session to NEAR AI. |
| Keep Gemini in charge. Ask Claude to review the design and a cheaper specialist to summarize sanitized logs. | Installs specialists and delegation guidance. |
| Give this workspace a pytest specialist I can retire after the migration. | Manages a workspace agent independently of profiles. |
| Suggest a test writer, compare two models on JSON and math, then try one short task. | Matches skills, evaluates replies and streams a one-off answer. |
| Check whether Claude rejects the reasoning setting and explain where retries can go. | Adjusts rejected fields and filters fallback candidates. |

Ask Antigravity in plain language. You or an authorized agent can run the corresponding commands.

## Sub-Flows

### UC01.1 · Catalog discovery

**What the user actually prompts (1–2 lines)**

> Find inexpensive tool models for a million-token log and compare them with frontier options.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`list` filters catalog metadata. `cheap` sorts by input price, then output price. The second command screens separately for context. Cross-check IDs and leave room for instructions, tools and output.

Look for GLM Flash and DeepSeek Flash for long inputs, open-weight releases from Qwen, DeepSeek and GLM, abliterated (uncensored) variants such as `Qwen/Qwen3.8-27B-abliterated` for defensive security reviews where commercial filters falsely refuse, and frontier choices such as GPT and Claude. Because Antigravity can inspect live catalog pricing for supported models, you can ask it to execute multi-step tasks in the most cost-effective manner and include the cost factor directly in your implementation plans. Check each release’s license and current availability. Open weights can still run remotely.

```sh
agy-bridge list --sort cheap --tools-only
agy-bridge pro exec --list-models --min-context 1m --sort cheap
agy-bridge list --search abliterated
agy-bridge list --search Qwen
```

### UC01.2 · Curated profiles and the 32-model fallback cap

**What the user actually prompts (1–2 lines)**

> Build a Qwen launcher only if every selection fits.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Choose `lite` for economy, `frontier` for capability, `qwen` or `anthropic` for a family, or `private` for TEE filtering. The bridge counts distinct selections first, then missing tier models in `flash`, `pro`, `flash_lite` order. Antigravity keeps the first entries up to its cap. `--strict` stops an overfull build. The fallback cap is 32.

```sh
agy-bridge list-profiles
agy-bridge build qwen --strict
```

### UC01.3 · Frontier refresh and custom builds

**What the user actually prompts (1–2 lines)**

> Refresh frontier choices, build an economy launcher and let me pick a research set.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Refresh fetches the catalog, resolves `latest:*` selectors and probes candidates with tool validation, reusing fresh verdicts. Add `--force` to retest. `build` writes a profile launcher. In `pick`, select the models and confirm to write a named launcher.

```sh
agy-bridge refresh-frontiers --json
agy-bridge build lite
agy-bridge pick --name research
```

### UC01.4 · Method 1 · Direct launch

**What the user actually prompts (1–2 lines)**

> Start a frontier session in my preferred Antigravity client.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Choose one command. `run` resolves the profile, fills missing model budgets and starts the client through a loopback `GatewayProxy`. Keep the launcher running. The separate `--direct` flag bypasses the proxy and its compatibility handling.

```sh
agy-bridge run frontier --target cli
agy-bridge run frontier --target ide --isolated
agy-bridge run frontier --target app --isolated
```

### UC01.5 · Method 2 · Hybrid Gemini orchestrator

**What the user actually prompts (1–2 lines)**

> Keep Gemini in charge. Ask Claude to review the design and a cheaper specialist to summarize sanitized logs.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Run setup once, then use the prompt in a Gemini session. The `nearai` plugin supplies routing instructions and skills including `nearai-delegation`, `nearai-review` and `nearai-bulk`. Ask for `nearai-claude` on architecture, `nearai-general` on logs, `nearai-deepseek` on algorithms or `nearai-frontier` for escalation. Gemini can combine the results.

```sh
agy-bridge pro setup
agy-bridge pro list
```

### UC01.6 · Custom specialists

**What the user actually prompts (1–2 lines)**

> Give this workspace a pytest specialist I can retire after the migration.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Check the model ID first. Workspace setup installs under `.agents/plugins/nearai`. `add` validates the name, adds the `nearai-` prefix, writes agent Markdown and syncs the model budget. Use the final command only when retiring the agent.

```sh
agy-bridge pro setup --workspace
agy-bridge pro add --workspace --name project-tests --model Qwen/Qwen3.8-27B --role 'Pytest regression tests'
agy-bridge pro list --workspace
agy-bridge pro remove nearai-project-tests --workspace
```

### UC01.7 · Recommend, benchmark and execute

**What the user actually prompts (1–2 lines)**

> Suggest a test writer, compare two models on JSON and math, then try one short task.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`recommend` scores keywords and can suggest `nearai-testgen`. `benchmark` sends the selected tasks to both models and evaluates replies. Review the results and set `--model` to your choice. `exec` streams by default and bounds the completion here.

```sh
agy-bridge pro recommend 'Write pytest regression tests'
agy-bridge pro benchmark --models Qwen/Qwen3.8-27B,anthropic/claude-sonnet-5-5 --tasks json_schema,algo_math
agy-bridge pro exec --model Qwen/Qwen3.8-27B --max-tokens 256 --prompt 'Suggest three tests for an empty CSV input.'
```

### UC01.8 · Proxy shimming and trust-preserving failover

**What the user actually prompts (1–2 lines)**

> Check whether Claude rejects the reasoning setting and explain where retries can go.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

The what-if probe tests omission of `reasoning_effort`. On recognized HTTP 400 errors the proxy can retry with `low` when `none` is rejected or remove the field. Before a response starts, transport failures or HTTP 429, 502, 503 or 504 can trigger a retry on another eligible profile model.

A TEE primary can fall back only to TEE. External primaries allow external or TEE candidates. Unknown primaries also allow unknown candidates.

```sh
agy-bridge probe --search claude-sonnet-5-5 --what-if
agy-bridge run anthropic --debug-proxy
```

## Prerequisites

Install `agy-bridge` and your Antigravity client. Complete [initial setup](11-onboarding-and-diagnostics.md) and confirm example IDs with `agy-bridge list`. Method 2 also needs a working Gemini session.

## Trust, Privacy & Cost

Review delegated content and possible fallback destinations. Remove secrets from inputs and protect debug logs. Live probes, benchmarks and inference may incur charges. Proxy token records use NEAR AI catalog prices for cost estimates. Check provider billing for actual charges.

**TEE attestation** — Catalog labels describe routing. Hardware evidence remains `overall: unverified`. The `private` profile fails closed by default. `--allow-unverified` explicitly relaxes that check while retaining TEE filtering.

Antigravity Bridge (`agy-bridge`) is an independent, unofficial, MIT-licensed community project. It has no affiliation with, endorsement from or sponsorship by Google LLC or NEAR AI.

## Troubleshooting

- **Cap exceeded** — Run `agy-bridge doctor --save-cap`, then reduce selections if necessary.
- **Agent missing** — Match `pro list` scope to setup, including `--workspace` for project installs.
- **Chat works but tools fail** — Follow the [diagnostic ladder](11-onboarding-and-diagnostics.md) before relying on the model.

## Related Video Episodes

| Episode | Topic | Status |
|---|---|---|
| 02 | Discover Cheap, Open-Weight & Frontier NEAR AI Models | [Watch Ep 02](https://youtu.be/heUmmr12Z5k) |
| 03 | Run Alternative Models in Antigravity CLI, IDE & App | [Watch Ep 03](https://youtu.be/-1LcKdANi24) |
| 04 | Keep Gemini and Delegate to Specialist AI Agents | [Watch Ep 04](https://youtu.be/7FMey60JlLs) |
| 05 | Choose Better Models with Recommendations & Benchmarks | [Watch Ep 05](https://youtu.be/pZe2CSGIRus) |
