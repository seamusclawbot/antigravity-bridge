# Native `/swarm` Integration & Multi-Upstream Virtual Router · UC13

## Developer Problem & Why It Matters

When running multi-agent `/swarm` sessions in Antigravity, you often need two different operating modes: keeping Google's built-in Gemini models in the driver's seat while adding quota checks, tiny-ack outputs, and cross-vendor verification (**Mode B**), or launching a single session that mixes NEAR AI TEE, low-cost open weights, local servers, and external APIs behind one budget fuse and trust policy (**Mode A**).

`antigravity-bridge` rides 100% on native Antigravity `/swarm`—it does not duplicate message boards, schedulers, worktrees, or `@monitor`. All swarm-specific features and router profiles are opt-in so default orchestrator sessions pay zero extra prompt or MCP schema overhead.

## [Assistant v1.1](14-lightweight-side-pane-ui.md) · Prepare a Swarm prompt

> Which peers should check the router change before I start a swarm?

In **Team**, select **Swarm** and choose peers. **Save** writes UI-scoped defaults to `~/.config/nearai-agy/ui_state.json` (schema `1`). Automatic CLI and skill consumption is deferred to Assistant v2.

Explicit **Attach** calls `updateModelContext`. Editing the current team can leave the attached context stale even after saving. **Clear** the old context, **Reattach** and inspect the pill. Attach never calls `sendMessage`, submits a prompt or launches a swarm or council.

Start `/swarm` yourself or launch the virtual router as described below. Assistant v1.1 does not manage Colab leases. Keep using `agy-bridge colab lease`.

## Prompt vs. Automated Work Quick Reference

