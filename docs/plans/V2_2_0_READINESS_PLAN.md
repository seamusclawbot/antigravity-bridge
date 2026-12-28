# Antigravity Bridge (`agy-bridge`) — `v2.2.0` Release Readiness Plan

> **Status:** Peer-Reviewed & Approved (Ready for Gate-by-Gate Execution)  
> **Authors:** Gemini 4 Neon (Architecture & Release Planning) · Peer-Reviewed by **GPT-6.3 Astra** (`codex exec --sandbox read-only --model gpt-6.3-astra`)  
> **Target Audience:** Fast / less-capable execution models running **one atomic gate per fresh chat session** via [`ResumeWork.md`](../maintainers/ResumeWork.md).
> **Baseline:** `main` at `4c781df` (9 commits ahead of `origin/main` `ccd2188`, `v2.1.0`). All 8 implementation phases (`S1.1`–`S2.4`) of [`SWARM_AND_ROUTER_PLAN.md`](SWARM_AND_ROUTER_PLAN.md) are merged locally (`264 passed, 1 skipped, 1 pre-existing secret-hygiene failure`).

---

## 1. Purpose & Non-Negotiable Release Principles

This living document closes every gap between **feature-complete (`S1.1`–`S2.4`)** and **release-ready (`v2.2.0`)**, incorporating all **18 verified GPT-6.3 Astra peer-review findings** (4 Blocker, 6 High, 7 Medium, 1 Low, plus R1.1 confirmation).

1. **Session-per-Gate Baton Workflow:** Execute **one gate (`R1`–`R5`) per fresh chat session**, using [`ResumeWork.md`](../maintainers/ResumeWork.md) as the baton. At the end of each gate: run its verification commands, check off completed boxes here, commit on `main`, and update `ResumeWork.md` Section 6.1 for the next gate.
2. **User-Perspective, Prompt-First UX:** Every playbook, skill, and YouTube episode must be written **outside-in from the developer's problem**, never as an inside-out tour of flags and internal mode names:
   - Open with a concrete situation and a 1-sentence plain-English prompt (`38–40px` hero card above clearly secondary CLI output).
   - Contrast *"What you prompt"* against *"Everything `agy-bridge` automates behind the scenes."*
   - **Zero-Overhead Default Invariant (S1.4):** Default `agy-bridge pro setup` (without `--with-swarm`) **MUST** leave `rules/AGENTS.md` byte-for-byte unchanged and omit the `agy-swarm` skill (`tests/test_v2_2_s1_4_swarm_preflight_lease_skill.py::test_s01_default_pro_setup_unchanged_vs_with_swarm`).
3. **Mandatory Human Script Review Gate (`R3a` → `R3b`):** Pause for explicit user approval of every `REVIEW_SHEET.md` (`Ep 23`, `Ep 24`, `Ep 25`) **before** running Cloud TTS (`synthesize_tts.py`), generating thumbnails, or handing off Remotion rendering.
4. **Zero-Token Terminal Video Rendering:** Reuse [`docs/youtube-series/scripts/render_pending.sh`](../youtube-series/scripts/render_pending.sh) so the user runs `./docs/youtube-series/scripts/render_pending.sh --only 23,24,25` directly in their terminal between **Gate R3b** and **Gate R4**, avoiding LLM token burn.
5. **No Broken Public Links:** Upload `Ep 23`–`Ep 25` as **`Unlisted`** in **Gate R4** (capturing permanent `youtu.be/...` URLs for `sync_youtube_urls.py`), push `main` and confirm CI green in **Gate R5**, then flip `Ep 23`–`Ep 25` to **`Public`** once all `/blob/main/docs/use-cases/...` URLs are live.
6. **Honest Trust & Telemetry Boundaries:**
   - NEAR AI TEE verification remains **evidence-only** until upstream verification contracts are published ([`SECURITY.md`](../../SECURITY.md)). Remove inaccurate `"100% hardware-TEE"` wording in `render_swarm_skill()`.
   - Advisory local Colab leases **never** auto-delete remote GPU VMs (expired leases only surface in `expired_unverified`).
   - Failed or unsupported quota probes report `null` with an explicit status taxonomy — never `0`.
   - `SpendFuse` scope is **per-`GatewayProxy` session**, not global/account-wide.
   - Core Python runtime stays **stdlib-only** (`dependencies = []`).

---

## 2. User-Perspective Use Case & 26-Episode Blueprint

Instead of bundling everything into one technical feature dump, `v2.2.0` maps cleanly to **3 user-level stories** (3 focused ~2.5-min videos: `Ep 23`–`Ep 25`) plus **1 MCP client enhancement**:

