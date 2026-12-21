# Assistant V1.1 acceptance tests

## Running the checks

From the repository root, with UI dependencies and the browser harness installed, run `cd ui && npm run test:e2e`. For strict execution, run `cd ui && npm run test:e2e -- --require-browser` from the repository root. A missing browser fails the strict run and skips the normal run. Use mocked host events, catalog, auth, ledger, quota and evidence for deterministic results.

Run `cd ui && npm run screenshots` from the repository root to generate the six sanitized documentation screenshots in `docs/assets/assistant/`.

For a quick manual check in an Antigravity test profile with the UI plugin enabled, invoke `open_agy_bridge_assistant`. Toggle the host theme, search for Codex, select it with a catalog model and switch from Swarm to Council. Return to Swarm, attach once and edit the selection. Inspect the context pill, Usage and Checks before closing and reopening the pane. Leave the prompt unsent. Exercise persistence only in a disposable profile.

## AT-1 Launch & Theme

Open with no tab argument. Team opens in the Antigravity Bridge side pane with the floating composer hidden. Switch light to dark and back. Text, focus indicators and controls stay readable without reloading or losing selections. Opening makes zero remote calls or CLI version probes.

## AT-2 Team Picker, Host, Auth & Mode

Seed a TEE model, cloud model, local model and unauthenticated Codex. Search independently by ID, provider, host and source. Each matching route appears once. Verify NEAR AI · TEE-hosted, NEAR AI · Cloud proxy, Local / Self-hosted and Codex · Subscription labels. OAuth login takes precedence over Key set. A missing login shows Not configured and warns in Swarm. Swarm explains preferences and advisory budget. Council explains concurrent review and accepts 2–4 distinct callable models. Codex blocks Council attachment. TEE-only rejects cloud and local selections.

## AT-3 State Persistence

Save one Swarm model at revision 0 and reopen. Revision is 1, the selection persists and Council defaults are unchanged. A second save using revision 0 reports conflict and leaves revision 1 intact. Invalid preferences never write. A corrupt file survives reload unchanged with an error and factory defaults.

## AT-4 Context Pill & Drift

Validate and attach a valid panel. Exactly one context update occurs and the pill shows the mode and model count. Edit the panel or budget. The pane indicates the attached context is stale until explicitly reattached. Invalid selections cannot attach. No action sends a chat message.

## AT-5 Usage & Quota Clarity

Seed one local call at $0 and one NEAR AI call at $2 within 24 hours. A $3 target shows two calls, $2 spend and $1 remaining. Local / Self-hosted ($0) includes LAN traffic. Grouping by model preserves totals. The scope note directs built-in Google usage to Provider quota. Only manual refresh requests quota. Missing values remain unavailable.

## AT-6 Checks & Attestation Separation

Select a TEE model and open Checks. Eligibility counts one and attestation stays unchecked. Only explicit preflight fetches evidence. A valid gateway quote alone leaves model execution unverified. Failed checks never show verified.

## AT-7 Isolation & Regression

Run the following from the repository root with loopback binding available.

```sh
./.venv/bin/pytest -q tests/test_v2_2_s2_3_proxy_router_e2e.py tests/test_mcp_app.py tests/test_v2_3_mcp_app_ui.py tests/test_secret_hygiene.py tests/test_use_case_matrix_coverage.py
```

All tests pass. Synthetic physical model rows go only to each test’s temporary ledger. Explicit test overrides still work. Inspect mocked responses for absence of dummy keys, headers and session paths. With UI disabled, its tools and resource remain absent.

## Recorded Acceptance Evidence — Gate R1.5 (2026-12-21)

**Environment** — macOS 15.8.3 (Build 24H241, x86_64), bridge baseline `02bb31d` (`main`, `agy-bridge 2.2.0`), `agy` CLI `1.6.1`. Installation via `agy-bridge ui setup` used a pinned `.venv` wrapper in the default user plugin directory. `agy plugin validate --strict` passed with zero missing-logo advisories and `mcpServers 1`.

### Automated / Mocked-Host Coverage

- Mocked-host Chromium E2E (`cd ui && npm run test:e2e -- --require-browser`) covered `AT-1`–`AT-7` with **7/7 PASS**.
- Python regression results were `91 passed, 4 subtests passed` for `AT-7` and `347 passed, 1 skipped, 4 subtests passed` for the full suite.
- CI run `50687144853` was **6/6 green** across Python 3.10–3.13, `dist-test` wheel proof and `frontend` build, drift check and strict E2E.

### Live Host Evidence

**Installed wrapper stdio probe** — With isolated `XDG_CONFIG_HOME`, the wrapper exposed 11 tools and served `ui://agy-bridge/assistant.html` (`text/html;profile=mcp-app`, 467,050 bytes). It wrote 0 stderr bytes and exited with code 0.

- `ui_team_state` returned 69 models across `claude`, `codex`, `grok`, `local` and `nearai`. Auth labels included `Key needed`, `Local (no key)`, `Not configured` and `OAuth login`.
- `ui_team_validate` returned valid. `ui_team_save` advanced revision `0 -> 1` and rejected stale revision 0 (`isError: true`, `conflict: true`). Reopening preserved revision 1. Both `ui_usage_summary` and `ui_readiness` passed.

**Disposable plugin lifecycle** — `ui setup`, the `--force` upgrade and `ui status` (`installed: true`, `missing: []`) passed. `ui uninstall` removed all four owned files and preserved unrelated files under `assets/` and `bin/`. Reinstallation passed.

#### Live Host Acceptance — Antigravity Desktop App `2.42.0` & Antigravity IDE `2.8.0`

The user verified the interactive walkthrough on 2026-12-21 using the approved Option B fast path. No separate `--user-data-dir` profile was needed or used. Post-test checks confirmed the temporary `ui_state.json` was absent. Host logs contained 0 `agy-bridge-ui` errors or warnings.

| Check | Antigravity Desktop App 2.42.0 | Antigravity IDE 2.8.0 |
| --- | --- | --- |
| AT-1 · Launch in `aux_pane` and toggle Light/Dark | PASS | PASS |
| AT-2 · Search, source/auth labels, Swarm ↔ Council and validation | PASS | PASS |
| AT-3 · Save → Close → Reopen preserved preferences | PASS | PASS |
| AT-4 · Attach → Context Pill → Stale Drift → Clear → Reattach with **zero automatic prompt submissions** | PASS | PASS |
| AT-5 · Usage and manual quota refresh | PASS | PASS |
| AT-6 · Checks wording for gateway and default preflight scope | PASS | PASS |
| AT-7 · Isolation and regression | PASS | PASS |
| Plugin Logo & Lifecycle · Local SVG display and disable/re-enable | PASS | PASS |

Desktop App 2.42.0 also verified live `open_agy_bridge_assistant` tab switching among `team`, `usage` and `checks`.

**Non-blocking polish note:** `ui_team_validate` emits `"Swarm · 1 models"`. Track singular `model` for a count of 1 as a follow-up.
