# Antigravity Bridge Assistant v1

The original v1 scope below now reflects the Assistant **v1.1** contract. The wheel includes the plugin logo installed as `assets/logo.svg`. Uninstall removes the owned logo while preserving unrelated assets and UI preferences. `agy-bridge mcp-serve --print-config --enable-ui` forwards an explicit `--ui-html` path to the generated command.

## Verified Host Versions (Gate R1.5, 2026-12-21)

Live `aux_pane` acceptance passed in Antigravity Desktop App `2.42.0` and Antigravity IDE `2.8.0` on macOS 15.8.3 (x86_64). Management used `agy` CLI `1.6.1`. CI `50687144853` was 6/6 green.

## Scope and delivery

Team selects, validates and saves defaults. Usage summarizes local spend and offers manual quota refresh. Checks shows local readiness and explicit gateway/default attestation preflight. It does not verify each selected model. No Colab lease management.

Install the opt-in companion with `agy-bridge ui setup`. Use `ui status` and `ui uninstall` for inspection and removal. The directory defaults to `~/.gemini/config/plugins/agy-bridge-ui/`. An explicit `--plugin-dir` takes priority over `AGY_BRIDGE_UI_PLUGIN_DIR`. The plugin starts the installing Python interpreter with `-m agy_bridge.cli.main mcp-serve --enable-ui`.

Only `--enable-ui` publishes the eight tools and `ui://agy-bridge/assistant.html` (`text/html;profile=mcp-app`, no border). The entrypoint advertises an Antigravity `aux_pane` titled Antigravity Bridge with the floating composer hidden. The remaining seven declare `visibility: ["app"]`. This controls discovery in the host UI and provides no authorization. Treat every caller as untrusted. Only `--enable-swarm-tools` enables model-facing quota_status and semantic_search.

Step 2 builds vanilla TypeScript with @modelcontextprotocol/ext-apps, Vite and vite-plugin-singlefile in dev-only `ui/`. Commit the resulting single file to `src/agy_bridge/resources/assistant.html`. Python 3.10+ uses only stdlib at runtime. Trusted operator overrides use `--ui-html` then AGY_BRIDGE_UI_HTML. Limit UTF-8 HTML to 10 MiB. Bundle scripts and styles inline with build-generated hashes under CSP `default-src 'none'` and explicit script-src/style-src hashes. No external assets, network requests or localStorage. Apply live host theme CSS variables. Render all runtime strings as text. Attach validated settings only on user action via app.updateModelContext(). Never auto-send via app.sendMessage().

## Tool input schemas

Each property below maps the registered tool name to its complete inputSchema.

```json
{
  "open_agy_bridge_assistant": {"type": "object", "properties": {"tab": {"type": "string", "enum": ["team", "usage", "checks"]}}, "required": [], "additionalProperties": false},
  "ui_team_state": {"type": "object", "properties": {"mode": {"type": "string", "enum": ["swarm", "council"]}, "search": {"type": "string"}}, "required": [], "additionalProperties": false},
  "ui_team_validate": {"type": "object", "properties": {"mode": {"type": "string", "enum": ["swarm", "council"]}, "preset": {"type": "string"}, "panel": {"type": "array", "items": {"type": "string"}}, "tee_only": {"type": "boolean"}, "dlp_mode": {"type": "string", "enum": ["off", "warn", "redact", "block"]}, "budget_target_usd": {"type": ["number", "null"], "minimum": 0}}, "required": ["mode"], "additionalProperties": false},
  "ui_team_save": {"type": "object", "properties": {"mode": {"type": "string", "enum": ["swarm", "council"]}, "preset": {"type": "string"}, "panel": {"type": "array", "items": {"type": "string"}}, "tee_only": {"type": "boolean"}, "dlp_mode": {"type": "string", "enum": ["off", "warn", "redact", "block"]}, "budget_target_usd": {"type": ["number", "null"], "minimum": 0}, "expected_revision": {"type": "integer", "minimum": 0}}, "required": ["mode", "expected_revision"], "additionalProperties": false},
  "ui_usage_summary": {"type": "object", "properties": {"window": {"type": "string", "enum": ["24h", "7d", "30d"]}, "group_by": {"type": "string", "enum": ["peer", "model"]}, "budget_target_usd": {"type": ["number", "null"], "minimum": 0}}, "required": [], "additionalProperties": false},
  "ui_quota_refresh": {"type": "object", "properties": {"timeout": {"type": "number"}, "check_local": {"type": "boolean"}}, "required": [], "additionalProperties": false},
  "ui_readiness": {"type": "object", "properties": {"mode": {"type": "string", "enum": ["swarm", "council"]}, "panel": {"type": "array", "items": {"type": "string"}}, "tee_only": {"type": "boolean"}, "dlp_mode": {"type": "string", "enum": ["off", "warn", "redact", "block"]}}, "required": [], "additionalProperties": false},
  "ui_attestation_check": {"type": "object", "properties": {"model": {"type": "string"}, "provider": {"type": "string"}, "verify_crypto": {"type": "boolean"}, "gateway": {"type": "string"}}, "required": [], "additionalProperties": false}
}
```

