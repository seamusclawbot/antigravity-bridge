# Legacy launchers and compatibility

Existing shell scripts can continue to open their configured Antigravity sessions while you migrate individual commands to the installed bridge. Use this mapping to distinguish the package command from wrappers that depend on a checkout.

**Before you start** — Have Google Antigravity installed and Python 3.10+. Help commands need no key or local model server. A live launch requires credentials or a running server appropriate to its profile.

| Existing invocation | Current equivalent |
|---|---|
| `./nearai_agy.py doctor` | `agy-bridge doctor` |
| `nearai-agy list-profiles` | `agy-bridge list-profiles` |
| `./bin/nearai-qwen` | `agy-bridge run qwen` |
| `./bin/nearai-ide-frontier` | `agy-bridge run frontier --target ide` |
| `./bin/nearai-app-lite` | `agy-bridge run lite --target app` |

The root Python file is a compatibility shim for source checkouts. The installed `nearai-agy` alias shares the package entry point. Both can display the canonical program name in help and diagnostic output. Update scripts that parse the old banner.

## Maintain a forwarder

Use `agy-bridge build --help` to inspect the available targets. Run `agy-bridge build qwen` when you intend to generate the profile launcher. Inspect the reported output path and compare any existing customization before replacing a wrapper in scheduled work.

The `./bin/nearai-*` profile forwarders depend on their launch environment. Keep their supporting files together. Check relative paths after moving a checkout and confirm the scheduled account has access to the intended interpreter.

## Validate a migration

Compare profile and target selections before sending a live request. A hosted model receives your prompt and may charge for it. In Antigravity ask “Reply with OK.” Check the selected model and response, then update one automation at a time.

**Undo / Reset** — Close the test session and restore the previous invocation from your script backup.

For new installations follow the [Quick Start](../QUICKSTART.md).
