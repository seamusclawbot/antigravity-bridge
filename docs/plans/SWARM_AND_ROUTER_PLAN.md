# Antigravity Bridge (`agy-bridge`) — Swarm Support & Multi-Upstream Virtual Router Plan (`v2.2.0`)

> **Status:** Peer-Reviewed Implementation Blueprint (Ready for Phase-by-Phase Execution)  
> **Authors:** Gemini 4 Neon (Architecture & Specification) · Peer-Reviewed by **GPT-6.3 Astra** (`codex exec --sandbox read-only --model gpt-6.3-astra`)  
> **Target Audience:** Junior / fast execution models running one atomic phase per fresh session via [`ResumeWork.md`](../maintainers/ResumeWork.md).
> **Baseline:** `v2.1.0` (`178` passing offline tests in `./.venv/bin/pytest -v`; Python 3.10+ stdlib-only core, `dependencies = []`).

---

## 1. Strategic Direction & Non-Negotiable Design Principles

1. **Ride 100% on Native Antigravity `/swarm`:**
   Never build message boards, worker schedulers, task queues, worker registries, or Git worktree managers. Native `/swarm` owns the shared board, `@mention` routing, `share`/`branch` worktrees, `@monitor`, Swarm UI (`Board`, `Members`, `Graph`), and per-worker model pinning/hot-swapping.
2. **Additive First — Never Exclude Built-In Antigravity Models:**
   - **Mode B (Default / Everyday):** Users keep 100% of Google's built-in Antigravity models (Gemini 4 Neon, Carbon, Hydrogen, Orchestrator, built-in Claude/GPT) untouched. `antigravity-bridge` purely **adds** external/open models, hardware-attested TEEs, local/LAN servers, Colab HF GPUs, and cross-vendor review/DLP/quota tools.
   - **Mode A (Opt-In Power Mode — Multi-Upstream Virtual Router):** For users who deliberately want 0% Google quota usage, 100% Hardware-TEE swarms, or native 32-slot multi-provider `/swarm` pickers (mixing NEAR AI, Ollama, MLX, `lobster`, OpenAI, Anthropic, Grok, OpenRouter, and Colab `vLLM` in one session—or side-by-side via `--isolated`).
3. **Zero Tax on Orchestrator (Gemini 4 Neon + Hydrogen without `/swarm`):**
   - Default `agy-bridge pro setup` MUST leave `rules/AGENTS.md` and the default installed skill inventory **byte-for-byte unchanged**.
   - Default `agy-bridge mcp-serve` MUST leave the 3-tool MCP discovery schema (`tee_attestation_preflight`, `privacy_filter`, `council_review`) **unchanged**.
   - Swarm-specific integrations (`pro setup --with-swarm`, `mcp-serve --enable-swarm-tools`, `--out`/`--ack-json`, `"kind": "router"` profiles) are **explicitly opt-in**.
   - Legacy profiles (`frontier`, `private`, `qwen`, `anthropic`, `lite`) and single-upstream `GatewayProxy` behavior remain 100% backwards-compatible.
4. **Honest Telemetry & Fail-Closed Security:**
   - Report exact live quota only from sanctioned CLIs (`agy usage --json`, `colab usage`, `grok usage`) and exact local token/USD logs (`usage_ledger.jsonl`). Never scrape interactive TUIs, never call undocumented private OAuth endpoints, and never report `0` on a failed probe.
   - **Critical Rule for Every Executor:** *If a required security or accounting invariant cannot be implemented with the available information, fail closed and record the unresolved limitation. Never substitute a weaker guarantee while retaining the original feature name.*

---

## 2. Architecture Overview & Key Decisions Locked From GPT-6.3 Astra Peer Review

```text
               ┌────────────────────────────────────────────────────┐
               │           Shared Core (Built Once in Stage 1)      │
               │  • Unified Quota Telemetry (`core/quota.py`)       │
               │  • Safe Atomic Artifact / Ack Sink (`core/ack.py`) │
               │  • Cross-Process Worktree/Session Ledger           │
               │  • Canonical Trust Policy & Two-Layer DLP          │
               └────────────────────────┬───────────────────────────┘
                                        │
            ┌───────────────────────────┴───────────────────────────┐
            ▼                                                       ▼
 Mode B: Additive Surface (Stage 1)              Mode A: Virtual Router (Stage 2)
 (Works with Gemini 4 Orchestrator & /swarm)     (0% Google Quota / 100% TEE / Multi-Provider)
 • `agy-bridge quota` (+ snapshot/diff)          • Standalone `core/router.py` compiler & policy
 • `--out` / `--ack-json` on `pro exec`/council  • Reservation-based `SpendFuse` (`Decimal`)
 • Opt-in `mcp-serve --enable-swarm-tools`       • Flat non-recursive single-attempt proxy loop
 • `doctor --swarm`, advisory `colab lease`      • Credential-to-origin binding & env scrubbing
 • Opt-in `pro setup --with-swarm` (`agy-swarm`) • `profiles/swarm-{tee,budget,hybrid}.json`
```

### Eight Hard Architectural Contracts (Resolved Before Coding)
1. **Reservation-Based `SpendFuse` (P0.1):** Retrospective check-then-charge allows concurrent swarm workers to blow past `--max-spend-usd`. `SpendFuse` uses `decimal.Decimal` (USD), atomically reserves a conservative upper-bound attempt cost under one lock against `committed + outstanding_reservations` **before** forwarding, and settles each reservation **exactly once** in `finally`. Missing upstream usage retains the conservative reservation. Unknown prices fail closed when a hard budget is active (explicit `"free": true` required for zero-cost local models). Scope is explicitly documented as **per-`GatewayProxy` session**.
2. **Single Authoritative Trust Policy (P0.2):** Profile JSON may request stronger protection (`"policy": "tee_required" | "local_restricted" | "general"`), but can **never** self-declare TEE capability. Effective trust is derived strictly from validated transport origin + NEAR AI catalog `_is_tee_model()` verification. Fallback is evaluated against the **original request's** confidentiality requirement using a flat, prevalidated candidate list (no multi-hop chains):
   - `tee` → `tee` ONLY
   - `local` → `local` | `tee` ONLY (`external` requires explicit `allow_local_to_external: true`)
   - `external` → `external` | `tee` | `local`
   - `unknown` → DENY (fail closed in router mode)
3. **Non-Recursive Single-Attempt Router Loop (P0.3):** Legacy single-upstream `_forward()` stays intact for backwards compatibility. Router mode uses a flat, bounded `for` loop (`_handle_router_post`) with immutable per-attempt `AttemptContext` objects. Never mutate `self.server.upstream_url`, `self.server.upstream_key`, `self.server.dlp_mode`, `self.server.model_trust_map`, or `self.server.e2ee_transport`. Release per-upstream concurrency semaphores in `finally` **before** trying the next candidate; never retry/fallback once downstream response headers/bytes have started; never trip circuit breakers on budget 429, local saturation 429, or client disconnects.
4. **Strict Attestation & E2EE Binding (P0.4):** For `attestation_required: true` router profiles, validate **every** reachable primary, tier, and fallback physical destination at launch; reject `--allow-unverified`, `--direct`, and `--no-proxy`. An E2EE-required route may **never** fall back to a plaintext route (even if TEE). `_forward_e2ee` must honor per-target `upstream_timeout` and settle `SpendFuse` + ledger usage.
5. **Credential-to-Origin Binding & Child Env Scrubbing (P0.5):** Repo profiles may **never** pair an arbitrary `url` with an arbitrary `api_key_env`, nor self-grant LAN access.
   - `"nearai_config"` resolves ONLY for the configured trusted NEAR AI origin (`_is_trusted_nearai_host`).
   - Built-in preset keys bind strictly to their official origins (`OPENAI_API_KEY` → `https://api.openai.com`, `ANTHROPIC_API_KEY` → `https://api.anthropic.com`, `XAI_API_KEY` → `https://api.x.ai`, `OPENROUTER_API_KEY` → `https://openrouter.ai`).
   - Custom origins/credentials and LAN HTTP permissions must live in trusted user config (`~/.config/nearai-agy/config.json` `"upstreams"`) or explicit CLI `--allow-lan`.
   - Child `agy` processes have **every** resolved upstream credential env var (including optional targets) scrubbed from `env`.
6. **Versioned Discriminator & Unified Build/Run Resolution (P0.6 & P0.7):** Router profiles carry `"schema_version": 1, "kind": "router"` and are dispatched **early** in both `cmd_build` and `cmd_run` *before* NEAR API key resolution or NEAR catalog filtering (so local-only router profiles work without `NEAR_AI_KEY`). Commands that cannot interpret router profiles (`pro exec --profile`, etc.) reject `"kind": "router"` explicitly. A single `route_to_catalog_model(route)` adapter emits `context_length` and `max_output_length` (matching `core/settings_sync.py:297,403`).
7. **Exact Slot & Surface Consistency (P1.1 & P1.2):** Reject case-insensitive virtual ID collisions before `plan_slots()`; reject >32 total models (including tier-only models) in router v1 rather than silently evicting routes. Extract `--max-spend-usd` / `--max-spend-usd=` from `agy_args` before `--` (matching `cmd_run` extraction for `--dlp` / `--e2ee-version`), and reject `--direct`/`--no-proxy` whenever a spend fuse is set.
8. **Zero-Drift Per-Phase Test Discipline (P1.3 & Matrix Checks):** Every phase updates `docs/USE_CASE_MATRIX.md` immediately when adding a CLI command, nested subcommand, MCP tool, profile, or playbook, so `./.venv/bin/pytest -v` (including `tests/test_use_case_matrix_coverage.py` and `tests/test_v2_6_mcp_serve.py`) passes 100% at the end of **every** phase.

