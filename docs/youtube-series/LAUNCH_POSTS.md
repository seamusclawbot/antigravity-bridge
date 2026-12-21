# v2.3.0 — Antigravity Bridge Assistant

**Draft — Pending Gate R5**

The v2.3.0 release tag URL is pending Gate R5. Ep 26 is planned. Update the Python counts if the Gate R2 full suite changes them and refresh all counts at Gate R5 before publishing.

## 1. GitHub Release (`v2.3.0` Draft)

### v2.3.0 — Antigravity Bridge Assistant

- **Team, Usage and Checks** bring reviewer selection, spend history and readiness into an opt-in App/IDE pane. The v1.1 contract stores UI preferences in `ui_state.json` (schema `1`). Only explicit **Attach** updates conversation context. You send the prompt.
- **Install and manage** with `agy-bridge ui {setup,status,uninstall}`. The wheel bundles self-contained HTML and `assets/logo.svg`. For manual MCP integration, use `mcp-serve --enable-ui` with an optional trusted `--ui-html` override.
- **Know the limits.** Quota and gateway attestation probes are manual. Hardware evidence remains `overall: unverified` pending upstream verification contracts. UI budget and DLP preferences express intent. Runtime controls include a per-session SpendFuse.
- **Try [UC14](https://github.com/seamusclawbot/antigravity-bridge/blob/main/docs/use-cases/14-lightweight-side-pane-ui.md)** in the [14-playbook Use-Case Matrix](https://github.com/seamusclawbot/antigravity-bridge/blob/main/docs/USE_CASE_MATRIX.md). The [27-episode series](https://www.youtube.com/playlist?list=PLJzVZZT1DsoQ) starts with [Ep 00](https://youtu.be/trCqh86R9NE) and concludes with Ep 26 (Planned).

**Gate R1.5 verification**

- Offline Python suite — 347 passed, 1 skipped, 4 subtests passed
- Strict mocked-host Chromium E2E — 7/7 (AT-1–AT-7)
- Separate live host acceptance verified on Antigravity Desktop App 2.42.0 and Antigravity IDE 2.8.0 (`agy` CLI 1.6.1, macOS 15.8.3)
- CI run `50687144853` — 6/6 green

Independent, unofficial MIT project. No affiliation with, endorsement by or sponsorship from Google LLC or NEAR AI.

## 2. Reddit Release Note / Announcement Post — r/LocalLLaMA and developer communities

### How do you pick two AI reviewers and check your quota without leaving Antigravity?

I’m about to merge a retry fix. I want a local model to look for duplicate writes and a second reviewer to check the backoff logic. How much have I spent this week? Do I have quota left? Is the route ready for private code? I’d like to answer all three before I send the diff, without leaving Antigravity.

That’s the idea behind **v2.3.0 — Antigravity Bridge Assistant**. It’s an opt-in `agy-bridge-ui` side pane for Antigravity Desktop App and IDE.

**Open it in two steps**

1. Run `agy-bridge ui setup` in the Python environment you plan to keep.
2. Enable the plugin in App or IDE, reload the host and ask Antigravity to invoke `open_agy_bridge_assistant`.

**Choose → check → attach**

- **Choose** Council in Team and select two reviewers. For a private diff, check where each route sends code before committing to the pair.
- **Check** the last week of ledger spend in Usage. Refresh quota manually. In Checks, local auth indicators show configuration presence only. The optional manual attestation preflight checks the gateway/default route. It cannot verify individual models. Hardware TEE attestation is evidence-only (`overall: unverified` until upstream verification contracts are published).
- **Attach** after you validate and save in Team. Attach calls `updateModelContext` with zero automatic `sendMessage` calls. Inspect the context pill, then send your own request, for example “Can a timeout after a successful write cause this retry to charge twice?”

**What’s behind the pane? The Version 2 story, v2.0–v2.3.0**

1. **Build a review workflow.** The modular `agy-bridge` CLI uses only the Python standard library. Dynamic frontier refresh updates model choices as catalogs change. Two-Layer DLP guards outbound work to non-TEE services. Ask several models the same question with `council` or focus them on a patch with `diff-review`.
2. **Mix local and hosted tools.** Use `connect` presets for Ollama, MLX, LM Studio, llama-server, OpenRouter, OpenAI or Anthropic. Bring in Codex, Claude or Grok as external peers. Private TEE routes support `vision`, `search` and `transcribe`. Hosted providers can bill per request or token, and subscriptions still have usage limits. Local inference avoids provider token fees but uses your own memory and power. Model size and context length affect speed and what fits.
3. **Track usage across tools.** Outbound stdio MCP exposes Bridge tools to MCP clients. A single `quota` command collects reports from agy, Colab and Grok. For a hard cap, `--max-spend-usd` activates SpendFuse for one GatewayProxy session. Other sessions have independent budgets.
4. **Coordinate a team.** For native `/swarm`, run `doctor --swarm`, write reports with `--out PATH --ack-json` and get a small acknowledgment back. Advisory `colab lease` locks never auto-delete VMs. The `agy-swarm` skill is opt-in. The multi-upstream Virtual Router puts several providers behind one picker with `swarm-tee`, `swarm-budget` and `swarm-hybrid` profiles. The Assistant brings team selection and checks beside the conversation.

One important distinction before trying it out. Saved `ui_state.json` preferences are UI-scoped. CLI and skill consumption is deferred to Assistant v2. The `budget_target_usd` field is advisory, and the DLP preference records intent. Configure runtime enforcement separately.

[Repo](https://github.com/seamusclawbot/antigravity-bridge) · [Try the two-reviewer walkthrough](https://github.com/seamusclawbot/antigravity-bridge/blob/main/docs/use-cases/14-lightweight-side-pane-ui.md)

Independent, unofficial MIT project. No affiliation with, endorsement by or sponsorship from Google LLC or NEAR AI.

For those running local reviewers, which checks would you keep on your machine even when you have hosted quota left?

## 3. NEAR AI Community / Discord

**v2.3.0 — Antigravity Bridge Assistant**

Reviewing private code through NEAR AI? Pick reviewers in Team, inspect ledger spend in Usage and request gateway attestation evidence in Checks, all beside your Antigravity conversation.

The manual preflight covers the gateway/default route only. Individual models remain unverified. Hardware TEE evidence stays `overall: unverified` pending upstream verification contracts. Attach adds preferences to context and leaves sending to you.

Run `agy-bridge ui setup`, enable the plugin, reload App or IDE and invoke `open_agy_bridge_assistant`.

[UC14 walkthrough](https://github.com/seamusclawbot/antigravity-bridge/blob/main/docs/use-cases/14-lightweight-side-pane-ui.md) · [Source](https://github.com/seamusclawbot/antigravity-bridge)

Independent, unofficial MIT project. No affiliation with or endorsement by Google or NEAR AI.

## 4. Show HN

### Show HN: Antigravity Bridge – pick local and hosted reviewers in an MCP side pane

The interesting part of getting local models and NEAR AI into Antigravity was figuring out why a model could appear in a catalog yet fail before the first prompt.

- The gateway list has a 32-model cap. Tier slots count too, so the builder budgets for them before the host silently drops entries.
- Missing token limits can produce a negative context budget and `ErrNoMessagesFit`. Bridge syncs positive limits into `settings.json` and `jetski_state.pbtxt`.
- For `anthropic/*` routes on NEAR AI, a loopback proxy strips the injected `reasoning_effort` field that triggers HTTP 400.

The v2.3.0 Assistant adds another boundary. MCP `visibility: ["app"]` controls presentation. The server still validates inputs. Explicit Attach updates context and leaves the prompt unsent. The Python runtime is stdlib-only, with HTML and SVG bundled in the wheel.

[Source](https://github.com/seamusclawbot/antigravity-bridge) · [Integration examples](https://github.com/seamusclawbot/antigravity-bridge/blob/main/docs/USE_CASE_MATRIX.md)

Independent, unofficial MIT project. No affiliation with or endorsement by Google or NEAR AI.

## 5. X / Twitter Thread (4 Short Posts)

1/4 Which two models should review this diff? How much quota is left? Is the route ready? Antigravity Bridge Assistant (v2.3.0) puts Team, Usage and Checks beside your conversation in App or IDE.

2/4 Run `agy-bridge ui setup`. Enable the plugin, reload and invoke `open_agy_bridge_assistant`. Choose two reviewers, check spend, then Attach. Inspect the context pill before you hit Send.

3/4 Quota and gateway checks run on request. Hardware TEE evidence remains unverified. The pane’s budget target is advisory. For a hard cap on one proxy session, use `--max-spend-usd`.

4/4 Explore 14 playbooks or start with Ep 00. Ep 26 is planned. Independent, unofficial MIT project with no Google or NEAR AI affiliation or endorsement.
https://github.com/seamusclawbot/antigravity-bridge
https://youtu.be/trCqh86R9NE

---

## Historical Archive

### [v2.2.0 Release Announcement](https://github.com/seamusclawbot/antigravity-bridge/releases/tag/v2.2.0)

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
