# Build a swarm for parallel investigations

Give independent workers separate questions and collect short answers in one Antigravity conversation. Choose Gemini as the coordinator or launch a session with models from multiple providers.

**Before you start** — Have Google Antigravity installed with native `/swarm` support, Python 3.10+ and the bridge. Set `NEAR_AI_KEY` for NEAR AI workers and configure credentials for any other paid providers you select. Only local routes need a running model server.

## Pattern one — Keep Gemini coordinating

```bash
agy-bridge pro setup --with-swarm
```

Look for the optional swarm skill in the installation summary. This gives workers instructions for readiness checks and short acknowledgments. Antigravity supplies the orchestration. Open a fresh conversation after installation.

```bash
agy-bridge doctor --swarm
```

Check model configuration, peer availability, quotas and active leases. An unknown quota means the check could not establish remaining capacity. Confirm it with the provider before starting several paid workers together.

If a task requires a shared Colab GPU, check `agy-bridge colab lease status` for current reservations. Ask the designated worker to claim the runtime before starting its job.

```bash
agy-bridge colab lease acquire --runtime colab-t4 --ttl 3600 --note "worker-a" --json
```

Look for the lease record and expiration. This advisory reservation coordinates cooperating workers. It cannot allocate a GPU or stop another notebook from using one. Keep the lease ID and owner token private. Release with `agy-bridge colab lease release --runtime colab-t4 --lease-id "$LEASE_ID" --owner-token "$OWNER_TOKEN"` using the values from acquisition. Check that the reservation disappears.

## Pattern two — Use a multi-provider Virtual Router

Pick one session below. Inspect the profile first with `agy-bridge privacy explain swarm-budget --json`, substituting your chosen name. Workers may share code with different services and bill concurrently. Use public tasks until you have reviewed every destination.

| Launch command | Expected behavior |
|---|---|
| `agy-bridge run swarm-budget --max-spend-usd 2.0` | Low-cost NEAR AI choices with optional Ollama |
| `agy-bridge run swarm-hybrid --max-spend-usd 2.0` | Mixed routes depending on configured providers |
| `agy-bridge run swarm-tee --max-spend-usd 2.0` | Launch blocked while required attestation remains unverified |

The limit applies to the routed session. Separately invoked tools and GPU runtimes can have their own charges. Check the model picker for the available routes before assigning workers.

## Run a small investigation

In Antigravity enter:

> /swarm Assign one worker to trace argument parsing and another to check documented examples. Use read-only access. Save separate reports and return only paths and finding counts.

Check that each worker has a distinct assignment. For a [staged review](review-code.md), have workers use distinct output paths with `--ack-json` so the shared conversation receives a tiny acknowledgment. Open each report and ask the coordinator to reconcile disagreements against the same revision.

Run `agy-bridge ledger --by-worktree` to compare recorded activity across worker checkouts. Workers sharing a checkout may appear together. Use session identifiers to investigate unexpected totals.

**Undo / Reset** — Stop workers, release your reservation through `agy-bridge colab lease release`, close the session and uninstall the optional plugin with `agy-bridge pro uninstall` if no longer needed.