---

## 3. Master 8-Phase Sequence (Sized for Junior Executors)

> **Why 8 phases instead of 7:** Peer review identified `GatewayProxy` + `launchers.py` + `settings_sync.py` integration as the highest risk concentration. Splitting Stage 2's integration into **S2.2** (build/run/settings/slots) and **S2.3** (non-recursive proxy forwarding, SpendFuse, concurrency, DLP/E2EE) keeps every session small, isolated, and safe for less-capable executors.

| Phase | Stage | Deliverable | Primary Files Touched | Mandatory Acceptance IDs |
| :--- | :--- | :--- | :--- | :--- |
| **S1.1** | Stage 1 | Unified Quota Telemetry, Safe Snapshot Writer & Worktree/Session Ledger | `core/fs_safe.py`, `core/quota.py`, `core/ledger.py`, `cli/main.py`, `docs/USE_CASE_MATRIX.md` | `S06` + concurrent ledger tests |
| **S1.2** | Stage 1 | Direct-Write Artifact Sink & Opt-In Tiny-Ack (`--out` / `--ack-json`) | `core/ack.py`, `peers/nearai.py`, `workflows/council.py`, `cli/main.py` | `S03`, `S04` |
| **S1.3** | Stage 1 | Opt-In Extended MCP Surface (`--enable-swarm-tools`: `quota_status`, `semantic_search`) | `workflows/mcp_server.py`, `cli/main.py`, `docs/USE_CASE_MATRIX.md` | `S02`, `S05` |
| **S1.4** | Stage 1 | `doctor --swarm`, Advisory `colab lease`, & Opt-In `pro setup --with-swarm` (`agy-swarm`) | `cli/main.py`, `peers/colab.py`, `peers/nearai.py`, `docs/USE_CASE_MATRIX.md` | `S01`, `S07`, `S08` |
| **S2.1** | Stage 2 | Pure Standalone Router Compiler, Canonical Trust Policy & Reservation `SpendFuse` | `core/router.py`, `core/privacy.py` | `R02`, `R03`, `R04`, `R09`, `R10`, `R11`, `R12`, `R13` |
| **S2.2** | Stage 2 | Router Build/Run Dispatch, Settings Metadata Adapter, Launchers & `--max-spend-usd` Parsing | `core/launchers.py`, `core/config.py`, `cli/main.py`, `peers/local.py` | `R12`, `R13`, `R14`, `R15`, `R17` |
| **S2.3** | Stage 2 | Non-Recursive Single-Attempt Router Forwarding, Per-Upstream Semaphores, DLP/E2EE & Fuse Wiring | `core/proxy.py` | `R01`, `R03`, `R04`, `R05`, `R06`, `R07`, `R08`, `R09`, `R10`, `R16`, `R17` |
| **S2.4** | Stage 2 | Curated Swarm Profiles (`swarm-{tee,budget,hybrid}`), Playbook `13`, Docs & Final Audit | `profiles/swarm-*.json`, `docs/use-cases/13-swarm-and-virtual-router.md`, `docs/USE_CASE_MATRIX.md`, `README.md`, `ResumeWork.md` | Full `R01`–`R17` + `S01`–`S08` + `agy plugin validate --strict` + `diff-review --preset tee-security` |

---

## 4. Detailed Phase Specifications

---

### Phase S1.1 — Unified Quota Telemetry, Safe File Writer & Worktree/Session Ledger

#### Objective
Provide `agy-bridge quota` (live sanctioned quota/cost telemetry + before/after snapshot diffing), a shared symlink-safe atomic file writer (`core/fs_safe.py`), and backwards-compatible `session_id` / `worktree` / `branch` / `attribution_source` / `virtual_model` ledger attribution with cross-process locking.

#### Authorized Scope (Modify ONLY These Files)
- **Create:** `src/agy_bridge/core/fs_safe.py`
- **Create:** `src/agy_bridge/core/quota.py`
- **Create:** `tests/test_v2_2_s1_1_quota_ledger.py`
- **Edit:** `src/agy_bridge/core/ledger.py`
- **Edit:** `src/agy_bridge/cli/main.py` (register `quota` subcommand; add `--by-worktree` and `--session` flags to `ledger` subcommand)
- **Edit:** `docs/USE_CASE_MATRIX.md` (add `quota` row to Section `3.1 Top-Level CLI Commands` so `test_use_case_matrix_coverage.py` passes)
- **DO NOT touch:** `core/proxy.py`, `workflows/mcp_server.py`, `peers/nearai.py`, `nearai_agy.py`.

#### Exact Interfaces & Contracts

1. **`src/agy_bridge/core/fs_safe.py`** (shared by S1.1 snapshots and S1.2 artifacts):
   - `safe_atomic_write_text(dest: Path, text: str, *, mode: int = 0o600, allowed_root: Path | None = None, overwrite: bool = True) -> Path`
   - Rules:
     - Resolve `dest = Path(dest).expanduser()`.
     - Reject if `dest` is a symlink (`dest.is_symlink()`) or exists and is not a regular file (directory, FIFO, device).
     - Walk parent components from `allowed_root` (if provided) or immediate parent: refuse any symlink component; if `allowed_root` is provided, verify `dest.parent.resolve().relative_to(allowed_root.resolve())` succeeds before creating directories or files.
     - If `overwrite is False` and `dest.exists()`, raise `FileExistsError`.
     - Create temp file in `dest.parent` (`tempfile.NamedTemporaryFile(dir=dest.parent, prefix=f".{dest.name}.", suffix=".tmp", delete=False)`), immediately `os.chmod(tmp_path, mode)`, write UTF-8, `flush()`, `os.fsync()`, then `os.replace(tmp_path, dest)`. Clean up `tmp_path` in `except` so partial files never remain.

2. **`src/agy_bridge/core/quota.py`**:
   - Probe status enum (exact lowercase strings):
     `PROBE_STATUSES = ("ok", "unavailable", "unsupported", "unauthenticated", "timeout", "invalid_response", "error")`
   - **Never report `0` on failure.** On any non-`ok` status, numeric fields MUST be `None`.
   - Subprocess helper `_run_bounded_probe(cmd: list[str], *, deadline: float, max_bytes: int = 262_144) -> dict[str, Any]`:
     - No `shell=True`, `stdin=subprocess.DEVNULL`, `env` sanitized/noninteractive.
     - Computes remaining timeout from shared `deadline = time.monotonic() + total_timeout` (default `total_timeout = 8.0`, clamped `1.0 <= total_timeout <= 30.0`).
     - Spawns `subprocess.Popen`, reads stdout/stderr incrementally up to `max_bytes` (stopping and killing process group/child if exceeded or if monotonic deadline expires; always calls `proc.kill()` + `proc.wait()` on timeout so no zombie subprocesses linger!).
     - Redacts any captured error snippets with `redact_secrets(...)` and truncates error text to `<= 200` chars. Never stores raw unredacted stdout/stderr in snapshots.
   - Probes executed concurrently using `concurrent.futures.ThreadPoolExecutor(max_workers=4)` (bounded by the shared monotonic deadline; do NOT block on `shutdown(wait=True)` after deadline expires):
     - `probe_agy_usage(deadline) -> dict`: runs `["agy", "usage", "--json"]` if `shutil.which("agy")` exists. Parses `command.data.groups` into:
       ```json
       {
         "status": "ok",
         "groups": [
           {
             "name": "Gemini Models",
             "buckets": [
               {"id": "gemini-weekly", "window": "weekly", "remaining_fraction": 0.3485, "reset_time": "2026-12-21T19:00:53Z"}
             ]
           }
         ],
         "error": null
       }
       ```
     - `probe_colab_usage(deadline) -> dict`: runs `["colab", "usage"]` if `shutil.which("colab")` exists. Parses `Current balance: <float> compute units`, `Usage rate: <float>/hr`, `Active assignments: <int>`. If stdout/stderr indicates auth required/login needed, return `status: "unauthenticated"`.
     - `probe_grok_usage(deadline) -> dict`: runs `["grok", "usage"]` if `shutil.which("grok")` exists. Extracts compact redacted summary (`<= 240` chars) and any parseable percentage/token numbers without failing if format changes (`status: "ok"` on exit 0 with summary, `"unauthenticated"` if login prompt/401).
     - `collect_ledger_summary(since: str = "24h") -> dict`: reads `LEDGER_PATH` offline via `ledger.py` (no network). Returns `by_peer`, `total_cost_usd`, `total_local_savings_usd`, `calls`, `corrupt_lines`.
     - Optional `probe_local_endpoints(deadline) -> list[dict]` (ONLY when `include_local=True`): fast HTTP GET `<url>/models` (2s cap per target) for configured local/LAN URLs (e.g. Ollama `http://127.0.0.1:11434/v1` and any user-configured local endpoints in `config.json`).
   - Public functions:
     - `collect_quota_snapshot(*, include_local: bool = False, offline: bool = False, timeout: float = 8.0) -> dict[str, Any]`
       Returns versioned schema:
       ```json
       {
         "schema_version": 1,
         "captured_at_utc": "2026-12-19T18:00:00Z",
         "captured_at_epoch": 1797703200.0,
         "antigravity": { "...": "..." },
         "colab": { "status": "...", "balance_cu": null, "usage_rate_cu_hr": null, "active_assignments": null, "error": null },
         "grok": { "status": "...", "summary": null, "error": null },
         "ledger_24h": { "...": "..." },
         "ledger_30d": { "...": "..." },
         "local_endpoints": []
       }
       ```
       When `offline=True`, skip external CLI/network probes (mark them `"status": "skipped_offline"` or omit network calls) and return local ledger stats only.
     - `diff_quota_snapshots(before: dict, after: dict) -> dict[str, Any]`:
       - Computes `elapsed_seconds`.
       - For each Antigravity bucket present in both with `status == "ok"`:
         - If `before.reset_time != after.reset_time` OR `after.remaining_fraction > before.remaining_fraction + 0.01`, flag `"reset_detected": true, "delta_fraction": null` (never report fake negative usage across a quota reset!).
         - Otherwise `delta_fraction = round(after - before, 6)` (negative means consumed).
       - For Colab: if both `status == "ok"` and numeric, `delta_cu = round(after - before, 4)`; else `"comparable": false`.
       - For Ledger (`ledger_30d` cumulative or timestamp-bounded): delta `cost_usd` and `local_savings_usd` per peer.
     - `cmd_quota(args) -> int`:
       CLI flags: `--json`, `--check-local`, `--offline`, `--timeout FLOAT` (default `8.0`), `--save-snapshot PATH`, `--diff-snapshot PATH`.
       Saves via `safe_atomic_write_text(..., mode=0o600)`.

