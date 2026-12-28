# Changelog

All notable changes to `antigravity-bridge` (formerly `nearai-antigravity`) are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.8.6] - 2026-12-28

> *Adds graceful in-flight request draining on `GatewayProxy` shutdown, restructures onboarding around prompt-first Antigravity workflows and subscription CLI model suppliers, adds a 5-layer documentation acceptance suite, and syncs YouTube Ep 33 (`v2.8.2`–`v2.8.5`). `pyproject.toml` remains at `dependencies = []` (Python 3.10+ stdlib only).*

### Fixed & Improved

- **`GatewayProxy` graceful shutdown (`92355c9`, `src/agy_bridge/core/proxy.py`, `tests/test_nearai_agy.py`):**
  - Drains in-flight request handlers cleanly on `GatewayProxy` shutdown so active requests finish settling before the server closes.
- **Prompt-first onboarding, Model Suppliers guide & 5-layer doc acceptance suite (`fca357b`, `3f9419c`, `a21246c`, `README.md`, `docs/QUICKSTART.md`, `docs/guides/model-suppliers.md`, `docs/workflows/`, `tests/docs/`, `tools/docs/`):**
  - Streamlined `README.md`, `docs/QUICKSTART.md`, and `docs/workflows/` around Antigravity-first workflows and clear undo/verification steps.
  - Added `docs/guides/model-suppliers.md` covering local/LAN servers, existing CLI subscriptions (Codex CLI, Claude CLI, Grok Build), NEAR AI Cloud TEE models, cloud GPUs, and direct APIs.
  - Added the 5-layer documentation acceptance suite (`tests/docs/`, `tools/docs/run_clean_room.py`, `tools/docs/evaluate_rubric.py`).
  - Clarified `docs/QUICKSTART.md` prerequisites for NEAR AI Cloud credits and local Ollama availability based on live rubric review.
- **YouTube series (`3af9c02`, `docs/youtube-series/`):**
  - Published Ep 33 (`v2.8.2`–`v2.8.5`) assets and synchronized 34-episode links.

### Verification

- Full stdlib-only pytest suite: `.venv/bin/python -m pytest -q` → `628 passed, 8 skipped, 31 subtests passed in 65.92s`.
- Live Layer 3 clean-room checks (`reuse-cli-subscription` on `Qwen/Qwen3.8-27B`, `local-zero-key` on `deepseek-ai/DeepSeek-V4.1-Flash-1017`): both passed (`slop_score: 1/10`, `stalls: []`).
- Live Layer 4 prose rubric review (`deepseek-ai/DeepSeek-V4.1-Flash-1017`): `major: []` across all core onboarding pages; both prerequisite clarifications applied to `docs/QUICKSTART.md`.
- `compat_snapshot.json` SHA-256 verified (`bridge_version: 2.8.6`), `git diff --check` clean, `assistant.html` untouched.

## [2.8.5] - 2026-12-27

> *This supply-chain hardening release exercises SHA-pinned GitHub Actions, pinned build tools with build isolation disabled, cross-job SHA-256 verification, build provenance attestation for Bridge Council zip assets, and environment-scoped PyPI Trusted Publishing (`environment: pypi`). `pyproject.toml` remains at `dependencies = []` (Python 3.10+ stdlib only).*

### Security & Hardening

- **GitHub Actions & release pipeline (`cf844a2`, `.github/workflows/ci.yml`, `.github/workflows/release.yml`, `.github/dependabot.yml`):**
  - Pinned all 17 `uses:` references to 40-character commit SHAs and upgraded to `checkout@v7.0.1`, `setup-python@v7.1.0`, `setup-node@v7.2.0`, `upload-artifact@v7.0.2`, `download-artifact@v8.0.2`, `attest-build-provenance@v4.2.2`, and `gh-action-pypi-publish@release/v1`.
  - Pinned release build tools (`pip==26.3.1`, `build==1.6.1`, `twine==7.0.0`, `setuptools==84.2.1`, `wheel==0.48.0`) and enabled `--no-isolation`.
  - Added cross-job verification against `SHA256SUMS.txt` before publishing, attesting, or uploading assets. Added the `attest-release-assets` job with `actions/attest-build-provenance` and removed `--clobber` from release uploads.
  - Added weekly Dependabot updates.
- **Repository & PyPI controls:**
  - Enabled the selected-actions allowlist, mandatory SHA pinning, Dependabot security updates, Private Vulnerability Reporting, and `delete_branch_on_merge`.
  - Activated three rulesets (`protect-main`, `require-ci-on-main`, `protect-release-tags`). Restricted the GitHub `pypi` environment to `v*` tags and bound the PyPI Trusted Publisher exclusively to `environment: pypi`.

### Verification

- CI run `52156442379` (`cf844a2`) → `6/6` green on SHA-pinned v7 Actions.
- Prior full stdlib-only suite (`9b812cf`) → `568 passed`, 1 flaky timing race (passed on rerun in `0.91s`), `8 skipped`, `31 subtests passed`.

## [2.8.4] - 2026-12-27

> *Publishes the PyPI distribution as `agy-bridge` to avoid a name collision with the unrelated third-party `antigravity-bridge` package on PyPI. Automates OIDC publishing to PyPI and packages the Bridge Council Marketplace zip and `SHA256SUMS.txt` as GitHub Release assets. `pyproject.toml` remains at `dependencies = []` (Python 3.10+ stdlib only).*

### Added & Changed

- **PyPI distribution rename (`pyproject.toml`, install hints in `src/agy_bridge/`, `tests/test_v2_7_phase4_interop.py`, `README.md`, `SECURITY.md`):**
  - Renamed `[project].name` to `agy-bridge`. Kept the GitHub repository `seamusclawbot/antigravity-bridge`, import package `agy_bridge`, CLI commands `agy-bridge` and `nearai-agy`, and all optional extras unchanged.
  - Aligned the `[e2ee]` SDK hint in `SECURITY.md` with `nearai-inference-sdk>=0.5.0`.
- **Automated release workflow (`.github/workflows/release.yml`):**
  - On GitHub Release publication, builds the wheel and sdist, runs `twine check --strict`, and cross-checks the tag against the versions in `pyproject.toml` and the wheel.
  - Asserts zero core `Requires-Dist` entries and verifies the required `Provides-Extra` entries (`verifiers`, `e2ee`, `sdk`, `adk`, `dev`).
  - Validates the Bridge Council Marketplace bundle, creates `bridge-council-vX.Y.Z.zip` and `SHA256SUMS.txt`, publishes to PyPI via OIDC Trusted Publishing (`environment: pypi`), and attaches the assets to the GitHub Release.

### Verification

- Dry-run `uv build` produced `agy_bridge-2.8.3-py3-none-any.whl` (pre-bump `Name: agy-bridge`, `8` optional extra `Requires-Dist` lines, zero core dependencies).
- Targeted packaging, interop, Marketplace, and hygiene tests → `25 passed in 3.89s`. Python 3.10 AST checks passed. Zero remaining `antigravity-bridge[` strings in `src/`, `tests/`, `SECURITY.md`, or `README.md`. YAML, Bash, and Python syntax checks passed for `release.yml`.
- Independent NEAR AI TEE audit (`deepseek-ai/DeepSeek-V4.1-Flash-1017 --tee --reasoning-effort none`): hardened `release.yml` with a concurrency guard, `set -euo pipefail`, a `pyproject.toml` vs tag cross-check, and `Provides-Extra` verification.

## [2.8.3] - 2026-12-26

> *Live-verified NVIDIA NIM router profile update replacing retired HTTP `410 Gone` models with Nemotron 3.5 routes, plus isolated E2EE and verifier checks and distribution readiness verification. `pyproject.toml` remains at `dependencies = []` (Python 3.10+ stdlib only).*

### Fixed & Improved

- **NVIDIA NIM router profiles (`profiles/nim.json`, `src/agy_bridge/data/profiles/nim.json`):**
  - Replaced `nvidia/llama-3.3-nemotron-super-49b-v1` and `meta/llama-3.1-70b-instruct` (EOL 2026-08-26, HTTP `410 Gone`) with live-verified Nemotron 3.5 models.
  - `nim/nemotron-super` → `nvidia/nemotron-3.5-super-vl-120b-a12b` (chat HTTP `200` in 1179ms, tool calling HTTP `200` with `tool_calls=['ping']` in 592ms, fallback `nim/nemotron-lightning`).
  - `nim/nemotron-lightning` → `nvidia/nemotron-3.5-lightning-30b-a3b` (chat HTTP `200` in 1675ms, tool calling HTTP `200` with `tool_calls=['ping']` in 629ms, fallback `[]`).
  - Preserved external/non-TEE prototyping settings (`attestation_required: false`, `policy: general`, `e2ee: false`, `free: false`).
