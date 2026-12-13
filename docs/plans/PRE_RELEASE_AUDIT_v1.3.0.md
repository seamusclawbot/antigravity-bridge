# Pre-Release Audit Report & Remediation Plan (`nearai-antigravity` v1.3.0)

**Baseline Audited:** `main` @ `09318b5` (`v1.3.0`), `106/106` offline tests passing, `py_compile` clean, `doctor` green.  
**Audit Method:** Full-codebase chunked review using NEAR AI skills (`nearai-redteam` via `Qwen/Qwen3.8-27B-abliterated` TEE, `nearai-audit` / `nearai-review` via `anthropic/claude-haiku-5-5` & `openai/gpt-6-luna`), plus live runtime observation and **manual source verification** of every reported issue to eliminate false positives (e.g., `plan_slots` tier-reservation semantics and `local-model run` `NEAR_AI_KEY` stripping were verified as working as intended and excluded).

> [!NOTE]
> **Status:** Both the **NEAR AI** audit pass and the independent **Grok (`grok-4.7`) Peer 3** second-opinion pass are **complete and manually verified against source code** (2026-12-13). All newly verified Grok findings have been deduplicated and merged into the unified `v1.3.1` remediation plan (Phases A–D) below. Ready to execute `v1.3.1` hardening.
>
> **Frontier Model Note:** The NEAR AI pass used ultra-low-cost routes (`Qwen/Qwen3.8-27B-abliterated`, `anthropic/claude-haiku-5-5`, and `openai/gpt-6-luna`) because `openai/gpt-6.2-sol` returned HTTP 402 (`Credit limit exceeded`). The Grok Peer 3 pass ran blind across 9 sanitized public-code chunks (`<=93 KB` each, `--tools ""`, `--no-memory`, `--disable-web-search`, zero local secrets/configs) on **`grok-4.7`** via official `grok 1.0.112` OAuth login.

---

## Executive Summary

| Severity | Count | Key Themes |
| :--- | :---: | :--- |
| **Critical** | **0** | No hardcoded secrets, RCE in local CLI, or direct credential exfiltration found. |
| **High** | **12** | Blocking stdin hang in `nearai-agent-runner`, TarSlip/ZipSlip in Colab script generators, unguarded `shutil.rmtree` in plugin uninstallers, `settings.json` data loss on parse error, TEE bypass in `attestation_required` profiles, self-signed trust-anchor acceptance in signature/OHTTP verifiers, separate-connection TLS SPKI check, dead `cloudflared` tunnel burning GPU credits, shell substitution in `local_commands`, `grok-live` auto-exec on untrusted web output. |
| **Medium** | **19** | `GatewayProxy` slow-header DoS & E2EE stream deadline gaps, `pro exec` truncated-stream false-success & unbounded SSE line read, `colab_hf` `MAX_SEQ_LEN` dropped from `SFTTrainer`, blocking `readline()` in `cloudflared` startup, JSON-escaped secret bypass in SFT dataset scanner, `verifiers/nvidia.py` missing `secboot`/`dbgstat` fail-open, `verifiers/tdx.py` nonce-free verification & unbounded inputs, `grok_peer` false `ready` state, `benchmark` `--offline`/latency/zero-cost bugs, `sync_custom_models` hidden protobuf failures. |
| **Low / Hygiene** | **14** | `pro setup` ignoring missing `--force`, `smoke-test` `vNone` display, CI Python 3.9 vs `pyproject.toml` mismatch, `tools/*.py` not compiled in CI, broken doc links, untracked diagnostic report in repo root. |

---

## Verified Findings (NEAR AI Pass)

### High Severity (12)