| What the user actually prompts (1–2 lines) | Everything `agy-bridge` automates behind the scenes (so the user doesn't have to) |
|---|---|
| Check whether my bridge, peers, quotas, and leases are ready before I start a swarm. | Runs read-only `custom_models_sync`, quota, peer, and advisory lease checks (`doctor --swarm`). |
| Capture quota before and after this swarm run and show what changed. | Queries sanctioned CLIs (`agy`, `colab`, `grok`), writes a `0600` snapshot, and diffs resets safely. |
| Run a TEE diff review, save the full report to disk, and return only a tiny JSON ack. | Streams output atomically via `ArtifactSink` and emits one redacted JSON ack (`<= 2048` bytes). |
| Launch a heterogeneous swarm with a `$2.00` session cap across NEAR AI and local Ollama. | Compiles `swarm-budget.json`, syncs virtual model limits, enforces `SpendFuse`, and routes per attempt. |
| Give external MCP clients read-only quota checks and root-jailed semantic search. | Enables `quota_status` and `semantic_search` only when `--enable-swarm-tools` is passed. |

## Sub-Flows

> **Prompt-First Overview:** You do not need to memorize mode names or internal flags. Ask Antigravity in plain English—these recipes show what you prompt and what `agy-bridge` automates behind the scenes.

### UC13.1 · Swarm Pre-Flight, Quota Snapshots & Advisory Colab Leases

**What the user actually prompts (1–2 lines)**

> Check if my bridge, peers, and quotas are ready before I start a swarm—and reserve my Colab GPU while this worker runs.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`doctor --swarm` checks synced custom-model token limits, sanctioned CLI quotas, peer availability, and local advisory Colab leases without modifying state. `quota` probes `agy usage --json`, `colab usage`, and `grok usage` under a shared monotonic deadline (reporting `null` rather than `0` on failure or unsupported plans). Snapshot diffs flag quota resets instead of emitting misleading negative usage.

```sh
agy-bridge doctor --swarm --offline --json
agy-bridge quota --save-snapshot /tmp/quota_before.json
agy-bridge quota --diff-snapshot /tmp/quota_before.json --json
```

When one worker owns a Google Colab GPU runtime, use advisory local leases to prevent accidental collisions across processes. Leases are stored in `CACHE_DIR/colab_leases.json` with a separate `colab_leases.lock` file; expired leases surface in `expired_unverified` and **never** trigger automatic remote VM deletion.

```sh
agy-bridge colab lease acquire --runtime colab-t4 --ttl 3600 --note "swarm worker" --json
agy-bridge colab lease status --json
```

### UC13.2 · Save Full Reports & Post Short Summaries (Opt-In `agy-swarm` Skill)

**What the user actually prompts (1–2 lines)**

> Have a security panel review our staged diff, save the report, and just post a short summary.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Run one-time opt-in setup (`agy-bridge pro setup --with-swarm`) to install the `agy-swarm` skill. Default `agy-bridge pro setup` (without `--with-swarm`) leaves `rules/AGENTS.md` and the default skill inventory byte-for-byte unchanged.

Passing `--out PATH --ack-json` streams the full output directly to a same-directory `0600` temp file (rejecting user-created symlinks and `allowed_root` escapes) and commits atomically via `os.replace`. Stdout receives **exactly one** redacted JSON ack (`<= 2048` UTF-8 bytes). `--ack-json` without `--out` / `-o` exits with status `2` before any network call.

```sh
agy-bridge pro setup --with-swarm
agy-bridge diff-review --staged --preset tee-security --out /tmp/review.md --ack-json
agy-bridge pro exec --budget cheap --out /tmp/summary.md --ack-json --prompt "Summarize the failing test log."
```

> **macOS `/tmp` Compatibility:** `fs_safe` and `ArtifactSink` recognize OS-level macOS symlinks (`/tmp`, `/var`, `/etc`), while continuing to reject user-created symlink directories, symlink destinations, and `..` root escapes.

### UC13.3 · Opt-In Extended Outbound MCP Surface

**What the user actually prompts (1–2 lines)**

> Let my external editor check my quotas or search my local code index privately.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Default `agy-bridge mcp-serve` exposes only the 3 base tools (`tee_attestation_preflight`, `privacy_filter`, `council_review`). Adding `--enable-swarm-tools` exposes two extra tools:

- `quota_status` — read-only quota snapshot (`timeout` clamped to `1.0..15.0`s).
- `semantic_search` — queries a pre-built local `.agy_search_index.sqlite` opened read-only (`?mode=ro`), strictly root-jailed to `--search-root` (rejecting absolute paths, `..`, symlinks, DBs `> 50 MiB`, and `> 10,000` chunks before calling the remote TEE embedding endpoint), capping chunks pre-rerank and total output at `<= 32 KiB`. Note that while the SQLite index remains local, the **query text** is transmitted to the remote NEAR AI TEE embedding endpoint (a billable TEE API call).

```sh
agy-bridge mcp-serve --print-config --enable-swarm-tools --search-root .
agy-bridge mcp-serve --enable-swarm-tools --search-root .
```

### UC13.4 · Build a Custom Multi-Provider AI Team in One Session

**What the user actually prompts (1–2 lines)**

> Set up a session where security runs on a private TEE model, coding uses free local Ollama, and architecture uses a frontier model—with a `$2` cap and no silent fallback to public APIs.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Router profiles use `"schema_version": 1, "kind": "router"`. The compiler validates strict JSON (rejecting duplicate keys, `NaN`/`Infinity`, literal `"api_key"`, untrusted credential-to-origin pairs, fallback cycles, and >32 slots), derives `effective_trust` from validated transport origins and NEAR AI catalog metadata, scrubs every upstream credential env var from child processes, and syncs virtual model token limits into `settings.json` and `jetski_state.pbtxt`.

| Profile | Purpose | Default `max_spend_usd` | Notable Behavior |
|---|---|---|---|
| `swarm-tee.json` | 100% NEAR AI TEE-classified models (`qwen-27b`, `qwen-27b-uncensored`, `deepseek-v4`, `glm-flash`) | `$5.00` | `attestation_required: true` — **fails closed** and refuses to launch until attestation passes |
| `swarm-budget.json` | Low-cost NEAR AI open-weight TEE models + optional local loopback Ollama (`http://127.0.0.1:11434/v1`, `qwen2.5-coder:7b`) | `$2.00` | Local Ollama marked `free: true`, `max_concurrency: 1` (pruned if unavailable; falls back to paid `budget/glm-flash` when active) |
| `swarm-hybrid.json` | Multi-upstream template: NEAR AI TEE + frontier/cheap + optional Ollama, OpenAI, and Grok | `$5.00` | Default `launch.model` is non-TEE `nearai/gpt-6.3-astra`; optional cloud presets auto-prune when `OPENAI_API_KEY` / `XAI_API_KEY` are unset |

```sh
agy-bridge list-profiles
agy-bridge build --all-profiles --dry-run
agy-bridge run swarm-budget --max-spend-usd 2.0
agy-bridge run swarm-hybrid --max-spend-usd 5.0 --target ide --isolated
```

At runtime, `GatewayProxy` routes each request through a flat, non-recursive attempt loop with immutable per-attempt contexts: per-upstream semaphores, per-`(upstream, physical_model)` circuit breakers and `reasoning_effort` caches, per-candidate Two-Layer DLP re-screening (`403` never fails over), and reservation-based `Decimal` `SpendFuse` accounting across JSON and SSE responses.

### UC13.5 · Worktree & Session Ledger Attribution

**What the user actually prompts (1–2 lines)**

> Show my spend and estimated local savings grouped by git worktree.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Ledger writes serialize across threads and processes via a dedicated sidecar lockfile (`LEDGER_PATH.lock`). Process-local git worktree/branch detection is cached lazily once per process (never spawning `git` per HTTP request).

```sh
agy-bridge ledger --by-worktree --since 30d
agy-bridge ledger --by-peer --since 24h --json
agy-bridge ledger --session <ID> --json
```

> **CLI Tip:** Do **not** combine `--by-peer --by-worktree` in text mode (only one grouping prints). Run them as separate commands or use `--json` for both breakdowns together.

## Prerequisites

Complete [initial setup](11-onboarding-and-diagnostics.md). Router profiles require `NEAR_AI_KEY` only when they include a required `nearai` upstream; local-only router profiles launch without NEAR credentials. Optional `openai`/`grok` routes in `swarm-hybrid.json` activate when `OPENAI_API_KEY` or `XAI_API_KEY` are set in the shell environment.

## Trust, Privacy, Cost & Honest Scope Limitations

- **Canonical Trust Policy (no silent downgrade):** `tee` routes fall back only to `tee`; `local` falls back only to `local` or `tee` (unless explicitly opted into `allow_local_to_external: true`); `external` falls back to `external`, `tee`, or `local`; `unknown` fails closed. An E2EE-required route never falls back to plaintext.
- **`swarm-tee.json` fails closed:** Because hardware attestation remains evidence-only (`overall: unverified`) until upstream verification contracts are published (see [SECURITY.md](../../SECURITY.md#verification-contract-blockers)), `swarm-tee.json` (`attestation_required: true`) refuses to launch and rejects `--allow-unverified`. Use `swarm-budget.json` or `swarm-hybrid.json` for non-`attestation_required` sessions.
- **Reservation-based `SpendFuse` scope:** `--max-spend-usd` protects a **single `GatewayProxy` session**, not a cross-process global pool across independent CLI invocations. Unknown pricing on a non-free route fails closed under an active fuse. Missing upstream usage or mid-SSE client disconnects retain the conservative reservation.
- **LAN access is explicit:** Repo profiles never self-authorize private RFC1918 / `.local` HTTP hosts (like a LAN `llama-server`). To target a LAN host, pass `--allow-lan` or add the host under `"trusted_lan_hosts"` in `~/.config/nearai-agy/config.json`.
- **Ledger & worker attribution:** `GatewayProxy` cannot auto-detect native `/swarm` worker names; attribution uses explicit `session_id` and process-local `worktree`.
- **Colab leases are advisory:** They coordinate cooperating local processes only and never delete remote Colab VMs automatically.

## Troubleshooting

- **`swarm-tee` refuses to launch** — Expected fail-closed behavior (`attestation_required: true`). Inspect live evidence with `agy-bridge attest-evidence Qwen/Qwen3.8-27B --verify-crypto --json` or choose `swarm-budget` / `swarm-hybrid`.
- **`--ack-json` exits with code `2`** — Always pair `--ack-json` with `--out PATH` (or `-o PATH` on `council`/`diff-review`).
- **HTTP `429` "Session spend fuse exceeded"** — Increase `--max-spend-usd` or verify local routes set `"free": true` and cloud routes specify valid pricing.
- **Private LAN upstream rejected** — Add the host to `trusted_lan_hosts` in `~/.config/nearai-agy/config.json` or launch with `--allow-lan`.
- **Legacy `pro exec --profile swarm-budget` rejected** — Router profiles are for `run` and `build`, not single-shot `pro exec`.

## Companion Video Episodes

| Episode | Topic | Status |
|---|---|---|
| 24 | Keep Multi-Agent `/swarm` Runs Clean and Collision-Free | [Watch Ep 24](https://youtu.be/wcwPQrf-7P0) |
| 25 | Build a Custom Multi-Provider AI Team in One Session | [Watch Ep 25](https://youtu.be/mKnWTbjLbBc) |