| Ep | Directory Slug & Working Title | Developer Problem & Plain-English Prompt | Playbook / UC Mapping |
| :---: | :--- | :--- | :--- |
| **23** | `23-quotas-and-hard-spend-limits`<br>*Check All Your Quotas & Put a Hard Spending Cap on Any Session* | Closes the exact caveats called out in `Ep 15` (*"budget tiers don't set a cap"* & *"check subscriptions/Colab separately"*). Works for **solo and `/swarm`** users.<br>• *"What do all of my current quotas and spend look like?"*<br>• *"Cap this session at `$2` so a runaway loop can't burn my balance."* | Expands **UC10** ([`10-budget-and-ledger.md`](../use-cases/10-budget-and-ledger.md)) & **UC05** (`quota`, snapshot diffs, worktree/session ledger, per-session `SpendFuse` `--max-spend-usd`) |
| **24** | `24-clean-swarm-collaboration`<br>*Keep Multi-Agent `/swarm` Runs Clean and Collision-Free* | Native `/swarm` users keeping Gemini in the lead who want readiness checks, compact artifact summaries instead of giant context dumps, and safe GPU sharing.<br>• *"Check if my bridge, peers, and quotas are ready before I start a swarm."*<br>• *"Have a security panel review our staged diff, save the report, and just post a short summary."*<br>• *"Reserve my Colab GPU while this worker runs."* | **UC13 Part 1** ([`13-swarm-and-virtual-router.md`](../use-cases/13-swarm-and-virtual-router.md)): `doctor --swarm`, `--out --ack-json`, `colab lease`, opt-in `agy-swarm` skill |
| **25** | `25-custom-multi-provider-team`<br>*Build a Custom Multi-Provider AI Team in One Session* | Power users & `/swarm` users wanting private TEE, free local Ollama, and frontier APIs behind one model picker, strict `tee -> tee` privacy policy, and a hard session cap.<br>• *"Set up a session where security runs on a private TEE model, coding uses free local Ollama, and architecture uses a frontier model—with a `$2` cap and no silent fallback to public APIs."* | **UC13 Part 2** ([`13-swarm-and-virtual-router.md`](../use-cases/13-swarm-and-virtual-router.md)): `swarm-tee`, `swarm-budget`, `swarm-hybrid`, custom `kind: "router"` profiles |
| — | *(MCP Enhancement — no separate video)* | External MCP clients (`Codex`, `Claude Code`, `Cursor`, `Zed`) checking quotas or searching a local code index privately via opt-in flags. | Expands **UC12** ([`12-outbound-mcp-server.md`](../use-cases/12-outbound-mcp-server.md)): `--enable-swarm-tools` (`quota_status`, root-jailed `semantic_search`) |

```text
R1 (Code / Packaging / Doctor / Skills / CI)
  └──► R2 (Matrix + User-Perspective Playbooks + Core Docs)
         └──► R3a (Draft Ep 23–25 Storyboards & REVIEW_SHEET.md)
                └──► [MANDATORY USER SCRIPT APPROVAL]
                       └──► R3b (Cloud TTS + Studio/Scripts + Thumbnails + Metadata)
                              └──► [User runs render_pending.sh --only 23,24,25]
                                     └──► R4 (Verify MP4s + Upload Unlisted + Check Ep 19 + URL Sync)
                                            └──► R5 (Bump v2.2.0 + Rebuild/Validate + Push + CI + Tag/Release + Flip Public)
```

---

## 3. Detailed 5-Gate Specifications

### Gate R1 — Outstanding Code, Packaging, Doctor, Skill & CI Fixes *(Execute FIRST)*

**Goal:** Resolve every outstanding code bug, test failure, packaging gap, router-aware `doctor` bug, version-drift defect, prompt-first skill gap, and CI risk before updating docs or producing videos.

#### Checklist
- [x] **R1.1 — Secret Hygiene Test Fix & `.gitignore` Policy:**
  - Fix the 2 synthetic test placeholders flagged by `tests/test_secret_hygiene.py`:
    - `tests/test_v2_2_s1_2_ack_contract.py:177` (preserve runtime redaction assertion fidelity at line 199).
    - `tests/test_v2_2_s2_1_router_engine.py:245` (preserve runtime representation assertion fidelity at line 247).
  - Construct synthetic strings dynamically (e.g., concatenation) **without** weakening `tests/test_secret_hygiene.py:15-35`.
  - Add `docs/youtube-series/published_urls.json` to `.gitignore` (currently untracked and NOT ignored by `.gitignore:26-29`) so local URL registries stay clean without risking stray commits.
- [x] **R1.2 — `fs_safe.py` & `ack.py` macOS OS-Level `/tmp` Symlink Fix:**
  - Update **all three** symlink-check sites so macOS OS-level symlinks (`/tmp`, `/var`, `/etc`) work consistently whether `allowed_root` is `None`, `/tmp`, `/private/tmp`, or `/`:
    1. Lexical walk inside `allowed_root` in `src/agy_bridge/core/fs_safe.py:87-100` (must consult `_is_os_level_symlink(cur)`).
    2. Post-`mkdir()` check in `src/agy_bridge/core/fs_safe.py:147` (`if raw_dest.parent.is_symlink() and not _is_os_level_symlink(raw_dest.parent):`).
    3. Post-`mkdir()` check in `src/agy_bridge/core/ack.py:131` (import `_is_os_level_symlink` from `agy_bridge.core.fs_safe` and apply the same guard).
  - Explicitly define policy for symlink-valued `allowed_root` and keep strict rejection for user-created symlink dirs (including `/tmp/<link>/file`), symlink destinations, and `..` root escapes.
  - Note affected callers verified in source: `core/quota.py:1008`, `peers/colab.py:3908`, `peers/nearai.py:2386`, `workflows/council.py:997-1007,1149`.
  - Add regression tests using real symlinks / filesystem operations (not merely mocking `sys.platform`) covering `/tmp/file` with `allowed_root` in `{None, "/tmp", "/private/tmp", "/"}`, symlink dirs/files, symlink roots, and `..` escapes for **both** `safe_atomic_write_text` and `ArtifactSink`.
