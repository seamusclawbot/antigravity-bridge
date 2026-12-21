# Antigravity Bridge (`agy-bridge`) — `v2.3.0` Release Readiness Plan

## 1. Purpose & Non-Negotiable Release Principles

**Release:** `v2.3.0 — Antigravity Bridge Assistant`
**Bridge version:** `2.3.0` · **Assistant UI contract:** `v1.1` · **`ui_state.json` schema:** `1`
**Baseline:** `main` at `a6c47ac` — **325 passed, 1 skipped** Python tests · **AT-1–AT-7 7/7** Chromium E2E.
**Author:** GPT-6.3 Astra, following Gate R0 approval.

The release makes the bridge's existing capabilities discoverable through a lightweight, opt-in **Antigravity Desktop App & IDE side pane**. Developers can choose an AI team, check usage and readiness, save preferences, and explicitly attach those preferences to their next prompt.

- **Prompt-first:** Lead with what developers want to accomplish. Keep installation, protocol details and CLI alternatives available one level deeper.
- **One coherent release:** Ship product hardening, packaging, live host acceptance, UC14, documentation, screenshots, Episode 26 and launch materials together.
- **Honest boundaries:** Preserve explicit user control over context attachment, prompt submission, network probes, routing, privacy and spend enforcement.
- **Backward compatibility:** Preserve existing CLI workflows, peer plugins, native `/swarm`, router profiles and default outbound MCP behavior.
- **No premature publication:** Obtain human script approval before paid synthesis. Keep Episode 26 `Unlisted` until the corresponding documentation is live on `main`.
- **Evidence over assumptions:** Record actual test counts, host versions, validation results, release SHA and published links at the gate where each becomes available.

### Execution Model & Session Baton

- **Primary delegated smart model:** GPT-6.3 Astra (`codex exec --model gpt-6.3-astra`) for substantial drafting, implementation, test design and independent review across all gates.
- **Session-per-gate:** Start each session from `ResumeWork.md`, this plan and the preceding gate's recorded evidence. Treat R3a and R3b as separate sessions.
- **Delegation discipline:** Give Astra bounded file ownership, acceptance criteria and verification commands. Review the resulting diff and independently validate material claims.
- **Baton:** Update `ResumeWork.md` before every handoff with completed items, commit SHA, test results, unresolved blockers, approval state and the exact next action.
- **Safety:** Use disposable fixtures and profiles. Keep credentials, personal configuration, raw account details, paid-service secrets and unpublished URLs out of tracked files and delegated prompts.
- **Gate closure:** Mark a gate complete only after its required evidence exists. Preserve failed checks and outstanding manual work explicitly.

### Gate Status

| Gate | Deliverable | Status |
| :---: | :--- | :---: |
| **R0** | Release decisions, scope & approved execution plan | **Done** |
| **R1** | Product hardening, packaging, CI, matrix tests & live host acceptance | **Done** |
| **R2** | UC14, documentation, screenshots & launch copy | **Done** |
| **R3** | Episode 26 script approval, production preparation & render handoff | **Next** |
| **R4** | MP4 verification, Unlisted upload, metadata staging & URL sync | Pending |
| **R5** | Version bump, verification, CI, tag, release & public launch | Pending |

## 2. Mandatory Product Truth Table — Assistant `v1.1`

Apply these boundaries consistently to the UI, tests, playbooks, screenshots, video narration, release notes and launch posts.

| Subject | Required Product Truth |
| :--- | :--- |
| **Host availability** | Antigravity Desktop App and IDE support the `aux_pane` experience subject to live host acceptance. The CLI provides installation, management and existing terminal workflows. |
| **Opening the pane** | Install the opt-in `agy-bridge-ui` plugin and invoke `open_agy_bridge_assistant` in a compatible host. |
| **Attach** | Explicit Attach uses `updateModelContext`. Never call `sendMessage`, submit a prompt, start a council or launch a swarm automatically. |
| **Attachment drift** | Editing preferences after attachment can leave stale context. Clearly distinguish saved, current and attached state. Explain Clear and Reattach. |
| **Saved preferences** | Schema `1` `ui_state.json` stores UI-scoped preferences for Swarm and Council. CLI and skill consumption is deferred to Assistant v2. |
| **Budget target** | `budget_target_usd` is advisory. The existing per-session `--max-spend-usd` `SpendFuse` provides runtime spend enforcement where configured. |
| **Usage & savings** | Show available ledger data and clearly qualified estimates. Missing records, unavailable prices and incomplete provider coverage must remain visible. |
| **Quota** | Provider quota refresh is an explicit action. Distinguish provider-reported limits from local usage, subscription availability and estimated cost. |
| **Attestation** | Network evidence checks require explicit action. Distinguish evidence retrieval, optional cryptographic verification and failure or unavailable states. |
| **TEE eligibility** | TEE-hosted or TEE-eligible does not establish verified execution for an individual request or every selected model. |
| **Checks scope** | Describe the implemented gateway/default attestation preflight precisely. Never imply individual verification of every selected team member. |
| **Auth indicators** | Local configuration and credential-presence indicators cannot establish remote authentication, entitlement, balance or successful inference. |
| **DLP** | A saved or attached DLP preference expresses intent. Actual protection depends on the execution path and applicable runtime enforcement. |
| **MCP visibility** | `visibility: ['app']` controls tool presentation. Maintain server-side validation and security boundaries independently of host visibility. |
| **Colab** | Assistant v1.1 does not acquire, release or manage Colab leases. Retain existing CLI and swarm workflows. |
| **Runtime** | Ship the stdlib-only Python bridge with a prebuilt, self-contained HTML resource. Node, TypeScript, Vite and Chromium are development/test dependencies. |