#### H1. `nearai-agent-runner` / `cmd_pro_exec` hangs indefinitely in non-TTY runners
- **Location:** [`nearai_agy.py#L6396-L6407`](../../nearai_agy.py#L6396-L6407)
- **Issue:** `_assemble_pro_exec_prompt()` unconditionally calls blocking `sys.stdin.read()` whenever `not sys.stdin.isatty()`, even when `--prompt` and/or `--file` are already provided. In agent tool runners, CI jobs, IDE tasks, or cron where stdin is an open non-TTY pipe, the command hangs forever unless the caller manually appends `< /dev/null`. *(Reproduced live during this audit.)*
- **Fix:** When `--prompt` or `--file` is supplied, only read stdin if data is immediately available (e.g., `select.select([sys.stdin], [], [], 0)` on POSIX or an explicit `--stdin` / `-` flag), or when neither `--prompt` nor `--file` is supplied.

#### H2. `attestation_required` profiles can silently launch non-TEE models
- **Location:** [`nearai_agy.py#L3485-L3495`](../../nearai_agy.py#L3485-L3495), [`nearai_agy.py#L3535-L3542`](../../nearai_agy.py#L3535-L3542)
- **Issue:** `resolve_profile_models()` appends `include` models directly from the unfiltered `by_id` catalog map and accepts `tiers` (`pro`, `flash`, `flash_lite`) without checking `tee_only` / TEE metadata. A profile with `attestation_required: true` can therefore include non-TEE models in its launcher.
- **Fix:** When `attestation_required` or `tee_only` is set, validate every resolved `include` model and tier model against TEE trust metadata and fail closed if any non-TEE model is present.

#### H3. `sync_custom_models()` silently wipes `settings.json` on parse/read error
- **Location:** [`nearai_agy.py#L1838-L1846`](../../nearai_agy.py#L1838-L1846)
- **Issue:** If `~/.gemini/antigravity-cli/settings.json` exists but fails `json.load()` (e.g., trailing comma or transient read error), `except Exception: settings = {}` silently discards the user's entire existing Antigravity configuration (`model`, `toolPermission`, `trustedWorkspaces`, etc.) and overwrites the file.
- **Fix:** Only initialize `{}` when `FileNotFoundError` occurs. On read or JSON decode errors, abort without writing and report the parse error.

#### H4. Unguarded `shutil.rmtree()` in `colab-hf` and `grok` plugin uninstallers
- **Location:** [`colab_hf.py#L2311-L2324`](../../colab_hf.py#L2311-L2324), [`grok_peer.py#L429-L442`](../../grok_peer.py#L429-L442)
- **Issue:** Both `uninstall_colab_plugin()` and `uninstall_grok_plugin()` pass `--path` directly to `shutil.rmtree(dest)` with zero ownership verification or symlink protection. Running `colab uninstall --path ~/Documents` or `grok uninstall --path .` recursively deletes user data.
- **Fix:** Reject symlinks (`dest.is_symlink()`), require `dest/plugin.json` to exist and match the expected plugin `"name"` (`"colab-hf"` / `"grok"`), and delete only installer-owned files plus empty parent directories.

#### H5. `pro setup` follows symlinks inside the plugin install tree
- **Location:** [`nearai_agy.py#L5763-L5810`](../../nearai_agy.py#L5763-L5810)
- **Issue:** `cmd_pro_setup()` writes generated plugin files into `target_dir/{agents,rules,skills,bin}` without checking whether `target_dir` or subdirectories are symlinks pointing outside the install tree.
- **Fix:** Reject symlinked install directories/subdirectories and verify each resolved write path stays beneath `target_dir.resolve()`.

#### H6. TarSlip / ZipSlip in Colab `llama.cpp` archive extraction (two places)
- **Location:** [`colab_hf.py#L1209-L1214`](../../colab_hf.py#L1209-L1214), [`colab_hf.py#L2904-L2905`](../../colab_hf.py#L2904-L2905)
- **Issue:** Generated Colab scripts call unfiltered `tarfile.extractall()` and `zipfile.ZipFile.extractall()` on downloaded GitHub release archives without `filter="data"` or member-path containment checks, allowing path-traversal writes (`../../...`) on compromised archives.
- **Fix:** Validate every tar/zip member's resolved path against the destination directory (and reject symlinks/hardlinks/device files) before extracting.

#### H7. Shell command substitution in `colab shrink-hf` `local_commands`
- **Location:** [`colab_hf.py#L1394-L1406`](../../colab_hf.py#L1394-L1406)
- **Issue:** `EVAL_PROMPT` is interpolated into copy-paste shell commands using `json.dumps(EVAL_PROMPT)` (double quotes), which still expands `$(...)`, backticks, and `$VAR` in POSIX shells.
- **Fix:** Use `shlex.quote(EVAL_PROMPT)` for all shell command strings in `local_commands` (and `shlex.quote(model_id)` in [`colab_hf.py#L3168`](../../colab_hf.py#L3168)).

#### H8. Dead `cloudflared` tunnel goes undetected in `colab serve`, silently burning GPU credits
- **Location:** [`colab_hf.py#L3104-L3108`](../../colab_hf.py#L3104-L3108)
- **Issue:** The keep-alive loop only checks `procs[0].poll()` (the LLM backend) and ignores `procs[1]` (`cloudflared`). If the tunnel crashes, the Colab GPU runtime stays alive for the full `MAX_MINUTES` while completely unreachable.
- **Fix:** Poll every process in `procs` (`backend` and `tunnel`) and fail fast + tear down cleanly if either exits unexpectedly.

#### H9. `verifiers/signatures.py` reports `verified: True` without authenticating the signer
- **Location:** [`verifiers/signatures.py#L123-L147`](../../verifiers/signatures.py#L123-L147)
- **Issue:** When `gateway_attestation is None` (gateway mode) or `model_attestations is None` (provider mode), `verify_response_signature()` skips signer-to-attestation matching and verifies the signature against the self-declared `signing_address` from the response payload, returning `verified: True`.
- **Fix:** Require an independently verified attestation anchor to return `verified: True`; when omitted, fail closed (`verified: False`, `status: "unverified_signer"` or `"unavailable"`).

#### H10. TLS SPKI in `attestation_evidence.py` is probed on a separate connection (and skipped when pinned)
- **Location:** [`attestation_evidence.py#L90-L112`](../../attestation_evidence.py#L90-L112), [`attestation_evidence.py#L646-L670`](../../attestation_evidence.py#L646-L670)
- **Issue:** `_extract_peer_spki_sha256()` opens a separate TLS connection from the HTTP attestation fetch (vulnerable to load-balancer/DNS split). Moreover, when `expected_tls_spki_sha256` is supplied, the code treats the expected pin as the observed SPKI without probing the live peer at all.
- **Fix:** Extract the peer certificate SPKI from the same TLS socket used for the HTTP request (or, at minimum, always probe the live peer and compare `live_spki == expected_tls_spki_sha256 == report_spki` using `hmac.compare_digest`).

#### H11. `grok-live` agent has `commandExecutionPolicy: auto` + write/exec tools on untrusted X/web content
- **Location:** [`grok_peer.py#L322-L343`](../../grok_peer.py#L322-L343)
- **Issue:** `grok-live` is configured with `commandExecutionPolicy: auto` and write/exec tools (`write_to_file`, `replace_file_content`, `run_command`) while ingesting untrusted live X/web content, creating an indirect prompt-injection risk.
- **Fix:** Restrict `grok-live` to read-only codebase tools + explicit prompt-injection guardrails (treating all Grok/X/web output as untrusted data) and avoid granting file-write tools.

#### H12. `anthropic/*` streaming in `cmd_pro_exec` fails on longer outputs with empty content (`finish_reason=length`)
- **Location:** [`nearai_agy.py#L6480-L6745`](../../nearai_agy.py#L6480-L6745)
- **Issue:** Observed live on both `anthropic/claude-sonnet-5-5` and `anthropic/claude-haiku-5-5`: `nearai-agent-runner` with default streaming (and `--no-stream` at `--max-tokens 8192` on larger inputs) returns `empty content (finish_reason=length, reasoning_chars=0)` when Anthropic extended thinking consumes the token budget or streams thinking blocks in a format not captured by `reasoning_content`.
- **Fix:** Inspect raw SSE/JSON response payloads from NEAR AI's `anthropic/*` route, capture Anthropic thinking/content blocks cleanly, and ensure sensible default `max_tokens` / clear diagnostics when `finish_reason == "length"`.

---

### Medium Severity (19)

#### Security & Cryptography
- **M1. `verify_ohttp_signature()` reports `verified` with self-provided key when `gateway_attestation` is absent** ([`attestation_evidence.py#L145-L170`](../../attestation_evidence.py#L145-L170)) — Require anchored gateway attestation or return `self_consistent_unverified`.
- **M2. `verifiers/nvidia.py` accepts per-GPU JWTs with missing `secboot` or `dbgstat` claims** ([`verifiers/nvidia.py#L175-L182`](../../verifiers/nvidia.py#L175-L182)) — Fail closed unless `secboot is True` and `dbgstat == "disabled"`.
- **M3. `verifiers/tdx.py` allows nonce-free replay (`nonce=None`) as `verified: True` and has unbounded quote/event-log parsing** ([`verifiers/tdx.py#L39-L55`](../../verifiers/tdx.py#L39-L55), [`#L151-L159`](../../verifiers/tdx.py#L151-L159), [`#L226-L244`](../../verifiers/tdx.py#L226-L244)) — Cap quote/event-log sizes and distinguish non-fresh quote validation from nonce-bound `verified: True`.
- **M4. HTTPS SSRF & DNS-rebinding gap in `_validate_gateway_url` and `_validate_evidence_gateway`** ([`nearai_agy.py#L497-L566`](../../nearai_agy.py#L497-L566), [`attestation_evidence.py#L62-L76`](../../attestation_evidence.py#L62-L76)) — Private RFC1918/ULA restrictions apply only to `http://`, allowing `https://10.x.x.x` or DNS-rebound private IPs to receive `Authorization: Bearer` headers. Enforce private-IP checks on HTTPS unless `--allow-lan` is explicitly set.
- **M5. `GatewayProxy` slow-header client DoS & E2EE stream deadline gap** ([`nearai_agy.py#L2075-L2140`](../../nearai_agy.py#L2075-L2140), [`#L2482-L2550`](../../nearai_agy.py#L2482-L2550)) — 64 unauthenticated slow-drip connections can exhaust `_BoundedThreadingHTTPServer` because socket timeout is inactivity-only; E2EE chunk iteration lacks an absolute deadline in error/non-SSE loops.
- **M6. JSON-escaped secrets & missing key prefixes bypass `validate_sft_dataset()`** ([`colab_hf.py#L692-L699`](../../colab_hf.py#L692-L699), [`#L953-L965`](../../colab_hf.py#L953-L965)) — Secret regexes run on raw JSONL text before `json.loads()`, so `sk-\u0041...` bypasses scanning; also misses `sk_live_` (Stripe) and `AIza` (Google API) patterns. Scan both raw text and parsed JSON strings.
- **M7. `colab_hf.py` `.bak` symlink overwrite & unlocked read-modify-write on `mcp_config.json`** ([`colab_hf.py#L1783-L1785`](../../colab_hf.py#L1783-L1785), [`#L1895-L1969`](../../colab_hf.py#L1895-L1969)) — `shutil.copy2` follows a pre-existing `.bak` symlink; concurrent updates can clobber `mcp_config.json`. Write backups atomically via temp-file + `os.replace` and add advisory file locking (`fcntl.flock`).
- **M8. `colab serve` bearer token in CLI argv (`--api-key`) & unpinned `cloudflared` / `llama.cpp` binaries without checksums** ([`colab_hf.py#L2903`](../../colab_hf.py#L2903), [`#L2970-L2972`](../../colab_hf.py#L2970-L2972), [`#L3043-L3060`](../../colab_hf.py#L3043-L3060)) — Pass `LLAMA_API_KEY` / `VLLM_API_KEY` via environment where supported, and pin/verify `cloudflared` version & SHA-256 (or document supply-chain trust model clearly).
- **M9. `grok_peer.py` reports `ready` without checking authentication & executes PATH-resolved `xai`/`grok` binaries** ([`grok_peer.py#L36`](../../grok_peer.py#L36), [`#L219-L239`](../../grok_peer.py#L219-L239)) — Separate `installed` vs `authenticated` status; avoid generic `xai` binary probing and skip group/world-writable binaries. Also update `grok-second-opinion` skill `curl` example to avoid exposing `XAI_API_KEY` in argv / unquoted `-d '...'` ([`#L374-L377`](../../grok_peer.py#L374-L377)).

#### Correctness & Reliability
- **M10. `colab finetune-hf` validates `MAX_SEQ_LEN` but never passes it to `SFTTrainer`** ([`colab_hf.py#L1624-L1629`](../../colab_hf.py#L1624-L1629)) — Silently falls back to TRL's default (1024), truncating longer training sequences.
- **M11. `colab serve` `start_cloudflared()` uses blocking `proc.stdout.readline()`** ([`colab_hf.py#L2983-L2993`](../../colab_hf.py#L2983-L2993)) — Defeats the 45s startup deadline if `cloudflared` stalls without emitting a newline. Use `select.select` with a 1s poll interval.
- **M12. `cmd_pro_exec` accepts truncated / non-`[DONE]` streams as success & uses unbounded line reads** ([`nearai_agy.py#L6593-L6624`](../../nearai_agy.py#L6593-L6624), [`#L6687-L6741`](../../nearai_agy.py#L6687-L6741)) — Partial responses hitting timeout/byte-limit or premature EOF return exit code 0; `for line in resp` can buffer an unbounded line without newlines. Same unbounded line-read / truncation-passes-as-OK issue in `cmd_smoke_test` ([`#L4886-L4901`](../../nearai_agy.py#L4886-L4901)).
- **M13. `sync_custom_models` swallows `sync_jetski_state` failures & protobuf validation is overly permissive** ([`nearai_agy.py#L1887-L1889`](../../nearai_agy.py#L1887-L1889), [`#L1977-L1990`](../../nearai_agy.py#L1977-L1990), [`#L1601-L1602`](../../nearai_agy.py#L1601-L1602)) — Failed protobuf sync still reports success; unreadable existing `jetski_state.pbtxt` skips state validation; missing `max_tokens`/`max_output_tokens` in protobuf default to positive values during validation.
- **M14. `pro benchmark` bugs: `--offline` still hits network, failed tasks deflate average latency, invalid `--tasks`/`--models` silently succeed with `0/0`, missing catalog pricing reports `$0.00`** ([`nearai_agy.py#L6924-L7053`](../../nearai_agy.py#L6924-L7053)).
- **M15. `resolve_profile_models` silently disables `drop_probe_failures` if probing raises `SystemExit` with no cache** ([`nearai_agy.py#L3511-L3519`](../../nearai_agy.py#L3511-L3519)).
- **M16. `sync-settings` misses `select.include` in profiles** ([`nearai_agy.py#L4316-L4323`](../../nearai_agy.py#L4316-L4323)) and `pick_numbered` ignores `--preselect-all` ([`#L3123-L3124`](../../nearai_agy.py#L3123-L3124)).
- **M17. `pro uninstall` on a workspace/custom path deletes shared launchers in `LAUNCHER_DIR`** ([`nearai_agy.py#L5949-L5955`](../../nearai_agy.py#L5949-L5955)), potentially breaking a still-installed global plugin.
- **M18. `--isolated` reuses the same deterministic user-data directory per profile** ([`nearai_agy.py#L2867-L2873`](../../nearai_agy.py#L2867-L2873), [`#L3963-L3969`](../../nearai_agy.py#L3963-L3969)) — Launching two isolated `local-model` or same-profile GUI windows collides on the same Electron instance.
- **M19. `colab fit` KV-cache fallback (`0.08 GiB/B`) can significantly understate memory when dimensions are missing** ([`colab_hf.py#L424-L426`](../../colab_hf.py#L424-L426)) — Use a conservative bound or flag the KV estimate as approximate.

---

### Low Severity & Release Hygiene (14)

1. **`pro setup` overwrites existing install without `--force`** despite printing `(use --force to overwrite)` ([`nearai_agy.py#L5758-L5762`](../../nearai_agy.py#L5758-L5762)).
2. **`GatewayProxy` GET/HEAD `_reject_unexpected_body` checks `.get("Content-Length")` instead of `.get_all("Content-Length")`** ([`nearai_agy.py#L2169-L2173`](../../nearai_agy.py#L2169-L2173)), and proxy debug logs persist up to 300 chars of upstream error bodies ([`#L2406-L2423`](../../nearai_agy.py#L2406-L2423)).
3. **`smoke-test --e2ee` prints `vNone (enabled)`** when `--e2ee-version` is omitted ([`nearai_agy.py#L4832-L4840`](../../nearai_agy.py#L4832-L4840)).
4. **`pro benchmark` ignores `--refresh`**, and `pro recommend` looks up `deepseek-ai/DeepSeek-V4.1-Flash-1017` while benchmark stores `deepseek/deepseek-v4.1-flash-1017` ([`nearai_agy.py#L6937`](../../nearai_agy.py#L6937), [`#L7143`](../../nearai_agy.py#L7143)).
5. **`cmd_build --dry-run` creates output directory before checking `dry_run`** ([`nearai_agy.py#L3338-L3342`](../../nearai_agy.py#L3338-L3342)); `parse_selection` range `1-1000000000` can OOM ([`#L3097-L3099`](../../nearai_agy.py#L3097-L3099)); `pick_numbered` `l` option returns all models when `usable == 0` ([`#L3137`](../../nearai_agy.py#L3137)).
6. **`load_config` only warns on world-readable permissions** and `_append_private_line` ignores `fchmod` failure ([`nearai_agy.py#L465-L475`](../../nearai_agy.py#L465-L475), [`#L600-L605`](../../nearai_agy.py#L600-L605)).
7. **`colab status` crashes (`AttributeError`) on non-dict `mcpServers["colab-mcp"]` entry** ([`colab_hf.py#L2464-L2467`](../../colab_hf.py#L2464-L2467)); `colab serve` double `_cleanup()` on SIGTERM during `finally` ([`#L3020-L3021`](../../colab_hf.py#L3020-L3021), [`#L3110-L3111`](../../colab_hf.py#L3110-L3111)).
8. **`attestation_evidence.py` error redaction misses `?password=` query params** ([`#L180-L188`](../../attestation_evidence.py#L180-L188)), and `validate_ita_metadata` ignores non-dict `models` entries + empty nonce ([`#L444-L450`](../../attestation_evidence.py#L444-L450)).
9. **`render_subagent_md` interpolates subagent `name` directly into YAML frontmatter** without identifier validation ([`nearai_agy.py#L5258-L5261`](../../nearai_agy.py#L5258-L5261)).
10. **`tools/mock_gateway.py` crashes on non-object JSON** (`[]`, `null`) and does not tighten existing `MOCKLOG` permissions ([`tools/mock_gateway.py#L25-L28`](../../tools/mock_gateway.py#L25-L28), [`#L67-L70`](../../tools/mock_gateway.py#L67-L70)).
11. **`pyproject.toml` vs CI Python 3.9 mismatch:** [`pyproject.toml#L11`](../../pyproject.toml#L11) declares `requires-python = ">=3.9"` while [`.github/workflows/ci.yml#L19`](../../.github/workflows/ci.yml#L19) tests `3.10–3.13` only, and CI does not compile `tools/*.py`.
12. **Broken local doc links:** `ResumeWork.md` links to `VIDEO_SCRIPT.md` (moved to `docs/VIDEO_SCRIPT.md`), `legacy/HANDOFF.md`, and `legacy/RemediationPlanForNonWorkingModels.md`, and still says `v1.2.1` in its File Map; `docs/plans/COLAB_HF_MULTI_PEER_PLAN.md` has relative links to `../../OutageManagement/README.md`.
13. **Untracked scratch file in repo root:** `NEARAI_RUNNER_DIAGNOSTICS_2026-12-05.md` is untracked in the repository root and should be removed or archived before release.
14. **Protobuf TextFormat edge cases:** `_unescape_pb` and `_parse_entry_tokens` don't handle hex/octal escapes or hex/signed integer literals ([`nearai_agy.py#L1518-L1532`](../../nearai_agy.py#L1518-L1532)).

---

## Grok (`grok-4.7`) Second-Opinion Audit Findings (Verified & Deduplicated)

**Audit Method:** Blind 9-chunk review across all 13,609 lines of tracked public Python source (`attestation_evidence.py`, `verifiers/*.py`, `colab_hf.py`, `grok_peer.py`, `nearai_agy.py`, `tools/*.py`) via official `grok 1.0.112` OAuth (`grok-4.7`, `--tools ""`, `--no-memory`, `--disable-web-search`, `--max-turns 1`).  
**Corroboration:** Independently confirmed **27** of the NEAR AI findings (including H2, H3, H4, H6, H7, H8, H9, H10, H11, M1–M4, M6–M14, M17, L1, L3–L5, L10) and upgraded **L3** (`smoke-test --e2ee` actually crashes with `TypeError` on `"v%d" % None` rather than merely printing `vNone`).  
**False Positives Filtered Out (2):** `colab_hf.py:1661-1672` (`len(records)` is inside doubled `{{ ... }}` dict braces, not single f-string braces) and `nearai_agy.py:1318-1357` (`plan_slots` tier-reservation semantics intentionally match `agy`'s binary behavior).

### Newly Verified Critical / High Findings from Grok (`+12`)

- **G-C1 (Critical). TDX `verified: True` does not pin caller reference measurements, and collector self-pins to untrusted server report** ([`verifiers/tdx.py#L221-L251`](../../verifiers/tdx.py#L221-L251), [`attestation_evidence.py#L567-L605`](../../attestation_evidence.py#L567-L605)) — `verify_tdx_quote()` returns `verified: True` when `app_compose`/`event_log` are omitted and does not return `mr_td`/`mr_config_id`/`rt_mr3`; `_verify_collected_crypto()` feeds `gw["info"]["app_compose"]` and `gw["event_log"]` from the same untrusted server JSON into the verifier. Return measurement registers on every result, keep server-supplied compose as an untrusted exhibit, and support/require caller-pinned reference measurements for strict workload verification.
- **G-H1 (High). `verify_chat_completion()` does not gate the `/chat/completions` POST on preflight attestation** ([`attestation_evidence.py#L724-L760`](../../attestation_evidence.py#L724-L760)) — Always sends `Authorization: Bearer <api_key>` and the user prompt even when `collect_evidence()` fails or nonce/TLS/quote verification fails; also hardcodes top-level `status: "unverified"` at `#L814`. Abort before sending the chat request when preflight validation/crypto fails, and derive top-level `status` from actual verification results.
- **G-H2 (High). `GatewayProxy --e2ee` silently falls back to plaintext on non-allowlisted paths** ([`nearai_agy.py#L2123-L2135`](../../nearai_agy.py#L2123-L2135), [`#L2337-L2345`](../../nearai_agy.py#L2337-L2345)) — When `e2ee_transport` is active, any POST path not matching the raw `endswith` list (or different casing/trailing segment) falls through to plaintext `urllib` with `Authorization: Bearer <upstream_key>`. Fail closed (`403`/`502`) when E2EE is enabled and a request with a body cannot be encrypted.
- **G-H3 (High). `E2EETransport` accepts cleartext `http://` `base_url` and unvalidated `send()` URLs** ([`verifiers/e2ee.py#L71-L88`](../../verifiers/e2ee.py#L71-L88), [`#L124-L162`](../../verifiers/e2ee.py#L124-L162)) — Validate `base_url` and every `send()` URL against the same HTTPS/no-userinfo policy, require `send()` origin to match `base_url`, and enforce normalized `supports_e2ee_path()` inside `send()`.
- **G-H4 (High). `pick_curses()` crashes immediately on open (`UnboundLocalError` on `chosen`)** ([`nearai_agy.py#L3145`](../../nearai_agy.py#L3145), [`#L3193`](../../nearai_agy.py#L3193), [`#L3262-L3265`](../../nearai_agy.py#L3262-L3265)) — `_run()` assigns `chosen = ...` on `a`/`n` without `nonlocal chosen`, causing interactive `cmd_pick` to crash on first paint. Mutate `chosen` in place or declare `nonlocal chosen`.
- **G-H5 (High). `--isolated` `isolated_user_data_dir()` allows `..` path traversal into `CONFIG_DIR` & dotted stem collisions** ([`nearai_agy.py#L2820-L2823`](../../nearai_agy.py#L2820-L2823), [`#L2861-L2873`](../../nearai_agy.py#L2861-L2873)) — `Path("..").stem == ".."` survives the regex sanitizer, normalizing `CONFIG_DIR/<target>-profiles/..` directly to `CONFIG_DIR` (exposing API key/config to Electron); `team.a`/`team.b` also collide on stem `team`. Reject `.`/`..`, stop using `.stem`, and verify the resolved path stays inside `CONFIG_DIR/<target>-profiles`.
- **G-H6 (High). `GatewayProxy` leaks upstream sockets on `HTTPError` (hot 400 `reasoning_effort` retry path)** ([`nearai_agy.py#L2397-L2436`](../../nearai_agy.py#L2397-L2436)) — `urllib.error.HTTPError` is never closed (`exc.close()`), leaking file descriptors under repeated 400 retries. Wrap `exc` with `try ... finally: exc.close()`.
- **G-H7 (High). `_append_private_line()` double-closes `fd` on non-regular files** ([`nearai_agy.py#L457-L473`](../../nearai_agy.py#L457-L473)) — Calls `os.close(fd)` at `#L462` before raising `OSError`, then closes `fd` again in `except BaseException:` at `#L470`. Close `fd` in one place only.
- **G-H8 (High). `_is_blocked_ip_host()` bypassed by IPv4-mapped IPv6 literals (`::ffff:169.254.169.254`) and `load_config()` silently falls back from rejected LAN URLs to public `DEFAULT_GATEWAY`** ([`nearai_agy.py#L497-L506`](../../nearai_agy.py#L497-L506), [`#L614-L618`](../../nearai_agy.py#L614-L618)) — Unwrap `ipv4_mapped`/`sixtofour` in IP checks (and resolve hosts), and abort instead of silently falling back to `DEFAULT_GATEWAY` when a configured gateway URL fails validation.
- **G-H9 (High). `colab serve` never drains `cloudflared` stdout pipe, stalling live tunnels after ~64 KiB** ([`colab_hf.py#L2967-L2997`](../../colab_hf.py#L2967-L2997)) — After matching the `trycloudflare.com` URL, nothing reads `proc.stdout` again; once the pipe buffer fills, `cloudflared` blocks on write and stops forwarding. Redirect `cloudflared` output to a log file (or drain in a daemon thread).
- **G-H10 (High). `colab finetune-hf` interpolates `dataset_path` raw into a Python `"""` docstring & `colab shrink-hf` prepends `.` to `LD_LIBRARY_PATH` for `git`/`cmake`** ([`colab_hf.py#L1469-L1478`](../../colab_hf.py#L1469-L1478), [`#L1120-L1127`](../../colab_hf.py#L1120-L1127)) — Escape/sanitize `dataset_path` before docstring interpolation, and only set `LD_LIBRARY_PATH` when `cmd[0]` is an absolute path under `LLAMA_CPP_DIR`.
- **G-H11 (High). `cmd_attest_evidence` exits `0` on failed validation checks & `_evaluate_attestation_route` treats any truthy `fresh` as eligible** ([`nearai_agy.py#L5074-L5154`](../../nearai_agy.py#L5074-L5154)) — Require `freshness.get("fresh") is True`, non-empty errors -> fail closed, exit `1` when checks/crypto fail, redact `str(exc)`, and don't hardcode `status: unverified` in text output.
- **G-H12 (High). `build_verification_summary()` labels unsigned JSON consistency as `"verified"`** ([`attestation_evidence.py#L521-L536`](../../attestation_evidence.py#L521-L536)) — Reserve `"verified"` for cryptographically verified checks; use `"consistent"` / `"pinned"` for unsigned structural checks.

### Newly Verified Medium Findings from Grok (`+18`)

- **G-M1.** `_fetch_catalog()` overwrites a good cached catalog with `[]` on HTTP 200 error/non-list `data` ([`nearai_agy.py#L746-L755`](../../nearai_agy.py#L746-L755), [`#L834-L853`](../../nearai_agy.py#L834-L853)).
- **G-M2.** `_fetch_privacy_metadata()` omits `Authorization` header, stops paging if `total == 0`, and caches a failed privacy fetch as privacy-complete for the full TTL ([`nearai_agy.py#L715-L734`](../../nearai_agy.py#L715-L734), [`#L811-L820`](../../nearai_agy.py#L811-L820)).
- **G-M3.** `smoke-test --e2ee` without `--e2ee-version` crashes with `TypeError` (`"v%d" % None`), and `e2ee_version_arg in (3, 4)` rejects CLI string `"3"`/`"4"` in both `smoke-test` and `pro exec` ([`nearai_agy.py#L4830-L4840`](../../nearai_agy.py#L4830-L4840), [`#L6471-L6472`](../../nearai_agy.py#L6471-L6472)). *(Upgrades L3.)*
- **G-M4.** `pro benchmark` crashes if any upstream error detail contains `%` (`f"... {safe_detail[:60]}" % tid`) ([`nearai_agy.py#L7028`](../../nearai_agy.py#L7028), [`#L7040`](../../nearai_agy.py#L7040)), and partial runs overwrite the entire benchmark cache non-atomically ([`#L7079-L7093`](../../nearai_agy.py#L7079-L7093)).
- **G-M5.** `pro exec` lets `http.client.IncompleteRead` / `LineTooLong` escape the retry loop as tracebacks, discards plain-text `HTTPError` bodies (breaking `reasoning_effort` retry), ignores `Retry-After` on E2EE retries, and omits `redact_secrets()` on `die()` error text ([`nearai_agy.py#L6528-L6538`](../../nearai_agy.py#L6528-L6538), [`#L6676-L6795`](../../nearai_agy.py#L6676-L6795)).
- **G-M6.** `systems-test --update-cache` writes `bool(None) -> False` for untested tool calls and classifies code `0` as `TRANSIENT` ([`nearai_agy.py#L4605-L4649`](../../nearai_agy.py#L4605-L4649), [`#L4749-L4760`](../../nearai_agy.py#L4749-L4760)); `doctor` marks launchers green `ok` even when catalog failed to load ([`#L4259-L4275`](../../nearai_agy.py#L4259-L4275)).
- **G-M7.** `pro uninstall` uses `shutil.rmtree(..., ignore_errors=True)` and reports success when deletion failed ([`nearai_agy.py#L5949-L5961`](../../nearai_agy.py#L5949-L5961)); `nearai-agent-runner` prefers PATH `nearai-agy` over its pinned `TOOL_PY` ([`#L5640-L5680`](../../nearai_agy.py#L5640-L5680)).
- **G-M8.** `pro add` / `pro list` TEE labeling (`attestation_supported or verifiable` / `"TEE" in content`) disagrees with `--tee` (`provider_trust_class == "tee" and attestable`) ([`nearai_agy.py#L5888-L5889`](../../nearai_agy.py#L5888-L5889), [`#L6025-L6041`](../../nearai_agy.py#L6025-L6041)).
- **G-M9.** Profile `strip_effort` is never passed to `GatewayProxy` or `FORWARDER_TEMPLATE` ([`nearai_agy.py#L3692`](../../nearai_agy.py#L3692), [`#L3799-L3806`](../../nearai_agy.py#L3799-L3806)); `--retry-transient` skips `--validate-tools` revalidation ([`#L1061-L1073`](../../nearai_agy.py#L1061-L1073)); `is_gui_target_running` & `detect_cap` decode subprocess output with strict locale encoding (`UnicodeDecodeError`) ([`#L2800-L2816`](../../nearai_agy.py#L2800-L2816), [`#L2973-L2998`](../../nearai_agy.py#L2973-L2998)).
- **G-M10.** `verifiers/tdx.py` skips `signing_address` length check for unknown `signing_algo` ([`verifiers/tdx.py#L135-L147`](../../verifiers/tdx.py#L135-L147)); `verify_chutes_gpu_evidence()` does not bind to the client nonce ([`verifiers/nvidia.py#L193-L230`](../../verifiers/nvidia.py#L193-L230)); `verifiers/nvidia.py` `jwt.decode` does not handle `aud` claim ([`#L159-L165`](../../verifiers/nvidia.py#L159-L165)).
- **G-M11.** `verifiers/e2ee.py` stream timeout truncates as clean EOF (`(None, None)`), `put_nowait` drops sentinel/error on `QueueFull`, non-SSE `aread()` is unbounded, and `supports_e2ee_path()` is a raw `.endswith` check ([`verifiers/e2ee.py#L52-L55`](../../verifiers/e2ee.py#L52-L55), [`#L167-L231`](../../verifiers/e2ee.py#L167-L231)).
- **G-M12.** `attestation_evidence.py` swallows live SPKI probe failure while keeping `valid: True` ([`#L98-L112`](../../attestation_evidence.py#L98-L112), [`#L341-L343`](../../attestation_evidence.py#L341-L343)), copies untrusted `gpu_verdict` into `verification_summary` ([`#L413-L423`](../../attestation_evidence.py#L413-L423)), and crashes on non-dict `/attestation/report` bodies ([`#L659-L683`](../../attestation_evidence.py#L659-L683), [`#L796-L806`](../../attestation_evidence.py#L796-L806)).
- **G-M13.** `colab shrink-hf` `ensure_llama_cpp(has_cuda)` never uses `has_cuda` (CPU binaries only while passing `-ngl 99`) ([`colab_hf.py#L1196-L1259`](../../colab_hf.py#L1196-L1259)); `colab serve` vLLM drops `--quant auto` / `8bit` ([`#L3062-L3065`](../../colab_hf.py#L3062-L3065)); `colab serve` auto-stop timer starts after downloads & doesn't kill process groups (`os.killpg`) for vLLM grandchildren ([`#L2887`](../../colab_hf.py#L2887), [`#L3003-L3017`](../../colab_hf.py#L3003-L3017)).
- **G-M14.** `colab finetune-hf` `next_gguf_command` is an unquoted shell string while `colab-hf` agent has `commandExecutionPolicy: auto` ([`colab_hf.py#L1652-L1658`](../../colab_hf.py#L1652-L1658), [`#L2048`](../../colab_hf.py#L2048)); `colab_hf.py` report parser `rfind(marker)` can be spoofed by model output ([`#L1695-L1705`](../../colab_hf.py#L1695-L1705)); `colab shrink-hf` tier selection follows caller order instead of fidelity order ([`#L906-L921`](../../colab_hf.py#L906-L921), [`#L1389-L1392`](../../colab_hf.py#L1389-L1392)).
- **G-M15.** `grok_peer.py` `_probe_binary_version` inherits stdin, uses strict locale decoding (`UnicodeDecodeError`), and prints raw ANSI/OSC bytes ([`grok_peer.py#L136-L149`](../../grok_peer.py#L136-L149)); `discover_grok_session_paths` doesn't check `is_dir()` or normalize paths ([`#L181-L190`](../../grok_peer.py#L181-L190)); `plugin.json` is written first instead of last ([`#L413-L418`](../../grok_peer.py#L413-L418)).
- **G-M16.** `tools/check_gateway_openapi.py` follows redirects without checking final URL, checks required terms via substring search on `json.dumps(document)`, and crashes with `KeyError` on malformed contract ([`tools/check_gateway_openapi.py#L15-L24`](../../tools/check_gateway_openapi.py#L15-L24)).
- **G-M17.** `cmd_build` does not enforce `attestation_required` ([`nearai_agy.py#L4070-L4100`](../../nearai_agy.py#L4070-L4100)), `cmd_attest_route_check` / `cmd_attest_evidence` skip `_validate_gateway_url` ([`#L5093-L5111`](../../nearai_agy.py#L5093-L5111)), and `cmd_verify_chat` can exit `0` when `summary["overall"]` is `"unverified"` ([`#L5204-L5209`](../../nearai_agy.py#L5204-L5209)).
- **G-M18.** `pro recommend` keyword scorer matches substrings inside unrelated words (`"ast"` in `"fast"`, `"log"` in `"logic"`) ([`nearai_agy.py#L7101-L7113`](../../nearai_agy.py#L7101-L7113)); `--budget balanced` crashes on non-numeric catalog price ([`#L6329-L6332`](../../nearai_agy.py#L6329-L6332)); `--min-context inf` raises uncaught `OverflowError` ([`#L6182-L6188`](../../nearai_agy.py#L6182-L6188)); `--file` read is unbounded/uncaught `UnicodeDecodeError` ([`#L6388-L6394`](../../nearai_agy.py#L6388-L6394)).

*(Additional Low items from Grok — `parse_signature_response` `rsplit(":", 2)` mismatch, `mock_gateway.py` keep-alive on rejected body, `json.loads("1e309")` non-finite float bypass in proxy, `pro ledger` all-or-nothing JSON parse, `smoke-test` unredacted `tool_err`, `systems-test` missing probe timeout, `colab fit` `num_parameters` plausibility check — are folded into Phase D.)*

---

## Unified Phased Remediation Plan (`v1.3.1`)

### Phase A — Critical Reliability, Crash & Data-Safety Fixes (Immediate Release Blockers)
1. **Fix `cmd_pro_exec` stdin hang (H1), `anthropic/*` streaming/length handling (H12), stream truncation/line-bounds (M12), and `IncompleteRead`/plain-text `HTTPError`/`Retry-After`/redaction (G-M5)** in `nearai_agy.py`.
2. **Fix `pick_curses()` `UnboundLocalError` crash (G-H4)**, **`_append_private_line()` double-close `fd` (G-H7)**, and **`smoke-test --e2ee` `TypeError` crash + string `--e2ee-version` parsing (G-M3 / L3)**.
3. **Fix `sync_custom_models` `settings.json` wipe-on-parse-error (H3)**, propagate `sync_jetski_state` / protobuf validation failures (M13), and fix `_fetch_catalog` empty-overwrite (G-M1) + `_fetch_privacy_metadata` auth/paging/cache bug (G-M2).
4. **Guard all plugin uninstallers & installers (`colab_hf.py`, `grok_peer.py`, `nearai_agy.py`)** against arbitrary `shutil.rmtree`, symlinks, swallowed errors, and shared launcher deletion (H4, H5, M17, G-M7, L1), and fix `--isolated` `..` traversal / dotted-stem collisions (G-H5, M18).
5. **Enforce TEE filtering on `include` and `tiers` for `attestation_required` profiles (H2)**, fail closed on `drop_probe_failures` with no cache (M15), and align `pro add`/`pro list` TEE predicates with `--tee` (G-M8).

### Phase B — Cryptography, Attestation, E2EE & Proxy Hardening
1. **Fail-closed TDX / GPU / Signature / OHTTP verifiers:** Return measurement registers & require/support caller-pinned reference measurements instead of self-pinning server `app_compose`/`event_log` (G-C1); anchor `verifiers/signatures.py` (H9) and `verify_ohttp_signature()` (M1); require `secboot=True` and `dbgstat="disabled"` + `aud` handling + Chutes client-nonce binding in `verifiers/nvidia.py` (M2, G-M10); require nonce, size caps, and strict `signing_algo` allowlist in `verifiers/tdx.py` (M3, G-M10).
2. **Gate `verify_chat_completion()` on preflight attestation (G-H1)**, stop labeling unsigned JSON consistency as `"verified"` (G-H12), bind TLS SPKI to the live peer & request connection + fail closed when SPKI probe fails (H10, G-M12), fix `cmd_attest_evidence`/`_evaluate_attestation_route`/`cmd_verify_chat` exit codes & URL checks (G-H11, G-M17), drop untrusted `gpu_verdict` from summary & guard non-dict `/attestation/report` (G-M12), and fix `?password=` / key-name redaction (L8).
3. **Harden `E2EETransport` & `GatewayProxy`:** Fail closed on non-allowlisted paths when `--e2ee` is enabled (G-H2), validate `E2EETransport` URLs & normalize `supports_e2ee_path()` + fix E2EE stream truncation/queue/size caps (G-H3, G-M11), close `HTTPError` sockets on retry (G-H6), unwrap IPv4-mapped IPv6 in `_is_blocked_ip_host()` & abort instead of falling back from rejected LAN URLs to `DEFAULT_GATEWAY` (G-H8, M4), harden slow-header exhaustion / E2EE deadlines / `1e309` floats / duplicate `Content-Length` / error-body debug logs (M5, L2), and wire profile `strip_effort` (G-M9).

### Phase C — `colab_hf.py` & `grok_peer.py` Hardening
1. **Colab script security & reliability:** Safe tar/zip extraction against TarSlip/ZipSlip (H6), `shlex.quote` in `local_commands` & `next_gguf_command` (H7, G-M14), sanitize `dataset_path` docstring & restrict `LD_LIBRARY_PATH` to `LLAMA_CPP_DIR` (G-H10), drain `cloudflared` output to a log file (G-H9), poll both `backend` and `cloudflared` in keep-alive loop (H8), non-blocking `select` for `cloudflared` startup (M11), `start_new_session=True` + `os.killpg` + re-entrant `_cleanup()` + startup timeout coverage (G-M13, L7), pass `MAX_SEQ_LEN` to `SFTTrainer` (M10), fix `ensure_llama_cpp(has_cuda)` & vLLM quant mapping & fidelity-order tier sorting (G-M13, G-M14).
2. **Colab dataset, parser & MCP hardening:** Scan decoded JSON strings + Stripe/Google key patterns in `validate_sft_dataset()` (M6), harden report marker parsing against model output spoofing (G-M14), symlink-safe atomic `.bak` + `flock` on `mcp_config.json` (M7), handle non-dict `colab-mcp` entry in `colab status` (L7), conservative KV-cache fallback (M19), env-var API key / pinned `cloudflared` (M8).
3. **Grok peer hardening:** Remove write/exec auto-approval from `grok-live` (H11), separate `installed` vs `authenticated` status & harden binary probing (`DEVNULL`, `errors="replace"`, ANSI strip) + `curl` skill snippet + normalize `is_dir()` session paths + write `plugin.json` last (M9, G-M15).

### Phase D — CLI Polish, Tooling, Docs & Regression Tests
1. Fix `pro benchmark` bugs (`--offline`, `%` format crash, atomic cache merge, latency denominator, empty selection, unknown cost, `--refresh`, DeepSeek ID mismatch) (M14, G-M4, L4), `pro recommend` word-boundary scoring & `--budget balanced`/`--min-context inf`/`--file` guards (G-M18), `systems-test --update-cache` & `doctor` empty-catalog status (G-M6), `sync-settings` `select.include` & `pick_numbered` (M16, L5), `is_gui_target_running`/`detect_cap` decoding & `--retry-transient` tool check (G-M9), and `tools/mock_gateway.py` + `tools/check_gateway_openapi.py` (L10, G-M16).
2. Align `pyproject.toml` (`requires-python = ">=3.10"` or add 3.9 to CI) and add `tools/*.py` to CI `py_compile` (L11).
3. Clean up untracked `NEARAI_RUNNER_DIAGNOSTICS_2026-12-05.md` (L13) and broken links in `ResumeWork.md` / docs (L12).
4. Add unit & regression tests for every Phase A–D fix, re-install & validate all 3 plugins (`agy plugin validate --strict`), and run full `pytest`, `py_compile`, and `doctor` verification for **`v1.3.1`**.
