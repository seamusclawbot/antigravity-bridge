# Security, Privacy, and Incident Response

## Scope and trust boundary

This repository configures Antigravity (`agy`) to use the NEAR AI Gateway. It does **not** independently prove that a remote model is executing inside a genuine TEE. Gateway responses may contain quotes, certificates, tokens, signatures, or metadata; those are evidence signals unless validated against authoritative verifier libraries, trust roots, collateral, policy, and canonical request/response semantics.

The implementation therefore uses conservative provider classification and evidence correlation. `overall: unverified` remains the safe default. The `private` profile sets `"attestation_required": true` and `nearai_agy.py run` enforces a fail-closed attestation preflight at launch — refusing to start unless the user explicitly passes `--allow-unverified` (which still preserves `tee_only` provider filtering).

## Operational rules

- Do not put API keys, JWTs, certificates, quotes, private keys, or raw live responses in Git, issue trackers, shell history, or logs.
- Use `NEAR_AI_KEY` or the tool's mode-0600 local configuration. Prefer environment injection from an approved secret manager for automation.
- Treat `vllm`, `chutes`, and `tinfoil` as recognized provider classes, not cryptographic proof. Unknown, legacy, and external providers are excluded from TEE-only selection.
- Use ordinary profiles for ordinary routing. Use `profiles/private.json` only when the fail-closed attestation workflow is understood and acceptable.
- Review generated launchers and settings changes before running an agent over sensitive repositories.
- **Opt-in E2EE v4:** For NEAR-hosted TEE models (e.g. `Qwen/Qwen3.8-27B`), install the optional `[e2ee]` extra (`pip install 'antigravity-bridge[e2ee]'`, Python 3.12+) and pass `--e2ee` to `run`, `pro exec`, or `smoke-test` to encrypt the full request and response body between `GatewayProxy` and the enclave using NEAR AI's `nearai-inference-sdk>=0.4.0`. Keep it disabled for external partner models (OpenAI/Anthropic/Google) that do not run inside NEAR-hosted TEEs.
- **Two-Layer DLP & Trust-Tier Fallback (v2.0):** Non-TEE `GatewayProxy` and `council` routes support Layer A local secret scanning (`--dlp off|warn|redact|block`, `--strict-dlp`) and opt-in Layer B TEE semantic screening (`--privacy-filter` via `openai/privacy-filter`). `GatewayProxy` enforces strict trust-tier fallback: TEE models may never fail over to non-TEE providers.
- **Companion microVM isolation (`nearai-red-sandbox`):** When auditing untrusted repositories or running security experiments with `nearai-uncensored` / `nearai-redteam`, consider running untrusted code inside NEAR AI's standalone [`nearai-red-sandbox`](https://github.com/nearai/nearai-red-sandbox) (disposable Linux microVM for macOS Apple Silicon and Windows, network disabled by default, credentials kept on the host).
- **Proxy diagnostics:** Pass `--debug-proxy` or `--proxy-log <file>` to log secret-redacted request/status/latency JSONL records without capturing API keys, session tokens, or prompt bodies.
- **Multi-peer non-TEE boundary (`colab-hf`, `grok`, `codex`, `claude`, `connect`/`local-model run`):** Google Colab VMs, Grok (xAI), OpenAI/Codex, Anthropic/Claude, and OpenRouter are **not** hardware-attested TEEs. Never send API keys, private credentials, or confidential/regulated code to non-TEE peers — route those to NEAR AI TEE models (`private` profile, `nearai-private` subagent, `council --preset tee-security`, `vision`, `search`, `transcribe`) and use only public, synthetic, or sanitized datasets for Colab shrinking/LoRA runs (`colab finetune-hf --validate-dataset`). For Mode B serving (`connect` / `local-model run`), loopback `http://` and remote `https://` are allowed by default; private RFC1918 / `.local` LAN hosts require explicit `--allow-lan`, and link-local/metadata/multicast addresses are always blocked.
- **Virtual Router trust policy & credential isolation (`v2.2.0`):** `evaluate_router_fallback_allowed()` enforces strict no-downgrade failover (`tee -> tee`, `local -> local|tee` unless explicitly opted in via `allow_local_to_external: true`, `external -> external|tee|local`, `unknown` fails closed). Router compilation binds credentials to trusted preset origins (`TRUSTED_PRESET_ORIGINS`), rejects literal `"api_key"` fields in profile JSON, scrubs all upstream credential env vars plus `NEAR_AI_KEY` from spawned child processes, and enforces per-session `SpendFuse` limits (`--max-spend-usd`, single `GatewayProxy` session scope).
- **Symlink-safe file writes (`fs_safe.py` & `ArtifactSink`):** `safe_atomic_write_text()` and `--out PATH --ack-json` create same-directory `0o600` temp files with atomic `os.replace`, recognize macOS OS-level symlinks (`/tmp`, `/var`, `/etc`), and strictly reject user-created symlink directories, symlink destinations, non-regular files, and `..` / `allowed_root` escapes.
- **Opt-in root-jailed `semantic_search` MCP tool (`v2.2.0`):** Enabled only via `mcp-serve --enable-swarm-tools --search-root <DIR>`. Opens `.agy_search_index.sqlite` read-only (`?mode=ro`), rejects symlink/oversized DBs (`> 50 MiB`) and `> 10,000` chunk counts before calling any remote API, and caps returned output at `<= 32 KiB`. **Data flow note:** while the SQLite index stays local, the **query text** is transmitted to the remote NEAR AI TEE embedding endpoint.