3. **`src/agy_bridge/core/ledger.py`** (anchors: `record_ledger_entry` at L105, `cmd_ledger` around L300):
   - Add optional keyword arguments to `record_ledger_entry(...)` (all default `None`, 100% backwards-compatible):
     - `session_id: str | None = None`
     - `worktree: str | None = None` (`"auto"` resolves process-local git toplevel basename + branch via a cached helper `_detect_process_worktree()` — **NEVER** call `git` per HTTP request!)
     - `branch: str | None = None`
     - `attribution_source: str | None = None` (`"explicit" | "process_local" | "unknown"`)
     - `virtual_model: str | None = None`
   - Cross-process serialization: wrap `_append_private_line(LEDGER_PATH, ...)` with a dedicated sidecar lock file `LEDGER_PATH.with_name(LEDGER_PATH.name + ".lock")` using lazy `fcntl.flock` (graceful thread-lock fallback on non-POSIX).
   - Extend `cmd_ledger` with `--by-worktree` and `--session <id>` filters (existing `--by-peer`, `--since`, `--json` untouched).

#### Forbidden Shortcuts
- Do NOT invoke `shell=True`.
- Do NOT wait indefinitely on `ThreadPoolExecutor` shutdown after deadline.
- Do NOT claim `GatewayProxy` can auto-detect native `/swarm` worker names.
- Do NOT conflate subscription `%`, Colab CUs, and USD spend into one scalar.

#### Mandatory Tests (`tests/test_v2_2_s1_1_quota_ledger.py`)
- **`S06` (Hung quota CLI with large output):** Fake subprocess fixture sleeps 30s and/or emits >1 MiB of output; assert `collect_quota_snapshot(timeout=1.5)` finishes within `< 3.0s`, kills the child, returns `status="timeout"` (or bounded capture), and keeps memory bounded.
- Missing binary → `status="unavailable"`, numeric fields `None` (never `0`).
- Unauthenticated `colab usage` output → `status="unauthenticated"`, `balance_cu is None`.
- Snapshot diff across a quota reset (`reset_time` changed or fraction jumped up) → `reset_detected=True`, `delta_fraction=None`.
- Concurrent multi-process ledger appenders (2 processes × 50 entries via `multiprocessing` or subprocesses) → 100 valid JSONL lines, `0` corrupt lines.
- `safe_atomic_write_text` rejects symlink target, symlink parent, and path escape outside `allowed_root`.

#### Exit Gate Commands
```bash
python3 -m py_compile src/agy_bridge/core/fs_safe.py src/agy_bridge/core/quota.py src/agy_bridge/core/ledger.py src/agy_bridge/cli/main.py
./.venv/bin/pytest -v
./.venv/bin/agy-bridge quota --offline --json
```

---

### Phase S1.2 — Direct-Write Artifact Sink & Opt-In Tiny-Ack Contract

#### Objective
Add a streaming-safe direct-write artifact sink (`core/ack.py`) and opt-in `--out PATH` / `--ack-json` support on `pro exec` (transparently via `bin/nearai-agent-runner`), `council`, and `diff-review` so Orchestrator (Hydrogen) and `/swarm` bridge workers can write full outputs to disk and emit a single bounded JSON ack (`<= 2 KiB`) to stdout.

#### Authorized Scope (Modify ONLY These Files)
- **Create:** `src/agy_bridge/core/ack.py`
- **Create:** `tests/test_v2_2_s1_2_ack_contract.py`
- **Edit:** `src/agy_bridge/peers/nearai.py` (`cmd_pro_exec` at L2284 — streaming, non-streaming, AND E2EE paths!)
- **Edit:** `src/agy_bridge/workflows/council.py` (`cmd_council` at L972 — reuse existing `output` destination!)
- **Edit:** `src/agy_bridge/cli/main.py` (add `--out` / `--ack-json` / `--artifact-root` to `pro exec`; alias `--out` to existing `-o/--output` and add `--ack-json` / `--artifact-root` to `council` and `diff-review`)
- **DO NOT touch:** `bin/nearai-agent-runner` (it already forwards `"$@"` directly to `pro exec`), `core/proxy.py`, `workflows/mcp_server.py`.

#### Exact Interfaces & Contracts

1. **CLI Precedence Matrix (Mandatory):**
   | Invocation | Stdout | Exit Code |
   | :--- | :--- | :--- |
   | Existing flags only (no `--out`, no `--ack-json`) | Exact existing behavior (unchanged) | Existing |
   | `--out PATH` (or `-o PATH` on `council`/`diff-review`) without `--ack-json` | Existing concise confirmation line (artifact written atomically to `PATH`) | `0` / `1` |
   | `--out PATH --ack-json` | **EXACTLY ONE** JSON object (`<= 2048` UTF-8 bytes) — zero streamed tokens or progress banners on stdout! | `0` on ok, non-zero on error |
   | `--ack-json` WITHOUT `--out` / `-o` | Usage error on stderr (no network call made) | `2` |
   | `--json --out PATH --ack-json` | Full JSON artifact written to `PATH`; **EXACTLY ONE** tiny ack JSON printed to stdout | `0` / `1` |
   | Write failure / symlink rejection / transport error with `--ack-json` | Single JSON error ack (`status: "error"`, `artifact: null`, redacted summary) | `1` or `2` |

2. **`src/agy_bridge/core/ack.py`**:
   - Constants: `ACK_SCHEMA_VERSION = 1`, `MAX_ACK_BYTES = 2048`, `MAX_ACK_SUMMARY_CHARS = 256`.
   - `class ArtifactSink`:
     - Streams chunks directly to a same-directory mode-`0o600` temporary file (using `fs_safe` symlink & `allowed_root` checks on `__enter__`), counting UTF-8 bytes incrementally without holding the entire artifact in RAM.
     - `write_chunk(text: str) -> None`
     - `commit() -> tuple[Path, int]` (flush, fsync, atomic `os.replace(tmp, dest)`)
     - `abort() -> None` (unlinks temp file cleanly; never leaves a partial final artifact on error or `KeyboardInterrupt`)
   - `build_tiny_ack(*, status: str, command: str, artifact: str | None, bytes_written: int, summary: str, metrics: dict[str, Any] | None = None, worktree: str | None = None) -> dict[str, Any]`:
     - Schema:
       ```json
       {
         "schema_version": 1,
         "status": "ok",
         "command": "diff-review",
         "artifact": "/abs/path/to/review.md",
         "bytes": 4120,
         "summary": "Review completed with 3/3 models (2 consensus, 1 unique).",
         "metrics": {
           "models_succeeded": 3,
           "models_total": 3,
           "consensus_issues": 2,
           "unique_catches": 1,
           "cost_usd": 0.0124
         },
         "worktree": "main"
       }
       ```
     - Enforces: `metrics` allows ONLY known scalar values (`int`, `float`, `bool`, `str <= 80 chars`, `None`); `summary` is passed through `redact_secrets()` and truncated to `<= 256` chars; serialized JSON is guaranteed `<= 2048` bytes (truncating `summary` further if needed). Never invokes an LLM to summarize.