- [x] **R1.3 — Allow Ollama `:` Tags in `physical_model_id`:**
  - In `src/agy_bridge/core/router.py`, add `PHYSICAL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/:+-]*$")` and `_validate_physical_model_id()` (explicitly preserving `if not cleaned or not PHYSICAL_ID_RE.match(cleaned) or ".." in cleaned:` from line 269).
  - Apply `_validate_physical_model_id()` at **both** physical-ID validation sites (`src/agy_bridge/core/router.py:1013` and `1027`). Keep `virtual_model_id` validated strictly against `ID_RE` (`core/config.py:46`).
  - Update `profiles/swarm-budget.json` and `profiles/swarm-hybrid.json` `local/ollama-coder` `physical_model_id` from `qwen2.5-coder-7b` → `qwen2.5-coder:7b`.
  - Add unit + E2E proxy test proving `qwen2.5-coder:7b` passes for `physical_model_id`, fails for `virtual_model_id`, rejects `..` / `;` / spaces / leading `:`, and reaches the upstream request and ledger intact while launcher/settings IDs remain virtual.
- [x] **R1.4 — Unify ALL Hardcoded Version Strings Across Peers:**
  - Import `VERSION` from `agy_bridge.core.config` (leaving `VERSION = "2.1.0"` until Gate R5) and replace **all** stale hardcoded defaults:
    - `src/agy_bridge/peers/codex.py:70,169,262` (`"2.1.0"` / `"2.0.0"`)
    - `src/agy_bridge/peers/claude.py:70,161,254` (`"2.1.0"` / `"2.0.0"`)
    - `src/agy_bridge/peers/colab.py:415` (`"User-Agent"` `"2.1.0"`) **and** `2334,2644,2881` (`"1.3.2"`)
    - `src/agy_bridge/peers/grok.py:286,425,621` (`"1.3.2"`)
  - Add a version-consistency unit test verifying direct plugin renderers, package metadata (`pyproject.toml`, `agy_bridge.__version__`, `config.VERSION`), and `User-Agent` all stay aligned. *(Note: `generate_branding_assets.py:246` `"v2.1.0"` badge is updated in Gate R3b.)*
- [x] **R1.5 — Prompt-First Skill Ergonomics (Preserving S1.4 Zero-Overhead Default Invariant):**
  - Upgrade `render_swarm_skill()` (`src/agy_bridge/peers/nearai.py:1466-1515`):
    - Trigger `description` phrased around what users actually ask (*quotas & spend*, *hard session cap*, *swarm readiness*, *save report with short summary*, *Colab GPU lease*, *multi-provider AI team*).
    - Explicit **User Prompt → Action** recipes for Mode B & Mode A (including custom `kind: "router"` profile placement, offline catalog prerequisite, `build <name> --offline --dry-run` validation, and `/swarm` virtual-model pinning).
    - **Remove inaccurate `"100% hardware-TEE"` wording** at lines `1511-1512`; state evidence-only attestation and per-session `SpendFuse` scope accurately.
    - **Never** combine `--by-peer --by-worktree` in text mode (`core/ledger.py:455-472` suppresses peer grouping via `elif`!); use separate commands or `agy-bridge ledger --since 30d --json`. Always spell out `--session <ID>`.
  - Upgrade `render_delegation_skill()` (`src/agy_bridge/peers/nearai.py:1153-1204`):
    - Add a concise **Quotas, Spend & Savings** recipe answering *"What do all of my current quotas and spend look like?"* with `agy-bridge quota` and `agy-bridge ledger --since 30d --json` (documenting `null` on failed probes, catalog-only `cost_usd`, and un-metered external CLI subscriptions).
  - Add concise prompt-first hints to adjacent existing skills (without expanding default skill count):
    - `agy-council` & `nearai-review` (`src/agy_bridge/peers/nearai.py:1268,1418`): mention `--out <path> --ack-json` for saving full reports while returning a compact summary.
    - `colab-gpu` & `colab-runtime` (`src/agy_bridge/peers/colab.py:2395,2426`): mention advisory `colab lease` for multi-worker GPU sharing (never auto-deletes remote VMs).
    - Explicitly out of scope: `codex` (`peers/codex.py:85,108`) and `claude-code` (`peers/claude.py:85,108`) external peer prompts, and `render_agents_rules()` (`peers/nearai.py:1043,1101`).
  - Leave `test_s01_default_pro_setup_unchanged_vs_with_swarm` (`tests/test_v2_2_s1_4_swarm_preflight_lease_skill.py:32-68`) untouched and add focused unit tests verifying prompt recipes, parser-valid commands (incl. required args), trust/spend boundaries, and an **independent baseline assertion** for `render_agents_rules()`.
