# Scheduled Watchdogs, Model Drift & Desktop-App Sidecars · UC17

## Developer Problem & Why It Matters

Models get retired, pricing jumps, TEE classifications change, upstream aliases shift silently, and idle Colab leases linger overnight. You need deterministic, zero-LLM watchdogs that catch drift and expired leases without touching remote VMs or mutating git state—plus draft-only overnight council audits and safe templates for Desktop-App sidecars and advisory hooks.

## Prompt vs. Automated Work Quick Reference

| What the user actually prompts (1–2 lines) | Everything `agy-bridge` automates behind the scenes (so the user doesn't have to) |
|---|---|
| Snapshot my catalog and alert me if any model retires, loses TEE status, or jumps in price. | Saves a normalized `0600` baseline (`catalog_baseline.json`), diffs retirements, TEE downgrades, context drops, and pricing jumps, maps affected profiles, and exits `2` on critical drift. |
| Run a morning health digest and check my Colab leases without spending tokens. | Runs `watchdog digest` and `watchdog leases` with zero LLM calls, flags missing token limits, corrupt ledger lines, drift, and expired/unverified leases with manual teardown reminders (never auto-deletes VMs). |
| Run a read-only overnight security review of my staged diff and save the report. | Executes `watchdog council-audit` read-only on git state, writes solely to `--out` (`0600` atomic write), and returns either a tiny ack or a path-free `UC16` delegation receipt with SHA-256. |
| Generate Desktop-App sidecar configs and an advisory PreToolUse DLP hook. | Emits `sidecar.json` templates scoped explicitly to Antigravity Desktop App (not `agy --hub`) and fail-open `hooks.json` + Python DLP hook templates clearly marked defense-in-depth only. |

## Sub-Flows

### UC17.1 · Model drift baselines & observed-model aliasing (`drift`)

**What the user actually prompts (1–2 lines)**

> Snapshot my catalog and alert me if any model retires, loses TEE status, or jumps in price.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`drift snapshot` writes a normalized `0600` baseline snapshot (default: `~/.config/nearai-agy/catalog_baseline.json`). `drift check` compares the current catalog against that baseline, flagging `removed_models`, `tee_downgrades`, `context_regressions`, and `pricing_changes` (including known-to-unknown transitions and increases `>= --price-jump-pct`), maps impacted profiles, and exits `2` on `critical` severity (any TEE downgrade or retired model referenced by a profile). During live proxying with debug logging enabled, `GatewayProxy` also checks upstream JSON `"model"` fields against the requested model and logs `model_identity_drifted: true` + `observed_model` when silent aliasing occurs (for example `grok-4` served as `grok-4.3`).

```sh
agy-bridge drift snapshot --offline --json
agy-bridge drift check --offline --price-jump-pct 20 --json
```

### UC17.2 · Deterministic zero-LLM health digests & lease watchdogs (`watchdog digest`, `watchdog leases`)

**What the user actually prompts (1–2 lines)**

> Run a morning health digest and check my Colab leases without spending tokens.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`watchdog digest` aggregates `collect_swarm_readiness`, read-only Colab lease status, ledger summary/health, and optional catalog drift with **zero LLM calls** (`llm_calls: 0`). Passing `--out` writes a secret-redacted atomic `0600` report.

`watchdog leases` inspects local `colab_leases.json` strictly read-only, flagging `expiring_soon` leases (`<= --warn-minutes`) and `expired_unverified` entries with explicit manual teardown reminders. `agy-bridge` **never** auto-deletes remote Colab VMs and never mutates git state in watchdog commands.

```sh
agy-bridge watchdog digest --offline --since 24h --out ./out/health-digest.md
agy-bridge watchdog leases --warn-minutes 15 --json
```

### UC17.3 · Draft-only overnight council audits (`watchdog council-audit`)

**What the user actually prompts (1–2 lines)**

> Run a read-only overnight security review of my staged diff and save the report.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`watchdog council-audit` runs a strictly read-only council review against staged changes or `--range` and writes output **solely** to `--out` via an atomic `0600` `ArtifactSink`. It never stages, commits, or pushes git state. Pass `--delegation-receipt` to emit a minimal path-free `UC16` receipt (`<= 1024` bytes) containing the artifact SHA-256 digest.

```sh
agy-bridge watchdog council-audit \
  --staged \
  --preset tee-security \
  --tee-only \
  --dlp redact \
  --out ./out/council-audit.md \
  --delegation-receipt
```

### UC17.4 · Desktop-App `sidecar.json` & advisory fail-open `hooks.json` (`sidecar`)

**What the user actually prompts (1–2 lines)**

> Generate Desktop-App sidecar configs and an advisory PreToolUse DLP hook.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`sidecar` manages three `sidecar.json` templates: `bridge-proxy` (pins `sys.executable`), `bridge-health-digest` (scheduled `CRON_TZ` zero-LLM digest), and `bridge-council-audit` (scheduled draft-only audit). All installs use atomic `0600` writes with symlink rejection and `--dry-run` support.

```sh
agy-bridge sidecar list --json
agy-bridge sidecar install --template bridge-health-digest --cron "0 9 * * 1-5" --tz UTC --dry-run
agy-bridge sidecar uninstall --template bridge-health-digest --dry-run
agy-bridge sidecar hooks-template --dir ./out/hooks --dry-run
```

## Prerequisites

Complete [initial setup](11-onboarding-and-diagnostics.md). `drift snapshot --offline`, `drift check --offline`, `watchdog digest --offline`, `watchdog leases`, and all `sidecar` commands run locally without network calls. `watchdog council-audit` requires `NEAR_AI_KEY` for remote NEAR AI TEE models.

## Trust, Privacy & Cost

- **Desktop-App sidecar scope:** `sidecar.json` files are managed by the **Antigravity Desktop App only** (NOT `agy --hub` or headless remote daemons).
- **Fail-open hooks boundary:** User/workspace Antigravity hooks **fail open** on errors, timeouts, or malformed JSON since Antigravity CLI `1.5.25`. Generated `hooks.json` and `dlp_advisory_hook.py` are defense-in-depth **only** and are **never** the authoritative DLP boundary—always enforce DLP in `GatewayProxy`, `--strict-dlp`, or `privacy validate`.
- **Zero-LLM / read-only guarantee:** `watchdog digest` and `watchdog leases` perform zero LLM calls, never mutate git state, and never auto-delete remote Colab VMs.
- **Draft-only audits:** `watchdog council-audit` writes exclusively to `--out` (`0600`) and leaves git working state untouched.

Antigravity Bridge (`agy-bridge`) is an independent, unofficial, MIT-licensed community project. It has no affiliation with, endorsement from or sponsorship by Google LLC or NEAR AI.

## Troubleshooting

- **`drift check` exits `2` with missing baseline** — Run `agy-bridge drift snapshot --offline` (or pass `--baseline <path>`) first.
- **`drift check` exits `2` on critical drift** — Review `tee_downgrades`, `removed_models`, and `affected_profiles`, update affected profiles, then either refresh the baseline or restore your previous `catalog_baseline.json`.
- **Refusing symlink sidecar/hooks path** — Point `--dir` to a real directory without symlink components.
- **Advisory hook never blocks on timeout** — Expected behavior since Antigravity CLI `1.5.25` (hooks fail open); rely on `GatewayProxy` DLP and `--strict-dlp` for enforcement.

## Related Video Episodes

| Episode | Topic | Status |
|---|---|---|
| 29 | Build Validated Multi-Provider Teams & Automated Watchdogs | [Watch Ep 29](https://youtu.be/9UGwFL_NYG4) |