3. **Critical `cmd_pro_exec()` Streaming Trap (`src/agy_bridge/peers/nearai.py:2284`):**
   - `cmd_pro_exec` currently calls `sys.stdout.write(...)` in **all three** code paths: (a) E2EE streaming, (b) ordinary SSE streaming, and (c) non-streaming / `--json`.
   - When `--out` is provided, instantiate `ArtifactSink` and route **every** response chunk from all three paths into `sink.write_chunk(...)` instead of `sys.stdout.write(...)`. On success, `sink.commit()`. On `--ack-json`, print ONLY `json.dumps(ack, separators=(",", ":"))` to stdout.
   - Deterministic default summary for `pro exec`: `"Completed with <model> (<bytes> bytes, <ptok> in / <ctok> out)."`
   - Deterministic default summary for `council` / `diff-review`: `"Review completed with <succeeded>/<total> models (<consensus> consensus, <unique> unique)."`

#### Mandatory Tests (`tests/test_v2_2_s1_2_ack_contract.py`)
- **`S03` (Concurrent artifact writers & symlink destinations):** Two concurrent `ArtifactSink` writers targeting the same path produce a valid non-corrupt final file; symlink destination or symlink ancestor is rejected without modifying symlink target; aborted/failed write leaves zero partial target or leftover `.tmp` files.
- **`S04` (Streaming `pro exec --out PATH --ack-json`):** Mock both SSE streaming AND E2EE streaming responses emitting multiple chunks; verify `PATH` receives the exact complete body while `stdout` parses as **exactly one** JSON object `<= 2048` bytes containing zero leaked prompt/response chunks.
- `--ack-json` without `--out` returns exit code `2` before any HTTP request.
- `council` and `diff-review` with `-o PATH --ack-json` and `--out PATH --ack-json` both work identically and redact secrets from `summary`.

#### Exit Gate Commands
```bash
python3 -m py_compile src/agy_bridge/core/ack.py src/agy_bridge/peers/nearai.py src/agy_bridge/workflows/council.py src/agy_bridge/cli/main.py
./.venv/bin/pytest -v
```

---

### Phase S1.3 — Opt-In Extended Outbound MCP Server (`quota_status` & `semantic_search`)

#### Objective
Add `quota_status` and a strictly bounded, root-jailed `semantic_search` adapter to `agy-bridge mcp-serve`, gated behind `--enable-swarm-tools` so default `mcp-serve` keeps **zero extra tool-schema overhead** and preserves existing tests byte-for-byte.

#### Authorized Scope (Modify ONLY These Files)
- **Edit:** `src/agy_bridge/workflows/mcp_server.py`
- **Edit:** `src/agy_bridge/cli/main.py` (add `--enable-swarm-tools` and `--search-root PATH` to `mcp-serve` subparser)
- **Edit:** `docs/USE_CASE_MATRIX.md` (document `quota_status` and `semantic_search` in Section `3.3 Profiles, Plugins & Outbound MCP Tools` noting `--enable-swarm-tools`)
- **Create:** `tests/test_v2_2_s1_3_mcp_swarm_tools.py`
- **DO NOT weaken** `tests/test_v2_6_mcp_serve.py:53` (its exact 3-tool assertion for default `McpServer()` MUST continue to pass unchanged!).

#### Exact Interfaces & Contracts

1. **Opt-In Gating in `McpServer.__init__` (`src/agy_bridge/workflows/mcp_server.py:558`):**
   - Add optional kwargs: `enable_swarm_tools: bool = False`, `search_root: Path | None = None`.
   - Split `_BASE_TOOL_DEFS` (existing 3 tools) and `_SWARM_TOOL_DEFS` (new 2 tools: `quota_status`, `semantic_search`).
   - Gate **BOTH** `tools/list` **AND** `tools/call`: when `enable_swarm_tools=False` (default), `tools/list` returns ONLY the 3 base tools AND `tools/call` for `"quota_status"` or `"semantic_search"` returns `_ERR_INVALID_PARAMS` (`"Unknown tool: ..."`).
   - `format_mcp_client_config(*, enable_swarm_tools: bool = False, search_root: str | None = None)` includes `"--enable-swarm-tools"` (and `"--search-root", search_root`) when requested via `agy-bridge mcp-serve --print-config --enable-swarm-tools`.

2. **Tool 4: `quota_status`:**
   - `inputSchema`: `{"type": "object", "properties": {"include_local": {"type": "boolean", "default": false}, "offline": {"type": "boolean", "default": false}, "timeout": {"type": "number", "default": 8.0}}, "additionalProperties": false}`.
   - Clamps `timeout` to `[1.0, 15.0]`. Calls `core/quota.py:collect_quota_snapshot(...)`. Read-only; zero credentials or raw CLI stderr exposed.

3. **Tool 5: `semantic_search` (Dedicated Safe Adapter — NOT a raw passthrough!):**
   - **Description MUST clearly note:** queries a pre-built local SQLite index (read-only on disk) using a remote NEAR AI TEE embedding call (and opt-in TEE rerank), which is a billable TEE API call.
   - `inputSchema`:
     - `query` (required string, stripped, length `1..2000`)
     - `subpath` (optional relative string path inside `search_root`, default `"."` — **NO** absolute paths, **NO** `..`, **NO** `gateway` override, **NO** `api_key` override!)
     - `top_k` (integer, default `5`, clamped `1..20`)
     - `candidates` (integer, default `20`, clamped `1..50`)
     - `use_rerank` (boolean, default **`false`** — opt-in for MCP to keep cost/latency low)
     - `max_chunk_chars` (integer, default `1200`, clamped `100..4000`)
     - `timeout` (number, default `30.0`, clamped `1.0..60.0`)
     - `additionalProperties: false`
   - **Hard Safety Guardrails in `_handle_semantic_search`:**
     1. Resolve `root = (self.search_root or Path.cwd()).resolve()`. Reject any `subpath` that is absolute, contains `..`, contains symlinks escaping `root`, or resolves outside `root`.
     2. Target DB path is `<resolved_subpath>/.agy_search_index.sqlite`. Reject if missing, symlink, non-regular file, or size `> 50 MiB` (`MAX_MCP_INDEX_BYTES = 50 * 1024 * 1024`) **before** opening SQLite or calling the remote embedding endpoint!
     3. Open SQLite **read-only**: `sqlite3.connect(f"file:{urllib.parse.quote(str(db_path))}?mode=ro", uri=True)`.
     4. Validate expected `chunks` table schema and check `SELECT COUNT(*) FROM chunks` — reject if row count `> 10_000` (`MAX_MCP_INDEX_CHUNKS = 10_000`) **before** `.fetchall()` or calling the remote embedding endpoint!
     5. Validate gateway via existing `_resolve_gateway(None, default_gateway, require_trusted_host=True)` and enforce `require_tee_model(...)` against offline catalog.
     6. Bound chunk content to `max_chunk_chars` **before** optional reranking AND cap total returned response text to `<= 32 KiB`.

#### Mandatory Tests (`tests/test_v2_2_s1_3_mcp_swarm_tools.py`)
- **`S02` (Default MCP discovery):** Default `McpServer()` returns ONLY the 3 legacy tools in `tools/list` and rejects direct `tools/call` to `quota_status` and `semantic_search` with `_ERR_INVALID_PARAMS`.
- Enabled `McpServer(enable_swarm_tools=True, search_root=tmp_path)` exposes all 5 tools.
- **`S05` (MCP index outside authorized root):** Passing `subpath="../outside"`, `subpath="/etc"`, or a symlink pointing outside `search_root` is rejected **before** opening SQLite or making any network call (assert mocked embedding call count == 0).
- Oversized DB (`> 50 MiB` via sparse file or patched limit) or `> 10,000` chunks rejected before network call.
- Existing `tests/test_v2_6_mcp_serve.py` and `tests/test_use_case_matrix_coverage.py` pass without weakening any existing assertion.

#### Exit Gate Commands
```bash
python3 -m py_compile src/agy_bridge/workflows/mcp_server.py src/agy_bridge/cli/main.py
./.venv/bin/pytest -v
```

---

### Phase S1.4 — Swarm Pre-Flight (`doctor --swarm`), Advisory `colab lease`, & Opt-In `agy-swarm` Skill

#### Objective
Deliver fast pre-swarm readiness checks (`doctor --swarm`), multi-process advisory Colab runtime leasing (`agy-bridge colab lease`), and the opt-in `agy-swarm` Coordinator skill (`pro setup --with-swarm`) with **zero** impact on default `pro setup`.

#### Authorized Scope (Modify ONLY These Files)
- **Edit:** `src/agy_bridge/cli/main.py` (add `--swarm`, `--profile`, `--json` to `doctor`; register `colab lease {acquire,renew,release,status}` nested subcommands; add `--with-swarm` to `pro setup`)
- **Edit:** `src/agy_bridge/peers/colab.py` (add advisory lease manager + `cmd_colab_lease`)
- **Edit:** `src/agy_bridge/peers/nearai.py` (add `render_swarm_skill()` and opt-in `--with-swarm` flag in `cmd_pro_setup`; **DO NOT touch** `render_agents_rules()`!)
- **Edit:** `docs/USE_CASE_MATRIX.md` (add `lease` to the `colab` bullet in Section `3.2 Nested Subcommands`)
- **Create:** `tests/test_v2_2_s1_4_swarm_preflight_lease_skill.py`

#### Exact Interfaces & Contracts

