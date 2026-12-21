# Onboarding & Diagnostics · UC11

## Developer Problem & Why It Matters

Start with a working client and a known model. Antigravity Bridge deploys in transparent Python standard-library source so every developer and every AI tool can inspect exactly what it does—and a plain-English prompt to Antigravity can run the initial setup for you. If a request fails, check local token limits, test the model directly, then test streaming through the proxy. Expand to a profile only when you need to compare failures.

## [Assistant v1.1](14-lightweight-side-pane-ui.md) · Check local readiness

> Can I open the Assistant and check my setup without contacting quota providers?

The opt-in `agy-bridge-ui` plugin opens in an `aux_pane` via `open_agy_bridge_assistant` in Antigravity Desktop App (verified on `2.42.0`) and IDE (verified on `2.8.0`). Terminal-only users (`agy` CLI `1.6.1` tested) can manage the plugin and run diagnostics without a graphical pane.

```sh
agy-bridge ui setup
agy-bridge ui status
```

Setup pins the Python interpreter. After moving the interpreter or virtual environment, run `agy-bridge ui setup --force` from the new environment. Use **Checks** for local readiness without quota probes or Colab lease operations. Network attestation requires explicit action. Remove the plugin with `agy-bridge ui uninstall`.

## Prompt vs. Automated Work Quick Reference

| What the user actually prompts (1–2 lines) | Everything `agy-bridge` automates behind the scenes (so the user doesn't have to) |
|---|---|
| Save my NEAR AI key and check what this Antigravity installation supports. | Prepares configuration and checks the installed client. |
| Open Qwen beside my current IDE window. | Starts a separate GUI process with its own user data. |
| Check this model’s input budget, preview repairs and verify the result. | Checks and repairs model token limits. |
| Can Claude return a structured tool call? Does removing the reasoning setting help? | Separates request errors from tool-call failures. |
| Check whether my everyday model can stream and call tools through the bridge. | Checks local limits, streaming and tool responses. |
| Compare three Qwen routes and save the failures for review. | Tests multiple routes and writes a comparison report. |

Ask Antigravity in plain language. You or an authorized agent can run the corresponding commands.

## Sub-Flows

### UC11.1 · Initialize and check the installation

**What the user actually prompts (1–2 lines)**

> Prompt Antigravity to set up `antigravity-bridge` from source, save my NEAR AI key, and check what this installation supports.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`init` prompts in an interactive terminal if no key is available. `--save-key` allows persistence in `config.json` (mode `0600`), including an environment key when no key is stored. Omit the flag to keep an exported `NEAR_AI_KEY` ephemeral. Initialization creates profile and launcher directories and seeds samples if there are no profile JSON files.

`doctor` checks client paths, configuration and launchers. With `agy` available, `--save-cap` saves a detected model cap if it differs from the configured value.

```sh
agy-bridge --version
agy-bridge init --save-key
agy-bridge doctor --save-cap
```

### UC11.2 · Side-by-side GUI sessions

**What the user actually prompts (1–2 lines)**

> Open Qwen beside my current IDE window.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Choose the IDE or Desktop App command. `--isolated` supplies a unique `--user-data-dir` unless you provide one. This lets a new GUI process use the bridge connection. Keep the launching terminal open. Model settings and workspace files can still be shared.

```sh
agy-bridge run qwen --target ide --isolated
agy-bridge run qwen --target app --isolated
```

### UC11.3 · Sync context budgets

**What the user actually prompts (1–2 lines)**

> Check this model’s input budget, preview repairs and verify the result.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Substitute a current ID from `agy-bridge list`. `--dry-run` lists missing or invalid budgets. The write updates `customModels` in `settings.json` and corresponding state in `jetski_state.pbtxt`. The bridge limits oversized output allowances to at most half the context so `maxTokens - maxOutputTokens` leaves input room. `--check` exits unsuccessfully if required limits are missing or invalid.

```sh
agy-bridge sync-settings --models Qwen/Qwen3.8-27B --dry-run
agy-bridge sync-settings --models Qwen/Qwen3.8-27B
agy-bridge sync-settings --models Qwen/Qwen3.8-27B --check
```

### UC11.4 · Probe model compatibility

**What the user actually prompts (1–2 lines)**

> Can Claude return a structured tool call? Does removing the reasoning setting help?

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`--search` matches ID substrings. `--validate-tools` checks structured `tool_calls` separately from reachability. Compare the baseline with `--what-if`, which strips `reasoning_effort` for Anthropic without overwriting the default probe cache. Use the last command for unknown or transient results only.

```sh
agy-bridge probe --search claude-sonnet-5-5 --validate-tools
agy-bridge probe --search claude-sonnet-5-5 --validate-tools --what-if
agy-bridge probe --search claude-sonnet-5-5 --retry-transient
```

### UC11.5 · Smoke-test one route

**What the user actually prompts (1–2 lines)**

> Check whether my everyday model can stream and call tools through the bridge.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Tests the `lite` default through `GatewayProxy`. Read `budget`, `stream` and `tools` separately. A stream needs valid server-sent event chunks. Use `--skip-tools` to isolate streaming. The second command is optional for a compatible model with the NEAR AI encryption SDK installed.

```sh
agy-bridge smoke-test --profile lite
agy-bridge smoke-test --models Qwen/Qwen3.8-27B --e2ee
```

### UC11.6 · Systems-test a profile

**What the user actually prompts (1–2 lines)**

> Compare three Qwen routes and save the failures for review.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Runs concurrent proxy checks, starting with a ping and testing tool calls on reachable models. `--limit` bounds the model count and `--workers` sets concurrency. Inspect the JSON before widening the run. Replace `--profile qwen` with `--all-catalog` for catalog coverage. Only add `--update-cache` if you want to record probe verdicts.

```sh
agy-bridge systems-test --profile qwen --limit 3 --workers 2 --json qwen-results.json
```

## Prerequisites

Install `agy-bridge` and the Antigravity client you intend to use. Put `agy` on your shell path for CLI and cap detection. Have a NEAR AI key ready for live checks. See [NEAR AI models and routing](01-nearai-models-and-routing.md) for profile choices.

## Trust, Privacy & Cost

A saved key is readable by your account. Keep it out of prompts, source control and diagnostic reports. GUI isolation does not isolate repository edits or change the upstream provider. Live diagnostics can incur inference charges. Start with one ID and check how many results a search matches before probing.

Antigravity Bridge (`agy-bridge`) is an independent, unofficial, MIT-licensed community project. It has no affiliation with, endorsement from or sponsorship by Google LLC or NEAR AI.

## Troubleshooting

- **Missing client** — Run `agy-bridge doctor` from the launching shell and check the executable paths.
- **`ErrNoMessagesFit`** — Sync the exact model ID. If limits are valid, shorten the prompt or reduce tool definitions.
- **Ping passes, tools fail** — Compare `probe --validate-tools` results for the affected model and a known working one.
- **Stream fails** — Retry `agy-bridge smoke-test --profile lite --skip-tools` and inspect the reported HTTP or stream error before expanding the test.

## Related Video Episodes

| Episode | Topic | Status |
|---|---|---|
| 01 | Your First Antigravity Bridge Setup | [Watch Ep 01](https://youtu.be/ESX6BclDKAo) |
| 22 | Diagnose Model Failures with Probes and Systems Tests | [Watch Ep 22](https://youtu.be/qQUnILJksKo) |
