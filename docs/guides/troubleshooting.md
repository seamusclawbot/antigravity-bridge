# Find the first failing step

Separate a broken installation from a model or provider failure. Start with the smallest local check and stop as soon as you can reproduce the symptom.

**Before you start** — Have Google Antigravity installed and check for Python 3.10+ in your active environment. Local diagnosis needs no API key. Live provider tests need credentials and local inference requires a running server.

## Match the symptom

| Symptom | Likely cause | Fix |
|---|---|---|
| Installation fails on Python <3.10 | The shell selected an older interpreter | Check `python --version`, create an environment with a supported interpreter and reinstall the bridge there. |
| Missing key despite successful setup | The editor inherited a different environment | Configure the intended account with `agy-bridge init` and restart the host. Avoid printing the secret. |
| Ollama connection refused | Ollama is not running or the URL points elsewhere | Start `ollama serve` and compare its listening address with the connection preview. |
| `ErrNoMessagesFit` before the first reply | The custom model lacks a usable context limit | Check settings synchronization below and reopen the affected session. |
| HTTP 400 mentioning `reasoning_effort` | The model rejects an injected field | Relaunch through the normal proxy without `--direct` and check the profile’s parameter handling. |
| Assistant vanished after moving a virtual environment | The plugin references the previous Python path | Activate the replacement environment, back up plugin customizations, run `agy-bridge ui setup --force` and reload the editor. |

## Climb the diagnostic ladder

1. Run `agy-bridge doctor`. Verify the Python version, executable discovery and profile location. If paths differ between terminals, repeat the check in the shell used to launch Antigravity.
2. Run `agy-bridge sync-settings --dry-run`. Inspect proposed context limits. Back up your settings before running `agy-bridge sync-settings` to apply the changes. Restart the host and retry the original prompt.
3. Run `agy-bridge probe --what-if` to investigate compatibility. Live probes can send test requests and incur charges. Distinguish an unsupported parameter from a transient provider failure before changing profiles.
4. Run `agy-bridge smoke-test --profile lite` for a small live check. Inspect chat and tool results separately. A model may produce text successfully but fail a structured tool request.
5. Run `agy-bridge systems-test --profile lite --limit 1` to narrow the broader live check. Read the reported failure stage before testing additional models.

For persistent context problems, consult the [architecture guide](../internals/architecture.md) for `jetski_state.pbtxt` and `updateModelContext`. For audio inputs, `inspect_local_audio_budget()` can help maintainers distinguish a local size limit from a provider rejection.

## Confirm recovery

In a fresh Antigravity chat ask “Reply with OK without calling tools.” Confirm the reply, then repeat the smallest failing example. Share only redacted diagnostics if the failure persists.

**Undo / Reset** — Restore backed-up settings and reopen the original session after closing diagnostic launches.