1. **`agy-bridge doctor --swarm [--profile NAME] [--json] [--offline]` (`cli/main.py`):**
   - Runs read-only pre-flight checks and returns exit code `0` (ready) or `1` (blocking issue found):
     - `custom_models_sync`: checks `settings.json` / `jetski_state.pbtxt` for active profile/launcher models (`ErrNoMessagesFit` guard).
     - `quota`: calls `collect_quota_snapshot(include_local=not offline, offline=offline, timeout=6.0)`.
     - `peers`: checks availability of `codex`, `grok`, `claude`, `colab`, `nearai` plugin.
     - `colab_leases`: reads local advisory lease status (never modifies state).
     - `profile_check` (when `--profile NAME` given): validates profile exists and (if `attestation_required`) reports preflight status.
   - Without `--swarm`, `cmd_doctor` behaves 100% identically to today.

2. **Advisory Colab Runtime Leases (`src/agy_bridge/peers/colab.py`):**
   - **Two separate files** in `CACHE_DIR` (NEVER lock the JSON file itself, because atomic `os.replace` changes its inode!):
     - Lock file: `CACHE_DIR / "colab_leases.lock"` (persistent inode, mode `0o600`)
     - State file: `CACHE_DIR / "colab_leases.json"` (atomically replaced via `safe_atomic_write_text`, mode `0o600`)
   - Lazy `fcntl` import (`try: import fcntl except ImportError: fcntl = None`); on non-POSIX where `fcntl` is absent, fail clearly with a structured error rather than crashing bridge imports.
   - Hold exclusive `fcntl.flock(lock_fd, LOCK_EX)` across the **entire** read → validate → lazy-prune expired → mutate → atomic-write cycle.
   - **No background watchdog process.** Pruning is strictly lazy on `acquire`, `renew`, `release`, and `status`.
   - Subcommands (`agy-bridge colab lease ...`):
     - `acquire --runtime RUNTIME_ID [--ttl 3600] [--note TEXT] [--json]`: generates an unpredictable `lease_id` (`secrets.token_urlsafe(16)`) and `owner_token` (`secrets.token_urlsafe(24)`), records `acquired_at`, `expires_at`, `pid`, `worktree`. Returns JSON with `lease_id`, `owner_token`, `active_lease_count`, `no_active_local_leases: false`.
     - `renew --runtime RUNTIME_ID --lease-id ID --owner-token TOKEN [--ttl 3600] [--json]`: verifies `hmac.compare_digest` on `owner_token` before extending `expires_at`.
     - `release --runtime RUNTIME_ID --lease-id ID --owner-token TOKEN [--json]`: verifies `owner_token` via `hmac.compare_digest`, removes lease, returns `active_lease_count`, `expired_leases_pruned`, `no_active_local_leases` (bool — **explicitly advisory**, NEVER triggers remote Colab VM deletion automatically!).
     - `status [--runtime RUNTIME_ID] [--json]`: reports active leases, recently expired leases (kept in an `expired_unverified` list so callers know a lease timed out without confirmed release!), and `no_active_local_leases`.
   - **Corrupt JSON handling:** If `colab_leases.json` is unreadable or malformed, return `status: "corrupt"`, `no_active_local_leases: false` (fail unsafe — NEVER claim safe teardown on corrupt state!).

3. **Opt-In `agy-swarm` Skill (`src/agy_bridge/peers/nearai.py`):**
   - Add `render_swarm_skill() -> str` with valid Antigravity 2.x YAML frontmatter (`name: agy-swarm`, `description: "..."`).
   - Content teaches the Coordinator:
     - Never duplicate native `/swarm` board/worktrees/`@monitor`.
     - Run `agy-bridge quota` / `doctor --swarm` before spawning workers; save/diff snapshot after swarm finishes.
     - Mode B recipes: (a) Cross-vendor `@verifier` via `agy-bridge diff-review --out <path> --ack-json --preset tee-security`, (b) Forbidden-model Bridge Worker (`nearai-agent-runner --out ... --ack-json`, `codex exec --json -o ...`), (c) Single-owner `@colab-gpu` worker using advisory `colab lease`, (d) Pre-merge Two-Layer DLP check.
     - Mode A reference: launching heterogeneous multi-upstream profiles (`swarm-tee`, `swarm-budget`, `swarm-hybrid`).
   - **Opt-In Gate in `cmd_pro_setup`:** Only include `"agy-swarm": render_swarm_skill()` in `skills_map` when `getattr(args, "with_swarm", False)` is `True`. Default `agy-bridge pro setup` produces **byte-for-byte identical** `rules/AGENTS.md` and `skills/`!

#### Mandatory Tests (`tests/test_v2_2_s1_4_swarm_preflight_lease_skill.py`)
- **`S01` (Default `pro setup` unchanged):** Run `pro setup` in a temp dir without `--with-swarm`; assert `skills/agy-swarm/SKILL.md` is NOT created and `rules/AGENTS.md` is unchanged. Run with `--with-swarm --force`; assert `skills/agy-swarm/SKILL.md` IS created with valid frontmatter.
- **`S07` (Multi-process lease race & ownership):** Spawn 2 concurrent processes acquiring, renewing, and releasing leases on the same runtime; assert zero lost updates, wrong `owner_token` rejected on renew/release, and final `active_lease_count == 0`.
- **`S08` (Corrupt or expired lease state):** Corrupt `colab_leases.json` → `status` reports `corrupt` and `no_active_local_leases is False`. Expired lease without explicit release → surfaced in `expired_unverified` and never triggers remote deletion.
- `doctor --swarm --offline --json` exits cleanly with valid JSON structure.

#### Exit Gate Commands
```bash
python3 -m py_compile src/agy_bridge/cli/main.py src/agy_bridge/peers/colab.py src/agy_bridge/peers/nearai.py
./.venv/bin/pytest -v
```

---

### Phase S2.1 — Pure Standalone Router Compiler, Canonical Trust Policy & Reservation `SpendFuse`

#### Objective
Build and exhaustively unit-test the entire Stage 2 policy, profile validation, credential-to-origin binding, capability matching, and reservation-based spend accounting engine in a standalone stdlib module (`core/router.py`) + canonical trust policy in `core/privacy.py` **before touching `proxy.py` or `launchers.py`**.

#### Authorized Scope (Modify ONLY These Files)
- **Create:** `src/agy_bridge/core/router.py`
- **Create:** `tests/test_v2_2_s2_1_router_engine.py`
- **Edit:** `src/agy_bridge/core/privacy.py` (add `evaluate_router_fallback_allowed(...)` without altering legacy `is_fallback_allowed` backwards-compatibility!)
- **DO NOT touch:** `core/proxy.py`, `core/launchers.py`, `cli/main.py`.

#### Exact Interfaces & Contracts

1. **Router Profile Schema (`schema_version: 1, kind: "router"`):**
   ```json
   {
     "schema_version": 1,
     "kind": "router",
     "description": "Heterogeneous swarm router profile",
     "attestation_required": false,
     "max_spend_usd": 5.0,
     "upstreams": {
       "nearai": {
         "preset": "nearai",
         "max_concurrency": null,
         "upstream_timeout": 180
       },
       "lobster": {
         "preset": "llama-server",
         "url": "http://192.168.12.113:8080/v1",
         "optional": true,
         "max_concurrency": 1,
         "upstream_timeout": 180
       }
     },
     "routes": [
       {
         "virtual_model_id": "tee/qwen-27b",
         "upstream": "nearai",
         "physical_model_id": "Qwen/Qwen3.8-27B",
         "policy": "tee_required",
         "e2ee": false,
         "tools": true,
         "streaming": true,
         "context_length": 262144,
         "max_output_tokens": 32768,
         "prompt_price": 0.00000015,
         "completion_price": 0.00000045,
         "free": false,
         "fallback_models": ["tee/deepseek-v4"]
       }
     ],
     "tiers": {
       "pro": "tee/qwen-27b",
       "flash": "tee/deepseek-v4",
       "flash_lite": "local/lobster-2b"
     },
     "launch": {
       "model": "tee/qwen-27b"
     }
   }
   ```
   - **Strict JSON Parser:** Reuse `_reject_json_constant`, `_reject_nonfinite_float`, `_strict_object_pairs_hook` (reject duplicate keys, `NaN`/`Infinity`, unknown top-level/upstream/route keys, `bool` supplied where `int`/`float` expected, negative prices, `max_output_tokens <= 0`, `context_length <= max_output_tokens`, self-fallback, fallback cycles, invalid `ID_RE` on `virtual_model_id`).
   - **Forbidden Literal Secrets:** Reject any `"api_key"` field in profile JSON!
   - **Credential-to-Origin Binding (`TRUSTED_PRESET_ORIGINS`):**
     - `preset: "nearai"` → uses configured trusted NEAR gateway URL (`_is_trusted_nearai_host`) + `"nearai_config"` key resolution.
     - `preset: "openai"` → origin MUST match `https://api.openai.com:443` for `OPENAI_API_KEY`.
     - `preset: "anthropic"` → origin MUST match `https://api.anthropic.com:443` for `ANTHROPIC_API_KEY`.
     - `preset: "grok"` → origin MUST match `https://api.x.ai:443` for `XAI_API_KEY`.
     - `preset: "openrouter"` → origin MUST match `https://openrouter.ai:443` for `OPENROUTER_API_KEY`.
     - `preset: "ollama" | "mlx" | "lmstudio" | "llama-server"` → loopback HTTP allowed; private RFC1918 / `.local` LAN HTTP allowed **ONLY** if explicitly authorized by CLI `--allow-lan` OR trusted user `~/.config/nearai-agy/config.json` `"trusted_lan_hosts"` (a repo profile can NEVER self-authorize LAN access!).
     - Custom upstream references (`"upstream_ref": "<name>"`) load `{url, api_key_env, allow_lan}` ONLY from trusted `~/.config/nearai-agy/config.json["upstreams"][name]`.
   - **No Secrets in `repr()`:** Override `__repr__` on `UpstreamTarget` so `api_key` is NEVER printed in exceptions, logs, or debug dumps.