## 3. Detailed Release Gates

### Gate R0 — Release Scope & Execution Decisions *(Completed)*

- [x] **R0.1** Approve `v2.3.0 — Antigravity Bridge Assistant`, UI contract `v1.1` and state schema `1`.
- [x] **R0.2** Approve UC14 and Episode 26, expanding the collection to **14 playbooks / 27 episodes**.
- [x] **R0.3** Approve evergreen channel branding and GitHub social preview artwork without baked-in episode or use-case counts.
- [x] **R0.4** Keep `ui_state.json` UI-scoped for this release. Defer automatic CLI/skill consumption to Assistant v2.
- [x] **R0.5** Include an original local `assets/logo.svg` in the wheel and installed UI plugin.
- [x] **R0.6** Approve GPT-6.3 Astra delegation and a dedicated Reddit announcement covering the Assistant and the complete Version 2 capability story.
- [x] **R0.7** Author this execution-ready readiness plan following approval of the decisions above.

### Gate R1 — Product Hardening, Packaging, CI, Matrix Tests & Live Host Acceptance

**Objective:** Prove that a developer can install, upgrade, open, use and remove the Assistant safely from a packaged bridge release.

#### R1.1 — UI Plugin Lifecycle & Local Logo

- [x] Create a small original SVG at `src/agy_bridge/resources/assets/logo.svg`. Use local vector geometry without scripts, remote references, embedded secrets or external fonts.
- [x] Extend `[tool.setuptools.package-data]` in `pyproject.toml:67–68` to include `resources/assets/*.svg` alongside the existing profiles and HTML.
- [x] Update `src/agy_bridge/peers/ui_plugin.py:14,26–37` to include `assets/logo.svg` in `FILES`, load the packaged asset and reference it correctly from `plugin.json`.
- [x] Install through the existing safe-write mechanism. Preserve executable wrapper permissions and ordinary read permissions for the manifest, configuration and SVG.
- [x] Extend uninstall at `src/agy_bridge/peers/ui_plugin.py:52–65` to remove owned files and empty owned directories, including `assets/`, while preserving unrelated files.
- [x] Test fresh install, repeated setup, dry-run, incomplete installation, upgrade from a pre-logo plugin, `--force`, uninstall, repeated uninstall and reinstall.
- [x] Cover malformed/unrecognized manifests, symlink safety, unrelated files under both `assets/` and `bin/`, and status reporting after partial removal.
- [x] Run strict validation against the installed plugin. Require **zero missing-logo advisory warnings** and no new validation errors.

#### R1.2 — MCP Resource, State & Product Hardening

- [x] Preserve UI-only state consumption. Test independent Swarm/Council defaults, schema handling, revision conflicts, invalid input and safe persistence.
- [x] Verify the packaged default `ui://agy-bridge/assistant.html` resource and explicit `--ui-html` override precedence (`src/agy_bridge/cli/main.py:1784`).
- [x] Cover missing, invalid UTF-8 and oversized HTML. Ensure failures are actionable and server diagnostics cannot corrupt the stdio JSON-RPC stream.
- [x] Verify `--print-config` represents the effective UI-enabled invocation. Document any override-path handling or omission explicitly and test the resulting configuration.
- [x] Verify wrapper interpreter portability (`src/agy_bridge/peers/ui_plugin.py:31–37`). Document reinstalling with `--force` after moving/removing the original interpreter or virtual environment.
- [x] Review the Checks tab and `ui_attestation_check` invocation at `ui/src/main.ts:356`. The request supplies `verify_crypto` without a selected-model list.
- [x] Correct any per-model verification implication in labels, success messages, errors, evidence summaries and accessibility text. Test the gateway/default preflight wording.
- [x] Reconfirm explicit Attach, Clear, Reattach, stale-state warnings, manual quota refresh, explicit attestation and **zero auto-send** behavior.

#### R1.3 — Matrix Coverage & Browser Verification

- [x] Expand `tests/test_use_case_matrix_coverage.py:100–124` to exercise all four MCP configurations independently.