## Incident response

If a credential or sensitive prompt may have reached an unintended provider:

1. Stop active agent sessions and disable private-profile launches.
2. Revoke and rotate `NEAR_AI_KEY` immediately; do not paste the old value into diagnostics.
3. Review shell history, process listings, CI logs, local caches, generated launchers, and Antigravity settings for exposure. Remove only after preserving the minimum non-sensitive incident timeline required by policy.
4. Record the approximate request time, selected model, provider class, request/model correlation identifiers, and sanitized error/evidence summaries. Do not retain raw prompt, response, JWT, quote, certificate, or key material.
5. Check gateway/account audit information through authorized NEAR AI support channels.
6. Keep private routing disabled until the exposure scope is understood and the verification contract is independently reviewable.

Re-enable private routing only after: the credential is rotated; affected caches/logs are reviewed; the selected provider/model is confirmed; fresh evidence is collected; and an authorized reviewer accepts the residual risk. `attest-route-check` should be treated as a gate, not as proof that the remote TEE is authentic.

## Evidence retention

Retain sanitized summaries only: endpoint, timestamp, model/provider identifiers, correlation identifiers, boolean check results, status codes, and short redacted diagnostics. Apply the project's retention policy and securely delete temporary evidence. Never commit raw live gateway output.

## Local artifact retention & disclosure

Derivative local artifacts (`.agy_search_index.sqlite` raw code chunks, `usage_ledger.jsonl`, opt-in proxy debug logs, `ArtifactSink` reports / `ack.py` tiny-acks containing `path`/`worktree` metadata, catalog caches, `ui_state.json`, and `colab_leases.json`) follow the exclusions, permissions, disclosure caveats, and deletion procedures in [`docs/ARTIFACT_RETENTION_POLICY.md`](docs/ARTIFACT_RETENTION_POLICY.md).

## Verification contract blockers

Independent verification still requires authoritative answers for:

- TDX and NVIDIA quote verifier implementations, trust roots, collateral, revocation, and policy.
- ITA issuer, audience, claims, clock-skew/expiry, JWKS rotation, and policy semantics.
- Gateway/provider signing-key registry, roots, rotation, revocation, and provider mapping.
- Canonical request/response bytes, hash algorithms, streaming/tool-call handling, and Unicode/JSON normalization.

Standalone hardware-token verifiers shipped in `[verifiers]` (optional extra, zero core deps):

- **GCP Confidential Space (H100) (`agy-bridge attest gcp-cs`):** Verifies `confidentialcomputing.googleapis.com` `RS256` OIDC/EAT JWTs against allowlisted Google JWKS, `eat_nonce`, `aud`, `exp`/`nbf`, `hwmodel`, `dbgstat == "disabled-since-boot"`, `secboot`, pinned `submods.container.image_digest`, `submods.nvidia_gpu.cc_mode == "ON"`, and GPU `hwmodel` (`GCP_NVIDIA_H100` by default). **Scope limit:** verifies workload identity and CPU/GPU TEE state only — not per-invocation inference receipts unless the workload itself signs request/response hashes.
- **Caller-pinned Intel Trust Authority JWT (`agy-bridge attest ita`, `--ita-policy-id`) & TDX pins (`--pin-mr-td`/`--pin-mr-config-id`/`--pin-rt-mr3`):** Verifies `PS384`/`RS256` tokens from allowlisted `portal[.eu].trustauthority.intel.com/certs` JWKS against caller-supplied policy IDs and optional 48-byte TDX measurement pins. Keeps NEAR AI `overall: unverified` while end-to-end chained model-to-Gateway proof and vendor-published production `ITA_POLICY_IDS` remain open upstream.

See [`docs/gateway-capability-matrix.md`](docs/gateway-capability-matrix.md) and [`docs/verification-contract-questions.md`](docs/verification-contract-questions.md).

## Reporting a vulnerability

If you discover a security vulnerability in this repository (for example, credential leakage, loopback proxy bypass, shell injection, or cryptographic verification bypass), please report it privately rather than opening a public issue:

- Use **GitHub Private Vulnerability Reporting** under this repository's **Security → Advisories → Report a vulnerability** tab.
- Include reproduction steps, affected files/versions, and sanitized diagnostics only. Do **not** include live API keys, JWTs, private keys, or confidential prompts.

## Useful commands

```bash
./bin/nearai-private-check
./nearai_agy.py attest-evidence --verify-crypto
./nearai_agy.py attest-route-check Qwen/Qwen3.8-27B
./nearai_agy.py list --tee-only
pytest -q
```

The first command collects evidence only. The second intentionally fails closed when authoritative verification is unavailable.

## Assistant UI security

The host uses `visibility: ["app"]` as a presentation hint only. The server treats callers as untrusted and validates every call independently. Model listings expose public catalog metadata only. Local credential-presence labels cannot establish remote authentication, entitlement, balance or successful inference. Responses exclude credentials, environment variables, raw probe output and ledger paths.

Only explicit **Attach** shares validated preferences through `updateModelContext`. The pane never calls `sendMessage`. Check the context pill after edits. A saved or attached DLP preference expresses intent. Enforcement depends on the actual execution path.

Quota refresh and gateway/default attestation preflight require explicit action. Evidence retrieval and optional cryptographic checks do not verify each selected model or prove individual request execution.

Treat `--ui-html` and `AGY_BRIDGE_UI_HTML` as trusted operator controls. They replace the executable page. Use only reviewed files under your control. The UTF-8 and 10 MiB limits provide no assurance of trust.