2. **Single Authoritative Trust Derivation (`core/privacy.py` + `core/router.py`):**
   - `UpstreamTarget` derives `transport_class` strictly from validated URL (`"loopback" | "lan" | "remote_https"`).
   - `ModelRoute.effective_trust` is NEVER taken at face value from JSON:
     - If `upstream.preset == "nearai"` AND `_is_tee_model(catalog_entry)` (or in `KNOWN_TEE_MODELS` only when explicitly offline AND `attestation_required=False`): `"tee"`.
     - If `transport_class in ("loopback", "lan")` and local preset: `"local"`.
     - Otherwise: `"external"` (or `"unknown"` if unrecognized).
   - If a route specifies `"policy": "tee_required"` and `effective_trust != "tee"` → **REJECT profile with `ValueError`!**
   - If `profile["attestation_required"] is True` and ANY reachable route (primary, tier, or fallback) has `effective_trust != "tee"` → **REJECT profile!**
   - `evaluate_router_fallback_allowed(original_trust: str, candidate_trust: str, *, allow_local_to_external: bool = False) -> bool`:
     - `"tee"` → `candidate_trust == "tee"`
     - `"local"` → `candidate_trust in ("local", "tee") or (allow_local_to_external and candidate_trust == "external")`
     - `"external"` → `candidate_trust in ("external", "tee", "local")`
     - anything else (`"unknown"`) → `False` (fail closed!)
   - **Capability & E2EE Fallback Checks (enforced at compile time):**
     - Fallback candidate MUST have `candidate.context_length >= primary.context_length`, `candidate.max_output_tokens >= primary.max_output_tokens`, `(not primary.tools) or candidate.tools`, `(not primary.streaming) or candidate.streaming`, and `(not primary.e2ee) or candidate.e2ee` (NO E2EE-to-plaintext downgrade!).
     - Flat single-hop candidate list only (compile validates `primary -> direct fallback_models`; never recursively expand fallbacks of fallbacks!).

3. **Reservation-Based `SpendFuse` (`Decimal` Arithmetic):**
   - Prices use the existing internal unit: **USD per token** (same as `core/ledger.py:_calc_task_cost`).
   - `SpendFuse(max_spend_usd: Decimal | float | str)`:
     - Validates finite positive `Decimal`; rejects `NaN`, `Inf`, `<= 0`, or `bool`.
     - Tracks `_committed: Decimal`, `_reservations: dict[str, Decimal]` under one `threading.Lock`.
     - `estimate_max_attempt_cost(route: ModelRoute, request_body_bytes: int, requested_max_output: int | None) -> tuple[Decimal, int]`:
       - If `route.free is True`: returns `(Decimal("0"), effective_max_out)`.
       - If `route.prompt_price is None or route.completion_price is None`: **raises `PricingUnavailableError`** (fail closed under hard fuse!).
       - Conservative input upper bound: `min(route.context_length, max(1, (request_body_bytes // 2) + 256))`.
       - Effective output cap: `min(requested_max_output, route.max_output_tokens)` if `requested_max_output` provided else `route.max_output_tokens`.
       - Returns `(Decimal(in_tok) * prompt_price + Decimal(out_tok) * completion_price, effective_max_out)`.
     - `reserve(max_cost_usd: Decimal) -> SpendReservation | None`: atomically checks `self._committed + sum(self._reservations.values()) + max_cost_usd <= self.max_spend_usd`. If yes, inserts unique reservation ID and returns `SpendReservation`; else returns `None`.
     - `settle(reservation: SpendReservation, actual_cost_usd: Decimal | None) -> None`: idempotent (settled **at most once**!). Pops reservation; if `actual_cost_usd is not None`, adds `actual_cost_usd` to `_committed`; if `actual_cost_usd is None` (missing usage / mid-stream client disconnect on a potentially billable attempt), retains `reservation.reserved_usd` in `_committed`!

4. **Shared Metadata Adapter & Slot Reconciliation (`core/router.py`):**
   - `route_to_catalog_model(route: ModelRoute) -> dict[str, Any]` returns exact keys consumed by `settings_sync.py` (`id`, `context_length`, `max_output_length`, `prompt_price`, `completion_price`).
   - `compile_router_profile(profile_dict, *, cfg, catalog, allow_lan=False, runtime_check=False, cap=32) -> CompiledRouterLaunch`:
     - Removes `optional: true` upstreams whose env var is unset or unavailable at runtime (recording warnings in `launch.warnings`), drops routes targeting skipped optional upstreams, prunes skipped IDs from `fallback_models`, and **revalidates** default model, tiers, and `len(active_routes) >= 1` (if default model was on a skipped optional upstream, deterministically selects first remaining route OR fails explicitly if none remain!).
     - Rejects case-insensitive duplicate `virtual_model_id`s before calling `plan_slots(selected_ids, tiers, cap)`.
     - Rejects any slot eviction (`if not plan["fits"]: raise ValueError(...)`).
     - Returns `CompiledRouterLaunch` containing: `route_table`, `plan` (from `plan_slots`), `default_model`, `synthetic_catalog` (list of `route_to_catalog_model` dicts), `scrub_env_vars` (frozenset of ALL upstream `api_key_env` names—including optional targets!), `max_spend_usd`, `attestation_required`, `warnings`.

#### Mandatory Tests (`tests/test_v2_2_s2_1_router_engine.py`)
- **`R02`:** External URL labeled `"policy": "tee_required"` → `compile_router_profile` raises `ValueError`.
- **`R03`:** TEE primary with external fallback configured → rejected at compile time (and `evaluate_router_fallback_allowed("tee", "external")` is `False`).
- **`R04`:** E2EE primary with plaintext TEE fallback → rejected at compile time.
- **`R09`:** `SpendFuse` concurrency test: 20 threads behind a `threading.Barrier` race to `reserve($0.45)` against a `$1.00` cap → **exactly 2** succeed and 18 return `None`.
- **`R10`:** Unknown price on non-free route under active `SpendFuse` → fails closed (`PricingUnavailableError`); `settle(res, None)` retains conservative reservation; double-`settle` is a no-op.
- **`R11`:** Optional upstream absent when its model was default → deterministic valid replacement (or explicit error if zero routes remain); optional upstream's env var is still listed in `scrub_env_vars`.
- **`R12`:** 32 routes + 1 distinct tier model (33 total) → rejected cleanly with evicted model names; case-insensitive duplicate IDs rejected.
- **`R13`:** `route_to_catalog_model` emits `context_length` and `max_output_length` matching `settings_sync.py`.
- Literal `"api_key"` in JSON rejected; untrusted origin paired with `OPENAI_API_KEY` rejected; profile self-enabling LAN without `allow_lan=True` rejected.

#### Exit Gate Commands
```bash
python3 -m py_compile src/agy_bridge/core/router.py src/agy_bridge/core/privacy.py
./.venv/bin/pytest -v
```

---

### Phase S2.2 — Shared Build/Run Dispatch, Settings Metadata Sync & `--max-spend-usd` CLI Wiring

#### Objective
Integrate `CompiledRouterLaunch` cleanly into `cmd_build`, `cmd_run`, `cmd_list_profiles`, `cmd_sync_settings`, `cmd_connect` / `cmd_local_model_run`, and `pro exec --profile` (explicit rejection), ensuring local-only router profiles launch with zero NEAR credentials, `settings.json` / `jetski_state.pbtxt` sync exact virtual limits, and `--max-spend-usd` works even when passed after profile names or through generated `bin/nearai-*` launchers.

#### Authorized Scope (Modify ONLY These Files)
- **Edit:** `src/agy_bridge/core/config.py` (add `"usage"`, `"conversations"` to `AGY_SUBCOMMANDS` if missing; helper `is_router_profile(profile: dict) -> bool`)
- **Edit:** `src/agy_bridge/core/launchers.py` (`_build`, `verify_launcher` — support `CompiledRouterLaunch` in build mode without requiring live upstream connectivity)
- **Edit:** `src/agy_bridge/core/proxy.py` (ONLY add optional constructor kwargs `route_table=None`, `spend_fuse=None`, `upstream_timeout=PROXY_UPSTREAM_TIMEOUT`, `session_id=""` stored on `self` / `self.server` — DO NOT edit handler forwarding methods yet!)
- **Edit:** `src/agy_bridge/cli/main.py` (`cmd_run`, `cmd_build`, `cmd_list_profiles`, `cmd_sync_settings`, parser flags `--max-spend-usd` and `--allow-lan` on `run`, `connect`, `local-model run`)
- **Edit:** `src/agy_bridge/peers/local.py` (wire `--max-spend-usd` into `_run_bridge_session` / `cmd_connect` / `cmd_local_model_run`)
- **Edit:** `src/agy_bridge/peers/nearai.py` (reject `"kind": "router"` explicitly if passed to `pro exec --profile`)
- **Create:** `tests/test_v2_2_s2_2_router_launch_lifecycle.py`