- [x] **R1.6 — Router-Aware `doctor`, Wheel Profile Delivery & `bin/` Launchers:**
  - **Fix `doctor` for router launchers (`src/agy_bridge/cli/main.py:1188-1220`):** Currently `doctor` compares `_extract_models(text)` against the physical NEAR AI catalog, falsely reporting virtual IDs like `tee/qwen-27b` as stale (or unchecked). Add router-aware validation that detects `kind: "router"` profiles and validates their virtual IDs against the compiled router profile. Add regression tests for CLI, IDE, and App router forwarders.
  - **Deliver all 8 profiles inside installed wheels (`pyproject.toml:61-65`, `src/agy_bridge/core/config.py:51-62`, `src/agy_bridge/core/launchers.py:899-931`, `src/agy_bridge/cli/main.py:1374-1379`):** Package the 8 shipped `profiles/*.json` (`anthropic`, `frontier`, `lite`, `private`, `qwen`, `swarm-tee`, `swarm-budget`, `swarm-hybrid`) under `src/agy_bridge/` package data (or bundled loader), and implement upgrade-safe seeding in `cmd_init` / config helper that copies any **missing** shipped profile without overwriting user-customized profiles.
  - **Generate router `bin/` launchers:** Run `./.venv/bin/agy-bridge build --all-profiles --all-targets` to generate all 9 router forwarders (`nearai-{swarm-tee,swarm-budget,swarm-hybrid}`, `nearai-ide-swarm-*`, `nearai-app-swarm-*`) bringing git-tracked `bin/` scripts from **`24` → `33`** (all executable mode `100755`).
  - **Settings side-effect check:** Non-dry-run builds call `sync_custom_models()` (`launchers.py:603-645`) and turn exceptions into warnings; verify custom-model settings synchronization explicitly after running `build` (do not assume exit `0` proves settings sync succeeded). Note `launchers.py:305` embeds a generation timestamp, so rebuilds are not byte-for-byte reproducible.
- [x] **R1.7 — Harden `.github/workflows/ci.yml`:**
  - Expand the seeded offline catalog fixture (`ci.yml:93-112`) preserving existing legacy entries and adding all 6 NEAR AI models referenced by `swarm-tee.json`, `swarm-budget.json`, and `swarm-hybrid.json`:
    - TEE (`provider_type: "vllm"`, `verifiable: true`, `attestation_supported: true`): `Qwen/Qwen3.8-27B`, `Qwen/Qwen3.8-27B-abliterated`, `deepseek-ai/DeepSeek-V4.1-Flash-1017`, `z-ai/glm-5.3-flash`
    - Partner (`provider_type: "external"`): `openai/gpt-6.3-astra`, `anthropic/claude-sonnet-5-5`
    - Retain normalized pricing, text modalities, tool support, `fetched_at`, and per-model probe entries (note `swarm-tee.json:5` disables offline known-TEE fallback via `attestation_required: true`; `build` uses `runtime_check=False` at `main.py:815`).
  - Add `--all-targets` to the seeded build command (`ci.yml:112`) and assert all 9 router forwarder filenames and contents.
  - Add the 5 `v2.2.0` CLI smoke checks validating JSON structure where applicable: `quota --offline --json`, `doctor --swarm --offline --json`, `colab lease status --json`, `mcp-serve --print-config --enable-swarm-tools --search-root .`, `pro setup --with-swarm --dry-run`.
  - Update `dist-test` (`ci.yml:129-144`) to assert all 8 shipped profile names exist in the isolated wheel venv and successfully compile router profiles from a seeded cache.

#### Gate R1 Verification Commands
```bash
python3 -m py_compile nearai_agy.py attestation_evidence.py colab_hf.py grok_peer.py verifiers/*.py tools/*.py src/agy_bridge/*.py src/agy_bridge/*/*.py src/agy_bridge/attestation/verifiers/*.py
./.venv/bin/pytest -v   # Expected: 0 failures (including secret hygiene 3/3 + new R1 tests)
for f in bin/nearai-*; do bash -n "$f"; done
git ls-files bin/ | wc -l   # Expected: 33
./.venv/bin/agy-bridge doctor --offline
./.venv/bin/agy-bridge doctor --swarm --offline --json
./.venv/bin/agy-bridge build --all-profiles --all-targets --offline --dry-run
```

---

### Gate R2 — Use Case Matrix Reconciliation & User-Perspective Documentation Sync

**Goal:** Align `docs/USE_CASE_MATRIX.md`, Playbooks (`10`, `13`, `02`, `03`, `05`, `12`), and all core/branding docs to `v2.2.0` and the **26-Episode Blueprint (`Ep 00`–`Ep 25`)**, framed around developer problems and plain-English prompts.

