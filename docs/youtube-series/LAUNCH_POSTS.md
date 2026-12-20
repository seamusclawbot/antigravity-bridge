# Antigravity Bridge (`v2.2.0` & `v2.1.0`) — Public Launch & Announcement Posts

> Replace `https://www.youtube.com/playlist?list=PLJzVZZT1DsoQ` and `https://youtu.be/trCqh86R9NE` with the live YouTube URLs after Phase 4 URL sync.  
> All posts preserve the mandatory independence disclaimer and accurate trust-boundary framing.

---

## 0. `v2.2.0` Release Announcement (Draft — Ready for Gate R5)

**Title:** `v2.2.0 — Quotas, Hard Session Spend Caps, Native /swarm Integration & Virtual Router`

```markdown
## Highlights

- **Check All Your Quotas & Put a Hard Spending Cap on Any Session (`Ep 23`):** `agy-bridge quota` probes sanctioned CLIs (`agy`, `colab`, `grok`) with honest `null` failure reporting and reset-aware snapshot diffing. `--max-spend-usd` attaches a reservation-based `Decimal` **`SpendFuse`** to any single `GatewayProxy` session (`run`, `connect`, `local-model run`).
- **Keep Multi-Agent `/swarm` Runs Clean & Collision-Free (`Ep 24`):** Read-only `doctor --swarm`, streaming atomic `--out PATH --ack-json` reports (`<= 2 KiB` redacted ack), advisory local `colab lease` locks, worktree/session ledger attribution (`--by-worktree`, `--session <ID>`), and opt-in `agy-swarm` skill (`pro setup --with-swarm`).
- **Build a Custom Multi-Provider AI Team in One Session (`Ep 25`):** Shipped `kind: "router"` profiles (`swarm-tee`, `swarm-budget`, `swarm-hybrid`) combining private TEE-classified models, free local Ollama (`qwen2.5-coder:7b`), and frontier APIs behind one picker with strict `tee -> tee` trust policy and flat non-recursive failover.
- **Opt-In Extended MCP Surface (`UC12`):** `mcp-serve --enable-swarm-tools --search-root .` adds read-only `quota_status` and root-jailed `semantic_search`.
- **26-Episode Series & 13 Prompt-First Playbooks:** Complete guide at `docs/USE_CASE_MATRIX.md` and https://www.youtube.com/playlist?list=PLJzVZZT1DsoQ.

### Trust & Independence Note
Antigravity Bridge (`agy-bridge`) is an independent, unofficial, MIT-licensed community project not affiliated with, endorsed by, or sponsored by Google LLC or NEAR AI. Hardware TEE attestation remains evidence-only (`overall: unverified` until upstream verification contracts are published); `SpendFuse` is per-`GatewayProxy` session; advisory Colab leases never auto-delete remote VMs.
```

---

## 1. GitHub Release (`v2.1.0`) — *Historical Archive*

**Title:** `v2.1.0 — Living Use-Case Matrix, 12 Playbooks, Colab HF Browser & 23-Episode Video Series`

```markdown
## Highlights

- **12 Prompt-First Use-Case Playbooks (`docs/use-cases/01..12-*.md`) & Living Matrix (`docs/USE_CASE_MATRIX.md`):** Every top-level CLI command, nested subcommand, `connect` preset, profile, plugin, and MCP tool is mapped to concrete plain-English Antigravity prompts, verified in CI by `tests/test_use_case_matrix_coverage.py`.
- **23-Episode YouTube Walkthrough Series (`Ep 00`–`Ep 22`):** Watch the full playlist here: https://www.youtube.com/playlist?list=PLJzVZZT1DsoQ (start with Episode 00: https://youtu.be/trCqh86R9NE).
- **New `agy-bridge colab list-hf` Command:** Stdlib-only Hugging Face Hub `/api/models` catalog browser with `--open-only`, `--sort`, `--author`, `--task`, `--json`, and quick Colab/Mac/edge GPU fit hints.
- **Zero Third-Party Core Dependencies:** Pure Python 3.10+ standard library core (`175+` offline unit tests passing).

### Trust & Independence Note
Antigravity Bridge (`agy-bridge`) is an independent, unofficial, MIT-licensed community project not affiliated with, endorsed by, or sponsored by Google LLC or NEAR AI. Hardware TEE attestation remains evidence-only (`overall: unverified` until upstream verification contracts are published); Google Colab, Grok (xAI), OpenAI/Codex, and Anthropic/Claude are external non-TEE services.
```