#### Exact Integration Contracts

1. **Early Dispatch in `cmd_run` (`src/agy_bridge/cli/main.py:160`):**
   - Load profile JSON **BEFORE** `resolve_api_key(cfg)`!
   - If `is_router_profile(profile)`:
     - Only resolve `NEAR_AI_KEY` if the compiled router profile actually contains a required NEAR AI upstream (allows 100% local-only router profiles to launch with zero NEAR credentials!).
     - Reject `--direct` / `--no-proxy` unconditionally for router profiles (exit `1`).
     - If `compiled.attestation_required`: reject `--allow-unverified` (exit `1`), and run `_evaluate_attestation_route(gateway=target.base_url, model=route.physical_model_id)` for **EVERY** reachable primary, tier, and fallback route; fail closed if any check fails!
     - If any active route has `e2ee=True`: verify `is_e2ee_available()` before launching; fail clearly with install hint if missing!
     - Sync `compiled.synthetic_catalog` into `settings.json` and `jetski_state.pbtxt` via `sync_custom_models(...)` (always refreshing limits for active virtual IDs so stale positive limits cannot cause `ErrNoMessagesFit`).
     - Scrub **every** env var in `compiled.scrub_env_vars` plus `NEAR_AI_KEY` from child `env`!
     - Set `AGY_LLM_GATEWAY_MODELS`, tier env vars, and `default_model` strictly from `compiled.plan`.
   - If NOT `is_router_profile(profile)`: execute the **exact** existing legacy `cmd_run` path unchanged!

2. **Exact `--max-spend-usd` Extraction Around `argparse.REMAINDER` (`cli/main.py`):**
   - Support ALL three invocation forms:
     - `agy-bridge run --max-spend-usd 5 swarm-budget`
     - `agy-bridge run swarm-budget --max-spend-usd 5`
     - `./bin/nearai-swarm-budget --max-spend-usd=5`
   - Stop scanning `agy_args` at the first literal `"--"` separator (anything after `"--"` belongs strictly to `agy`).
   - CLI `--max-spend-usd` overrides profile `max_spend_usd` (validate finite positive `Decimal`; reject negative/zero/NaN/non-numeric with exit code `2`).
   - Reject `--direct` / `--no-proxy` whenever a spend fuse is active (exit `2` — never silently discard a budget!).

3. **`cmd_build` & `build --all-profiles` (`cli/main.py:461`):**
   - If `is_router_profile(profile)`: compile with `runtime_check=False` (validates schema, slots, tiers, capabilities, no network required), sync `compiled.synthetic_catalog`, and render the standard 19-line `bin/nearai-<name>` forwarder invoking `run <name> "$@"`.
   - `cmd_list_profiles`: label router profiles clearly as `[router]` without crashing on missing `"select"` keys.

#### Mandatory Tests (`tests/test_v2_2_s2_2_router_launch_lifecycle.py`)
- **`R13`:** Router virtual model with `context_length=65536, max_output_tokens=8192` → both `settings.json` and `jetski_state.pbtxt` receive clamped positive limits matching `65536` / `8192`, while unrelated existing `customModels` entries are preserved.
- **`R14`:** Test all 3 CLI placements (`run --max-spend-usd 5 prof`, `run prof --max-spend-usd 5`, `run prof --max-spend-usd=5`) AND verify `--max-spend-usd` after `--` is forwarded to `agy` while before `--` enables the fuse; verify `--direct` + `--max-spend-usd` fails with exit 2.
- **`R15`:** Local-only router profile with `NEAR_AI_KEY` unset and no config file launches successfully (mocked `subprocess.call`) with zero NEAR calls.
- **`R17`:** Legacy profile (`frontier`, `private`, `lite`) launch preserves exact existing environment and behavior.
- `cmd_build` with `--all-profiles` handles mixed legacy + router profiles cleanly; `pro exec --profile <router>` fails explicitly.

#### Exit Gate Commands
```bash
python3 -m py_compile src/agy_bridge/core/config.py src/agy_bridge/core/launchers.py src/agy_bridge/core/proxy.py src/agy_bridge/cli/main.py src/agy_bridge/peers/local.py src/agy_bridge/peers/nearai.py
./.venv/bin/pytest -v
```

---

### Phase S2.3 — Non-Recursive Single-Attempt Router Forwarding, Per-Upstream Semaphores, DLP/E2EE & `SpendFuse` Wiring in `GatewayProxy`

#### Objective
Implement the flat, non-recursive, request-scoped router execution loop inside `src/agy_bridge/core/proxy.py`, integrating per-upstream concurrency semaphores, per-`(upstream_name, physical_model)` circuit breakers & effort caches, per-attempt DLP/privacy-filter re-screening, E2EE isolation, `GET/HEAD /v1/models` synthesis, and atomic `SpendFuse` reserve/settle across both JSON and SSE streaming.

#### Authorized Scope (Modify ONLY These Files)
- **Edit:** `src/agy_bridge/core/proxy.py`
- **Create:** `tests/test_v2_2_s2_3_proxy_router_e2e.py`
- **DO NOT alter** the legacy single-upstream `_forward()` behavior when `self.server.route_table is None`!

#### Exact Execution Contracts in `src/agy_bridge/core/proxy.py`

1. **Supported Router Endpoints (`do_GET`, `do_HEAD`, `do_POST` when `route_table is not None`):**
   - All existing `_authorized()`, single-`Host`, `_reject_unexpected_body()`, and `_read_request_body()` checks run FIRST.
   - `GET /v1/models` and `HEAD /v1/models` (or `/models`): return synthesized OpenAI list `{"object": "list", "data": [...]}` containing every active registered virtual model ID (including tier-only models) with `Content-Length` and `application/json`.
   - `POST /v1/chat/completions` (or `/chat/completions`): handled by `_handle_router_post(raw_body)`.
   - Any other path in router mode → HTTP `404` JSON error (never fall through to legacy single upstream!).

2. **Immutable Request-Scoped Flat Attempt Loop (`_handle_router_post`):**
   - Parse immutable `original_payload` using strict JSON hooks (`_reject_json_constant`, `_reject_nonfinite_float`, `_strict_object_pairs_hook`).
   - Extract `virtual_model = original_payload.get("model")`. If missing, non-string, or not in `route_table.active_routes` → HTTP `400` / `404` (`"Unknown virtual model"` — **NEVER** fall through to an upstream even if it matches a real upstream model name!).
   - Resolve `primary_route = route_table.get_route(virtual_model)` and record `original_trust = primary_route.effective_trust`, `original_e2ee = primary_route.e2ee`.
   - Build flat bounded candidate list `[primary_route] + route_table.get_fallbacks(virtual_model)` (re-verifying `evaluate_router_fallback_allowed(original_trust, cand.effective_trust)` and `(not original_e2ee) or cand.e2ee` defensively!).
   - Enforce global request deadline (`request_deadline = time.monotonic() + max_request_seconds`) and max total attempts (`MAX_ROUTER_ATTEMPTS = 4`, at most 1 `reasoning_effort` retry per candidate).
   - **NEVER mutate `self.server.*` per request!** Construct an immutable `AttemptPlan` per attempt containing:
     - `route`, `target` (`UpstreamTarget`), `upstream_url`, `api_key`, `breaker_key = f"{target.name}:{route.physical_model_id.lower()}"`, `effort_key = breaker_key`, `effective_dlp_mode`, `effective_timeout = target.upstream_timeout`, `e2ee_transport` (looked up per-target from `self.server.target_e2ee_transports` ONLY when `route.e2ee` is True!).
   - Inside `for cand_route in candidates:`:
     1. Skip if `breaker` is open (`not breaker.allow_probe(breaker_key)`).
     2. Build fresh `attempt_payload = copy.deepcopy(original_payload)`; set `attempt_payload["model"] = cand_route.physical_model_id`; if `spend_fuse` is active, enforce `max_completion_tokens` / `max_tokens <= effective_max_out` on `attempt_payload` so the upstream cannot exceed the reserved output cap!
     3. Apply effort normalization using `effort_key` and `target.force_strip_effort`.
     4. Run `_apply_dlp_and_privacy_filter_for_target(attempt_bytes, effective_trust=cand_route.effective_trust, dlp_mode=effective_dlp, ...)` **per candidate** (so a fallback to an external target ALWAYS gets screened!). If DLP blocks → return HTTP `403` immediately (do NOT fail over past a DLP block!).
     5. Acquire per-upstream concurrency semaphore `target.semaphore.acquire(timeout=queue_timeout)` (if `target.max_concurrency` is set). If acquisition times out → do NOT trip upstream circuit breaker; try next candidate or return HTTP `429` (`Retry-After: 5`, `"Upstream concurrency saturated"`).
     6. Inside `try:` (with `finally: target.semaphore.release()` wrapping the ENTIRE attempt including SSE streaming!):
        - If `spend_fuse` is active: compute `(max_cost, _)` and call `reservation = spend_fuse.reserve(max_cost)`. If `reservation is None` → return HTTP `429` (`"Session spend fuse exceeded"`, do NOT trip breaker!).
        - Inside inner `try:` (with `finally: spend_fuse.settle(reservation, settled_cost)` guaranteed to execute ONCE!):
          - Execute **exactly one** HTTP/SSE or E2EE attempt via `_execute_single_attempt(...)` (respecting `target.upstream_timeout` AND `request_deadline`, preserving `read1()` SSE streaming, and capturing usage JSON/SSE from both ordinary and E2EE responses!).
          - Compute `settled_cost` strictly from `cand_route.prompt_price` / `cand_route.completion_price` (NEVER letting the upstream response `"model"` override the billing schedule!). Record ledger entry with `peer=target.peer`, `model=cand_route.physical_model_id`, `virtual_model=cand_route.virtual_model_id`, `session_id=self.server.session_id`.
          - If downstream response headers/bytes were committed (`self._response_started`), **return immediately** (never retry or fallback after partial SSE/body emission; if client disconnected mid-SSE, `settled_cost` remains `None` so `SpendFuse` retains the conservative reservation!).
          - If upstream returned HTTP 400 with `reasoning_effort` error AND effort retry not yet used on this candidate: **release semaphore & settle reservation (`Decimal("0")` for rejected 400)** FIRST, record effort policy under `effort_key`, then perform at most 1 retry iteration (zero semaphore self-deadlock!).
          - If upstream returned `429/502/503/504` or pre-response timeout: `breaker.record_failure(breaker_key)`, settle reservation, release semaphore, and continue to next candidate in `for` loop!