- **Tests (`tests/test_v2_8_2_dogfooding_polish.py`):**
  - Strengthened `test_nim` with explicit `physical_model_id`, `fallback_models`, and `tiers` assertions.

### Verification

- Full stdlib-only pytest suite: `.venv/bin/python -m pytest -q` → `569 passed, 8 skipped, 31 subtests passed in 62.13s`.
- Targeted NIM suite → `29 passed, 4 subtests passed in 9.24s`.
- Isolated `[e2ee,verifiers]` temporary venv (`nearai-inference-sdk 0.6.0`): verifier/attestation suite → `39 passed, 55 subtests passed in 8.80s` (`0 skipped`).
  - Live `verify-chat` (`Qwen/Qwen3.8-27B`) verified gateway/model TDX quotes, GPU evidence, and OHTTP/TLS/request bindings. The result remained `overall: unverified` (ITA HTTP `429` rate limit, `2` `model_attestation` candidates).
  - Live E2EE v4 round-trip → HTTP `200` in 5326ms.
- Distribution dry-runs: `bridge-council` Marketplace bundle passed `agy plugin validate --strict` (rc `0`). `uv build` produced a pre-bump `2.8.2` dry-run wheel and sdist with `11` profiles, `5` HTML resources, `compat_snapshot.json`, and zero core `Requires-Dist` entries.
- Independent NEAR AI TEE diff audit (`deepseek-ai/DeepSeek-V4.1-Flash-1017 --tee --reasoning-effort none`): PASS.

## [2.8.2] - 2026-12-26

> *Dogfooding polish release fixing false-positive `intel-npu` silicon detection, surfacing `ttft_ms` latency telemetry and ANSI-aligned tables in `ledger`, adding fail-closed AMD SEV-SNP attestation evidence detection, shipping the NVIDIA NIM router profile (`11` profiles), and refreshing Method 2 docs. `pyproject.toml` remains at `dependencies = []` (Python 3.10+ stdlib only).*

### Fixed & Improved

- **Intel NPU silicon detection (`src/agy_bridge/peers/local.py`):**
  - Replaced the generic `x86_64`/`amd64` heuristic with offline, zero-subprocess `_has_linux_intel_npu_device()` checks (`/dev/accel/accel*` or `/sys/class/accel/*` on Linux only; `darwin` and `win32` return `False`). Preserves `["m90n-edge"]` fallback when no accelerator is detected.
- **Ledger `ttft_ms` telemetry & table alignment (`src/agy_bridge/core/ledger.py`):**
  - Normalized optional `ttft_ms` in `load_ledger_entries()` (rejecting booleans, negatives, NaN/inf, and invalid strings without coercing missing values to `0`; drops invalid raw values).
  - Added nearest-rank `_summarize_ttft()` (`ttft_samples`, `ttft_ms_mean`, `ttft_ms_p50`, `ttft_ms_p95`) to `by_model`, `by_peer`, `by_worktree`, and top-level summary dicts (including `--json`).
  - Fixed ANSI padding skew across all three `ledger` views by padding plain text before coloring, added `p50 TTFT` columns, and printed a `latency (TTFT)` summary line when samples exist.
- **Fail-closed AMD SEV-SNP evidence detection (`src/agy_bridge/attestation/evidence.py`):**
  - Added `_detect_cpu_tee_evidence()` and `_unsupported_snp_verification()` wired into `parse_model_attestations()`, `build_verification_summary()`, and `_verify_collected_crypto()`, keeping `overall: "unverified"` unconditionally.
  - Added `cpu_tee_type`, `sev_snp_quote`, `gateway_cpu_tee_type`, and conditional `sev_snp_evidence: "present_unverified"` fields; `parse_model_attestations()` now reports `"quote": "present"` for either Intel TDX or AMD SEV-SNP quotes/reports.
  - Hardened after NEAR AI TEE audit so bare `tee_type`/`cpu_tee` hints without actual quote/report bytes track `amd_sev_snp_hint` separately and never flip `quote`/`sev_snp_quote` to `"present"` or emit `unsupported_verifier`.
- **NVIDIA NIM profile parity (`profiles/nim.json`, `src/agy_bridge/data/profiles/nim.json`, `docs/USE_CASE_MATRIX.md`, `tests/test_v2_2_r1_fixes.py`):**
  - Added byte-identical non-TEE router profiles (`NVIDIA_API_KEY`, ~40 RPM, unknown trial pricing — prototyping only). Updated shipped profile count `10` → `11` and Virtual Router count `5` → `6`.
- **Documentation parity (`ArchitectureGuide.md`, `UserGuide.md`):**
  - Updated stale `Gemini 3.5` Method 2 references to `Gemini 4 Carbon / Hydrogen / Orchestrator` (noting they remain non-TEE Google Cloud models) and added a `/voice` compatibility note in `UserGuide.md`.
- **Tests (`tests/test_v2_8_2_dogfooding_polish.py`):**
  - Added Python 3.10-compatible stdlib tests with `src/` `sys.path` guard covering all five polish areas including hint-only SEV-SNP rejection and NIM `tee_required` fallback rejection.

### Verification

- Full stdlib-only pytest suite: `.venv/bin/python -m pytest -q` → `569 passed, 8 skipped, 31 subtests passed in 57.89s`.
- Targeted suite (`test_v2_8_2_dogfooding_polish.py`, `test_v2_6_phase1_local_silicon.py`, `test_v2_2_r1_fixes.py`, `test_profile_parity.py`, `test_use_case_matrix_coverage.py`, `test_secret_hygiene.py`) → `36 passed, 8 subtests passed in 6.80s`.
- Independent NEAR AI TEE diff audit (`deepseek-ai/DeepSeek-V4.1-Flash-1017 --tee --reasoning-effort none`, 17s): caught 1 valid MED finding (hint-only SEV-SNP presence), hardened and verified.
- Live CLI re-checks (`local-model silicon`, `ledger --window 7d` / `--by-peer` / `--json`, `list-profiles`, `doctor`), Python 3.10 AST check (`5` files), `cmp -s profiles/nim.json src/agy_bridge/data/profiles/nim.json`, `assistant.html` untouched, and `git diff --check` → exit `0`.

## [2.8.1] - 2026-12-26

> *Patch release adding effort-aware `pro-exec` empty-content/timeout hints and fixing uninstalled source-checkout CI parity across Python 3.10–3.13. `pyproject.toml` remains at `dependencies = []` (Python 3.10+ stdlib only).*

### Fixed & Improved

- **Effort-aware `pro-exec` diagnostics (`src/agy_bridge/peers/nearai.py`, `tests/test_v2_8_pro_exec_reasoning_hint.py`):**
  - Made empty-content reasoning-budget and timeout hints in `cmd_pro_exec` effort-aware so retry guidance matches the caller's `--reasoning-effort` (`none` / `low` / unset) and points to `--max-tokens`, smaller input chunks, or `--timeout` without silently auto-retrying or double-billing.
- **Uninstalled source-checkout CI parity (`tests/test_v2_8_dogfooding_polish.py`, `tests/test_v2_8_pro_exec_reasoning_hint.py`, `.github/workflows/ci.yml`):**
  - Fixed `test_all_help_and_alias` failing in CI's stdlib-only step (before `pip install --no-deps .` installs `agy-bridge`) by adding the standard `src/` `sys.path` guard and falling back to `python -m agy_bridge.cli.main --help` when the console script is not yet present; retained the installed `agy-bridge --help` path when present.
  - Added `src/` `sys.path` guard to `tests/test_v2_8_pro_exec_reasoning_hint.py` for standalone uninstalled runs.
  - Added post-install `agy-bridge --help | grep -q "context %"` verification in `.github/workflows/ci.yml`.

### Verification

- Full stdlib-only pytest suite: `.venv/bin/python -m pytest -q` → `564 passed, 8 skipped, 27 subtests passed in 60.32s`.
- Targeted suite (`test_v2_8_dogfooding_polish.py`, `test_v2_8_pro_exec_reasoning_hint.py`, `test_secret_hygiene.py`) → `47 passed in 12.62s`, plus simulated uninstalled-checkout fallback check (`FALLBACK_OK`).
- Version & compat integrity: `.venv/bin/agy-bridge --version` (`nearai_agy.py 2.8.1`), `load_compat_snapshot()` SHA-256 integrity (`bridge_version: 2.8.1`, `freshness: current`), Python 3.10 AST check, `git diff --check`, and `assistant.html` untouched → exit `0`.

