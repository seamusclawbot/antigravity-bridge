# Outbound Stdio MCP Server for External Tools · UC12

## Developer Problem & Why It Matters

You’re reviewing a patch in another editor and want to check the route, screen a prompt or ask several models for feedback. Register the bridge once and call the same three tools from your MCP client.

## [Assistant v1.1](14-lightweight-side-pane-ui.md) · Choose what the MCP server exposes

> How can I open the Assistant in my editor and keep swarm tools optional?

| Flags for `agy-bridge mcp-serve` | Exposed tools and resources |
| --- | --- |
| Default (no flags) | 3 base tools |
| `--enable-swarm-tools` | Base plus 2 swarm tools (5 total) |
| `--enable-ui` | Base plus `open_agy_bridge_assistant`, `open_agy_bridge_command_center`, `open_agy_bridge_file_viewer`, and 7 tools with `visibility: ["app"]` (13 total), plus 5 `ui://` HTML resources (`assistant.html`, `council-card.html`, `privacy-card.html`, `command-center.html`, `file-viewer.html`) |
| `--enable-swarm-tools --enable-ui` | Union of both sets (15 tools, no duplicates) and the same 5 UI resources |

In a compatible host, invoke `open_agy_bridge_assistant` (`aux_pane`), `open_agy_bridge_command_center` (`global` dashboard — save defaults / copy CLI only, no chat attachment or prompt submission), or `open_agy_bridge_file_viewer` (read-only `file` viewer for `.agy-profile.json`, `.attest.json`, `.council.json`). Host visibility controls presentation only. The server validates requests independently of host filtering.

Use the bundled HTML unless a trusted operator supplies an override via `--ui-html PATH` or `AGY_BRIDGE_UI_HTML` with UI enabled. The file must be UTF-8 HTML within the 10 MiB limit.

## Prompt vs. Automated Work Quick Reference