| MCP Invocation | Expected Coverage |
| :--- | :--- |
| `mcp-serve` | Existing default tools only. UI resource and opt-in swarm tools absent. |
| `mcp-serve --enable-swarm-tools` | Default tools plus `quota_status` and `semantic_search`. UI absent. |
| `mcp-serve --enable-ui` | Default tools plus the Assistant opener, seven app tools and Assistant HTML resource. Swarm additions absent. |
| `mcp-serve --enable-ui --enable-swarm-tools` | Union of both opt-in sets, one Assistant resource and no duplicate tool names. |

- [x] Assert exact exposure, documented names, resource URI, resource readability and unavailable-resource behavior. Retain existing CLI, preset and profile assertions.
- [x] Use the seven-tool contract in `tests/test_v2_3_mcp_app_ui.py:21–22`. Keep the playbook minimum change for R2 alongside UC14.
- [x] Fix `ui/tests/e2e.mjs:10–17`, where missing Chrome/Chromium currently prints `SKIP` and exits successfully.
- [x] Add `--require-browser` support through `npm run test:e2e -- --require-browser`. Fail visibly with a nonzero exit when a browser is missing in strict mode.
- [x] Retain convenient optional local skipping outside strict mode. Test both modes and require actual AT-1–AT-7 execution for release evidence.

#### R1.4 — CI & Installed-Wheel Proof

- [x] Extend `.github/workflows/ci.yml` with disposable-directory `ui setup`, `ui status` and `ui uninstall` smoke checks. Parse JSON and assert dry-run operations leave the filesystem unchanged.
- [x] Check installed `mcp_config.json` and wrapper behavior for `--enable-ui` and absence of unintended `--enable-swarm-tools`.
- [x] Exercise `mcp-serve --print-config --enable-ui`, parse the output and assert the intended invocation and flag isolation.
- [x] Extend the existing `dist-test` job (`.github/workflows/ci.yml:130`) to install the built wheel into a clean environment and change to an unrelated temporary directory.
- [x] Assert `importlib.resources.files('agy_bridge.resources').joinpath('assistant.html').is_file()`, strict UTF-8 decoding and `0 < size <= 10 * 1024 * 1024` bytes.
- [x] Assert the SVG is bundled. Start the installed `agy-bridge mcp-serve --enable-ui`, initialize MCP, list/read the Assistant resource and compare its content with the packaged HTML.
- [x] Run the installed-wheel proof without Node, frontend dependencies, checkout imports or `PYTHONPATH` assistance. Require clean initialization, valid protocol output and clean shutdown.
- [x] Add a **frontend** CI job with a pinned compatible Node version, `cd ui && npm ci && npm run typecheck && npm run build`, then check the generated tracked HTML for drift.
- [x] Provision Chrome/Chromium explicitly in CI and run strict E2E. Preserve Python **3.10–3.13** coverage, existing distribution checks and launcher smoke tests.

#### R1.5 — Mandatory Live Host Acceptance

- [x] Verify both hosts using the approved Option B fast path. Record host versions, OS, bridge SHA and installation method. Isolated stdio and disposable plugin lifecycle probes supplemented the walkthrough. No separate `--user-data-dir` was used. Post-test checks confirmed `ui_state.json` was absent (see acceptance record).
- [x] Run AT-1–AT-7 from `docs/plans/LIGHTWEIGHT_GUI_MCP_APP_ACCEPTANCE_TESTS.md` against each real host. Record individual outcomes, distinguishing mocked browser coverage from live evidence.
- [x] Verify opening in `aux_pane`, light/dark theme switching, search, source/auth labels, Swarm/Council mode changes, validation, persistence and reopening.
- [x] Attach once, inspect the host context pill, edit preferences, verify stale drift, clear and reattach. Confirm **zero automatic prompt submissions** throughout.
- [x] Exercise Usage and Checks with sanitized fixtures or authorized test accounts. Record unavailable-provider states and the scope of any explicit live probe.
- [x] Verify disable/re-enable in both hosts and test forced upgrade, uninstall, cleanup and reinstall in a disposable plugin directory. Confirm unrelated files survive and account for temporary user state.
- [x] Record sanitized evidence in the acceptance document. A failed or untested required host remains an R1 blocker.

#### Gate R1 Verification Commands

Run from the repository root after implementing the strict browser flag and CI changes. Use an installed editable development environment.