---

## 2. NEAR AI Community / Discord

```text
Hey everyone — I just shipped **v2.2.0** of **Antigravity Bridge** (`agy-bridge`), an open-source, stdlib-only Python bridge connecting Google Antigravity (CLI, IDE & Desktop App) to NEAR AI Cloud (plus local LLMs, Colab GPUs, Codex, Claude Code, Grok, and stdio MCP).

What's new in v2.2.0 for NEAR AI users:
• Unified quotas & hard per-session spend cap (`agy-bridge quota` with reset-aware snapshot diffs + `--max-spend-usd` `SpendFuse` per `GatewayProxy` session)
• Native `/swarm` workflow helpers: read-only `doctor --swarm`, streaming atomic `--out PATH --ack-json` reports (`<= 2 KiB` redacted ack), worktree/session ledger attribution (`--by-worktree`, `--session <ID>`), and opt-in `agy-swarm` skill (`pro setup --with-swarm`)
• Virtual Router profiles (`swarm-tee`, `swarm-budget`, `swarm-hybrid`) mixing NEAR AI TEE-classified models, free local Ollama, and frontier APIs behind one picker with strict `tee -> tee` trust policy and flat non-recursive failover
• Opt-in extended MCP tools (`mcp-serve --enable-swarm-tools --search-root .`): `quota_status` and root-jailed read-only `semantic_search`

Also included from v2.x:
• Full catalog discovery & 32-slot profile management (1M-context workhorses, open-weight Qwen/DeepSeek, abliterated security-review variants, and frontier models)
• Hardened loopback proxy with `reasoning_effort` shimming, context-budget sync, and fail-closed `private` profile (evidence-only TDX/NRAS/OHTTP attestation, `overall: unverified` until upstream verification contracts are published) plus opt-in E2EE v4 and private TEE `vision`, `search`, and `transcribe`
• 13 reader-facing Use-Case Playbooks + a 26-episode YouTube walkthrough series (`Ep 00`–`Ep 25`)

Repo (MIT): https://github.com/seamusclawbot/antigravity-bridge
Release v2.2.0: https://github.com/seamusclawbot/antigravity-bridge/releases/tag/v2.2.0
26-Episode Playlist: https://www.youtube.com/playlist?list=PLJzVZZT1DsoQ

(Independent, unofficial community project — not affiliated with Google LLC or NEAR AI.)
```

---

## 3. Show HN / Reddit (`r/LocalLLaMA` / Developer Communities)

**Title:** `Show HN: Antigravity Bridge v2.2 – Quotas, Spend Caps, Multi-Provider Routing & /swarm Tools for Google Antigravity`