#### Checklist
- [x] **R2.1 — Fully reconcile `docs/USE_CASE_MATRIX.md` to `v2.2.0`:**
  - Update banner (line 3) and Section 1 baseline note (line 27) from `v2.1.0` → `v2.2.0`.
  - Update impacted rows in Section 1:
    - `UC02` (`colab lease`), `UC03` (`--out --ack-json`), `UC05` (`quota`, snapshot diffs), `UC10` (`quota`, `ledger --by-worktree --session <ID>`, `SpendFuse` `--max-spend-usd`, Video: `Ep 15` · `Ep 23 Planned`), `UC12` (`--enable-swarm-tools`: `quota_status`, `semantic_search`), `UC13` (prompt-first prompts, Video: `Ep 24 Planned` · `Ep 25 Planned`).
    - Keep exact row formatting expected by `sync_youtube_urls.py:104-110` (4 intermediate cells, video cell, final backtick-delimited version cell).
  - Add a prompt-first **Section 2 — Detailed Sub-Flow Breakdown** for `UC13` (`UC13.1`–`UC13.5`) matching `UC01` and `UC02`.
  - Reconcile Section 3 counts (`line 82` + bullets): `35` top-level (`31` canonical + `4` aliases), `34` nested subcommands, `7` `connect` presets, `8` profiles (`5` legacy + `3` router), `18` default generated skills + **`1` opt-in skill (`agy-swarm`, `pro setup --with-swarm`)**, **`33`** git-tracked `bin/` scripts (+1 gitignored), `3` default + `2` opt-in MCP tools.
  - Update **Section 4C** to **26-Episode Series Blueprint (`Ep 00`–`Ep 25`)**, with `**23**`, `**24**`, `**25**` in exact 4-column format matching `sync_youtube_urls.py:83` (`Planned`).
- [x] **R2.2 — Polish Playbooks `13` & `10` (Primary `v2.2.0` Stories):**
  - `docs/use-cases/13-swarm-and-virtual-router.md`: lead every sub-flow with plain-English user prompts; show one-time `pro setup --with-swarm` enablement; update `qwen2.5-coder-7b` → `qwen2.5-coder:7b`; replace obsolete macOS `/tmp` warning (fixed in R1.2); add bottom **Companion Video Episodes** table (`24` & `25`, plain 2-digit numbers, exact 3 columns matching `sync_youtube_urls.py:58`); parser-validate all `sh` blocks against `agy_bridge.cli.main.main`.
  - `docs/use-cases/10-budget-and-ledger.md`: add `v2.2.0` user-prompt section covering `quota`, reset-aware snapshots, `--by-worktree` / `--session <ID>` (never combining `--by-peer --by-worktree` in text mode), and per-session `SpendFuse` `--max-spend-usd`; add `23` row to its 3-column video table.
- [x] **R2.3 — Concise prompt-first `v2.2.0` callouts in impacted playbooks:**
  - `docs/use-cases/02-colab-hugging-face-lab.md` (advisory `colab lease`)
  - `docs/use-cases/03-multi-model-council.md` (`--out <path> --ack-json`)
  - `docs/use-cases/05-quotas-and-outages.md` (`quota` + reset-aware snapshot diffing)
  - `docs/use-cases/12-outbound-mcp-server.md` (`--enable-swarm-tools`: `quota_status`, read-only root-jailed `semantic_search` with remote query-text disclosure)
- [x] **R2.4 — Sync core docs & branding text:**
  - `README.md` (incl. lines `95-96`: `23` → `26` episodes, `12` → `13` use cases, `UC01–UC12` → `UC01–UC13`).
  - `UserGuide.md` (incl. lines `13-14`, Mode B `/swarm`, Mode A Virtual Router, `quota`, `SpendFuse`, `colab lease`, `--out --ack-json`, `--with-swarm`).
  - `ArchitectureGuide.md` (`core/router.py`, non-recursive `GatewayProxy` attempt loop, `SpendFuse`, `ArtifactSink`, `fs_safe.py`, sidecar-locked `ledger.py`).
  - `SECURITY.md` (router trust policy `tee -> tee`, credential-to-origin binding, child env scrubbing, `fs_safe` symlink/root guards, root-jailed `semantic_search` MCP tool + remote query-text disclosure).
  - `docs/youtube-series/CHANNEL_BRANDING.md` (lines `28, 64, 74, 85`: `26-Episode` counts and playlist bounds).
  - `docs/youtube-series/LAUNCH_POSTS.md`: add a dedicated **`v2.2.0`** section while preserving historical `v2.1.0` copy (lines `10, 16, 35, 38, 62, 76`).
  - *(Note: `ExecutiveBrief.md` has no stale 23-episode count.)*

#### Gate R2 Verification Commands
```bash
./.venv/bin/pytest -v tests/test_use_case_matrix_coverage.py tests/test_secret_hygiene.py
# Parser-validate all sh blocks in docs/use-cases/13-swarm-and-virtual-router.md and updated blocks in 10-budget-and-ledger.md
```

---

### Gate R3 — YouTube Series Expansion (`Ep 23`, `Ep 24`, `Ep 25`) — Two-Step With Mandatory Script Review

