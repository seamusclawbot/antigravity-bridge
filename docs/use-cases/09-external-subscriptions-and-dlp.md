# Reusing Paid Subscriptions & External APIs with Two-Layer DLP · UC09

## Developer Problem & Why It Matters

A subscription can cover a second opinion through a signed-in CLI. A direct API session uses a separate key and can screen outbound requests through the bridge. Choose the route before sharing any context.

> In [Assistant v1.1](14-lightweight-side-pane-ui.md), peer sign-in indicators show only local configuration or credential presence. Codex is Swarm-only.
> They cannot confirm remote authentication, entitlement, balance or successful inference.
> Saved or attached DLP preferences express intent. Check that the runtime route enforces DLP before sharing code.

## Prompt vs. Automated Work Quick Reference

| What the user actually prompts (1–2 lines) | Everything `agy-bridge` automates behind the scenes (so the user doesn't have to) |
|---|---|
| Ask Codex for a read-only review of this public patch. | Installs Codex delegation guidance and checks authentication options. |
| Use my Claude Code subscription to review this public design. | Installs the Claude Code agent and distinguishes CLI and API access. |
| Ask Grok whether this public dependency changed this week. Include dated release notes. | Installs live research guidance and checks Grok authentication. |
| Open a direct API session with my chosen provider and block likely secrets. | Selects the provider endpoint and key variable and starts the proxy. |
| Mask likely credentials in a public example or stop the request entirely. | Scans outbound content locally using regular expressions and entropy checks. |
| Check for sensitive context as well as credentials before sending a public example to OpenRouter. | Runs the local check first and asks a NEAR AI TEE model to screen extracted text. |

Ask Antigravity in plain language. You or an authorized agent can run the corresponding commands.

## Sub-Flows

### UC09.1 · Codex CLI

**What the user actually prompts (1–2 lines)**

> Ask Codex for a read-only review of this public patch.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Use the signed-in OpenAI Codex CLI for subscription access. `setup` installs the `codex` plugin with `codex-astra` and `codex-bridge`. Ask the agent to report findings without editing files. Run `uninstall` only when retiring the plugin.

```sh
agy-bridge codex status
agy-bridge codex setup
agy-bridge codex doctor
agy-bridge codex uninstall
```

### UC09.2 · Claude Code CLI

**What the user actually prompts (1–2 lines)**

> Use my Claude Code subscription to review this public design.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`setup` supplies `claude-code` and `claude-code-bridge`. Choose the route explicitly. The last command removes the plugin when you are finished with it.

| Route | Where the request goes |
|---|---|
| `agy-bridge claude setup` then delegate to `claude-code` | Signed-in Claude Code CLI via subscription OAuth |
| `agy-bridge connect anthropic` | Direct Anthropic API with `ANTHROPIC_API_KEY` |
| `agy-bridge run anthropic` | Claude through the NEAR AI profile with `NEAR_AI_KEY` |

```sh
agy-bridge claude status
agy-bridge claude setup
agy-bridge claude doctor
agy-bridge claude uninstall
```

### UC09.3 · Grok and live web context

**What the user actually prompts (1–2 lines)**

> Ask Grok whether this public dependency changed this week. Include dated release notes.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Use `grok-live` with `grok-second-opinion` after setup. Give it the public package name and version. Verify cited changes against the release notes. Use CLI OAuth for subscription access. `XAI_API_KEY` is a separate API credential. Reserve `uninstall` for cleanup.

```sh
agy-bridge grok status
agy-bridge grok setup
agy-bridge grok doctor
agy-bridge grok uninstall
```

### UC09.4 · Direct API presets

**What the user actually prompts (1–2 lines)**

> Open a direct API session with my chosen provider and block likely secrets.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Choose one command. The presets read `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` or `OPENROUTER_API_KEY` respectively. Add `--model` for a specific provider ID or let the preset discover models.

```sh
agy-bridge connect openai --strict-dlp
agy-bridge connect anthropic --strict-dlp
agy-bridge connect openrouter --strict-dlp
```

### UC09.5 · Layer A · Local secret scan

**What the user actually prompts (1–2 lines)**

> Mask likely credentials in a public example or stop the request entirely.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

On non-TEE proxy routes, `--dlp off` skips Layer A, `--dlp warn` (the default) forwards matches unchanged, `--dlp redact` masks matches and `--dlp block` rejects the request. `--strict-dlp` is shorthand for blocking. Choose one mode before starting the session.

```sh
agy-bridge connect openai --dlp redact
agy-bridge connect openai --dlp block
```

### UC09.6 · Layer B · TEE semantic filter

**What the user actually prompts (1–2 lines)**

> Check for sensitive context as well as credentials before sending a public example to OpenRouter.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Combine `--strict-dlp` with `--privacy-filter`. For non-TEE destinations the proxy sends up to 32,768 characters of extracted text to `openai/privacy-filter` through NEAR AI. A sensitive verdict or filter error stops forwarding. Text outside that sample can escape semantic review.

```sh
agy-bridge connect openrouter --strict-dlp --privacy-filter
```

## Prerequisites

Install Antigravity and `agy-bridge`. Install and sign in to each vendor CLI you intend to use. For direct APIs, export the selected provider’s key in the launching shell. Complete [NEAR AI setup](11-onboarding-and-diagnostics.md) for Layer B or the `anthropic` profile.

## Trust, Privacy & Cost

OpenAI/Codex, Anthropic/Claude, Grok (xAI) and OpenRouter are external non-TEE destinations. Never send secrets or confidential code. Direct CLI delegation relies on sanitization instructions outside proxy enforcement. Use a clean workspace containing only public material. Neither layer catches everything.

CLI OAuth subscriptions are not metered locally. Direct API proxy records log tokens and look up `cost_usd` only in the NEAR AI catalog. Unmatched models show `cost_usd = 0.0` even when the provider bills you. Layer B can add NEAR AI charges.

Antigravity Bridge (`agy-bridge`) is an independent, unofficial, MIT-licensed community project. It has no affiliation with, endorsement from or sponsorship by Google LLC or NEAR AI.

## Troubleshooting

- **Subscription missing** — Run the peer’s `status` and `doctor` from the launching shell. Confirm CLI sign-in separately from API key detection.
- **Request blocked** — Remove sensitive context and retry with a minimal public example.
- **Filter returns 502** — Check NEAR AI credentials and filter availability before retrying.

## Related Video Episodes

| Episode | Topic | Status |
|---|---|---|
| 10 | Reuse Codex, Claude Code & Grok Subscriptions | [Watch Ep 10](https://youtu.be/Tu2DZnYfDhw) |
| 11 | Protect Your Prompts with Two-Layer DLP | [Watch Ep 11](https://youtu.be/8F4U1C9Bn80) |