## [2.8.0] - 2026-12-26

> *Live dogfooding polish across CLI UX, `SpendFuse` accounting & session telemetry, single-retry parameter compatibility, and `statusline` quota/model rendering. `pyproject.toml` remains at `dependencies = []` (Python 3.10+ stdlib only).*

### Fixed & Improved

- **CLI UX (`src/agy_bridge/cli/main.py`):**
  - Fixed `agy-bridge --help` crash caused by an unescaped `%` in the `statusline` subparser help string (`context %` → `context %%`).
  - Extracted `build_parser() -> argparse.ArgumentParser` and replaced repetitive subparser help branches with a generic recursive fallback.
  - Added `--window` as an alias for `ledger --since` to match `statusline --window`.
  - Wired `statusline --show-model` and `_session_fuse` lifecycle cleanup in `cmd_run`.
- **`SpendFuse` correctness & diagnostics (`src/agy_bridge/core/router.py`, `src/agy_bridge/core/proxy.py`):**
  - Fixed non-router over-commit on pre-response HTTP `4xx`/`500`/`FALLBACK_HTTP_CODES` rejections (settling `$0`) while preserving conservative reservations on HTTP `200` responses missing `usage`, retries returning `200` without `usage`, and mid-stream disconnects.
  - Made `_cap_output_tokens_in_payload` model-aware (uses `max_completion_tokens` for modern OpenAI/reasoning models while keeping `max_tokens` for legacy `gpt-3*`/`gpt-4*` such as `openai/gpt-4o`, `openai/gpt-4.1`, and `openai/gpt-3.5-turbo`).
  - Added actionable HTTP `429` `"Session spend fuse exceeded..."` messages with remaining/cap/estimated/committed/reserved USD figures and structured debug logs in both standard and router modes.
  - Added optional `state_file` to `SpendFuse` publishing atomic `0o600` JSON snapshots serialized outside `self._lock`.
- **Tool-calling & parameter compatibility (`src/agy_bridge/core/proxy.py`, `src/agy_bridge/core/catalog.py`):**
  - Added bounded per-model learned caches and single-retry HTTP `400` normalization for `max_tokens` ↔ `max_completion_tokens` and `parallel_tool_calls` across standard, E2EE, and router modes (with lazy `_param_retries` initialization).
  - Added non-breaking `shim_recoverable: True` metadata hint on `probe_one` for HTTP `400` errors mentioning `reasoning_effort`, `max_completion_tokens`, or `parallel_tool_calls`.
- **`statusline` polish (`src/agy_bridge/workflows/statusline.py`):**
  - Added support for flat quota objects, `remaining_percentage`, ISO-8601 `reset_time`, and piped `agy usage --json` `groups` payloads.
  - Added live `AGY_BRIDGE_SPEND_FILE` session readout (`spend_source: "session_fuse"`) with empty-path guard and `os.lstat` + `stat.S_ISREG` symlink/non-regular-file rejection.
  - Added opt-in `--show-model` compact slug with secret redaction.
- **Tests (`tests/test_v2_8_dogfooding_polish.py`):**
  - Added offline unit and loopback E2E coverage across all changes above, including legacy GPT-3/4 token clamping, symlink rejection, and encrypted transport retries.

### Verification

- Full stdlib-only pytest suite: `.venv/bin/python -m pytest -q` → `555 passed, 8 skipped, 27 subtests passed in 60.81s`.
- Targeted suite (`test_v2_4_phase0_spend_fuse.py`, `test_v2_5_phase3_gemini_statusline.py`, `test_v2_8_dogfooding_polish.py`, `test_secret_hygiene.py`) → `52 passed in 15.89s`.
- Independent NEAR AI TEE diff audit (`deepseek-ai/DeepSeek-V4.1-Flash-1017 --tee --reasoning-effort none`): triaged 9 findings and applied 3 hardening fixes (`gpt-3*`/`gpt-4*` token key default, lazy `_param_retries` init, `os.lstat` regular-file guard).
- Live CLI checks (`agy-bridge --help`, `agy-bridge ledger --window 24h --json`, `agy usage --json | agy-bridge statusline --offline --show-model --json`), Python 3.10 AST check, and `git diff --check` → exit `0`.

## [2.7.1] - 2026-12-26

> *Adds Track 5 (`B-04`): optional `[verifiers]`-only GCP Confidential Space (H100) OIDC/EAT verifier, optional caller-pinned Intel Trust Authority (ITA) JWT verifier, and CLI TDX measurement pinning flags. `pyproject.toml` remains at `dependencies = []` (Python 3.10+ stdlib only; optional `[verifiers]`, `[e2ee]`, `[sdk]`, `[adk]`, and `[dev]` extras strictly isolated).*

### Added

- **GCP Confidential Space (H100) OIDC/EAT verifier (`B-04`):**
  - Added `src/agy_bridge/attestation/verifiers/gcp_confidential_space.py` (stdlib-only at import time, lazy `PyJWT`) plus backwards-compatibility shim `verifiers/gcp_confidential_space.py`.
  - Verifies `confidentialcomputing.googleapis.com` `RS256` tokens against allowlisted Google JWKS (`www.googleapis.com`, `confidentialcomputing.googleapis.com`), `kid`, `iss`, `aud`, `exp`/`nbf`, `eat_nonce` (string or list), `hwmodel`, `dbgstat == "disabled-since-boot"`, `secboot`, `swname`, pinned `submods.container.image_digest`, `submods.nvidia_gpu.cc_mode == "ON"`, and GPU `hwmodel == "GCP_NVIDIA_H100"`.
  - Explicitly labels results `verification_scope: "workload_identity_and_tee_state"` and `inference_receipt_verified: false` (does not prove per-invocation inference receipts unless the workload itself signs request/response hashes).
- **Caller-pinned Intel Trust Authority (ITA) JWT verifier & TDX measurement pinning (`B-04`):**
  - Added `src/agy_bridge/attestation/verifiers/ita.py` (stdlib-only at import time, lazy `PyJWT`) plus `verifiers/ita.py` shim verifying `PS384`/`RS256` JWTs from allowlisted `portal[.eu].trustauthority.intel.com/certs` JWKS with `jku` matching, cross-region issuer locking, caller-pinned `policy_ids` (1–10), `policy_ids_unmatched` rejection, explicit non-debug checks, `attester_tcb_status`, flat/nested TDX measurement pins (`mr_td`/`mr_config_id`/`rt_mr3`), optional nonce matching, and aggregate `verify_ita_response()`.
  - Wired `expected_model_measurements`, `ita_policy_ids`, `ita_jwks_url`, `ita_policy_must_match`, and `ita_jwks_fetch_fn` into `collect_evidence()` / `verify_chat_completion()` (aborting before `/chat/completions` on failed ITA preflight).
- **CLI exposure:**
  - Added `agy-bridge attest {gcp-cs,ita}` with bounded regular non-symlink `--token-file` / `--token-stdin` input guards.
  - Added `--pin-{,model-}{mr-td,mr-config-id,rt-mr3}`, `--ita-policy-id`, `--ita-jwks-url`, and `--pccs-url` to `attest-route-check`, `attest-evidence`, and `verify-chat` (fail-closed without `--verify-crypto` or when combined with `--no-verify-crypto`).
- **Tests, CI & documentation:**
  - Added `tests/test_v2_7_phase5_attestation.py` (Python 3.10-safe `tomllib` guard, zero literal JWTs, full positive and fail-closed negative-test matrices for both GCP Confidential Space H100 and caller-pinned ITA JWTs).
  - Updated `.github/workflows/ci.yml` (`tests/test_v2_7_phase5_attestation.py` crypto test run and `attest` `--help` checks), `docs/USE_CASE_MATRIX.md` (`52` top-level / `89` nested), `docs/use-cases/07-private-routing-attestation-e2ee.md`, and `SECURITY.md`.

### Compatibility and safeguards

`pyproject.toml` keeps `dependencies = []` (Python 3.10+ stdlib only). Core imports never pull in `PyJWT` or `cryptography`. NEAR AI `overall` remains `"unverified"` unconditionally while end-to-end chained model-to-Gateway proof and vendor-published production `ITA_POLICY_IDS` remain open upstream. `src/agy_bridge/resources/assistant.html` is unchanged.

### Release verification

