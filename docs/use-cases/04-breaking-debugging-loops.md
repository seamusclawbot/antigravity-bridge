# Breaking Debugging Loops · UC04

## Developer Problem & Why It Matters

Gemini keeps changing the retry delay, but the same test still fails. Give another model the evidence without the proposed fix. Use a test to decide which explanation fits.

> Before prompting, switch between **Swarm** and **Council** in the [Assistant v1.1](14-lightweight-side-pane-ui.md) **Team** tab.
> Use **Attach** for a second opinion, inspect the context pill and send the failing test yourself. Attach never sends a prompt.

## Prompt vs. Automated Work Quick Reference

| What the user actually prompts (1–2 lines) | Everything `agy-bridge` automates behind the scenes (so the user doesn't have to) |
|---|---|
| Give another model the sanitized failure log. Ask for three hypotheses and a way to distinguish them. | Runs a separate request with the supplied evidence. |
| Find out why retries slow down as the queue grows before changing the code. | Matches the task to specialist guidance and offers a frontier review. |
| Write a minimal test for the extra retry and check whether my fix covers it. | Drafts a test and reviews the staged change against the failure. |

Ask Antigravity in plain language. You or an authorized agent can run the corresponding commands.

## Sub-Flows

### UC04.1 · Independent second opinion

**What the user actually prompts (1–2 lines)**

> Give another model the sanitized failure log. Ask for three hypotheses and a way to distinguish them.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Put the expected result, actual result and shortest failing trace in `failure.txt`. Use `nearai-compress` for a long trace and check that the attempt numbers survived. Choose a model different from the first reviewer. `--system` sets the task and `--file` supplies the evidence.

```sh
agy-bridge pro exec --model Qwen/Qwen3.8-27B --system 'Give three hypotheses and one distinguishing observation for each.' --file failure.txt
```

### UC04.2 · Escalate to a specialist

**What the user actually prompts (1–2 lines)**

> Find out why retries slow down as the queue grows before changing the code.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`pro recommend` suggests a specialist. In Gemini, ask `nearai-deepseek` to trace complexity with `nearai-optimize`, or `nearai-claude` to examine structure with `nearai-refactor`. Escalate unresolved disagreements to `nearai-frontier`. The second command requests a separate frontier answer. The repository also supplies `bin/nearai-run-frontier`.

```sh
agy-bridge pro recommend 'Analyze the time complexity of queue retries'
agy-bridge pro exec --budget frontier --system 'Identify the operation to time first and predict how it scales.' --file failure.txt
```

### UC04.3 · Diagnosis to regression test

**What the user actually prompts (1–2 lines)**

> Write a minimal test for the extra retry and check whether my fix covers it.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Ask for `nearai-testgen` or use the first command with a sanitized function and reproduction. Run the test against the original code. Confirm it fails on the extra call, apply the fix and rerun it. Stage both files for `nearai-review` or the panel below.

```sh
agy-bridge pro exec --budget balanced --system 'Draft a pytest test with a fake clock. Assert exactly three calls after repeated timeouts.' --file failure.txt
agy-bridge diff-review --staged --preset fast --prompt 'Would this test catch a fourth call?'
```

## Prerequisites

Complete [initial setup](11-onboarding-and-diagnostics.md), check the model ID with `agy-bridge list` and run `agy-bridge pro setup` for Gemini specialists. Have a reproducible failure and a working test runner.

## Trust, Privacy & Cost

Hosted requests and panel reviews may incur charges. For public examples, [external peers](09-external-subscriptions-and-dlp.md) include `codex-astra`, `claude-code` and `grok-live` with `grok-second-opinion`. OpenAI/Codex, Anthropic/Claude and Grok (xAI) are external non-TEE services. Never send secrets or confidential code. CLI OAuth subscriptions are not metered locally.

Antigravity Bridge (`agy-bridge`) is an independent, unofficial, MIT-licensed community project. It has no affiliation with, endorsement from or sponsorship by Google LLC or NEAR AI.

## Troubleshooting

- **Same advice again** — Remove the previous diagnosis and supply a counterexample.
- **Test passes before the fix** — Check that the fake timeout fires and the assertion counts calls, including the first attempt.

## Related Video Episodes

| Episode | Topic | Status |
|---|---|---|
| 07 | Break Out of an AI Debugging Loop | [Watch Ep 07](https://youtu.be/DHP19IOBkQs) |