#### Sub-Step R3a — Draft Storyboards & Review Sheets → **STOP FOR USER APPROVAL**
- [x] Draft 6-scene `storyboard.json` + `REVIEW_SHEET.md` (~360–390 spoken words each, Prompt-First hierarchy with `38–40px` hero prompt above secondary CLI output, calm balanced trust-boundary framing) for:
  1. `docs/youtube-series/23-quotas-and-hard-spend-limits/` (*Check All Your Quotas & Put a Hard Spending Cap on Any Session*)
  2. `docs/youtube-series/24-clean-swarm-collaboration/` (*Keep Multi-Agent `/swarm` Runs Clean and Collision-Free*)
  3. `docs/youtube-series/25-custom-multi-provider-team/` (*Build a Custom Multi-Provider AI Team in One Session*)
- [x] **MANDATORY STOP:** Present all 3 `REVIEW_SHEET.md` files to the user and **wait for explicit approval** before running Cloud TTS, generating thumbnails, or rendering video. *(Approved 2026-12-20 after softening Ep 23 costing claims to "best-effort / work in progress, not an exact accounting".)*

#### Sub-Step R3b — After User Approval: Cloud TTS, Studio/Script Updates & Zero-Token Terminal Render Handoff
- [x] Run `synthesize_tts.py` **once per episode directory** (positional `episode_dir` is required; do NOT change global `gcloud config project`):
  ```bash
  python3 docs/youtube-series/scripts/synthesize_tts.py \
    docs/youtube-series/23-quotas-and-hard-spend-limits \
    --project antigravity-bridge-gcp

  python3 docs/youtube-series/scripts/synthesize_tts.py \
    docs/youtube-series/24-clean-swarm-collaboration \
    --project antigravity-bridge-gcp

  python3 docs/youtube-series/scripts/synthesize_tts.py \
    docs/youtube-series/25-custom-multi-provider-team \
    --project antigravity-bridge-gcp
  ```
  Confirm `render_manifest.json` exists inside each episode dir and MP3s exist in `docs/youtube-series/audio/` and `docs/youtube-series/studio/public/audio/`.
- [x] Update YouTube studio & scripts (exact lines verified by GPT-6.3 Astra):
  - `docs/youtube-series/studio/src/Root.tsx` (lines `25, 52`): import manifests & register `Episode23`, `Episode24`, `Episode25`.
  - `docs/youtube-series/studio/package.json` (line `30`): add render scripts for `23`, `24`, `25`.
  - `docs/youtube-series/scripts/render_pending.sh` (lines `2, 41`): update series comment and register all 3 compositions (`ep<slug>.mp4`).
  - `docs/youtube-series/scripts/generate_branding_assets.py` (lines `2, 53, 204, 246, 255-256`): add `"23"`, `"24"`, `"25"` badges; update `23-Episode` → `26-Episode`, `12 Use-Case Playbooks` → `13 Use-Case Playbooks`, and line `246` badge `v2.1.0` → `v2.2.0`.
  - `docs/youtube-series/scripts/export_youtube_metadata.py` (lines `38, 55, 79, 98`): add `23`, `24`, `25` metadata entries (playbook links, tags, playlists); update `00`–`22` → `00`–`25`, `23-Episode` → `26-Episode`, `12-Use-Case Matrix` → `13-Use-Case Matrix`.
  - `docs/youtube-series/scripts/sync_youtube_urls.py` (lines `34, 36, 113, 137-165`):
    - Set `"UC10": ["15", "23"]` and add `"UC13": ["24", "25"]`.
    - **Make `sync_top_docs()` idempotent** — currently it skips `README.md` and `UserGuide.md` whenever `playlist_url` is already present! Update it to replace existing playlist rows/text (`23-Episode` → `26-Episode`, `12 Use Cases` → `13 Use Cases`, `Ep 00`–`Ep 22` → `Ep 00`–`Ep 25`) cleanly on repeated runs.
    - Verify with a dry run using representative `23`/`24`/`25` URLs and a second idempotence pass.
- [x] Run `(cd docs/youtube-series/studio && npx tsc --noEmit)`.
- [x] Run `python3 docs/youtube-series/scripts/generate_branding_assets.py` (outputs: `docs/youtube-series/renders/branding/` and `docs/youtube-series/renders/thumbnails/ep<slug>.png`).
- [x] Run `python3 docs/youtube-series/scripts/export_youtube_metadata.py` → refreshes `docs/youtube-series/YOUTUBE_METADATA.md`.
- [x] Run `./docs/youtube-series/scripts/render_pending.sh --only 23,24,25 --dry-run` (confirm all 3 compositions listed; allow skip count to reflect existing local assets).
- [x] Run `./.venv/bin/pytest tests/test_secret_hygiene.py -v`.
- [x] **STOP and hand off zero-token terminal render command to user:**
  ```bash
  ./docs/youtube-series/scripts/render_pending.sh --only 23,24,25
  ```

---

### Gate R4 — Verify Local MP4s, Upload `Unlisted` (`Ep 23`–`Ep 25`), Check `Ep 19` & Two-Way URL Sync