```bash
set -euo pipefail
AGY="$PWD/.venv/bin/agy-bridge"
TMP_UI="$(mktemp -d)"
PLUGIN="$TMP_UI/agy-bridge-ui"
./.venv/bin/python -m compileall -q src/agy_bridge
./.venv/bin/pytest -v tests/test_v2_3_mcp_app_ui.py tests/test_use_case_matrix_coverage.py tests/test_secret_hygiene.py
./.venv/bin/pytest -v
"$AGY" ui setup --plugin-dir "$PLUGIN" --dry-run --json | python3 -m json.tool
test ! -e "$PLUGIN"
"$AGY" ui setup --plugin-dir "$PLUGIN" --json | python3 -m json.tool
"$AGY" ui status --plugin-dir "$PLUGIN" --json | python3 -m json.tool
test -s "$PLUGIN/assets/logo.svg"
grep -R -q -- '--enable-ui' "$PLUGIN/bin"
if grep -R -q -- '--enable-swarm-tools' "$PLUGIN"; then exit 1; fi
"$AGY" ui setup --plugin-dir "$PLUGIN" --force --json | python3 -m json.tool
"$AGY" mcp-serve --print-config --enable-ui | python3 -m json.tool
"$AGY" ui uninstall --plugin-dir "$PLUGIN" --dry-run --json | python3 -m json.tool
test -f "$PLUGIN/plugin.json"
"$AGY" ui uninstall --plugin-dir "$PLUGIN" --json | python3 -m json.tool
test ! -e "$PLUGIN/plugin.json"
(cd ui && npm ci && npm run typecheck && npm run build && npm run test:e2e -- --require-browser)
git diff --exit-code -- src/agy_bridge/resources/assistant.html
"$AGY" doctor --offline
"$AGY" doctor --swarm --offline --json
"$AGY" build --all-profiles --all-targets --offline --dry-run
git diff --check
```

**Exit criteria:** Green Python and strict browser suites, reproducible HTML, installed-wheel proof, clean plugin validation and recorded live acceptance in both hosts. Stage intentional HTML regeneration before running the drift check.

### Gate R2 — UC14, Matrix Reconciliation, Playbooks, Core Docs, Screenshots & Reddit Release Note

#### R2.1 — New Playbook: UC14

- [x] Create `docs/use-cases/14-lightweight-side-pane-ui.md` — **Choose Your AI Team, Check Usage and Attach Preferences in Antigravity**.
- [x] Lead with a realistic developer prompt, a screenshot and a short happy path. Include prerequisites, expected results, trust boundaries, recovery steps and related playbooks.

| Flow | Prompt-First Entry Point | Required Coverage |
| :--- | :--- | :--- |
| **UC14.1** | “Open the Bridge Assistant beside my conversation.” | Install, status, enable/reload and open in App & IDE. Explain CLI-only alternatives. |
| **UC14.2** | “Help me choose a team for this code review.” | Swarm vs Council, search, model/provider sources, peers, local auth indicators and TEE eligibility. |
| **UC14.3** | “Save this team and attach it to my next prompt.” | Validate, save, attach, inspect context, edit, detect drift, clear and reattach. User submits explicitly. |
| **UC14.4** | “What have I spent, and what quota is left?” | Usage windows, groupings, estimated savings, advisory targets, manual provider refresh and hard-cap alternative. |
| **UC14.5** | “Is my setup ready for a private review?” | Readiness, missing credentials, routing/DLP caveats, explicit gateway attestation and optional verification. |
| **UC14.6** | “Repair or remove the pane without losing unrelated settings.” | Troubleshooting, interpreter changes, upgrade/force, HTML override, uninstall, retained preferences and deliberate cleanup. |

#### R2.2 — `docs/USE_CASE_MATRIX.md` Reconciliation

- [x] Update the release baseline to `v2.3.0`, trust table, plugin inventory, UI resource, CLI command ownership and **14-playbook** index.
- [x] Assign primary ownership of `ui setup`, `ui status`, `ui uninstall` and `open_agy_bridge_assistant` to UC14.
- [x] Assign all seven app tools to UC14 — `ui_team_state`, `ui_team_validate`, `ui_team_save`, `ui_usage_summary`, `ui_quota_refresh`, `ui_readiness`, `ui_attestation_check`.
- [x] Cross-reference UC12 for MCP exposure, `ui://agy-bridge/assistant.html`, flag combinations and protocol boundaries. Cross-reference UC11 for installation and diagnostics.
- [x] Update Section 4C to the **27-Episode Blueprint**. Add Episode 26 as **Planned** with UC14 ownership and accurate related links.
- [x] Raise the minimum playbook baseline from `12` to `14` in `tests/test_use_case_matrix_coverage.py:129`. Preserve on-disk/index equality and backlink assertions.

#### R2.3 — Existing Playbooks