```text
I built Antigravity Bridge (`agy-bridge`), an MIT-licensed, zero-dependency Python 3.10+ CLI and loopback gateway proxy that lets you use alternative cloud models, local/LAN OpenAI-compatible servers (Ollama, MLX, LM Studio, llama-server), Google Colab GPUs, and peer CLIs (Codex, Claude Code, Grok) inside Google Antigravity (CLI, IDE, and Desktop App).

Why it exists — three real integration snags it solves automatically:
1. Antigravity caps `AGY_LLM_GATEWAY_MODELS` at 32 entries and silently drops extras (`plan_slots` curates profiles cleanly within cap).
2. Models missing from `settings.json` / `jetski_state.pbtxt` compute a negative compaction budget (`ErrNoMessagesFit`) — the bridge atomically syncs clamped token limits.
3. Antigravity injects `reasoning_effort` for certain routes, triggering HTTP 400 on strict OpenAI-compatible gateways — the local loopback proxy strips/retries dynamically and enforces Two-Layer DLP (local regex/entropy scanning + optional TEE semantic filtering) on non-TEE routes.

New in v2.2.0:
- `agy-bridge quota` & `--max-spend-usd` (`SpendFuse`): probe sanctioned CLIs with honest `null` failure reporting and attach a `Decimal` reservation-based spend cap to any `GatewayProxy` session
- Virtual Router profiles (`swarm-tee`, `swarm-budget`, `swarm-hybrid`): combine private TEE-classified models, free local Ollama, and frontier APIs behind one picker with strict `tee -> tee` trust policy and flat non-recursive failover
- Native `/swarm` helpers: `doctor --swarm`, atomic `--out PATH --ack-json` reports (`<= 2 KiB` ack), advisory local `colab lease` locks, worktree/session ledger attribution, and opt-in `agy-swarm` skill (`pro setup --with-swarm`)
- Extended opt-in stdio MCP (`mcp-serve --enable-swarm-tools --search-root .`): `quota_status` and root-jailed `semantic_search` (on top of `tee_attestation_preflight`, `privacy_filter`, and `council_review`)

Everything is backed by 13 prompt-first playbooks, a living CLI coverage matrix verified in CI (`275+` offline tests), and a 26-episode walkthrough series (2–3 min each):
- GitHub: https://github.com/seamusclawbot/antigravity-bridge
- Release v2.2.0: https://github.com/seamusclawbot/antigravity-bridge/releases/tag/v2.2.0
- Use-Case Matrix: https://github.com/seamusclawbot/antigravity-bridge/blob/main/docs/USE_CASE_MATRIX.md
- Video Series: https://www.youtube.com/playlist?list=PLJzVZZT1DsoQ

(Independent, unofficial community project; not affiliated with Google LLC or NEAR AI. Hardware TEE attestation checks are currently evidence-only / `overall: unverified`; `SpendFuse` is per-session; advisory Colab leases never auto-delete remote VMs.)
```

---

## 4. X / Twitter Thread (4 Short Posts)

**Post 1:**
```text
Just released Antigravity Bridge v2.2.0 (MIT, pure Python stdlib) + a 26-episode YouTube series.

Keep Google Antigravity (CLI, IDE & App) — now with unified quotas, per-session SpendFuse caps, native /swarm helpers & multi-provider Virtual Router profiles.

Repo: https://github.com/seamusclawbot/antigravity-bridge
Series: https://www.youtube.com/playlist?list=PLJzVZZT1DsoQ
```

**Post 2:**
```text
What's new in v2.2.0 (Ep 23–25):
• `agy-bridge quota` + `--max-spend-usd` SpendFuse per session
• `doctor --swarm`, `--out --ack-json` (<=2 KiB ack) & advisory `colab lease`
• Virtual Router (`swarm-tee`, `swarm-budget`, `swarm-hybrid`) with strict `tee -> tee` trust policy
```

**Post 3:**
```text
From the 13 Use-Case Playbooks:
• Multi-model `diff-review --staged` (Consensus Issues vs. Unique Catches)
• Trust-tier-preserving failover on 429/5xx outages
• Local/LAN `ollama`, `mlx`, `lmstudio`, `llama-server` with zero-cost savings tracking
• Opt-in stdio `mcp-serve` (incl. `quota_status` & root-jailed `semantic_search`)
```

**Post 4:**
```text
Every episode is 2–3 minutes, prompt-first, and paired with a parser-validated GitHub playbook — plus a CI drift test so docs never fall behind the CLI.

Start with Episode 00: https://youtu.be/trCqh86R9NE
(Independent MIT project; not affiliated with Google LLC or NEAR AI.)
```