3. **Model Identity Contract:**
   - Outbound POST `"model"` = `route.physical_model_id`.
   - Ledger records BOTH `model` (physical) and `virtual_model` (alias).
   - Circuit breaker & effort cache keys = `f"{target.name}:{route.physical_model_id.lower()}"`.
   - Do NOT perform naive string replacement on SSE chunks.

#### Mandatory Tests (`tests/test_v2_2_s2_3_proxy_router_e2e.py`)
All tests use stdlib fake local HTTP/SSE servers + `threading.Barrier` (zero real credentials):
- **`R01`:** Two concurrent workers hit 2 distinct fake upstreams with distinct Bearer tokens (`token-A`, `token-B`) simultaneously (20 parallel calls) → assert upstream A ONLY ever receives `token-A` + A's payloads, and upstream B ONLY ever receives `token-B` + B's payloads.
- **`R05`:** Primary route's breaker is open; fallback target is `external` with `dlp_mode="block"`; request contains an AWS key fixture → DLP blocks with HTTP `403` and external fake server receives **0** requests.
- **`R06`:** Upstream with `max_concurrency=1` returns HTTP 400 `reasoning_effort` on first call and HTTP 200 on second → completes cleanly with **no self-deadlock**!
- **`R07`:** Client abruptly closes socket mid-SSE stream on a `max_concurrency=1` upstream with active `SpendFuse` → semaphore is released (subsequent request succeeds) AND `SpendFuse` retains conservative reservation.
- **`R08`:** Fake SSE server sends 2 chunks then drops connection → proxy does NOT issue a second upstream/fallback request.
- **`R09` (E2E):** 20 concurrent HTTP requests hit `GatewayProxy` behind `threading.Barrier` with budget for exactly 2 reservations → fake upstream receives **exactly 2** requests; 18 receive HTTP `429`.
- **`R10` (E2E):** Fake upstream omits `"usage"` in response → `SpendFuse` retains conservative reservation (no free bypass).
- **`R16`:** POST with an unknown model ID (even if it happens to match a real upstream physical model name) → rejected with HTTP `400`/`404` and **0** upstream requests.
- **`R17`:** Legacy single-upstream `GatewayProxy(upstream_url, key)` passes all existing proxy tests untouched.
- `GET /v1/models` and `HEAD /v1/models` enforce Bearer auth + Host check and return synthesized active virtual models.

#### Exit Gate Commands
```bash
python3 -m py_compile src/agy_bridge/core/proxy.py
./.venv/bin/pytest -v
```

---

### Phase S2.4 — Curated Swarm Profiles, Playbook `13`, Matrix Audit & Release Review (`v2.2.0`)

#### Objective
Ship 3 ready-to-use heterogeneous swarm profiles (`swarm-tee.json`, `swarm-budget.json`, `swarm-hybrid.json`), author Use-Case Playbook 13 (`docs/use-cases/13-swarm-and-virtual-router.md`), reconcile `docs/USE_CASE_MATRIX.md` and `README.md`, validate plugins strictly, and run a full adversarial `diff-review` + test verification.

#### Authorized Scope (Modify ONLY These Files)
- **Create:** `profiles/swarm-tee.json` (100% NEAR AI TEE router profile, `attestation_required: true`, fail-closed — documented clearly that it refuses to launch until attestation passes or user picks non-`attestation_required` profile!)
- **Create:** `profiles/swarm-budget.json` (Low-cost NEAR AI open-weight + optional local Ollama/`lobster` router profile with default `max_spend_usd: 2.0`)
- **Create:** `profiles/swarm-hybrid.json` (Multi-upstream router template: NEAR AI TEE + NEAR AI frontier/cheap + optional local Ollama/`lobster` + optional Grok/OpenAI via preset origins)
- **Create:** `docs/use-cases/13-swarm-and-virtual-router.md` (covering both Mode B additive usage with Gemini 4 Orchestrator & `/swarm` and Mode A Virtual Router swarms, plus honest quota/spend-fuse scope limitations)
- **Edit:** `docs/USE_CASE_MATRIX.md` (add `swarm-tee.json`, `swarm-budget.json`, `swarm-hybrid.json` to Section 3.3, add `UC13` entry, link `13-swarm-and-virtual-router.md`)
- **Edit:** `README.md` (link `docs/use-cases/13-swarm-and-virtual-router.md` in Use-Case Playbooks table; add brief Swarm & Virtual Router positioning note)
- **Edit:** `tests/test_use_case_matrix_coverage.py` (add coverage test verifying enabled `McpServer(enable_swarm_tools=True)` tools are also documented, WITHOUT weakening existing tests!)
- **Edit:** `ResumeWork.md` (record `v2.2.0` completion & verification evidence)

#### Exit Gate Commands
```bash
./.venv/bin/pytest -v
./.venv/bin/agy-bridge doctor --offline
./.venv/bin/agy-bridge doctor --swarm --offline --json
./.venv/bin/agy-bridge build --all-profiles --dry-run
agy plugin validate --strict ~/.gemini/config/plugins/nearai
./.venv/bin/agy-bridge diff-review --staged --preset tee-security --out /tmp/v2_2_review.md --ack-json
```

---

## 5. Mandatory `ResumeWork.md` Baton Contract (Use Between Every Phase)

At the end of every phase session, update `ResumeWork.md` with the exact next phase using this template so the next junior executor starts with zero ambiguity:

```markdown
## Active Phase: <Phase ID — Title>

### Objective
One explicit implementation outcome.

### Authorized Scope
Exact files to create/modify and explicit DO NOT TOUCH list.

### Existing Behavior to Preserve
Concrete invariants and named regression tests (`pytest -v` baseline).

### Required Contracts
Exact schemas, error handling, CLI precedence, security policy, concurrency ownership, and compatibility behavior (link to `docs/plans/SWARM_AND_ROUTER_PLAN.md` section).

### Forbidden Shortcuts
- No weakened tests.
- No silent security or trust-tier downgrade.
- No always-on prompt additions (`rules/AGENTS.md` byte-for-byte unchanged).
- No unbounded subprocess, SQLite, or network reads.
- No new mandatory runtime dependencies (`dependencies = []`).
- Fail closed if an invariant cannot be satisfied—never ship a weaker guarantee under the same name.

### Acceptance Tests
Exact adversarial test IDs (`S01`–`S08`, `R01`–`R17`) and expected pass criteria.

### Documentation Obligations
Update `docs/USE_CASE_MATRIX.md` in THIS phase so `tests/test_use_case_matrix_coverage.py` stays green.

### Completion Evidence (Fill Before Committing)
- Changed files
- Commands & test results (`pytest -v` total passing count)
- Known limitations / unresolved items
- Commit hash
- Ideal prompt to resume next phase
```

---

## 6. Explicitly Deferred Out of `v2.2.0` (Scope Cuts)

To keep the implementation lean, auditable, and junior-executor-safe, these items are explicitly **out of scope** for v1 of this plan:
1. Persistent background Colab lease watchdog daemons (lazy expiration + `renew` is sufficient).
2. Configurable multi-hop fallback chains (flat prevalidated single-hop candidate lists only).
3. Automatic per-worker HTTP attribution inside `GatewayProxy` (requires upstream Antigravity header correlation; `session_id` + CLI process-local `worktree` is honest and accurate today).
4. Dynamic multi-provider catalog auto-discovery inside router profiles (explicit physical model routes + validated metadata first).
5. Cross-process global spend pooling across independent CLI invocations (per-`GatewayProxy` session fuse first).
6. Any swarm board, scheduler, worker registry, or worktree creator inside `antigravity-bridge`.