| Scope | Playbooks | Required Changes |
| :--- | :--- | :--- |
| **Primary** | `03` Council · `05` Quotas & Outages | Team selection vs execution, quota refresh, unavailable providers and recovery. |
| **Primary** | `07` Private Routing · `10` Budget & Ledger | Eligibility vs verification, gateway scope, Usage, estimates, advisory targets and `SpendFuse`. |
| **Primary** | `11` Onboarding · `12` Outbound MCP · `13` Swarm & Virtual Router | Plugin lifecycle, host boundaries, UI resource/tools, attachment semantics and existing execution workflows. |
| **Callout** | `01` Models & Routing · `04` Debugging · `06` Local/LAN · `09` Subscriptions & DLP | Short contextual UC14 link and relevant source, privacy or workflow caveat. |
| **Unchanged** | `02` Colab/Hugging Face Lab · `08` Private Non-Chat Utilities | Preserve existing content. No Assistant expansion. |

- [x] Update all **seven Primary** and **four Callout** playbooks. Verify command examples against the parser and avoid duplicating the entire UC14 tutorial.

#### R2.4 — Nine Core Documents & Acceptance Records

| Document | Required Update |
| :--- | :--- |
| `README.md` | Assistant introduction, sanitized hero screenshot, quick start, UC14, host support, 14 playbooks and 27-episode navigation. |
| `UserGuide.md` | End-to-end installation, team selection, usage, checks, attachment, troubleshooting, retention and CLI alternatives. |
| `ArchitectureGuide.md` §19 | MCP App architecture, stdio/resource flow, trust boundaries, state schema, packaged HTML and frontend build process. |
| `ExecutiveBrief.md` | Developer value, adoption path, Version 2 capability summary and accurate operational limitations. |
| `SECURITY.md` | UI visibility, local data, attachment, DLP, explicit probes, credential indicators and override-resource trust. |
| `CHANGELOG.md` | Draft `2.3.0` entry covering features, packaging, security boundaries, compatibility and verification. |
| `CONTRIBUTING.md` | Frontend prerequisites, reproducible build, strict browser tests, wheel checks and live host acceptance. |
| `docs/gateway-capability-matrix.md` | Add the P2 Assistant cross-link and distinguish gateway preflight from per-model evidence. |
| `docs/VIDEO_SCRIPT.md` | Clearly archive the historical script or refresh its active navigation to the current series and UC14. |

- [x] Reconcile `docs/plans/LIGHTWEIGHT_GUI_MCP_APP_V1_SPEC.md` with contract `v1.1`. Preserve historical context and add the actual verified host versions from R1.
- [x] Replace stale “no `test:e2e` script yet” text at `docs/plans/LIGHTWEIGHT_GUI_MCP_APP_ACCEPTANCE_TESTS.md:5` with current normal/strict commands and recorded coverage.
- [x] Capture **Team, Usage and Checks in both App and IDE** using disposable, sanitized data. Remove account identifiers, paths, keys, private prompts and sensitive ledger details.
- [x] Store six optimized screenshots under a consistent tracked documentation asset directory. Supply meaningful alt text and use representative images in README and UC14.

#### R2.5 — Dedicated GPT-6.3 Astra Deliverable: Reddit Release Note & Launch Posts

- [x] Delegate a standalone, engaging **Reddit Release Note / Announcement Post** in `docs/youtube-series/LAUNCH_POSTS.md`. Lead with the problem of choosing a team and understanding cost without leaving Antigravity.
- [x] Introduce the new `agy-bridge-ui` App/IDE plugin with a concrete choose → check → attach example and a short installation/opening path.
- [x] Tell the **complete Version 2 story (`v2.0`–`v2.3.0`)** in accessible language, including all of the following capability groups.
  - Modular stdlib-only `agy-bridge`, dynamic frontier refresh, Two-Layer DLP, council and diff-review workflows.
  - `connect` presets, Codex/Claude/Grok peers, private TEE vision, search and transcription.
  - Outbound stdio MCP, unified quota visibility and per-session `SpendFuse`.
  - Native `/swarm` helpers and the multi-upstream Virtual Router alongside the new Assistant.
- [x] Include accurate provider costs, subscription limits, local-model trade-offs, TEE evidence boundaries, manual probes, attachment behavior and advisory budget semantics.
- [x] Replace stale `275+` claims with verified contemporaneous test counts. Refresh the numbers again at R5 and distinguish Chromium tests from live host acceptance.
- [x] Refresh the **GitHub Release**, **NEAR AI Discord**, **Show HN** and **four-post X thread** for their respective audiences. Archive v2.2.0 copy and preserve v2.1.0 history.
- [x] Review all drafts for technical accuracy, community relevance, working links and transparent limitations. Keep publication pending through R5.

#### Gate R2 Verification Commands