## Results and trust

All tools return text content, structuredContent and boolean isError. Operation failures include an error or validation errors. A negative policy verdict is a successful validation result.

- Open returns initial_tab (team by default), team, usage and readiness. No probe, quota subprocess or remote attestation runs on open.
- Team state returns mode (swarm by default), filtered cached models, presets, dlp_modes and saved state. Only project public model metadata. Exclude credentials, configuration, environment, raw probe output and ledger paths.
- Validate fills omitted settings from factory defaults. Swarm requires a nonempty unique panel. Council resolves an empty panel from its preset and requires 2–4 unique models. Reject ineligible TEE-only selections. Warn about unredacted external traffic under off or warn. Return valid, errors, warnings, enforcement_note, resolved panel, trust_summary, attachment and attachment_label. Invalid selections have no attachment.
- Save validates then replaces the specified mode and returns the full saved state. A stale write returns conflict=true and an error. Reload before retrying.
- Usage defaults to 24h grouped by peer. Return groups, health, spend_usd, calls, tokens, estimated_savings_usd and remaining_usd (target minus spend, null without a target). budget_target_usd is advisory. It imposes no hard proxy spend cap.
- Manual quota refresh defaults to six seconds clamped to 1–15, with check_local false. Return captured_at_utc, antigravity groups and buckets, colab, grok and local_endpoints. Preserve null, unavailable and unsupported.
- Readiness overlays supplied fields on saved defaults. Return local doctor checks without quota or leases, policy_valid, errors, warnings, selected_count, tee_eligible_count, models and attestation_status=unchecked. TEE eligible describes catalog policy. Only evidence can establish verified attestation.
- Attestation uses the configured origin or a trusted NEAR AI HTTPS origin. verify_crypto defaults to false. Return ok for requested checks, status and a limited verification_summary. Keep request binding, gateway quote and model execution distinct.

## Server state

`CONFIG_DIR / "ui_state.json"` starts with this exact shape and factory values.

```json
{"schema_version":1,"revision":0,"updated_at":"1970-01-01T00:00:00+00:00","defaults":{
  "swarm":{"preset":"custom","panel":[],"tee_only":false,"dlp_mode":"warn","budget_target_usd":null},
  "council":{"preset":"frontier","panel":[],"tee_only":false,"dlp_mode":"warn","budget_target_usd":null}
}}
```

Every key is required. No extra keys. Version is integer 1, revision a nonnegative integer and updated_at an ISO timestamp. Both modes use the five team fields other than mode. IDs use bridge ID syntax, with optional `local:`, `codex:`, `grok:` or `claude:` prefixes for models. Reject secret-like strings, invalid DLP modes, boolean numbers and nonfinite or negative budgets. Missing files use factory values. Invalid files return factory values plus corrupt=true and error. Preserve the original until restored or moved.

Serialize writers, compare expected_revision against the latest global revision, increment once and stamp UTC on each eager atomic replacement. Only internal callers can omit the check with None. CLI and skill consumption is deferred to v2.

## V1.1 clarity

Team state and the open result’s team include `mode_descriptions` and `sources`. Each model exposes `source`, `host_label`, `auth_ready`, `auth_label` and `council_eligible`. Readiness reflects local configuration only. Missing credentials trigger a warning. Council rejects Swarm-only routes. Usage adds `peer_labels` and `usage_scope_note` to distinguish bridge traffic from provider quota. See the [acceptance tests](LIGHTWEIGHT_GUI_MCP_APP_ACCEPTANCE_TESTS.md).
