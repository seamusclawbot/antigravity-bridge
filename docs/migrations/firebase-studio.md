# Migrating From Firebase Studio (Sunset Guide)

> **Timeline:** Firebase Studio retires on **March 22, 2027**. Plan and rehearse workflow migrations ahead of the cutoff while keeping secrets, workspace trust boundaries, and rollback paths explicit.

This guide maps Firebase Studio workspaces, templates, and preview/agent workflows onto **Google Antigravity** and **Antigravity Bridge (`agy-bridge`)**.

---

## 1. Workspace, Environment & MCP Inventory

1. Export repository configs, dev-environment files, and MCP server lists from Firebase Studio **without** copying raw secret values into source control.
2. Inspect every primary and secondary data hop offline and test strict DLP with zero secret echo:

```bash
agy-bridge privacy explain --profile swarm-hybrid --json
agy-bridge privacy simulate --file ./workspace-env-redacted.txt --dlp block --json
agy-bridge privacy validate --profile swarm-tee --policy tee_required
```

3. Record which workflows need:
   - **External cloud models** (`connect gemini`, `connect openai`, `connect anthropic`, `connect grok`)
   - **Confidential TEE-classified routes** (`run private`, `swarm-tee`)
   - **Local / offline execution** (`connect ollama`, `connect mlx`, `connect litert`, `local-model silicon`)
   - **Temporary cloud GPUs** (`colab hosted`, `kaggle`, `graduate`)

---

## 2. Mapping Firebase Studio Capabilities to Antigravity + `agy-bridge`

| Firebase Studio Capability | Antigravity + `agy-bridge` Equivalent | Key Note |
| :--- | :--- | :--- |
| Cloud workspace & editor | Antigravity IDE / Desktop App / `agy` CLI | Pair with Method 2 Remote Control for mobile supervision |
| Workspace model routing & caps | `agy-bridge gateway {inspect,generate,validate}` | Emits Enterprise Gateway `admin_settings.json` fragments |
| External/local LLM switching | `agy-bridge connect <preset>` / router profiles | Keeps `dependencies = []` and enforces `SpendFuse` where priced |
| MCP tool integrations | `agy-bridge mcp-serve` (`stdio`) | `--untrusted-workspace` guards restricted repos |
| Scheduled checks / automation | `agy-bridge sidecar install` + `watchdog` | Requires Desktop App (`agy --hub` does not start Sidecars) |
| Model compatibility validation | `agy-bridge compat check --tools-only` | Cross-checks snapshot hashes and local `probe.json` |

*(Note: ACP in JetBrains/Zed supports the `genai` wire protocol only; OpenAI-gateway configs do not connect over ACP.)*

---

## 3. Dry-Run Rehearsal & Regression Verification

1. Check model and accelerator compatibility for your local machine:
   ```bash
   agy-bridge local-model silicon
   agy-bridge compat check --tools-only --json
   ```
2. Run representative tasks inside isolated sandboxes (`--sandbox-mode disposable_tempdir`) and rank candidates empirically by cost per successful task:
   ```bash
   agy-bridge eval qualify --candidates nearai:Qwen/Qwen3.8-27B --json
   ```
3. Attach sanitized test/browser/device evidence to a pre-cutover adversarial review:
   ```bash
   agy-bridge diff-review --staged --evidence pytest:pytest.log --preset fast
   ```

---

## 4. Cutover & Rollback Checklist

- [ ] Secrets stripped locally; `privacy simulate --dlp block` verified with zero leaked values.
- [ ] All active routes checked with `privacy validate` and `compat check --strict`.
- [ ] Existing Firebase Studio workspace exported read-only before changing team defaults.
- [ ] Keep isolated launch profiles (`--isolated`) available during parallel transition so rollback requires only switching back to the prior workspace profile or configuration.
- [ ] Do **not** assume `hooks.json` enforces mandatory DLP (user/workspace hooks fail **open** since CLI `1.5.25`); enforce strict DLP inside `GatewayProxy` and Bridge CLI flags.