```bash
set -euo pipefail
./.venv/bin/pytest -v tests/test_use_case_matrix_coverage.py tests/test_secret_hygiene.py tests/test_v2_3_mcp_app_ui.py
test -f docs/use-cases/14-lightweight-side-pane-ui.md
test "$(find docs/use-cases -maxdepth 1 -name '[0-9][0-9]-*.md' | wc -l | tr -d ' ')" = 14
for n in 1 2 3 4 5 6; do grep -Fq "UC14.$n" docs/use-cases/14-lightweight-side-pane-ui.md; done
grep -Fq 'open_agy_bridge_assistant' docs/USE_CASE_MATRIX.md
grep -Fq 'ui://agy-bridge/assistant.html' docs/USE_CASE_MATRIX.md
git diff --exit-code a6c47ac -- docs/use-cases/02-colab-hugging-face-lab.md docs/use-cases/08-private-non-chat-utilities.md
./.venv/bin/agy-bridge ui setup --help
./.venv/bin/agy-bridge ui status --help
./.venv/bin/agy-bridge ui uninstall --help
./.venv/bin/agy-bridge mcp-serve --help
git diff --check
```

- [x] Parser-check every new or materially changed CLI example without executing real provider requests. Inspect rendered Markdown, relative links, screenshot alt text and historical count exceptions.
- [x] Record an Astra documentation review against the product truth table and resolve material discrepancies before R3.

### Gate R3 — YouTube Series Expansion (Ep 26) — Two-Step With Mandatory Human Script Approval

#### Sub-Step R3a — Storyboard, Review Sheet & Metadata Drafts → **STOP FOR USER APPROVAL** *(Approved 2026-12-21)*

- [x] Create `docs/youtube-series/26-lightweight-side-pane-ui/storyboard.json` and `REVIEW_SHEET.md` using the current series conventions.
- [x] **Title:** *Ep 26 — Choose Your AI Team & Check Usage in Antigravity App & IDE*. Target **2½–3 minutes**, approximately `2:45`.
- [x] **Thumbnail:** `YOUR AI TEAM, ONE PANE`. Use prompt-first narration and sanitized, legible App/IDE pane visuals.

| Scene | Timing | Narration & Visual Objective |
| :---: | :---: | :--- |
| 1 | `0:00–0:15` | Hook — “Which models should review this change, and what have I spent?” Reveal the side pane. |
| 2 | `0:15–0:35` | Install and open `agy-bridge-ui` in App & IDE. Show the opt-in workflow. |
| 3 | `0:35–1:05` | Team — search, source/auth labels, Swarm vs Council, model selection and validation. |
| 4 | `1:05–1:30` | Save, explicitly Attach, edit, show stale drift, clear and reattach. Leave the prompt unsent. |
| 5 | `1:30–1:55` | Usage — ledger, estimated savings, advisory targets, manual quota refresh and the separate hard-cap option. |
| 6 | `1:55–2:20` | Checks — readiness, TEE eligibility and explicit gateway preflight. Explain verification scope. |
| 7 | `2:20–2:45` | CLI boundary, UC14, installation links and invitation to explore related episodes. |

- [x] Draft refreshed descriptions and pinned comments for **10 high-impact episodes** — `00`, `01`, `03`, `06`, `13`, `15`, `21`, `23`, `24`, `25`.
- [x] Resolve Ep 00's “12 use cases” vs “13 use cases” drift with **What Is Antigravity Bridge? — Original Overview** and a pinned current index covering Ep 23–26 and all 14 playbooks.
- [x] Preserve every existing recording and permanent URL. Defer a replacement trailer. Identify contextual callouts for `02`, `04`, `07–12`, `22`. Leave `05`, `14`, `16–20` unchanged.
- [x] Present the complete narration, scene visuals, timing, thumbnail copy, Ep 00 correction and proposed metadata updates for human review.

**MANDATORY STOP:** Record explicit user approval in `ResumeWork.md` before paid Cloud TTS or rendering. Resolve requested script changes and obtain approval of the revised script.

#### Sub-Step R3b — After Approval: Cloud TTS, Studio, Branding & Render Handoff *(Completed 2026-12-21)*

- [x] Run `synthesize_tts.py` with the positional episode directory and explicit `--project antigravity-bridge-gcp`. **Do not change the global `gcloud` project.**
- [x] Reconcile synthesized audio durations, scene timing, captions and transitions. Reapprove material narration changes before resynthesis.
- [x] Register Ep 26 in `docs/youtube-series/studio/src/Root.tsx`, `studio/package.json` and `scripts/render_pending.sh`. Preserve existing episode mappings.
- [x] Update `scripts/generate_branding_assets.py` with the Ep 26 thumbnail badge and evergreen **Developer Walkthrough Series** wording on the channel banner and GitHub social preview. No baked-in counts.
- [x] Update `scripts/export_youtube_metadata.py` for **27-Episode / 14-Use-Case**, Ep 26 metadata and the evergreen Ep 00 title override.
- [x] Update `scripts/sync_youtube_urls.py` with `UC14: ['26']` in the existing mapping format and idempotent **27-Episode / 14 Use Cases** templates.
- [x] Correct `docs/youtube-series/CHANNEL_BRANDING.md:52,83,86,92` including obsolete upload ranges, visibility sequencing, counts and release references.
- [x] Extend `docs/youtube-series/published_urls.example.json` with placeholder entries for `23`–`26`. Keep real unpublished URLs outside tracked files.

