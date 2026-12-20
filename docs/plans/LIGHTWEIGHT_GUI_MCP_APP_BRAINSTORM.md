# Lightweight GUI Brainstorm: Antigravity MCP App Side-Pane Assistant

> **Status:** Brainstorm captured — **not yet approved for implementation**  
> **Date:** 2026-12-20  
> **Contributors:** User, Gemini (Antigravity orchestrator), GPT-6.3 Astra (`codex exec --sandbox read-only --model gpt-6.3-astra`)  
> **Reason for saving:** Antigravity quota was at ~13%; capturing all decisions, architecture notes, and Astra's full repo-grounded brainstorm so a future session can pick up immediately with zero wasted tokens.

---

## 1. Goals & Scope Guardrails (Agreed Session Decisions)

- **Lightweight tabbed side-pane assistant — NOT a full-blown UI:** Target **3 compact tabs max** inside Antigravity's auxiliary side pane (`aux_pane`). No sprawling multi-page dashboards, wizards, or complete CLI replacement.
- **App & IDE only for now:** MCP Apps render in Antigravity Desktop App and IDE. Terminal `agy` CLI stays prompt/flag-driven for now (MCP tools degrade gracefully to plain text `content`, and GUI-persisted config/presets can be shared with CLI later). Terminal UX improvements are explicitly deferred until needed.
- **Zero-LLM-token UI interactions:** Every click, toggle, filter, ledger read, readiness check, and preset save should talk directly between the UI iframe and the local Python MCP server via `visibility: ["app"]` tools—spending **0 Antigravity LLM tokens** until the user intentionally sends a prompt.
- **Already agreed core features:**
  1. **Swarm / Council model picker** with checkboxes, TEE/DLP/budget controls, and one-click attach to next message (`app.updateModelContext()`) or save default.
  2. **Tabular session usage, spend, and remaining budget/quota display** (`quota` + `ledger`).

---

## 2. Antigravity MCP App Architecture Summary

Antigravity natively supports **MCP Apps** (SEP-1865 / `@modelcontextprotocol/ext-apps` + Antigravity extensions):

- **Surfaces:**
  - `aux_pane` (Primary home): Openable anytime from the side pane **`+` menu** or auto-opened/updated by a tool call. Supports conversation integration (`app.updateModelContext()` and `app.sendMessage()`).
  - Inline in chat: Compact interactive widget rendered inside a conversation step.
  - `global`: Full-page left sidebar view (no attached conversation, so `message` and `updateModelContext` are unavailable there).
- **Server-side contract:**
  - Serve a single self-contained HTML document via a `ui://` resource with MIME type `text/html;profile=mcp-app` (10 MiB limit; fetched on open, not stored in trajectory).
  - Point a tool at it via `_meta.ui.resourceUri` and declare entrypoints via `_meta["com.google.antigravity/ui"].entrypoints` (e.g., `{"type": "aux_pane", "title": "..."}`). Entrypoint launches call the tool with `{}`.
  - Mark UI-only backend tools with `_meta.ui.visibility: ["app"]` so the model never sees them and they run with zero LLM mediation.
- **App-side contract:**
  - Use `@modelcontextprotocol/ext-apps` (`App` / `useApp`, `applyHostStyleVariables` / `useHostStyles`) bundled into a single HTML file (default CSP is `default-src 'none'`; external CDNs/scripts/styles are blocked).
  - Call own-server tools with `app.callServerTool()`.
  - Attach compact selections as a context pill on the user's next message with `app.updateModelContext()`.
  - Trigger an intentional chat turn only via explicit user action with `app.sendMessage()`.
  - **No `localStorage` / `IndexedDB` persistence:** Views load in isolated iframes on ephemeral origins; persist all state server-side (e.g., `${PLUGIN_DATA}` or shared `agy_bridge` config/state files) eagerly on edit (no teardown event is sent).
  - **Live theming:** Apply host CSS variables (`--color-background-*`, `--color-text-*`, `--color-border-*`, `--font-sans`, etc.) with fallbacks and update on `onhostcontextchanged`.
- **Packaging:** Ships inside a plugin directory (`~/.gemini/config/plugins/<name>/`) via `plugin.json` + `mcp_config.json`.
- **Why MCP Apps beat alternatives here:**
  - vs. **Generative UI (`<agent-embed>` / HTML artifacts):** Artifacts cost tokens to generate and can't call back into the Python backend.
  - vs. **Sidecar UI Plugins (`sidecar.json`):** Sidecars require managing a separate HTTP server process; MCP Apps reuse stdio MCP with no daemon.
