# Local Artifact Retention & Disclosure Policy

This document inventories every local derivative artifact produced by `antigravity-bridge`, what it stores, how it is protected, what may be disclosed to orchestrator contexts or external tools, and how to exclude or delete it.

All paths using `~/.cache/nearai-agy` respect `XDG_CACHE_HOME`; all paths using `~/.config/nearai-agy` respect `XDG_CONFIG_HOME`.

---

## 1. Semantic Search SQLite Index (`search.py`)

- **Default path:** `<project>/.agy_search_index.sqlite`
- **What is stored:** File relative paths, line ranges (`start_line`, `end_line`), content hashes, **raw source chunk text**, and embedding vectors (`embedding_json`).
- **Built-in exclusions:** Automatically skips common VCS/build/cache directories (`.git`, `node_modules`, `.venv`, `__pycache__`, `dist`, `build`, etc.), known secret files (`.env`, `.env.*`, `credentials.json`, `secrets.*`, `id_rsa`, `id_ed25519`, `.netrc`, `service-account*`), and binary/key extensions (`.pem`, `.key`, `.p12`, `.pfx`, `.jks`, `.keystore`, `.sqlite`, `.db`, images, etc.). Additional paths can be excluded with `--exclude <pattern>`.
- **MCP access controls:** When `mcp-serve --enable-swarm-tools --search-root <DIR>` is enabled, the index is opened strictly read-only (`?mode=ro`), symlinks and path traversal outside `--search-root` are rejected, databases `> 50 MiB` or `> 10,000` chunks are refused before network access, and returned payloads are capped at `<= 32 KiB`.
- **Data-flow caveat:** While the SQLite index stays local on disk, search **query text** (and bounded candidate chunks when `use_rerank=true`) is sent to the configured NEAR AI TEE embedding/reranking endpoint.
- **Retention & deletion:** Add `.agy_search_index.sqlite` to `.gitignore`. Remove anytime with:
  ```bash
  rm -f .agy_search_index.sqlite
  ```

## 2. Usage & Spend Ledger (`ledger.py`)

- **Default path:** `~/.cache/nearai-agy/usage_ledger.jsonl`
- **Permissions:** Mode `0o600` (private append helper).
- **What is stored:** Metadata only — timestamp, model ID, peer, caller label, prompt/completion token counts, recorded cost/estimated savings, optional `session_id`, and optional `worktree`/branch label. **No** API keys, tokens, prompts, or responses are recorded.
- **Retention & deletion:** Retain only as long as local spend auditing is needed. Clear completely with:
  ```bash
  agy-bridge ledger --clear
  ```

## 3. Proxy Debug Log (`proxy.py`)

- **Default path:** Disabled unless explicitly opted in via `--debug-proxy` or `--proxy-log <path>`.
- **What is stored:** Secret-redacted request/status/latency JSONL diagnostic records. Excludes API keys, session tokens, and prompt bodies.
- **Caveat:** Redaction is defense-in-depth; treat debug logs as sensitive local diagnostics and never attach raw logs to public issues.
- **Retention & deletion:** Delete the file directly when troubleshooting ends:
  ```bash
  rm -f <proxy-log-path>
  ```

## 4. Direct-Write Reports & Tiny-Ack Receipts (`ArtifactSink` / `ack.py`)

- **Full reports (`--out PATH`):** Written via `ArtifactSink` using same-directory `0o600` temp files and atomic `os.replace`, strictly rejecting symlinks, non-regular files, and `..` / `allowed_root` escapes. Full reports may contain review findings or model output based on the prompt you supplied.
- **Tiny-ack receipts (`--ack-json`):** Bounded (`<= 2048` bytes), secret-redacted scalar metrics plus a short summary.
- **Disclosure caveat:** Tiny-ack receipts intentionally include the local artifact **`path`** and optional **`worktree`/branch label**. Do **not** forward raw tiny-ack payloads into untrusted external contexts if local directory paths or branch names are sensitive.
- **Retention & deletion:** Remove report files once reviewed; store sensitive audit outputs outside synced or public folders.

## 5. Cached Catalogs, Liveness & Benchmark Caches (`catalog.py`)

- **Paths:**
  - `~/.cache/nearai-agy/models.json` (model catalog metadata)
  - `~/.cache/nearai-agy/alive.json` (model ID liveness list)
  - `~/.cache/nearai-agy/probe.json` (on-demand probe status/error cache)
  - `~/.cache/nearai-agy/benchmark_matrix.json` (local benchmark summary cache)
- **What is stored:** Public catalog metadata, pricing/context limits, and redacted probe results. No credentials or prompts.
- **Retention & deletion:** Safe to delete anytime; regenerated on the next online refresh:
  ```bash
  rm -f ~/.cache/nearai-agy/models.json ~/.cache/nearai-agy/alive.json ~/.cache/nearai-agy/probe.json ~/.cache/nearai-agy/benchmark_matrix.json
  ```

## 6. Assistant UI State (`ui_state.json`)

- **Default path:** `~/.config/nearai-agy/ui_state.json`
- **Permissions:** Mode `0o600`, written atomically with compare-and-replace revision checks.
- **What is stored:** Schema version, revision counter, timestamp, and `swarm`/`council` preference defaults (`preset`, `panel`, `tee_only`, `dlp_mode`, `budget_target_usd`). No credentials, prompts, or usage history.
- **Disclosure note:** Mobile/CLI plain-text fallback from `open_agy_bridge_assistant` emits only a bounded (`<= 320` char) allowlisted summary (tab, team counts, attestation state, 24h calls/spend, advisory target) and excludes paths, worktrees, account IDs, and raw errors.
- **Retention & deletion:** Delete to reset Assistant preferences to defaults:
  ```bash
  rm -f ~/.config/nearai-agy/ui_state.json
  ```

## 7. Advisory Colab Lease State (`peers/colab.py`)

- **Paths:** `~/.cache/nearai-agy/colab_leases.json` and `~/.cache/nearai-agy/colab_leases.lock`
- **What is stored:** Local advisory coordination records (`runtime_id`, `lease_id`, TTL/expiry, optional note, and `owner_token` hash/record). `owner_token` is never printed by `status` or `doctor --swarm`.
- **Retention & deletion:** Release active leases cleanly via `agy-bridge colab lease release`, or remove both files when no local sessions hold leases:
  ```bash
  rm -f ~/.cache/nearai-agy/colab_leases.json ~/.cache/nearai-agy/colab_leases.lock
  ```

---

## General Hygiene Rules

- Never commit `.agy_search_index.sqlite`, `usage_ledger.jsonl`, debug logs, full reports, or raw attestation responses to Git.
- Treat `docs/ARTIFACT_RETENTION_POLICY.md` alongside [`SECURITY.md`](../SECURITY.md) when reviewing incident scope or before sharing diagnostic bundles.
