# Multi-Model Adversarial Review & Council · UC03

## Developer Problem & Why It Matters

A reviewer can miss a failure path that looks obvious to someone else. Give independent reviewers the same proposal or patch, then check both the findings they share and the ones only one reviewer spotted.

## [Assistant v1.1](14-lightweight-side-pane-ui.md) · Choose a review panel

> Which reviewers can independently check my staged patch for race conditions?

In **Team**, choose **Council** and validate 2–4 distinct callable models. Codex is Swarm-only and cannot attach to Council. Saving or attaching a panel never submits a prompt or runs a review. Explicitly request the review through the skill or supply the panel to `agy-bridge council` for text or `agy-bridge diff-review` for a patch.

## Prompt vs. Automated Work Quick Reference

| What the user actually prompts (1–2 lines) | Everything `agy-bridge` automates behind the scenes (so the user doesn't have to) |
|---|---|
| Check the retry proposal and implementation for missing cases, correctness and security. | Sends the same question and files to independent reviewers. |
| Review just what I staged. Show me how to check the whole branch or a saved patch too. | Collects the selected Git diff or reads a patch from disk. |
| Keep the proposal on a TEE panel. For a public patch, compare two models on my LAN. | Checks panel membership and screens input before non-TEE reviews. |
| Save the findings and show me which ones need a second look. | Groups overlapping findings and preserves single-reviewer observations. |

Ask Antigravity in plain language. You or an authorized agent can run the corresponding commands.

## Sub-Flows

### UC03.1 · Proposal and file review

**What the user actually prompts (1–2 lines)**

> Check the retry proposal and implementation for missing cases, correctness and security.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

`council` accepts a question on its own. Add `--files` to include selected sources. Put the question first. In a Gemini session with `pro setup` installed, ask for `agy-council` to coordinate the panel or `nearai-review` for a focused review.

```sh
agy-bridge council 'Check completeness, correctness and security.' --files proposal.md retry.py
```

### UC03.2 · Staged, range and patch review

**What the user actually prompts (1–2 lines)**

> Review just what I staged. Show me how to check the whole branch or a saved patch too.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Choose one input. `diff-review` alone reads unstaged changes. Include `--diff` explicitly when adding a focus question for the working tree. `--range` accepts a Git comparison. `--diff-file` works outside the repository.

```sh
agy-bridge diff-review --staged --preset fast
agy-bridge diff-review --range main...HEAD
agy-bridge diff-review --diff-file change.patch
agy-bridge diff-review --diff --prompt 'Can a retry duplicate a write?'
```

### UC03.3 · Panel and privacy selection

**What the user actually prompts (1–2 lines)**

> Keep the proposal on a TEE panel. For a public patch, compare two models on my LAN.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

Choose `--preset frontier` for the default panel, `fast` for a quick pass or `tee-security` for TEE reviewers. `--models` overrides the list with two to four distinct IDs. `--tee-only` rejects ineligible members. Prefix server IDs with `local:` and point `--local-url` at their shared endpoint. Use `--allow-lan` only for a trusted LAN.

For a panel containing a non-TEE reviewer, `--dlp warn` reports matches, `redact` masks them and `--strict-dlp` blocks them. `--privacy-filter` adds a NEAR AI semantic check, even if the reviewers run locally.

```sh
agy-bridge council 'Check rollback safety.' --files proposal.md --preset tee-security --tee-only
agy-bridge diff-review --staged --models local:reviewer-a,local:reviewer-b --local-url http://review.local:8080/v1 --allow-lan --dlp redact
agy-bridge diff-review --staged --preset frontier --strict-dlp --privacy-filter
```

### UC03.4 · Consensus Issues and Unique Catches

**What the user actually prompts (1–2 lines)**

> Save the findings and show me which ones need a second look.

**Everything `agy-bridge` automates behind the scenes (so the user doesn't have to)**

**Consensus Issues** group findings reported by at least two reviewers. **Unique Catches** come from one reviewer. Reproduce high-impact findings in either group. Check for failed reviewers before interpreting a lack of agreement. Choose Markdown or `--json` and save with `-o` or `--output`. Each command starts a new review.

```sh
agy-bridge diff-review --staged --preset fast -o review.md
agy-bridge diff-review --staged --preset tee-security --tee-only --json --output review.json
```

> **`v2.6.0` Runtime-Evidence Mode (`--evidence [KIND:]PATH`):** Pass repeatable `--evidence` flags (kinds: `pytest`, `chrome-devtools`, `android`, `log`, `json`; symlinks rejected; `64 KiB` per file / `192 KiB` total cap; Layer-A secret redaction) so reviewers cross-check findings against sanitized runtime evidence. Reports clearly distinguish **`Runtime evidence attached (N artifact(s))`** (`evidence_mode: "runtime_evidence_attached"`) from **`Static/document review only — no runtime evidence attached`** (`evidence_mode: "static_review_only"`).
> ```sh
> agy-bridge diff-review --staged --evidence pytest:pytest.log --evidence trace.json --json -o review.council.json
> ```

> **`v2.2.0` Tip — Save Report & Return Short Summary (`--out --ack-json`):** Ask *"Have a security panel review our staged diff, save the report, and just post a short summary."* Passing `--out PATH --ack-json` streams the full report atomically (`0600`) to disk and emits exactly one redacted JSON ack (`<= 2048` bytes) to stdout so large reviews do not flood your context window or `/swarm` board.
> ```sh
> agy-bridge diff-review --staged --preset tee-security --out /tmp/review.md --ack-json
> ```

## Prerequisites

Complete [initial setup](11-onboarding-and-diagnostics.md) for NEAR AI reviewers or the privacy filter. Use Git for repository diffs. Replace filenames, branch names and server aliases with your own.

## Trust, Privacy & Cost

Every reviewer receives the assembled input. Remove secrets and keep confidential code off external non-TEE routes. TEE selection uses model metadata. Each hosted reviewer and the optional filter can incur charges. Protect the saved report like the source.

Antigravity Bridge (`agy-bridge`) is an independent, unofficial, MIT-licensed community project. It has no affiliation with, endorsement from or sponsorship by Google LLC or NEAR AI.

## Troubleshooting

- **Empty diff** — Check which changes are staged. New untracked files need explicit inclusion with `--files`.
- **Panel rejected** — Check distinct IDs and TEE eligibility before retrying.
- **Incomplete input** — Check the report for truncation and split large files into smaller excerpts.

## Related Video Episodes

| Episode | Topic | Status |
|---|---|---|
| 06 | Get a Multi-Model Code Review Before You Merge | [Watch Ep 06](https://youtu.be/EE_BJokzUrE) |