| What the user actually prompts (1–2 lines) | Everything `agy-bridge` automates behind the scenes (so the user doesn't have to) |
|---|---|
| Show me how to connect my editor to the bridge. | Prints the server configuration and handles MCP requests over standard input and output. |
| Check the Qwen route before I share any code. | Collects gateway and model evidence and reports validation errors. |
| Scan this draft locally and show me a masked version before I send it. | Checks text for sensitive patterns and returns findings and optional redactions. |
| Review only my staged changes with a TEE panel. | Reads the selected Git diff and combines independent reviews. |

Ask your MCP client in plain language. You or an authorized agent can run the corresponding commands.

## Sub-Flows

### UC12.1 · Connect Codex CLI, Claude Code, Cursor or Zed

**What the user actually prompts (1–2 lines)**

> Show me how to connect my editor to the bridge.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Run the first command to print the `mcpServers` JSON entry. In Codex CLI, register a stdio server named `agy-bridge` with command `agy-bridge` and argument `mcp-serve`. Use the printed entry in Claude Code or Cursor. In Zed, put the same command and arguments under `context_servers` for `agy-bridge`.

The client starts the second command. The third illustrates optional server arguments for a specific gateway and a trusted LAN endpoint for `local:*` council models. Replace the host and omit `--allow-lan` for loopback.

```sh
agy-bridge mcp-serve --print-config
agy-bridge mcp-serve
agy-bridge mcp-serve --gateway https://cloud-api.near.ai/v1 --local-url http://review.local:8080/v1 --allow-lan
```

### UC12.2 · `tee_attestation_preflight`

**What the user actually prompts (1–2 lines)**

> Check the Qwen route before I share any code.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Call `tee_attestation_preflight` with `model` set to `Qwen/Qwen3.8-27B` and `verify_crypto` set to `true` for optional cryptographic checks. Inspect `checks`, `errors` and `overall_trust`. Even when `ok` is true, hardware trust can remain unverified. Compare the evidence from a shell with this command.

```sh
agy-bridge attest-evidence Qwen/Qwen3.8-27B --verify-crypto --json
```

### UC12.3 · `privacy_filter`

**What the user actually prompts (1–2 lines)**

> Scan this draft locally and show me a masked version before I send it.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Call `privacy_filter` with the draft in `text` and `mode` set to `redact`. Review `redacted_text` before forwarding it. `warn` reports matches and `block` returns a `blocked` flag the client must honor. Leave `use_tee_classifier` off for local scanning. Enabling it sends text to `openai/privacy-filter`.

The client calls this tool over the running server. Use this command to check the server configuration if the tool is missing.

```sh
agy-bridge mcp-serve --print-config
```

### UC12.4 · `council_review`

**What the user actually prompts (1–2 lines)**

> Review only my staged changes with a TEE panel.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Call `council_review` with `staged` and `tee_only` set to `true`, `preset` set to `tee-security` and `cwd` set to the repository path. For other inputs, supply `text` or `diff_range` instead of `staged`. Optionally pass inline `evidence_text` (max `64 KiB`, Layer-A redacted) and `evidence_kind` (`pytest`, `chrome-devtools`, `android`, `log`, `json`); arbitrary host file paths are never read over MCP. Use `panel` for two to four explicit model IDs. Run the equivalent [staged review](03-multi-model-council.md) from the repository to compare results.

```sh
agy-bridge diff-review --staged --preset tee-security --tee-only
```

### UC12.5 · Opt-in swarm tools (`--enable-swarm-tools`)

**What the user actually prompts (1–2 lines)**

> Let my external editor check my quotas or search my local code index privately.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Default `agy-bridge mcp-serve` exposes only the 3 base tools above. Pass `--enable-swarm-tools` (with `--search-root PATH` for semantic search) to add two opt-in tools:

- **`quota_status`** — read-only quota snapshot (`timeout` clamped to `1.0..15.0`s).
- **`semantic_search`** — queries a pre-built local `.agy_search_index.sqlite` opened read-only (`?mode=ro`), strictly root-jailed to `--search-root` (rejecting absolute paths, `..`, symlinks, DBs `> 50 MiB`, and `> 10,000` chunks before any remote call) with output capped at `<= 32 KiB`. **Disclosure:** while the SQLite index stays local, the **query text** is sent to the remote NEAR AI TEE embedding endpoint (a billable TEE API call).

```sh
agy-bridge mcp-serve --print-config --enable-swarm-tools --search-root .
```

### UC12.7 · Server-side scoping, A2A Agent Cards, optional SDK/ADK adapter & `Watch`-status HTTP MCP

**Server-side capability authorization (`--allow-tools`, `--caller-role`):** `visibility: ["app"]` is a UI presentation hint only, not authorization. Pass `--caller-role external` to hide and block all app-only `ui_*` tools and `ui://` resources (`-32003`), and `--allow-tools privacy_filter,council_review` to restrict exposed and callable tools server-side.

**Read-only A2A Agent Cards (`a2a export|validate`):** Emit and validate sanitized A2A v0.3.0 Agent Cards describing scoped capabilities, trust posture, and auth requirements (`--out` writes mode `0o600`; HTTP cards fail validation without `securitySchemes` and `security`).

```sh
agy-bridge a2a export --skills privacy_filter,council_review --out agent-card.json
agy-bridge a2a validate agent-card.json --json
```

**Optional SDK/ADK router adapter (`adapter status|snippet`):** Core `pyproject.toml` stays stdlib-only (`dependencies = []`). Optional extras `[sdk]` (`google-antigravity`) and `[adk]` (`google-adk`) are probed safely without importing third-party packages.

```sh
agy-bridge adapter status --json
agy-bridge adapter snippet --target sdk --profile swarm-budget
agy-bridge adapter snippet --target adk --allow-tools privacy_filter,council_review
```

**`Watch`-status opt-in Streamable HTTP MCP (`--transport http`):** `stdio` remains the default local-only transport. Streamable HTTP requires explicit `--allow-http-mcp` plus a dedicated `>=32`-character Bridge bearer token (`--http-auth-token-env`, mode-`0o600` `--http-auth-token-file`, or `--ephemeral-http-token`). Antigravity's OAuth 2.0 PKCE client is **not** a Bridge authorization server. HTTP MCP rejects `--enable-ui`, enforces `caller_role="external"`, rejects wildcard/public bind hosts (`--allow-http-lan` required for RFC1918/Tailnet IPs), and checks `Host`/`Origin` headers to block DNS rebinding and CSRF.

```sh
agy-bridge mcp-serve --transport http --print-config
```

## Prerequisites

Complete [initial setup](11-onboarding-and-diagnostics.md). Make `agy-bridge` available to the client process. Use Git for staged reviews and the `verifiers` extra for cryptographic checks.

## Trust, Privacy & Cost

Hardware attestation is currently evidence-only (`overall: unverified`) until upstream verification contracts are published. See [SECURITY.md](../../SECURITY.md#verification-contract-blockers). The `private` profile fails closed by default. Opting in with `--allow-unverified` relaxes the launch check while keeping TEE filtering. `--e2ee` (v3 or v4) encrypts inference transport without independently proving remote enclave execution.

The client already has any text you give it. A filter call cannot retract earlier disclosures or intercept later messages. Review client permissions and panel destinations. Hosted classification and each hosted reviewer can incur charges.

Antigravity Bridge (`agy-bridge`) is an independent, unofficial, MIT-licensed community project. It has no affiliation with, endorsement from or sponsorship by Google LLC or NEAR AI.

## Troubleshooting

- **Server exits immediately** — Remove `--print-config` from the client’s launch arguments. It prints JSON and exits.
- **No tools listed** — Check the executable path in the client environment and restart the server.
- **Empty review** — Check `cwd` and confirm the intended changes are staged.

## Related Video Episodes

| Episode | Topic | Status |
|---|---|---|
| 21 | Use Antigravity Bridge from Other MCP Clients | [Watch Ep 21](https://youtu.be/2mnI0_eO3Pw) |