- Full stdlib-only pytest suite: `.venv/bin/python -m pytest -q` → `520 passed, 8 skipped, 27 subtests passed in 51.23s`.
- Cryptographic Track 5 matrix (`PyJWT` + `cryptography`): `PYTHONPATH=src:. /usr/local/bin/python3 -m pytest -v tests/test_v2_7_phase5_attestation.py` → `17 passed, 55 subtests passed in 1.05s` (`0 skipped`).
- `py_compile`, `bash -n` on `bin/nearai-*` and `examples/*.sh`, and `git diff --exit-code -- src/agy_bridge/resources/assistant.html` → exit `0`.
- Isolated wheel `dist-test` (`antigravity_bridge-2.7.1-py3-none-any.whl`): `agy-bridge --version` / `nearai-agy --version` → `nearai_agy.py 2.7.1`, `10` shipped/seeded profiles, `5` packaged `ui://` HTML resources, `compat_snapshot.json` SHA-256 integrity (`7` models, `freshness: current`), `a2a export --json` (`version: 2.7.1`), `adapter status --json` (`core_dependencies: []`), and `attest {,--help,gcp-cs --help,ita --help}` verified.

## [2.7.0] - 2026-12-26

> *Consolidates `v2.7` Tracks 1–4: compatibility snapshots & sunset migration guides, DLP-gated async batch offload & sanitized Decisions API eval, scale-to-zero Cloud Run GPU vLLM peer, and A2A/SDK/ADK interoperability with server-side MCP auth and `Watch`-status Streamable HTTP MCP. `pyproject.toml` remains at `dependencies = []` (Python 3.10+ stdlib only; optional `[verifiers]`, `[e2ee]`, `[sdk]`, `[adk]`, and `[dev]` extras strictly isolated). Track 5 (`B-04` hardware-attested verification contracts) is deferred to `v2.7.1`/`v2.8`.*

### Added

- **Track 1 — Compatibility Snapshots & Sunset Migration Guides (`B-18`, `B-16`):**
  - Added `agy-bridge compat {export,check,diff}` (`src/agy_bridge/core/compat.py`) with bundled SHA-256-verified `src/agy_bridge/data/compat_snapshot.json`, staleness/version mismatch warnings, and fail-closed Layer-A secret/path/email stripping.
  - Added docs-first sunset migration kits: `docs/migrations/jules-sunset.md` (Jules retiring Dec 31, 2026) and `docs/migrations/firebase-studio.md` (Firebase Studio retiring Mar 22, 2027).
- **Track 2 — Async Batch Offload & Sanitized Decisions API Eval (`B-13`):**
  - Added `batch_api_base` / `batch_protocol` metadata in `src/agy_bridge/core/providers.py`.
  - Added `agy-bridge batch {submit,status,fetch,cancel}` (`src/agy_bridge/workflows/batch.py`) with mandatory pre-upload Layer-A DLP (`block|redact`, fail-closed on uninspectable binary blobs), `0o600` job manifests and outputs, explicit non-TEE disclosure, and distinct batch billing/cancellation semantics separate from `GatewayProxy` `SpendFuse`.
  - Added sanitized `agy-bridge eval decisions` (`src/agy_bridge/workflows/decisions_eval.py`, non-TEE `Watch`-status clustering eval; never replaces Layer-B TEE `privacy-filter` or authorization gates).
- **Track 3 — Cloud Run Serverless GPU vLLM Peer (`B-12`):**
  - Added `agy-bridge cloudrun {plan,deploy,status,probe,retire}` (`src/agy_bridge/peers/cloudrun.py`) with zero-resource `plan`, confirm-gated `deploy` / `retire`, strict `external` / non-TEE labeling, honest `unknown` pricing (`--max-instances` is not a hard USD cap), IAM negative-auth verification (`401`/`403`), cold-start/TTFT + tool-calling probing, and live L4 hardening (startup probe, eager mode, `gcloud` flag validation).
- **Track 4 — Agent Interoperability, Server-Side MCP Auth & `Watch`-Status HTTP MCP (`B-17`):**
  - Added isolated optional extras `[sdk]` (`google-antigravity>=0.1.0`) and `[adk]` (`google-adk>=1.0.0`) in `pyproject.toml` (`dependencies = []` preserved).
  - Added read-only sanitized A2A v0.3.0 Agent Card export & validation: `agy-bridge a2a {export,validate}` (`src/agy_bridge/workflows/a2a.py`).
  - Added zero-import-overhead optional SDK/ADK router adapter: `agy-bridge adapter {status,snippet}` (`src/agy_bridge/adapters/sdk_router.py`).
  - Added server-side MCP capability and caller-role authorization in `src/agy_bridge/workflows/mcp_server.py` (`--allow-tools`, `--caller-role host|external`; returns `-32003` blocking app-only `ui_*` tools and `ui://` resources on external callers).
  - Added `Watch`-status opt-in Streamable HTTP MCP transport (`src/agy_bridge/workflows/mcp_http.py`, `--transport http --allow-http-mcp`, dedicated `>=32`-char bearer token, loopback/LAN-opt-in bind guard, `Host`/`Origin` checks, `Mcp-Session-Id` lifecycle; refuses `--enable-ui`).

### Compatibility and safeguards

`pyproject.toml` keeps `dependencies = []` (Python 3.10+ stdlib only). `stdio` remains the default local-only MCP transport; Streamable HTTP MCP is strictly opt-in and never enabled by default. Non-TEE services (Gemini Batch, Cloud Run GPU, Decisions API) retain explicit non-TEE labeling and honest `unknown` pricing (never coerced to `$0.00`). `src/agy_bridge/resources/assistant.html` is unchanged. Track 5 (`B-04` hardware-attested verification contracts) remains deferred to `v2.7.1`/`v2.8` while NEAR AI's chained model-to-Gateway proof and production ITA policy contract remain open upstream.

### Release verification

- Full pytest suite: `.venv/bin/python -m pytest -q` → `510 passed, 1 skipped, 27 subtests passed in 49.01s`.
- Stdlib compilation (`py_compile`) and shell script syntax (`bash -n` on `bin/nearai-*` and `examples/*.sh`): exit `0`.
- Isolated wheel `dist-test` (`antigravity_bridge-2.7.0-py3-none-any.whl`): `agy-bridge --version` / `nearai-agy --version` → `nearai_agy.py 2.7.0`, `10` shipped/seeded profiles, `5` packaged `ui://` HTML resources verified via `mcp-serve --enable-ui`, `compat_snapshot.json` SHA-256 integrity (`7` models, `freshness: current`), `a2a export --json` (`version: 2.7.0`), `adapter status --json` (`core_dependencies: []`), `ui setup|status|uninstall` (`plugin.json` version `2.7.0`), and `bridge-council` Marketplace build/validate (`valid: true`, `errors: []`, `warnings: []`, `agy plugin validate --strict` passed).
- Drift check: `git diff --exit-code -- src/agy_bridge/resources/assistant.html` → exit `0`.

## [2.6.0] - 2026-12-25

> *Consolidates the `v2.4`, `v2.5`, and `v2.6` development milestones into the first tagged release after `v2.3.0`. `pyproject.toml` remains at `dependencies = []` (Python 3.10+ stdlib only; optional ML/SDK/Harbor/verifier/E2EE extras isolated).*

### Added

- **Enterprise Gateway Tools & Model Catalog Cleanup (`v2.5` Phase 1):**
  - Added `agy-bridge gateway {inspect,generate,validate,capabilities}` (`src/agy_bridge/core/gateway.py`) for Enterprise Gateway `admin_settings.json` fragment generation and surface constraint diagnostics (`--hub`, ACP).
  - Added opt-in `?format=antigravity` query support in `GatewayProxy` and replaced retired `openai/gpt-5-nano` with `openai/gpt-5.4-nano`.
- **Offline Data-Flow Inspector & `UC16` Delegation Receipts (`v2.5` Phase 2):**
  - Added `agy-bridge privacy {explain,simulate,validate}` (`src/agy_bridge/core/dataflow.py`) with zero secret echo, fresh-context delegation flags on `pro exec`, and path-free SHA-256 `UC16` delegation receipts (`docs/use-cases/16-privacy-preserving-delegation.md`).
- **Direct Gemini Peer & Live CLI `statusLine` (`v2.5` Phase 3):**
  - Added `connect gemini` and `profiles/gemini.json` (external non-TEE, unknown pricing) onto the shared provider descriptor registry.
  - Added zero-network `agy-bridge statusline` (`src/agy_bridge/workflows/statusline.py`) with `--snippet` output.
- **Model Drift, Deterministic Watchdogs & Desktop-App Sidecars (`v2.5` Phase 4):**
  - Added `agy-bridge drift {snapshot,check}` (`src/agy_bridge/core/drift.py`) and observed-model aliasing checks in `GatewayProxy` debug logs.
  - Added `agy-bridge watchdog {digest,leases,council-audit}` (`src/agy_bridge/workflows/watchdog.py`) and `agy-bridge sidecar {list,install,uninstall,hooks-template}` (`src/agy_bridge/peers/sidecars.py`), plus playbook `17` (`docs/use-cases/17-scheduled-watchdogs-and-model-drift.md`).