- **Key codebase discovery:** [mcp_server.py](file:///Users/bearyg/Documents/GitHub/antigravity-bridge/src/agy_bridge/workflows/mcp_server.py) (`agy-bridge mcp-serve`) **already exists** (stdlib-only JSON-RPC 2.0 stdio server) and already imports catalog, quota, ledger, council, privacy/DLP, and attestation modules. We can extend it instead of building a separate backend.

---

## 3. Initial Ideas Discussed (Gemini + User)

Before running the Astra brainstorm, we noted these candidate areas from inspecting [main.py](file:///Users/bearyg/Documents/GitHub/antigravity-bridge/src/agy_bridge/cli/main.py) and [mcp_server.py](file:///Users/bearyg/Documents/GitHub/antigravity-bridge/src/agy_bridge/workflows/mcp_server.py):

- **Swarm & Council Builder:** Model checkboxes (TEE/cost/context badges), preset chips, DLP toggle, attach pill / save default.
- **Usage, Quota & Budget Table:** Unified view of `quota` + `ledger` (spend by peer/model, local `lobster` savings, remaining cap).
- **Peer Readiness & Health Matrix (`doctor` / `status`):** Compact status strip across NEAR AI, Codex/Astra, Grok, Claude, Colab, and `lobster`.
- **TEE Attestation & Privacy Guardrails Inspector:** Explicit visibility into Intel TDX / H200 TEE vs. external cloud peers + DLP mode.
- **Colab GPU Lease & VRAM Fit Helper:** Active/expired advisory leases (`colab lease status`) with renew/release + compact VRAM fit picker. *(Note: Astra recommended deferring Colab lease management as a non-goal to avoid side-pane bloat—revisit in open decisions.)*
- **Model Catalog & Profile Picker (`list` / `pro list`):** Searchable/sortable model table with pricing, context, and TEE flag.
- **Initial non-goals:** Setup wizards (`init`, `setup`, `uninstall`), LoRA/shrink script generators (`finetune-hf`, `shrink-hf`), and one-off workflows (`transcribe`, `vision`).

---

## 4. GPT-6.3 Astra Brainstorm (Read-Only Repo Review)

*Source: `codex exec --sandbox read-only --model gpt-6.3-astra` (session `01a294dc-2893-7170-98e5-21214b58b560`, 15,498 tokens used, no secrets/credentials accessed).*

# Antigravity Bridge MCP App — UX and architecture proposal

**Recommendation: three tabs — `Team` · `Usage` · `Checks`.** The pane should help users decide which models to use, how much they can afford, and whether their configuration is safe before spending a single Antigravity prompt.

Keep orchestration in the existing skills and CLI. Make the pane a lightweight configuration, inspection, and context-attachment surface.

I've inspected `cli/main.py`, `workflows/mcp_server.py`, relevant sections of `UserGuide.md`, and supporting modules. This is a read-only proposal. No credentials or secret directories were accessed.

### 4.1 Additional high-value UI candidates

Beyond the agreed model picker and usage display, these are the features I'd prioritize.

| Candidate | Why UI beats prompts or flags | Priority |
|---|---|---|
| **Swarm readiness checklist** | Immediately identify missing prerequisites, unavailable peers, and configuration problems before attempting a swarm. | V1 |
| **Model trust and compatibility badges** | Compare TEE eligibility, provider trust, and model capabilities while selecting models. Prevent invalid selections immediately. | V1 |
| **Reusable team presets** | Switch between a cheap everyday team, security team, and frontier review team without reconstructing arguments. | V1 |
| **Local DLP preview** | Paste text, inspect detected secret categories, and preview redaction before sending anything to a model. | V2 |
| **Quota change comparison** | See how much quota a swarm consumed by comparing before/after snapshots. Particularly valuable for low-quota users. | V2 |
| **Scoped diff-review preparation** | Select staged changes, a review team, and privacy policy, then attach a compact review request to the next message. | V2 |
| **Local peer availability** | Quickly determine whether a local model is available before selecting a paid alternative. | V2 |

#### The strongest additional feature is readiness

The repository already has `agy-bridge doctor --swarm` in `cli/main.py` through `_run_doctor_swarm()`.

A compact readiness display could look like this:

```text
Swarm readiness                    ↻

✓ Coordinator skill installed
✓ Ledger healthy
✓ Council selection valid
✓ Selected models TEE eligible
! Local endpoint unavailable
○ Attestation not checked

              [Run checks]
```

This replaces a diagnostic prompt, a terminal excursion, and potentially a failed delegation attempt.

The distinction between **TEE eligible** and **attestation verified** should remain explicit throughout the interface.

### 4.2 Explicit non-goals

Keep these entirely CLI- or skill-driven.

| Stay CLI / skill-only | Reason |
|---|---|
| `init`, `build`, `sync-settings`, `pro setup` | Installation, filesystem mutations, launcher generation, and settings management. |
| `run`, `connect`, `local-model run` | Process lifecycle, proxy management, and interactive terminal behavior. |
| Full `/swarm` orchestration | The coordinator skill already owns delegation, reasoning, and synthesis. |
| Full council report viewer | Long-form findings belong in chat or generated Markdown reports. |
| Semantic search browser and index management | Easily expands into a separate search application. |
| Vision, transcription, Colab lease management | Specialized workflows with additional resource and lifecycle requirements. |
| Router profile editor | Complex fallback policies and routing rules deserve explicit configuration. |
| Credential and gateway management | Unnecessary exposure of sensitive configuration to an embedded UI. |
| Ledger clearing, historical analytics, elaborate charts | Adds destructive actions and dashboard complexity with limited everyday value. |

**Scope rule:** if an interaction requires a dedicated page, extended wizard, background job manager, or large output viewer, leave it outside the pane.

### 4.3 Proposed compact tab layout

#### Tab 1 — Team

The default landing tab and primary interaction surface.

```text
 TEAM          USAGE          CHECKS
 ────

 Mode       [Swarm ▾]
 Preset     [Budget ▾]

 Select models                 2 / 4
 ☑ Model A                 TEE   $
 ☑ Model B                 TEE  $$
 ☐ Model C                     $$$
 ☐ local:Model D          LOCAL

 ────────────────────────────────
 TEE only                    [ON]
 DLP policy              [Block ▾]
 Budget target            [$0.50]

 [Save default]    [Attach team]
```

*Illustrative model names and pricing indicators.*

**Controls**

- Swarm / Council mode selector.
- Preset dropdown populated from existing presets and saved user selections.
- Compact checkbox list with optional search.
- TEE, local, capability, and pricing badges where metadata exists.
- TEE-only toggle.
- DLP policy selector.
- Budget target with clear enforcement status.
- Save default and Attach team actions.

**Existing backend**

| Module | Reuse |
|---|---|
| `workflows/council.py` | `COUNCIL_PRESETS`, `resolve_council_panel()`, `is_model_tee()`, `require_tee_model()` |
| `workflows/mcp_server.py` | `_load_offline_catalog()` |
| `core/catalog.py` | `load_catalog()` and existing model metadata |
| `core/privacy.py` | `normalize_dlp_mode()`, `provider_trust_class()`, `build_model_trust_map()` |
| `core/config.py` | `load_config()` and existing configuration conventions |

**Proposed app-only tools**

| Tool | Purpose |
|---|---|
| `ui_team_state` | Return sanitized catalog metadata, presets, defaults, and policy options. |
| `ui_team_validate` | Resolve the selection and return validation errors, warnings, and compact attachment data. |
| `ui_team_save` | Persist a validated default or named preset server-side. |

**Important repository-specific distinctions**

- `resolve_council_panel()` already enforces **2–4 unique models** and the `tee-security` policy. Reuse that validation for Council mode.
- Swarm is a coordinator skill. The repository does not expose an equivalent general-purpose swarm panel executor. Treat Swarm selections as delegation preferences until the skill consumes a formal shared configuration.
- Existing `--max-spend-usd` enforcement belongs to supported proxy/run paths. `_handle_council_review()` does not currently expose a hard spend cap. Label unsupported caps as **budget targets**, never guaranteed limits.

##### Attach behavior

Use `app.updateModelContext()` to attach a compact, validated selection.

```json
{
  "mode": "council",
  "panel": ["model-a", "model-b"],
  "tee_only": true,
  "dlp_mode": "block",
  "budget_target_usd": 0.5
}
```

Display an attached-state pill with a remove action.

**Attaching must never automatically send a message.** Reserve `app.sendMessage()` for a separate, explicit action such as **Start review**, ideally deferred to V2.

#### Tab 2 — Usage

A compact accounting table with quota and spend kept visually distinct.

```text
 TEAM          USAGE          CHECKS
               ─────

 [Session ▾]                 [↻]

 Spend                 $0.18 / $0.50
 ███████░░░░░░░░░░░░░          36%
 Remaining target              $0.32

 Peer         Calls  Tokens     USD
 NEAR AI          5   12.4k    0.18
 Local            3    8.1k    0.00

 Antigravity quota
 Bucket A                     24% left
 Bucket B                     61% left

 Updated 2 min ago
```

*Illustrative values.*

**Controls**

- Session selector, 24-hour and 7-day filters.
- Group by peer or model.
- Spend, tokens, calls, and remaining target.
- Provider quota and reset information where available.
- Manual refresh with timestamp.
- V2 snapshot comparison.

**Existing backend**

| Module | Reuse |
|---|---|
| `core/ledger.py` | `load_ledger_entries(since=..., session_id=...)`, `summarize_ledger()`, `get_ledger_health()` |
| `core/quota.py` | `collect_quota_snapshot()`, `collect_ledger_summary()`, `diff_quota_snapshots()` |
| `workflows/mcp_server.py` | `_handle_quota_status()` and its existing timeout validation |

**Proposed app-only tools**

| Tool | Purpose |
|---|---|
| `ui_usage_summary` | Return filtered ledger aggregates and budget arithmetic without external probes. |
| `ui_quota_refresh` | Perform a bounded quota refresh and return sanitized provider results. |
| `ui_quota_compare` | V2 only. Compare server-side snapshots. |

**UX details that matter**

- Load ledger information immediately without waiting for external quota probes.
- Render missing provider information as `Unknown` or `Unavailable`, never zero.
- Keep Antigravity quota, NEAR AI spend, and local savings separate.
- Only show **Current session** when the host session can reliably map to a ledger `session_id`. Otherwise default to a clearly labeled rolling window.
- Preserve the existing `--enable-swarm-tools` opt-in for quota probing.

The existing `quota_status` MCP handler permits timeouts up to 15 seconds. That is long enough to make a synchronous pane feel broken if called automatically on startup.

#### Tab 3 — Checks

A small preflight inspector with optional privacy preview.

```text
 TEAM          USAGE          CHECKS
                              ──────

 Readiness                  [Recheck]

 ✓ Ledger healthy
 ✓ Team policy valid
 ✓ Coordinator installed
 ! One peer unavailable

 Privacy
 DLP                         Block
 TEE eligibility               2/2
 Attestation               Unchecked

 [Verify attestation]

 ▸ Preview redaction
```

**Existing backend**

| Module | Reuse |
|---|---|
| `cli/main.py` | Extract reusable checks from `_run_doctor_swarm()` |
| `core/ledger.py` | `get_ledger_health()` |
| `core/privacy.py` | `scan_text_for_secrets()`, `redact_text_secrets()`, `evaluate_router_fallback_allowed()` |
| `core/quota.py` | `probe_local_endpoints()` |
| `workflows/mcp_server.py` | `_handle_tee_attestation_preflight()`, `_handle_privacy_filter()` |

**Proposed app-only tools**

| Tool | Purpose |
|---|---|
| `ui_readiness` | Return structured, sanitized local diagnostic results. |
| `ui_attestation_check` | Explicit verification using existing attestation safeguards. |
| `ui_dlp_preview` | V2 only. Local regex scanning and redaction preview. |

Extract a shared diagnostic collector from `_run_doctor_swarm()` so both the CLI and MCP server consume the same structured results. Avoid invoking the CLI as a subprocess or parsing its formatted terminal output.

Keep remote attestation and local endpoint probing explicit. Opening this tab should be cheap.

### 4.4 Recommended MCP architecture

#### Extend the existing stdio server

No second daemon, localhost web server, Python MCP SDK, or additional runtime dependency is necessary.

```text
Antigravity Desktop / IDE
  └── aux_pane
       └── ui://agy-bridge/assistant.html
            ├── Team
            ├── Usage
            └── Checks
                  │
             MCP App bridge
                  │
          Existing stdio MCP server
                  ├── App-only handlers
                  ├── Existing text tools
                  └── Shared Python modules
                       ├── catalog / config
                       ├── ledger / quota
                       ├── privacy / council
                       └── readiness
```

#### Suggested file structure

```text
src/agy_bridge/
├── core/
│   ├── ui_state.py             # New shared preset persistence
│   └── readiness.py            # Extracted diagnostic collector
├── workflows/
│   ├── mcp_server.py           # Protocol and tool registration
│   └── mcp_app.py              # UI-specific handlers
└── resources/
    └── assistant.html          # Bundled single-file MCP App
```

Keep `mcp_server.py` responsible for transport, registration, and dispatch. Put UI-specific response shaping in `mcp_app.py`.

#### Required protocol changes

The current `McpServer.handle_request()` advertises only tools and handles initialization, ping, tool listing, and invocation.

Extend it with:

- Resource capability advertisement.
- `resources/list` and `resources/read`.
- A packaged `ui://agy-bridge/assistant.html` resource.
- MIME type `text/html;profile=mcp-app`.
- Antigravity `aux_pane` entrypoint metadata.
- Separate app tool definitions and handler registries.
- Structured UI responses alongside ordinary text `content`.

Following the requested MCP App contract, app-only tools would carry metadata such as:

```json
{
  "name": "ui_usage_summary",
  "_meta": {
    "ui": {
      "visibility": ["app"]
    }
  }
}
```

Keep the existing model-facing tools intact:

- `tee_attestation_preflight`
- `privacy_filter`
- `council_review`
- `quota_status` — opt-in
- `semantic_search` — opt-in

Avoid making these existing tools app-only. Add narrow UI wrappers that reuse their underlying logic.

For clients without MCP App support, preserve the existing text behavior through `_tool_text_result()` and avoid exposing unnecessary UI tools to the model.

#### Token and cost boundaries

| Interaction | Antigravity LLM turn | Other potential cost |
|---|---|---|
| Toggle models, change tabs | None | None |
| Validate team against cached catalog | None | Local computation |
| Save preset | None | Local filesystem write |
| Read ledger | None | Local filesystem read |
| Refresh quota | None | Provider or CLI probes |
| Local DLP preview | None | Local computation |
| Attach model context | No immediate turn | Added context on subsequent inference |
| Run remote privacy classifier | No host-model turn required | Potential remote inference cost |
| Execute council review | No host-model turn required if directly invoked | Council model inference costs |
| `app.sendMessage()` | Potentially consumes quota | Host inference |

This is the key design principle for a low-quota user. **App-only tool visibility avoids model mediation, but does not make remote inference free.**

### 4.5 V1 MVP vs. V2

#### V1 — Ship the smallest useful companion

| Feature | Scope |
|---|---|
| Team | Cached model picker, existing council presets, TEE/DLP validation, budget target |
| Context | Attach and remove compact team context |
| Persistence | One saved default per mode |
| Usage | Ledger summary, peer/model grouping, manual quota refresh |
| Checks | Local readiness indicators and explicit attestation check |
| Host integration | Single-file HTML, live host theme, text fallback |

**Seven app-only tools are sufficient for V1:**

```text
ui_team_state
ui_team_validate
ui_team_save
ui_usage_summary
ui_quota_refresh
ui_readiness
ui_attestation_check
```

No automatic model calls. No background polling. No fourth tab.

#### V2 — Add only demonstrated workflow improvements

1. Named presets and explicit CLI/skill consumption of shared defaults.
2. Quota snapshot comparison using `diff_quota_snapshots()`.
3. Local DLP preview with sanitized findings.
4. Local endpoint availability checks.
5. Staged diff-review preparation with explicit send confirmation.
6. Optional estimated team cost when reliable pricing and token assumptions exist.

I'd keep all of these inside the original three tabs.

### 4.6 Technical and UX gotchas

| Concern | Recommendation |
|---|---|
| **Single-file CSP** | Bundle the App bridge JavaScript, CSS, and markup into one packaged HTML resource. Avoid CDNs, remote fonts, external scripts, and direct gateway fetches. Validate inline execution against the host CSP. |
| **Stdlib-only server** | Use `importlib.resources` to serve packaged HTML. A build-time frontend bundler is acceptable if Python installation requires no Node runtime. |
| **Stdio latency** | The existing server dispatches requests synchronously. Separate cheap ledger reads from slow quota probes, cache results, bound timeouts, and avoid polling. |
| **Protocol cleanliness** | Reserve stdout exclusively for JSON-RPC. Extract CLI collectors instead of calling functions that print terminal output. |
| **State synchronization** | Persist versioned, allowlisted preferences server-side using atomic writes. Reload on pane open and detect stale revisions before overwriting CLI changes. No `localStorage`. |
| **CLI compatibility** | Keep explicit CLI flags authoritative. Shared saved defaults should have defined opt-in semantics so existing scripts remain reproducible. |
| **Security** | Return sanitized model metadata and aggregates. Never serialize raw configuration, API keys, environment variables, or unrestricted filesystem paths into the pane. |
| **DLP** | Local preview should never silently invoke `use_tee_classifier=True`. Never attach raw findings or sensitive snippets to model context. |
| **Trust boundaries** | `visibility: ["app"]` is a presentation and invocation boundary, not authorization. Retain server-side validation, gateway restrictions, LAN controls, and feature gates. |
| **Theme and sizing** | Use live host CSS variables with fallbacks. Design for a narrow pane, compact rows, keyboard navigation, and dark/light theme changes. |
| **Context drift** | Invalidate or replace attached context when the team changes. Show what is currently attached separately from what is saved. |
| **Budget accuracy** | Distinguish estimated spend, advisory budget targets, provider quota, and actually enforced proxy spend limits. |

#### Bottom line

Build **Team · Usage · Checks**.

The ideal everyday interaction is:

1. Open the pane.
2. Check remaining quota.
3. Select a cheap, policy-compliant team.
4. Confirm readiness.
5. Attach the selection.
6. Spend exactly one intentional prompt on the actual work.

Everything before step six should be achievable without an Antigravity model turn.

---

## 5. Open Decisions Before Implementation

1. **Plugin placement:** Register the MCP App inside the existing `nearai` / `nearai-pro` plugin or ship a thin companion `agy-bridge-ui` plugin?
2. **V1 tab & feature freeze:** Confirm Astra's **`Team · Usage · Checks`** 3-tab layout and 7 app-only tools as v1 MVP (and confirm whether Colab lease status stays excluded or becomes a later v2 line item).
3. **Frontend bundling choice:** Minimal build step with `@modelcontextprotocol/ext-apps` + Vite `vite-plugin-singlefile` committed as `src/agy_bridge/resources/assistant.html` (zero Node requirement at Python runtime), or pure vanilla HTML/JS if we confirm protocol handshake compatibility. *(Antigravity MCP App docs strongly recommend using `@modelcontextprotocol/ext-apps` rather than hand-writing `postMessage`.)*
4. **CLI/skill consumption of saved defaults:** Decide how `agy-swarm` skill and CLI flags opt into reading `ui_state.py`'s persisted defaults without surprising existing scripts.
5. **Quota probe gating:** Confirm whether `ui_quota_refresh` keeps requiring `--enable-swarm-tools` or gets an explicit MCP App launch flag.

---

## 6. Ready-to-Paste Next-Session Prompt

```markdown
We are continuing work on a lightweight Antigravity MCP App side-pane GUI for `antigravity-bridge` in `/Users/bearyg/Documents/GitHub/antigravity-bridge`.

Please read `docs/plans/LIGHTWEIGHT_GUI_MCP_APP_BRAINSTORM.md` first — it captures our agreed scope guardrails, Antigravity MCP App architecture summary, and GPT-6.3 Astra's repo-grounded brainstorm (`Team · Usage · Checks`, 7 app-only tools, extending `src/agy_bridge/workflows/mcp_server.py`).

Remember the guardrails:
- Lightweight tabbed side-pane assistant (`aux_pane`), NOT a full-blown multi-page dashboard.
- App & IDE only for now (terminal CLI stays prompt/flag-driven).
- Zero-LLM-token UI interactions via `visibility: ["app"]` tools; delegate heavy coding/spec drafting to GPT-6.3 Astra (`codex exec`) when helpful to conserve Antigravity quota.

Let's resolve the open decisions in Section 5 and write a tight v1 implementation spec (or begin v1 implementation) once I confirm.
```
