# Review a change with independent models

Get a second opinion on a staged patch and turn conflicting feedback into a regression test. You can also ask reviewers to investigate a failure without proposing edits.

**Before you start** — Have Google Antigravity installed, Python 3.10+, Git, the bridge and a funded NEAR AI key. The hosted examples need no local model server. Choose a repository where you can share the staged changes.

## Limit the review to one decision

Stage only the files involved in a change. Run `git diff --cached` and read every hunk, including deleted lines. A removed credential can still appear in the patch. Unstage unrelated files and replace private fixtures with public examples before proceeding.

```bash
agy-bridge diff-review --staged
```

This sends the staged diff to reviewers and can incur charges for each model. Expect a combined report. Check that the reviewers actually returned answers before interpreting a quiet report as evidence that the change is safe.

## Choose a panel

For a focused question, give the council a concrete invariant. The same sharing and cost considerations apply to every panel run.

```bash
agy-bridge council --preset fast --staged "Can retrying a failed write duplicate a record?"
```

Look for a path through the changed code that supports each answer. Use `--preset frontier` for a difficult cross-module question when the additional cost is justified. Use `--preset tee-security` for a security review with TEE-classified candidates. Check [attestation limits](../guides/private-routing-and-attestation.md) before deciding which inputs qualify.

Read **Consensus Issues** first to find concerns repeated by multiple reviewers. Then inspect **Unique Catches** for a failure that only one reviewer noticed. Agreement can reflect the same mistaken assumption. Ask which line would execute twice and whether a database constraint prevents the duplicate.

## Break a debugging loop

Save just the failing assertion and relevant trace in failure.txt. Strip real identifiers, absolute paths, tokens and environment dumps. The attached evidence travels with the prompt.

```bash
agy-bridge council --template debug-hypotheses --evidence failure.txt "Why did a single retry produce two records?"
```

Compare the predictions. A client sending two requests and a server committing twice can produce the same symptom. Look for a request count or transaction identifier that distinguishes them.

## Bring one finding back into Antigravity

For a fresh review saved to disk, choose an unused private path. This command runs the reviewers again.

```bash
agy-bridge diff-review --staged --out /tmp/review.md --ack-json
```

Expect a compact acknowledgment pointing to the report. Read the file locally and paste one sanitized finding into Antigravity.

> Write a failing test for the reported duplicate write. Simulate a timeout after commit. Leave production files unchanged.

Check that the test fails for the stated reason, then run it again after the fix. Keep the smallest reproducer with the patch.

**Undo / Reset** — Discard only the experimental test changes and remove your temporary evidence and report when finished.