- **MCP Hygiene, Inline Cards, `debug-hypotheses` & `Bridge Council` Marketplace (`v2.5` Phase 5):**
  - Added audited MCP `annotations` (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`) to every tool across base, swarm, and UI surfaces.
  - Added Workspace Trust guard (`--untrusted-workspace` / `AGY_WORKSPACE_TRUSTED=false`) blocking git diff execution and outside-cwd paths in `council_review`.
  - Added `--template review|debug-hypotheses` to `council`, `diff-review`, and MCP `council_review` for ranked root-cause hypothesis generation with falsifying experiments.
  - Added inline interactive MCP App cards (`ui://agy-bridge/council-card.html`, `ui://agy-bridge/privacy-card.html`) with exact SHA-256 CSP headers, sanitized `structuredContent`, and explicit **Attach** (`updateModelContext`) only — exposed solely when `--enable-ui` is active.
  - Added `agy-bridge marketplace {build-council,validate}` (`src/agy_bridge/peers/marketplace.py`) generating the self-contained `bridge-council` Marketplace plugin (validated cleanly with `agy plugin validate --strict`, using server key `council` to stay within the 64-character tool-name limit).
  - Expanded `.github/workflows/ci.yml` (`test` Marketplace validation) and `tests/test_use_case_matrix_coverage.py`.
- **Local Silicon, LiteRT-LM & Offline Multimodal Search (`v2.6` Phase 1):**
  - Added `connect litert` preset, offline `agy-bridge local-model silicon`, `colab fit --target apple-ane|nvidia-rtx-16|intel-npu`, and optional `--litertlm` export on `colab shrink-hf`/`finetune-hf`.
  - Added local `EmbeddingGemma 2` code search (`search index|query --backend local --per-model-index --rebuild`), `search status`, `search purge`, and offline 30s Gemma 4 WAV audio budget helper (`inspect_local_audio_budget()`).
- **Hosted Colab Lifecycle, Kaggle Sibling & `UC22` Graduation (`v2.6` Phase 2):**
  - Added ownership-safe `colab hosted` session tracking (`colab_sessions.json`, no blind retries, confirm-gated runtime deletion), `colab serve` remote-proxy policy notice, and `watchdog.run_lease_watchdog()`.
  - Added `agy-bridge kaggle {status,fit,bundle}` (external non-TEE, `pricing_source="unknown"`) and `agy-bridge graduate {init-suite,run}` held-out local acceptance harness (`GRADUATE`/`HOLD`/`REJECT`).
- **`UC18` Empirical Cross-Provider Benchmarking & NVIDIA NIM Tier (`v2.6` Phase 3):**
  - Added `connect nim` (`NVIDIA_API_KEY`, non-TEE, ~40 RPM max, `unknown_rate_limited_trial`, excluded from production defaults).
  - Added `agy-bridge eval {qualify,run,rank,export-harbor,ingest-otel,history}` (`src/agy_bridge/workflows/eval_bench.py`) with Tier 1 qualification, Tier 2 honest cost-per-successful-task & team evals, secret-gated Cloud Harbor export (w/ GCS disclosure), OTel span ingestion, and `0o600` locked `eval_history.jsonl` feeding `pro recommend` (`docs/use-cases/18-empirical-cross-provider-benchmarking.md`).
- **Runtime-Evidence Council, Full-Page Command Center (`global`) & Custom `file` Viewers (`v2.6` Phase 4):**
  - Added repeatable `--evidence [KIND:]PATH` (`pytest`, `chrome-devtools`, `android`, `log`, `json`; symlink-safe, bounded, Layer-A redacted) to `council` and `diff-review`, plus inline `evidence_text`/`evidence_kind` on MCP `council_review`, with explicit `static_review_only` vs. `runtime_evidence_attached` reporting.
  - Added `open_agy_bridge_command_center` (`ui://agy-bridge/command-center.html`, `global` dashboard aggregating team, 24h usage, readiness, eval rankings, and read-only Colab leases/sessions; no `updateModelContext`/`sendMessage`) and `open_agy_bridge_file_viewer` (`ui://agy-bridge/file-viewer.html`, read-only redacted viewer for `.agy-profile.json`, `.attest.json`, and `.council.json` with symlink, `2 MiB`, and untrusted-workspace guards).
  - Expanded `.github/workflows/ci.yml` (`dist-test` 5-resource wheel checks) and MCP UI test assertions (`3/5/13/15` tools, `5` `ui://` HTML resources).

### Included Foundations (`v2.4` Phases 0–2)

- `SpendFuse` parity, router ledger cost attribution, CLI `--` separator grammar, canonical trust & compiled execution plans, mobile fallback summary, MCP server-side auth guards, shared provider descriptor registry, capability-aware model discovery, `connect grok`, TTFT telemetry, and Dec 18 TEE allowlist checks.

### Compatibility and safeguards

Default MCP and CLI behavior remain unchanged when optional flags (`--enable-ui`, `--enable-swarm-tools`) are omitted. The `private` profile remains fail-closed, untrusted-workspace guards confine MCP path access, and external non-TEE tiers (Gemini, Grok, Kaggle, NVIDIA NIM) keep honest `unknown` pricing labels (never coerced to `$0.00`). New UI cards, the `global` Command Center, and the `file` viewer ship as strict SHA-256 CSP static HTML (`default-src 'none'`, zero `innerHTML`), and `src/agy_bridge/resources/assistant.html` is unchanged.

### Release verification

- Full pytest suite: `.venv/bin/python -m pytest -q` → `465 passed, 1 skipped, 4 subtests passed in 46.31s`.
- Stdlib compilation (`py_compile`) and shell script syntax (`bash -n` on `bin/nearai-*` and `examples/*.sh`): exit `0`.
- Isolated wheel `dist-test` (`antigravity_bridge-2.6.0-py3-none-any.whl`): `agy-bridge --version` / `nearai-agy --version` → `nearai_agy.py 2.6.0`, `10` shipped/seeded profiles, `5` packaged `ui://` HTML resources verified via `mcp-serve --enable-ui`, `ui setup|status|uninstall` (`plugin.json` version `2.6.0`), and `bridge-council` Marketplace build/validate (`valid: true`, `errors: []`, `warnings: []`, `agy_cli: {ran: true, returncode: 0, findings: []}`).
- Drift check: `git diff --exit-code -- src/agy_bridge/resources/assistant.html` → exit `0`.

## [2.3.0] - 2026-12-21

### Added

- Antigravity Bridge Assistant (v1.1 contract) with Team, Usage and Checks. The wheel ships self-contained `assistant.html` and the plugin logo (`assets/logo.svg`). Manage the companion with `agy-bridge ui {setup,status,uninstall}` or use `mcp-serve --enable-ui`. Configuration output via `--print-config` forwards an explicit trusted `--ui-html` override when enabled.
- [UC14](docs/use-cases/14-lightweight-side-pane-ui.md), reconciled coverage matrix and six reproducible sanitized screenshots from `ui/scripts/capture_screenshots.mjs`.

### Compatibility and safeguards

Default MCP, CLI and existing plugins remain unchanged. Schema `1` of `ui_state.json` stores UI-only preferences. Explicit Attach updates context without sending prompts. App visibility grants no authority. The server validates calls independently. Quota refresh and gateway/default preflight are manual. Evidence cannot certify every model. DLP depends on runtime enforcement and the advisory budget leaves hard per-session limits to SpendFuse.

### Release verification

[Recorded acceptance](docs/plans/LIGHTWEIGHT_GUI_MCP_APP_ACCEPTANCE_TESTS.md) includes Python `347 passed, 1 skipped, 4 subtests passed`, strict Chromium E2E with a mocked host (AT-1–AT-7) 7/7 PASS and CI `50687144853` (6/6 green). Live pane acceptance passed on Antigravity Desktop App `2.42.0` and IDE `2.8.0`, with `agy` CLI `1.6.1` for management.

Known non-blocking wording issue — `ui_team_validate` emits `"Swarm · 1 models"` for one model.

## [2.2.0] - 2026-12-20

### Added
- **Unified Quota Telemetry & Hard Per-Session Spend Cap (`SpendFuse`):**
  - Added `agy-bridge quota` (`--json`, `--check-local`, `--offline`, `--timeout`, `--save-snapshot`, `--diff-snapshot`) in `src/agy_bridge/core/quota.py` with explicit probe status taxonomy (`ok | unavailable | unsupported | unauthenticated | timeout | invalid_response | error`), `null` numeric values on failure (never `0`), bounded subprocess execution, secret redaction, and reset-aware snapshot diffing.
  - Added `Decimal` reservation-based `SpendFuse` (`--max-spend-usd`) across router profiles, `connect`, and `local-model run` (per-`GatewayProxy` session scope, atomic `reserve()` and idempotent single-settlement `settle()`).
- **Locked Worktree/Session Ledger & Tiny-Ack Artifact Sink:**
  - Added sidecar-locked `usage_ledger.jsonl` (`fcntl.flock` on `LEDGER_PATH.lock`) with `session_id`, `worktree`, `branch`, `attribution_source`, `virtual_model`, `--by-worktree`, and `--session <ID>` flags in `src/agy_bridge/core/ledger.py`.
  - Added symlink-safe atomic writer (`src/agy_bridge/core/fs_safe.py`) and streaming `ArtifactSink` + bounded `<= 2048`-byte tiny-ack contract (`src/agy_bridge/core/ack.py`) wired into `pro exec`, `council`, and `diff-review` via opt-in `--out`, `--ack-json`, and `--artifact-root`.
- **Swarm Integration & Virtual Router Profiles:**
  - Added opt-in extended outbound MCP tools (`quota_status`, root-jailed read-only `semantic_search`) behind `--enable-swarm-tools` and `--search-root` in `src/agy_bridge/workflows/mcp_server.py`.
  - Added advisory multi-process Colab GPU leases (`agy-bridge colab lease {acquire,renew,release,status}`), read-only `doctor --swarm`, and opt-in `agy-swarm` skill (`pro setup --with-swarm`, leaving default `pro setup` and `rules/AGENTS.md` byte-for-byte unchanged).
  - Added pure router compiler and canonical trust policy (`src/agy_bridge/core/router.py`, `evaluate_router_fallback_allowed()` in `src/agy_bridge/core/privacy.py`), flat non-recursive router forwarding with per-target semaphores/DLP/E2EE/`SpendFuse` in `src/agy_bridge/core/proxy.py`, and 3 curated router profiles (`swarm-tee`, `swarm-budget`, `swarm-hybrid`) packaged inside installed wheels with 9 new `bin/` forwarders (`33` tracked launchers total).
- **26-Episode YouTube Series & Playbook 13:**
  - Added Playbook 13 (`docs/use-cases/13-swarm-and-virtual-router.md`), expanded `docs/use-cases/10-budget-and-ledger.md` and `docs/USE_CASE_MATRIX.md` (`UC01`–`UC13`, `v2.2.0`), and produced Episodes `23`–`25` (`Ep 00`–`Ep 25` live on `@antigravity-bridge`).

### Changed & Fixed
- **Release Readiness Hardening (`R1`–`R4`):**
  - Fixed macOS OS-level `/tmp` symlink handling in `fs_safe.py` and `ack.py`, allowed Ollama `:` tags in `PHYSICAL_ID_RE` (preserving `".."` rejection), unified all peer plugin/CLI version defaults to `agy_bridge.core.config.VERSION`, made `doctor` router-aware, packaged all 8 shipped profiles under `src/agy_bridge/data/profiles/` with upgrade-safe seeding, fixed synthetic secret-hygiene placeholders, made `sync_youtube_urls.py` idempotent, and expanded CI with all 9 router forwarders and `v2.2.0` JSON smoke checks.

## [2.1.0] - 2026-12-16

### Added
- **Outbound Stdio MCP Server (`agy-bridge mcp-serve`, Phase V2.6):**
  - Added stdlib-only `McpServer` (`src/agy_bridge/workflows/mcp_server.py`) over newline-delimited JSON-RPC 2.0 stdio (`4 MiB` per-line framing bounds) exposing `tee_attestation_preflight`, `privacy_filter`, and `council_review` for external coding tools (Codex CLI, Claude Code, Cursor, Zed, Antigravity), plus `--print-config`.

### Changed & Fixed
- **GPT-6.3 Astra Persistent-State & Workflow Hardening:**
  - Added shared `_sync_lock` (`fcntl.flock` + `threading.Lock`), two-file pre-commit staging, and automatic `settings.json` rollback on `jetski_state.pbtxt` failure in `core/settings_sync.py`.
  - Added schema v2 + gateway identity validation, `_probe_cache_lock` merge protection, and `_should_reprobe()` precedence fix in `core/catalog.py` and `peers/nearai.py`.
  - Added monotonic workflow deadline in `workflows/council.py`, narrowed `record_ledger_entry()` error handling + `get_ledger_health()` in `core/ledger.py` (`doctor`), `types.ModuleType` namespace filtering in `nearai_agy.py`, `NotificationTimeoutSeconds: 300` guardrails in `codex-astra`, and isolated wheel `dist-test` CI job.
- **Repository & Package Rename:**
  - Renamed repository and package references from `nearai-antigravity` to `antigravity-bridge` (`agy-bridge` primary CLI, with `nearai-agy` / `nearai_agy.py` compatibility shims preserved).

## [2.0.0] - 2026-12-16

### Added
- **Modular `src/agy_bridge/` Package & `agy-bridge` CLI (Phase V2.0):**
  - Reorganized the stdlib-only runtime (`dependencies = []`, Python 3.10+) into `agy_bridge.{core,peers,workflows,attestation,cli}` with `agy-bridge` as primary CLI and `nearai-agy` / `nearai_agy.py` preserved as zero-regression compatibility shims.
- **Dynamic Frontier Refresh, Trust-Tier Fallback & Two-Layer DLP (Phase V2.1):**
  - Added floating `latest:*` selectors (`latest:openai/gpt-*-astra`, `latest:anthropic/claude-fable-*`, `latest:z-ai/glm-*`) and `agy-bridge refresh-frontiers`.
  - Added `CircuitBreaker` + automatic `GatewayProxy` failover on HTTP `429`/`502`/`503`/`504` with strict trust-tier enforcement (TEE models never fail over to non-TEE providers).
  - Added Layer A deterministic secret scanner (`--dlp off|warn|redact|block`, `--strict-dlp`) and opt-in Layer B TEE semantic gate (`--privacy-filter` via `openai/privacy-filter`).
- **Multi-Model Adversarial Review & Unified Cross-Peer Ledger (Phase V2.2):**
  - Added `agy-bridge council` / `agy-bridge diff-review` (`--preset frontier|tee-security|fast`, `--tee-only`) with concurrent fan-out, consensus/unique-catch synthesis, and `agy-council` plugin skill.
  - Extended `usage_ledger.jsonl` with `peer` attribution and `estimated_savings_usd`, plus `agy-bridge ledger [--by-peer] [--since 30d]`.
- **Universal Provider Presets & Peer 4/5 Bridges (Phase V2.3):**
  - Added `agy-bridge connect <preset>` for `ollama`, `mlx`, `lmstudio`, `llama-server`, `openrouter`, `openai`, and `anthropic`.
  - Added Peer 4 (`agy-bridge codex`) and Peer 5 (`agy-bridge claude`) dual-auth status, plugin installers, and `doctor` diagnostics.
- **Private Non-Chat TEE Utilities (Phase V2.4):**
  - Added `agy-bridge vision` (`Qwen/Qwen3-VL-30B-A3B-Instruct` + `agy-vision` skill), `agy-bridge search index|query` (`Qwen/Qwen3-Embedding-0.6B` + `Qwen/Qwen3-Reranker-0.6B` with `.gitignore`-aware & secret-excluding local SQLite index), and `agy-bridge transcribe` (`openai/whisper-large-v3`), all enforcing strict TEE model routing.
- **Dual-Peer Audit & Hardening (Phase V2.5):**
  - Audited `src/agy_bridge/` via `agy-bridge council --preset tee-security`, `nearai-agent-runner --stream --tee`, and `grok-live` (`grok-4.7`), and remediated verified findings across `privacy.py` (redacted finding previews, overlapping span union merge, expanded outbound key coverage, strict bool parsing), `proxy.py` (bounded chunked request-body deadline, fixpoint double-percent-encoding traversal check, single-flight half-open `CircuitBreaker.allow_probe()`, ASCII `Content-Length`, safe usage ints), `council.py` (SSE streaming support, git option-injection guard, word-boundary severity matching), `search.py` (per-batch SQLite commits, embedding dimensionality/finiteness checks, rerank deduplication, ANSI preview sanitization), `vision.py`/`transcribe.py` (safe JSON/usage parsing, multipart boundary collision & backslash sanitization), `ledger.py` (corrupt-line tolerance), and `peers/local.py` (child env key stripping, `OLLAMA_HOST` validation, `--api-key-env` naming guard, `OSError` spawn handling).

## [1.3.2] - 2026-12-14

### Fixed & Polished (Public-Readiness & Dual-Peer Audit)
- **Colab `llama.cpp` Extraction & T4 Guard:** Allowed safe intra-archive relative `.so` symlinks in `colab shrink-hf` tar extraction, added a T4 FP16 quantization guard, and passed `filter="data"` (with Python 3.10/3.11 fallback) to eliminate Python 3.14 `tarfile.extractall()` deprecation warnings.
- **Public Documentation & Hygiene:** Removed personal homelab and private sibling-repo references from `colab_hf.py`, `docs/LLM_SHRINKING_GUIDE.md`, and `docs/plans/COLAB_HF_MULTI_PEER_PLAN.md`; added `edge-8gb` as a generic alias for the `m90n-edge` 8 GB CPU-only hardware profile.
- **Clarity & Trust-Boundary Alignment:** Moved the unofficial/unaffiliated notice and trust-boundary callout to the top of `README.md`, clarified `git clone` (`bin/` forwarders) vs. `pip install` (`nearai-agy` CLI) modes, restored missing `README.md` section headings, documented the multi-peer non-TEE boundary in `SECURITY.md`, aligned all docs to Python 3.10+, and verified **126 passing offline tests** with zero warnings.

## [1.3.1] - 2026-12-13

### Security & Hardening (Dual-Peer NEAR AI + Grok `grok-4.7` Audit Remediation)
- **Phase A — Critical Reliability, Crash & Data-Safety Fixes:**
  - Prevented indefinite `nearai-agent-runner` / `pro exec` stdin hangs on idle non-TTY pipes (`os.fstat` + `select.select`), added Anthropic/thinking block extraction, bounded SSE line reading (`_iter_sse_lines_bounded`), fail-closed handling on truncated/premature-EOF streams, and plain-text `HTTPError` / `http.client.HTTPException` handling.
  - Fixed `pick_curses()` `UnboundLocalError`, `_append_private_line()` double-close `fd`, and `smoke-test --e2ee` `TypeError` + string `--e2ee-version` parsing.
  - Prevented `sync_custom_models()` from overwriting corrupt `settings.json`, propagated `sync_jetski_state()` errors, failed closed on unreadable/limit-less `jetski_state.pbtxt`, guarded `_fetch_catalog()` against empty/error overwrites, and fixed `_fetch_privacy_metadata()` auth/paging/`privacy_complete` caching.
  - Hardened all 3 plugin installers/uninstallers (`nearai-pro`, `colab-hf`, `grok`) against arbitrary `shutil.rmtree`, symlinks, and unintended shared-launcher removal; fixed `--isolated` `..` traversal & dotted-stem collisions; enforced TEE filtering on `include` and `tiers` for `attestation_required` profiles.
- **Phase B — Cryptography, Attestation, E2EE & `GatewayProxy` Hardening:**
  - Returned TDX measurement registers (`mr_td`, `mr_config_id`, `rt_mr3`) with caller-pinned reference verification, removed server self-pinning of `app_compose`/`event_log`, required client nonce for `verified: True`, capped quote/event-log sizes, and enforced strict `signing_algo` allowlists.
  - Required attestation anchors in `verifiers/signatures.py` and `verify_ohttp_signature()`, required per-GPU `secboot=True` and `dbgstat="disabled"` plus Chutes client-nonce binding in `verifiers/nvidia.py`, gated `verify_chat_completion()` on preflight attestation, bound live HTTPS TLS SPKI, and reserved `"verified"` labels for cryptographic checks.
  - Hardened `E2EETransport` URL/origin/path/stream bounds and failed closed (`403`) on non-E2EE POST paths in `GatewayProxy --e2ee`; closed `HTTPError` sockets on retry; blocked IPv4-mapped IPv6 SSRF & unflagged HTTPS LAN URLs; rejected non-finite `1e309` JSON floats and duplicate `Content-Length` headers; wired profile `strip_effort` to `GatewayProxy`.
- **Phase C — `colab_hf.py` & `grok_peer.py` Hardening:**
  - Added TarSlip/ZipSlip-safe archive extraction, `shlex.quote` command escaping, `dataset_path` docstring sanitization, scoped `LD_LIBRARY_PATH`, `cloudflared` log-file draining & dual-process polling, `start_new_session=True` + `os.killpg` re-entrant cleanup, `LLAMA_API_KEY`/`VLLM_API_KEY` env-var auth, `SFTTrainer` `MAX_SEQ_LEN` forwarding, decoded-JSON secret scanning, and symlink-safe atomic `.bak` + `fcntl.flock` on `mcp_config.json`.
  - Restricted `grok-live` agent to read-only codebase tools with prompt-injection guardrails, separated `installed` vs `authenticated` status in `detect_grok_auth()`, hardened binary probing, and updated `grok-second-opinion` `curl` example to keep `XAI_API_KEY` out of argv.
- **Phase D — CLI Polish, Tooling, Packaging/CI & Regression Tests:**
  - Fixed `pro benchmark` (`--offline`, `%` format crash, atomic cache merge, latency denominator, unknown cost, `--refresh`), word-boundary scoring in `pro recommend`, `parse_selection` range clamping, `--min-context` finite guard, `tools/mock_gateway.py` & `tools/check_gateway_openapi.py`, aligned `pyproject.toml` (`requires-python = ">=3.10"`) and CI `tools/*.py` compilation, cleaned up docs/scratch files, and expanded the offline test suite to **125 passing tests**.

## [1.3.0] - 2026-12-12

### Added
- **Colab GPU & Hugging Face Model Lab Peer Plugin (`colab_hf.py`, Phases 10–12):**
  - Added `./nearai_agy.py colab {status,setup,uninstall}` with atomic `colab-mcp` registration in `~/.gemini/config/mcp_config.json` (`.bak` backup), `google-colab-cli` dual-bridge detection, and peer plugin `~/.gemini/config/plugins/colab-hf/` (`colab-gpu` & `colab-hf` agents, `colab-runtime`, `hf-model-lab`, `hf-shrink`, & `hf-finetune` skills, and strict TEE-vs-Colab privacy & compute-unit rules).
  - Added Hardware & VRAM Fit Advisor (`./nearai_agy.py colab fit <hf-model-id> [--explain] [--json]`) covering Colab GPUs (`T4`, `L4`, `A100 40/80GB`, `H100`), Apple Silicon unified memory, and the 8 GB CPU-only Lenovo ThinkCentre M90n-1 Nano IoT (`m90n-edge`).
  - Added Mode A Hugging Face Colab runner (`colab script-hf`), `llama.cpp` GGUF + `imatrix` shrinking & MLX workshop (`colab shrink-hf`), guided LoRA fine-tuning & JSONL schema/secret-hygiene validator (`colab finetune-hf`), and beginner-friendly [`docs/LLM_SHRINKING_GUIDE.md`](docs/LLM_SHRINKING_GUIDE.md).
- **Mode B Live Serving Bridge (`local-model run` & `colab serve`, Phase 13):**
  - Generalized hardened `GatewayProxy` and `_validate_gateway_url()` with SSRF/link-local blocking, explicit `--allow-lan` opt-in for RFC1918/`.local` LAN hosts, and keyless local upstream support.
  - Added `./nearai_agy.py local-model run --url <url> [--model ...] [--allow-lan] [--api-key-env ...]` with automatic `/v1/models` discovery and `settings.json` / `jetski_state.pbtxt` context-budget sync.
  - Added `./nearai_agy.py colab serve <hf-model-id> [--backend llama-server|vllm]` generating `chmod 600` Colab serving scripts with ephemeral bearer tokens, optional `cloudflared` HTTPS quick-tunneling, and compute-unit auto-shutdown guardrails.
- **Grok (`xai`) Peer 3 Plugin (`grok_peer.py`, Phase 14):**
  - Added `./nearai_agy.py grok {status,setup,uninstall,doctor}` with dual authentication detection (official xAI OAuth / `grok-cli` subscription bridge and/or `XAI_API_KEY` against `https://api.x.ai/v1` via `local-model run`) and peer plugin `~/.gemini/config/plugins/grok/` (`grok-live` agent, `grok-second-opinion` skill, and multi-peer routing rules).
- **Diagnostics & Offline Test Coverage:**
  - Extended `./nearai_agy.py doctor` with non-fatal **Colab GPU / HF Lab** and **Grok (xAI)** sections.
  - Expanded offline test suite to **106 passing tests** (`tests/test_colab_hf.py`, `tests/test_grok_peer.py`, and `TestPhase13ModeBServingBridge`).

## [1.2.1] - 2026-12-05

### Added
- **Transient Overload Retries (`--max-retries`, default `3`):** `pro exec` / `nearai-agent-runner` now retries HTTP `429`/`502`/`503`/`504` with bounded exponential backoff + jitter (honoring `Retry-After` up to 30s) on both standard HTTP and `--e2ee` paths.
- **Reasoning Effort & Output Controls:** Added `--reasoning-effort none|low|medium|high` (with automatic strip-and-retry once if rejected with HTTP 400) and `--max-tokens` to `pro exec`.

### Fixed
- **Combined Inputs (`--prompt` + `--file` + `stdin`):** Piped `stdin` is no longer ignored when `--prompt` is passed, and `--file` no longer overwrites `--prompt`; all supplied inputs are cleanly combined.
- **Empty-Output & SSE Error Guard:** `pro exec` now detects upstream SSE `"error"` payloads, distinguishes `--timeout` vs. `byte_limit`, and exits non-zero with `finish_reason` and `reasoning_chars` instead of silently exiting `0` on empty responses.
- **Long-Reasoning Timeouts & Skill Chunking:** Bumped default `pro exec --timeout` to `300s`, tuned `bin/nearai-run-*` timeout presets (`180s`–`360s`), and documented empirical 30k–45k char chunking and `--reasoning-effort low` guidance across skills.

## [1.2.0] - 2026-12-05

### Added
- **Dynamic Model-Skill Routing (`pro exec` / `nearai-agent-runner`):** Added `--profile <name> [--tier pro|flash|flash_lite]`, `--budget cheap|balanced|frontier`, `--tee`, `--min-context <N>`, and `--list-models [--sort ...] [--search ...] [--json]` so any skill or agent can dynamically pair with any model in NEAR AI's live catalog without hardcoded lock-in.
- **4 Cost-Saving Direct-CLI Skills:** Added `nearai-compress` (context shielding / large log & diff summarization), `nearai-testgen` (unit test & edge-case scaffolding), `nearai-review` (fast diff / pre-PR code review), and `nearai-bulk` (docstrings, structured extraction, commit/PR drafts, batch triage).
- **Explicit `nearai-frontier` Subagent:** Added a dedicated heavyweight reasoning / second-opinion subagent (`openai/gpt-6.2-sol` / `--budget frontier`).
- **Zero-Flag Human Convenience Wrappers (`bin/`):** `pro setup` now generates (and `pro uninstall` cleans up) `nearai-run-cheap`, `nearai-run-tee`, `nearai-run-workhorse`, `nearai-run-frontier`, and `nearai-models`.

### Changed
- **Re-tiered `nearai-general` & Upgraded `nearai-deepseek` to TEE:** Pointed `nearai-general` at ultra-cheap 1M-context TEE `z-ai/glm-5.3-flash` (`--budget cheap`), upgraded `nearai-deepseek` to hardware-attested TEE `deepseek-ai/DeepSeek-V4.1-Flash-1017` (same price as non-TEE), updated `pro recommend` with `compress`/`testgen`/`review`/`bulk`/`frontier` domains, and added the Cost-Preservation Rule to `AGENTS.md` to avoid double-hop frontier wrapper overhead.

## [1.1.1] - 2026-12-05

### Fixed
- **Plugin & Starter Profile Model Alignment:** Synced remaining `anthropic/claude-sonnet-4-5` and `openai/gpt-5.6-sol` references in `STARTER_PROFILES`, `render_agents_rules()`, `render_delegation_skill()`, `render_refactor_skill()`, `pro benchmark`, and `pro recommend` to `anthropic/claude-sonnet-5-5`, `openai/gpt-6.2-sol`, and `openai/gpt-6.2-astra`.
- **Documentation Polish:** Replaced remaining legacy `Near_AI` directory references in `README.md` and `UserGuide.md` with `nearai-antigravity` and updated the test count.

## [1.1.0] - 2026-12-05

### Added
- **Opt-in E2EE v4 Support (`[e2ee]` extra):** Added optional `verifiers/e2ee.py` transport adapter backed by `nearai-inference-sdk>=0.4.0` (Python 3.12+), keeping core `nearai_agy.py` stdlib-only. Pass `--e2ee` (or set `"e2ee": true` in a profile) on `run`, `pro exec`, or `smoke-test` to transparently encrypt full request/response bodies and SSE streams to NEAR-hosted TEE enclaves.
- **Live `smoke-test` Subcommand:** Added `./nearai_agy.py smoke-test` to validate context-budget config, SSE streaming, and tool-calling end-to-end through `GatewayProxy` (with optional `--e2ee`).
- **Opt-in Proxy Debug Logging:** Added `--debug-proxy` / `--proxy-log <file>` (and `NEARAI_PROXY_DEBUG=1` / `NEARAI_PROXY_LOG`) for secret-redacted JSONL request/error diagnostics in `GatewayProxy`.
- **GPT-6.2 & Updated Catalog Models:** Added `openai/gpt-6.2-astra` and `openai/gpt-6.2-sol` to `profiles/frontier.json` and `nearai-general`, and replaced retired `anthropic/claude-sonnet-4-5` / `google/gemini-3.5-flash` with `anthropic/claude-sonnet-5-5` / `google/gemini-3.8-flash`.

### Fixed
- **Zero-Token Context Budget Crash (`ErrNoMessagesFit`):** Clamped `maxOutputTokens` below `maxTokens` in `sync_custom_models()` / `sync_jetski_state()` and flagged zero-budget entries in `validate_custom_models_configured()` (fixing `z-ai/glm-5.3-flash`, which reported `max_output == context_length`).
- **`GatewayProxy` SSE Buffering & Effort Retry:** Switched SSE forwarding from blocking `resp.read(4096)` to immediate `resp.read1(4096)` flushing, and added automatic HTTP 400 `reasoning_effort` strip/inject retry with per-session model caching.
- **Profile Reliability (`lite` & `qwen`):** Enforced `tools_only: true` in `profiles/qwen.json` (dropping `Qwen/Qwen3-VL-30B-A3B-Instruct`, which fails tool calling) and set explicit default model/tiers in `profiles/lite.json` (`openai/gpt-5-nano`).
- **`pro exec` Reasoning Streams:** Increased default timeout to 120s, handled `reasoning_content` deltas (`--show-reasoning`), and improved token accounting.

## [1.0.0] - 2026-11-25

Initial public release.

### Added
- **Unified Antigravity Engine (`nearai_agy.py`):** Zero-dependency Python 3.9+ stdlib CLI supporting **Antigravity CLI (`agy`)**, **Antigravity IDE**, and **Antigravity Desktop App** (`--target cli|ide|app`, `--all-targets`, and `--isolated` side-by-side Electron windows).
- **Curated Profiles & 32-Slot Accounting:** Five starter profiles (`private`, `frontier`, `anthropic`, `qwen`, `lite`) with automatic non-chat filtering, live request/tool-calling probes, and exact 32-slot tier planning (`plan_slots`).
- **Automatic Context Budget Sync:** Atomic `settings.json` and `jetski_state.pbtxt` `customModels` synchronization with `.bak` backups to prevent `ErrNoMessagesFit`.
- **Hardened Loopback `GatewayProxy`:** Ephemeral `127.0.0.1` proxy with constant-time session-token authentication, bounded concurrency (`BoundedSemaphore`), bounded request/upstream/SSE reads, redirect blocking, path-traversal rejection, and strict recursive `reasoning_effort` stripping for `anthropic/*`.
- **Method 2 "Agy Pro" Hybrid Plugin (`pro setup`):** Installs a native Antigravity plugin with 5 specialist NEAR AI subagents (`nearai-private`, `nearai-uncensored`, `nearai-claude`, `nearai-deepseek`, `nearai-general`), companion skills, usage ledger (`pro ledger`), empirical benchmark suite (`pro benchmark`), and task recommender (`pro recommend`).
- **Fail-Closed Attestation & Optional Cryptographic Verifiers:** Evidence collector (`attestation_evidence.py`) plus opt-in Intel TDX (`dcap-qvl`), NVIDIA NRAS GPU JWT, OHTTP Ed25519, and exact-byte `/v1/signature/{chat_id}` verifiers (`verifiers/`). Enforces fail-closed preflight on `attestation_required` profiles (`--allow-unverified` explicit override).
- **Packaging & CI:** PEP 621 `pyproject.toml` (`nearai-agy` console entry point and `[verifiers]` extra), GitHub Actions matrix across Python `3.10–3.13`, and automated secret/path hygiene tests.
