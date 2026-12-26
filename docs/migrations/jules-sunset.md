# Migrating From Jules (Sunset Guide)

> **Timeline & Operating Constraint:** Jules entered **read-only mode after November 11, 2026** and retires on **December 31, 2026**. Because live dual execution is no longer possible, compare replacements strictly against **sanitized historical exports and local baselines**.

This guide maps exported Jules workflows onto **Google Antigravity** and **Antigravity Bridge (`agy-bridge`)** without leaking credentials or committing unverified assumptions.

---

## 1. Local Secret Stripping & Export Inventory

Before sending any exported Jules configuration, task prompt, or environment dump to an AI model or repository commit:

1. Keep raw exported bundles outside your repository (e.g., inside a `0o700` local directory).
2. Remove or redact environment secret values locally and verify with zero secret echo:

```bash
agy-bridge privacy simulate --file ./sanitized-export.json --dlp block --json
```

3. Inventory each historical task's:
   - **Model/provider dependency** (and whether it requires TEE, local-only, or external cloud routing)
   - **Schedule/trigger** (manual vs. recurring cron)
   - **Tool/permission scope** (read-only audit vs. branch/PR write)
   - **Historical output artifact** (baseline diff, test pass/fail, or summary)

---

## 2. Mapping Jules Workflows to Antigravity + `agy-bridge`

| Legacy Jules Pattern | Recommended Replacement | Key Flag / Guardrail |
| :--- | :--- | :--- |
| One-shot coding / triage task | `agy-bridge pro exec` (or Antigravity IDE/CLI) | `--fresh-context --strict-dlp` prevents inherited context leaks |
| Multi-model / adversarial diff review | `agy-bridge council` / `diff-review --staged` | Attach sanitized logs with `--evidence pytest:out.log` |
| Scheduled nightly repo audit | `agy-bridge watchdog council-audit` + `sidecar install` | Draft-only output (`0o600`), Desktop App required for Sidecars |
| Historical baseline comparison | `agy-bridge eval run` / `eval rank` | Use `--sandbox-mode disposable_tempdir` |
| Model compatibility check | `agy-bridge compat check` | Flags stale snapshots across Antigravity versions |

---

## 3. Antigravity Surface Boundaries

| Surface | Compatibility Note |
| :--- | :--- |
| **Antigravity CLI / IDE / Desktop App** | Full support for Method 1 (`GatewayProxy`) and Method 2 (hybrid plugins + MCP). |
| **Desktop-App Sidecars (`sidecar.json`)** | Run in the **Antigravity Desktop App**; do **not** start in `agy --hub`. |
| **`agy --hub` (local Web UI)** | Treats opened workspaces as trusted and excludes `--print`, Sidecars, and shared-server flags. |
| **ACP (`agy acp` — JetBrains / Zed)** | Supports the **`genai` wire protocol only**; OpenAI-gateway configs fail to connect. Use Method 2 or stdio MCP instead. |
| **User/workspace `hooks.json`** | Fail **open** on errors (CLI `1.5.25+`); never rely on hooks as your mandatory DLP boundary. |

---

## 4. Historical-Baseline Dry-Run Replay & Rollback Checklist

- [ ] Strip all exported secret values locally; confirm `privacy simulate --dlp block` exits cleanly.
- [ ] Run `agy-bridge compat check --tools-only` against your installed `agy` version before selecting default models.
- [ ] Replay representative sanitized prompts against your saved historical outputs in dry-run or isolated sandbox mode (`--sandbox-mode disposable_tempdir`).
- [ ] Verify trust labels (`execution_location`, `attestation`, `pricing_source`) match policy before promoting any route.
- [ ] Retain the sanitized historical export archive read-only so any workflow that fails acceptance can be paused cleanly or reassigned.