- [x] **R4.1 — Independently verify the 3 new MP4s** (do NOT rely only on `render_pending.sh --dry-run` skip counts):
  - Confirm `docs/youtube-series/renders/ep23-*.mp4`, `ep24-*.mp4`, and `ep25-*.mp4` exist, are playable, have both video & audio streams, and match their `render_manifest.json` durations (via `ffprobe` if installed or QuickTime/`mdls`/`afinfo` + quick visual spot-check). *(Verified 2026-12-20 via `mdls`: all 3 `1920×1080` `H.264` + `MPEG-4 AAC`; `ep23` `8.3M`/`141.01s`, `ep24` `8.6M`/`143.47s`, `ep25` `9.0M`/`149.65s`; `Rendered=3 | Skipped=0 | Failed=0` in `967s`.)*
- [x] **R4.2 — Upload as `Unlisted` in YouTube Studio (`@antigravity-bridge`, `UCyFxxVD-p82WPIpWLJ_de_w`):**
  - Confirm `Ep 19` (`https://youtu.be/LY5-RQmBxCs`) is `Public` (not stuck in `Pending`). *(Confirmed `Public`, Published Dec 18, 2026.)*
  - Upload `Ep 23`, `Ep 24`, and `Ep 25` as **`Unlisted`** (flipped to `Public` in R5 after `main` is pushed so `/blob/main/...` links never 404!). *(Done: `Ep 23` `https://youtu.be/Bqh-hRteHR4`, `Ep 24` `https://youtu.be/wcwPQrf-7P0`, `Ep 25` `https://youtu.be/mKnWTbjLbBc`; all checks complete with zero issues. Note: custom thumbnails, pinned comments, and optional refreshed banner can be attached manually in Studio.)*
  - Attach thumbnails, titles, descriptions, exact `MM:SS` chapters, tags, pinned comments, and playlists (`PLJzVZZT1DsoQ` renamed/updated for 26 episodes + relevant thematic playlists). *(Titles, descriptions, chapters, tags, and playlists done; `PLJzVZZT1DsoQ` renamed to `Antigravity Bridge — Complete 26-Episode Guide` with `26` videos.)*
  - Optionally upload refreshed `docs/youtube-series/renders/branding/channel-banner-2560x1440.png`.
  - Record permanent `youtu.be/...` URLs in gitignored `docs/youtube-series/published_urls.json`. *(Done.)*
- [x] **R4.3 — Two-Way URL Sync & Idempotence Check:**
  - Run `python3 docs/youtube-series/scripts/sync_youtube_urls.py --urls docs/youtube-series/published_urls.json` **twice**; confirm second run makes zero additional diffs. *(Verified: pass 1 synced 3 files, pass 2 produced zero changes.)*
  - Confirm `README.md`, `UserGuide.md`, `docs/USE_CASE_MATRIX.md`, `docs/use-cases/10-budget-and-ledger.md`, and `docs/use-cases/13-swarm-and-virtual-router.md` all have live `Ep 23`–`Ep 25` links and `26-Episode` wording. *(Verified.)*
  - Run `./.venv/bin/pytest tests/test_use_case_matrix_coverage.py tests/test_secret_hygiene.py -v` and commit synced docs on `main`. *(Verified: `9/9` passed.)*

---

### Gate R5 — `v2.2.0` Version Bump, Plugin Refresh, CI, Tag, Release & Flip Videos Public

- [x] **R5.1 — Version Bump & Changelog:**
  - Bump `2.1.0` → `2.2.0` in `pyproject.toml`, `src/agy_bridge/__init__.py`, and `src/agy_bridge/core/config.py` (all peer modules inherit `VERSION` thanks to R1.4).
  - Finalize `## [2.2.0] - <YYYY-MM-DD>` in `CHANGELOG.md`.
- [x] **R5.2 — Rebuild Launchers & Refresh Installed Peer Plugins:**
  - Run `./.venv/bin/agy-bridge build --all-profiles --all-targets` so all `bin/` headers reflect `2.2.0`, verify executable modes & `git ls-files bin/` count (`33`), and check settings sync separately.
  - Refresh installed peer plugins (`pro setup --with-swarm --force`, `colab setup --force`, `grok setup --force`, `codex setup --force`, `claude setup --force` — skipping any optional plugin the user does not want installed) and run `agy plugin validate --strict` on every installed plugin.
- [x] **R5.3 — Full Verification Ladder:**
  ```bash
  python3 -m py_compile nearai_agy.py attestation_evidence.py colab_hf.py grok_peer.py verifiers/*.py tools/*.py src/agy_bridge/*.py src/agy_bridge/*/*.py src/agy_bridge/attestation/verifiers/*.py
  ./.venv/bin/pytest -v
  for f in bin/nearai-* examples/*.sh; do bash -n "$f"; done
  ./.venv/bin/agy-bridge --version
  ./.venv/bin/nearai-agy --version
  ./.venv/bin/agy-bridge doctor
  ./.venv/bin/agy-bridge doctor --swarm --offline --json
  git status --short   # Must be clean before tagging
  ```
