# Control where data goes and how much a session spends

Trace the destinations of a request before sharing code. Test secret handling with synthetic text, set a session cap and compare the resulting usage with your provider account.

**Before you start** — Have Google Antigravity installed, Python 3.10+ and the bridge. Offline checks require neither a key nor a local server. The live frontier example requires a funded NEAR AI key.

## Read the route offline

<!-- acceptance: workflow-privacy-explain -->
```bash
agy-bridge privacy explain frontier --json
```

Identify the provider and trust classification for each hop. Include fallback destinations in the decision. A route that starts on a trusted machine can still send a prompt to an external endpoint. Repeat the inspection after changing a profile or enabling a filter.

For each recipient, decide whether it may receive source code, filenames and diagnostic output. If the answer depends on hardware verification, read [private routing and attestation](../guides/private-routing-and-attestation.md) before launching. Use synthetic data while requirements are unresolved.

## Test two-layer data loss prevention

```bash
agy-bridge privacy simulate --profile frontier --dlp redact --text "sample public payload"
```

Read the local scan result. Repeat with an approved fake credential fixture to see what the scanner recognizes. Never paste a live key into a shell command because command history can retain it.

Layer A scans locally. On supported non-TEE routes, `--dlp redact` replaces detected secrets before forwarding. Choose `--strict-dlp` to block detected secrets instead. A clean result can miss customer names, business plans or unusual credential formats. Review the payload yourself.

Layer B adds a semantic check with `--privacy-filter`. This can send content to a separate TEE-classified model before external dispatch and can incur usage charges. Preview that extra destination with `agy-bridge privacy explain frontier --privacy-filter --json`. Leave this option off when policy requires entirely local inspection.

## Put a limit on live work

Check `agy-bridge quota` for reported capacity. Missing values mean remaining capacity is unknown. Confirm balances through the provider before running a large job.

```bash
agy-bridge run frontier --strict-dlp --max-spend-usd 2.0
```

The proxy applies a hard two-dollar session cap to metered requests. A request can be refused before generation if the estimated reservation exceeds the remaining budget. Independent subscriptions and compute rentals require separate limits.

In the launched Antigravity chat ask “Explain binary search in two sentences.” This sends a paid request. Confirm a short reply, then run `agy-bridge ledger --by-peer` to find recorded usage. Compare the provider and amount with the expected route. Reconcile estimates with actual billing before expanding the budget.

## Keep the numbers visible

Run `agy-bridge statusline --snippet` to print the CLI settings fragment. Back up your settings and merge the entry. Reopen Antigravity CLI and look for context, quota, trust and spend indicators. The widget reads local state, so stale snapshots may lag behind a provider dashboard.

**Undo / Reset** — Exit the capped session and restore your previous status line settings. Existing charges remain on the provider account.
