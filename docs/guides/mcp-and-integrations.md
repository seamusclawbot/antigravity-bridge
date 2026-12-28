# Give another editor access to bridge tools

Connect an MCP client to the bridge and choose which operations it can request. Start with a single tool so you can verify the permissions before exposing additional capabilities.

**Before you start** — Have Google Antigravity installed, Python 3.10+, the bridge and a client that supports Model Context Protocol over standard input and output. Printing configuration needs no API key or running model server. Live tools need credentials or a server for their chosen route.

## Inspect the client configuration

```bash
agy-bridge mcp-serve --print-config
```

Find the executable and arguments in the generated configuration. Confirm the executable belongs to the environment you intend to maintain. A graphical client may have a different search path from your shell. Use the absolute executable path when necessary.

Before copying the entry, restrict the server arguments. The following example prints a configuration for an external caller that can request only an attestation preflight.

```bash
agy-bridge mcp-serve --print-config --allow-tools tee_attestation_preflight --caller-role external
```

Check that the generated entry includes the restrictions. Merge it into the client's MCP settings alongside existing servers. Keep credentials out of shared configuration files. Restart the client and inspect its advertised tools. Expect the preflight tool alone. If other bridge tools appear, check for duplicate server entries before continuing.

## Expand access deliberately

The default tool set includes `privacy_filter` and `council_review` alongside preflight. Use a comma-separated allowlist for approved operations. Calling the filter can send text to a remote model. Council review can distribute a patch to multiple paid reviewers. Test with a public example and check the resulting [usage](../workflows/control-data-and-spend.md).

The external role restricts host-only UI actions. For local search, review `--enable-swarm-tools` and set `--search-root` to a narrow project directory. Inspect embedding destinations before submitting search terms. Leave unrelated workspaces outside the search root.

## Pick an integration by task

| Need | Where to start |
|---|---|
| Advertise capabilities to another agent | Inspect `agy-bridge a2a --help` for sanitized Agent Card export and validation. |
| Embed a launch in a project | Run `agy-bridge adapter status` to check optional SDK support. |
| Queue asynchronous work | Review `agy-bridge batch --help` before sending sanitized jobs to a non-TEE service. |
| Compare model quality | Use `agy-bridge eval --help` to choose a repeatable suite and budget for live calls. |
| Detect catalog changes | Inspect `agy-bridge drift --help` for baseline and comparison options. |
| Schedule health checks | Review `agy-bridge watchdog --help` and test the digest manually first. |
| Configure the Desktop App | Inspect `agy-bridge sidecar --help` for configuration and advisory hooks. |
| Share hardware results | Use `agy-bridge compat --help` to compare sanitized snapshots. |
| Distribute a plugin | Check `agy-bridge marketplace --help` for bundle validation before sharing. |

In Antigravity paste the sanitized tool list and ask “Which tools can send code to another provider?” Compare the answer against your allowlist and remove unnecessary access.

**Undo / Reset** — Remove the added server entry and restart the client. Confirm its bridge tools disappear.