- [x] **R5.4 — Push, Confirm CI Green, Tag, Release & Flip `Ep 23`–`Ep 25` Public:**
  - Commit release bump & rebuilt launchers on `main` and push to `origin/main`. *(Done: `22c472f`, CI fix `aa98f93`.)*
  - Confirm GitHub Actions CI (`Python 3.10–3.13` + `dist-test`) is **green** for the exact release commit. *(Done: run `50662548787` — all 5 jobs green.)*
  - Create and push annotated tag `v2.2.0` (`git tag -a v2.2.0 -m "v2.2.0: Quotas, SpendFuse, Swarm Integration & Virtual Router"`). *(Done.)*
  - Publish GitHub Release `v2.2.0` (optionally upload refreshed `docs/youtube-series/renders/branding/github-social-preview-1280x640.png`). *(Done: `https://github.com/seamusclawbot/antigravity-bridge/releases/tag/v2.2.0`.)*
  - Now that `/blob/main/docs/use-cases/...` links are live, flip `Ep 23`, `Ep 24`, and `Ep 25` from `Unlisted` → **`Public`** in YouTube Studio. *(Done: `Bqh-hRteHR4`, `wcwPQrf-7P0`, `mKnWTbjLbBc` all `Public`.)*
  - Update [`ResumeWork.md`](../maintainers/ResumeWork.md) with completed `v2.2.0` release evidence. *(Done.)*

---

## 4. Peer Review Log (GPT-6.3 Astra — 2026-12-19)

All 18 findings from `codex exec --sandbox read-only --model gpt-6.3-astra` were cross-checked against source and folded into Gates `R1`–`R5`:

| # | Severity | Finding Summary | Where Resolved |
| :---: | :---: | :--- | :--- |
| 1 | BLOCKER | `doctor` checks router virtual IDs against physical NEAR AI catalog (`cli/main.py:1195-1214`) | **R1.6** |
| 2 | BLOCKER | Installed wheel does not bundle shipped `profiles/*.json` or seed routers (`pyproject.toml:61-65`, `launchers.py:899-931`) | **R1.6, R1.7** |
| 3 | BLOCKER | `synthesize_tts.py` requires positional `episode_dir` per run (`synthesize_tts.py:154-163`) | **R3b** |
| 4 | BLOCKER | `sync_youtube_urls.py:137-165` skips `README.md`/`UserGuide.md` when playlist URL already exists | **R3b, R4.3** |
| 5 | HIGH | `fs_safe.py:87-100` `allowed_root` lexical walk rejects `/tmp` before post-`mkdir()` check | **R1.2** |
| 6 | HIGH | Six missing `"1.3.2"` defaults in `colab.py:2334,2644,2881` & `grok.py:286,425,621` + `generate_branding_assets.py:246` `"v2.1.0"` | **R1.4, R3b** |
| 7 | HIGH | Proposed `PHYSICAL_ID_RE` must keep explicit `".." not in cleaned` check at both sites (`router.py:269,1013,1027`) | **R1.3** |
| 8 | HIGH | CI must add `--all-targets`, assert all 9 router forwarders, retain legacy fixtures, and validate JSON smoke checks | **R1.7** |
| 9 | HIGH | `ledger --by-peer --by-worktree` drops peer grouping in text mode (`elif` at `ledger.py:455-472`); `--session` requires `<ID>` | **R1.5, R2.2** |
| 10 | HIGH | R4 previously flipped videos `Public` before R5 pushed `main`, causing 404s on `/blob/main/...` links | **R4.2, R5.4** |
| 11 | MEDIUM | Skill tests too weak + `render_swarm_skill():1511-1512` inaccurately says `"100% hardware-TEE"` | **R1.5** |
| 12 | MEDIUM | Scope adjacent prompts (`agy-council`, `nearai-review`, `colab-gpu`, `colab-runtime`) and note out-of-scope peers | **R1.5** |
| 13 | MEDIUM | Exact regex/column formats & hardcoded counts in `sync_youtube_urls.py`, `export_youtube_metadata.py`, `generate_branding_assets.py`, `render_pending.sh`, `Root.tsx`, `package.json` | **R2.1, R2.2, R3b** |
| 14 | MEDIUM | `render_pending.sh --dry-run` skip counts don't prove video playability; verify exact asset paths | **R3b, R4.1** |
| 15 | MEDIUM | Non-dry-run `build` mutates local settings (`launchers.py:603-645`) and warns on sync failure | **R1.6, R5.2** |
| 16 | MEDIUM | Additional stale counts in `README.md:95-96`, `UserGuide.md:13-14`, `CHANNEL_BRANDING.md`, `LAUNCH_POSTS.md` (not `ExecutiveBrief.md`) | **R2.4** |
| 17 | MEDIUM | `docs/youtube-series/published_urls.json` is NOT in `.gitignore:26-29` | **R1.1** |
| 18 | LOW | Tracked `bin/` grows `24` → `33`; use `for f in bin/nearai-*` loop (not bare `bash -n bin/nearai-*`); check exec bits | **R1.6, R5.2** |
| — | NOTE | R1.1 reproduced exact 2 offenders (`test_v2_2_s1_2_ack_contract.py:177`, `test_v2_2_s2_1_router_engine.py:245`); preserve assertions at lines 199 & 247 | **R1.1** |