```bash
set -euo pipefail
YT=docs/youtube-series
python3 "$YT/scripts/synthesize_tts.py" "$YT/26-lightweight-side-pane-ui" --project antigravity-bridge-gcp
(cd "$YT/studio" && npm ci && npx tsc --noEmit)
python3 "$YT/scripts/generate_branding_assets.py"
python3 "$YT/scripts/export_youtube_metadata.py"
./docs/youtube-series/scripts/render_pending.sh --only 26 --dry-run
./.venv/bin/pytest -v tests/test_secret_hygiene.py tests/test_use_case_matrix_coverage.py
git diff --check
```

- [x] Inspect generated artwork, thumbnail legibility, metadata, chapter timing and the dry-run's exact episode selection.

**STOP — Terminal render handoff:** Record the approved production state and hand off `./docs/youtube-series/scripts/render_pending.sh --only 26` for local execution. Resume at R4 when the MP4 exists.

### Gate R4 — Verify Ep 26 MP4, Upload Unlisted, Stage Comment Drafts & Two-Way URL Sync *(Completed 2026-12-21)*

- [x] **R4.1** Locate the rendered Ep 26 MP4. Use `ffprobe` to verify playable video/audio streams, duration, resolution and frame rate. Watch the complete result with sound.
- [x] Check narration alignment, opening/closing frames, readable pane text, transitions, thumbnail, chapter markers and absence of credentials, personal paths, private conversations or account details.
- [x] **R4.2** Upload Ep 26 **Unlisted** to `@antigravity-bridge`, apply approved metadata and thumbnail, add it to the series playlist and verify playback.
- [x] **Do not flip Public before R5 pushes `main`.** Preserve all existing videos, recordings, playlist links and permanent URLs.
- [x] **R4.3** Record the new URL in the gitignored `docs/youtube-series/published_urls.json` through the authorized publishing workflow. Confirm ignore coverage before use and never stage the file.
- [x] Run `sync_youtube_urls.py` twice. Verify the second run produces no additional tracked changes, including when the playlist URL already exists.
- [x] Verify both directions — GitHub README/UserGuide/matrix/UC14 → Episode 26, and Episode 26 description → GitHub UC14, project and related playbooks.
- [x] **R4.4** Stage refreshed descriptions and pinned-comment drafts for `00`, `01`, `03`, `06`, `13`, `15`, `21`, `23`, `24`, `25`. Hold public edits until R5.

```bash
set -euo pipefail
git check-ignore -q docs/youtube-series/published_urls.json
python3 docs/youtube-series/scripts/sync_youtube_urls.py
FIRST_SYNC="$(git diff HEAD --binary | git hash-object --stdin)"
python3 docs/youtube-series/scripts/sync_youtube_urls.py
test "$FIRST_SYNC" = "$(git diff HEAD --binary | git hash-object --stdin)"
./.venv/bin/pytest -v tests/test_use_case_matrix_coverage.py tests/test_secret_hygiene.py
git diff --check
```

- [x] Record playback evidence, Unlisted status, URL-sync results and outstanding publication actions in the baton without exposing unpublished URLs.

### Gate R5 — `v2.3.0` Version Bump, Rebuild/Validate, Full Verification, CI, Tag, Release, Flip Ep 26 Public & Launch

#### R5.1 — Release Version & Installed Artifacts

- [ ] Bump `2.2.0` → `2.3.0` in `pyproject.toml:7`, `src/agy_bridge/__init__.py:4` and `src/agy_bridge/core/config.py:32`. Keep Assistant contract `v1.1` and schema `1`.
- [ ] Finalize `CHANGELOG.md` with release date, compatibility, Assistant features, packaging, security boundaries and actual verification results.
- [ ] Rebuild tracked `bin/` launchers with `./.venv/bin/agy-bridge build --all-profiles --all-targets`. Confirm all 33 expected launchers, executable modes, current headers and nine router forwarders.
- [ ] Explicitly verify settings synchronization through the supported authorized workflow. Treat sync warnings as unresolved until the intended launcher registrations are confirmed.
- [ ] Refresh installed plugins as applicable — `pro setup --with-swarm --force`, `colab setup --force`, `grok setup --force`, `codex setup --force`, `claude setup --force` and `ui setup --force`.
- [ ] Run `agy plugin validate --strict` against every installed plugin. Confirm `agy-bridge-ui` has **zero missing-logo advisory warnings** and the intended interpreter/configuration.

#### R5.2 — Full Verification Ladder

