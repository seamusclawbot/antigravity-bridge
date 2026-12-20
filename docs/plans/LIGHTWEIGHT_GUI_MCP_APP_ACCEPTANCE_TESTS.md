# Assistant V1.1 acceptance tests

## Running the checks

From the repository root, with UI dependencies and the browser harness installed, run `cd ui && npm run test:e2e`. Step 1 has no `test:e2e` script yet. Record browser coverage as pending until the UI harness lands. Use mocked host events, catalog, auth, ledger, quota and evidence for deterministic results.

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