```bash
set -euo pipefail
python3 -m py_compile nearai_agy.py attestation_evidence.py colab_hf.py grok_peer.py verifiers/*.py tools/*.py src/agy_bridge/*.py src/agy_bridge/*/*.py src/agy_bridge/attestation/verifiers/*.py
./.venv/bin/pytest -v
(cd ui && npm ci && npm run typecheck && npm run build && npm run test:e2e -- --require-browser)
git diff --exit-code -- src/agy_bridge/resources/assistant.html
for f in bin/nearai-*; do test -x "$f"; bash -n "$f"; done
test "$(git ls-files bin/ | wc -l | tr -d ' ')" = 33
./.venv/bin/python -c 'import agy_bridge; from agy_bridge.core.config import VERSION; assert agy_bridge.__version__ == VERSION == "2.3.0"'
./.venv/bin/agy-bridge --version
./.venv/bin/agy-bridge doctor
./.venv/bin/agy-bridge doctor --swarm --offline --json
git diff --check
git status --short
```

- [ ] Reconfirm installed-wheel resource serving, strict browser execution, live host acceptance and plugin validation against the final release candidate.
- [ ] Update all current test-count claims from the completed run. Investigate unexpected skips, failures, environmental gaps and generated-file drift.
- [ ] Review the complete release diff, commit the intended changes and require `test -z "$(git status --porcelain)"` before pushing.

#### R5.3 — Publish in Dependency Order

- [ ] Push `main`. Confirm **all CI jobs green** on the exact release SHA — Python 3.10–3.13, `dist-test` including packaged Assistant HTML, frontend build/drift and strict E2E.
- [ ] Verify public GitHub documentation links, UC14 screenshots and Episode 26 navigation. Apply the evergreen GitHub social preview.
- [ ] Create and push annotated tag `v2.3.0` at the verified SHA. Publish the GitHub Release titled **v2.3.0 — Antigravity Bridge Assistant** with approved release notes.
- [ ] Flip Episode 26 **Unlisted → Public**. Verify signed-out playback, playlist placement, chapters and two-way links.
- [ ] Apply the Ep 00 evergreen title and approved high-impact episode descriptions/pinned comments. Verify existing permanent URLs remain intact.
- [ ] Publish the approved Reddit Release Note and approved channel-specific announcements from `LAUNCH_POSTS.md`. Verify live links and record publication outcomes.
- [ ] Update `ResumeWork.md` with release/tag SHA, CI evidence, final test counts, host versions, public release/video links, launch status and deferred follow-ups. Close R5.

## 4. Locked Decisions & Non-Blocking Follow-Ups

References below identify the pre-release implementation at the approved baseline.

| Decision | Verified Repository Reference | Release Disposition |
| :--- | :--- | :--- |
| Bridge version is independent of UI contract/schema | `pyproject.toml:7` · `src/agy_bridge/__init__.py:4` · `src/agy_bridge/core/config.py:32` | Bump bridge only in R5. |
| UI defaults remain UI-scoped | `tests/test_v2_3_mcp_app_ui.py:30–41,154–170` | Preserve schema and revision semantics. Defer CLI/skill consumption to Assistant v2. |
| Original local plugin logo | `pyproject.toml:67–68` · `src/agy_bridge/peers/ui_plugin.py:14,35–37,52–65` | Required R1 packaging and lifecycle work. |
| Interpreter-bound wrapper | `src/agy_bridge/peers/ui_plugin.py:31–37` | Document forced reinstall. Broader interpreter discovery is future work. |
| Gateway/default attestation scope | `ui/src/main.ts:356` | Correct copy and tests now. Individual per-model evidence is future work. |
| Strict browser requirement | `ui/tests/e2e.mjs:10–17` · `ui/package.json:5–8` | Required for CI and release. Optional local skipping remains available. |
| Four MCP configurations and 14 playbooks | `tests/test_use_case_matrix_coverage.py:100–131` · `tests/test_v2_3_mcp_app_ui.py:21–22` | Expand MCP tests in R1. Raise playbook floor in R2. |
| Current acceptance instructions | `docs/plans/LIGHTWEIGHT_GUI_MCP_APP_ACCEPTANCE_TESTS.md:5–7` | Replace obsolete harness guidance and record live host evidence. |
| Evergreen branding and historical videos | `docs/youtube-series/CHANNEL_BRANDING.md:52,83,86,92` | Refresh artwork and metadata. Preserve recordings and URLs. Defer replacement trailer. |
| Explicit Cloud TTS project | `docs/plans/V2_2_0_READINESS_PLAN.md:178–180` | Preserve positional episode directory and project isolation after approval. |
| Launcher and plugin refresh | `docs/plans/V2_2_0_READINESS_PLAN.md:236–237` | Retain the established rebuild/validation sequence and include the UI plugin. |

**Release complete when:** The verified `v2.3.0` tag and GitHub Release are public, both hosts have recorded acceptance, all 14 playbooks and 27 episodes are navigable, Episode 26 is Public, approved launch materials are published and `ResumeWork.md` contains the final evidence.