# Choose your team in Bridge Assistant

Inspect your team, usage and readiness inside the Antigravity Desktop App or IDE. Attach the preferences you want to a conversation and open saved review artifacts without leaving the editor.

**Before you start** — Have Google Antigravity installed, Python 3.10+ and the bridge in an environment you plan to keep. Installation and local status need no provider key or local model server. Live checks require credentials for the services you check.

## Install and verify the plugin

```bash
agy-bridge ui setup
```

Check the reported plugin destination. Keep the Python environment at its current location because the plugin needs to launch the installed server later.

<!-- acceptance: workflow-ui-status -->
```bash
agy-bridge ui status --json
```

Look for `installed` set to true and an empty `missing` list. If files are missing or the environment moved, review [troubleshooting](troubleshooting.md) before reinstalling.

Enable the bridge plugin in Antigravity and reload the host. In a fresh chat ask “Call open_agy_bridge_assistant and show my team.” Look for the Team view in the side pane. If you receive only a prose response, check that the host actually invoked the tool.

![Team in the Desktop App](../assets/assistant/app-team.png)

## Choose preferences for this conversation

Review the listed peers and pick a small team for your task. Check any validation messages before saving defaults. Save only choices you want to carry into future work. Keep a note of the previous selection for easy recovery.

Inspect the preferences before attaching them to chat. The attachment becomes part of the conversation context. Remove sensitive notes and check the destination before sending. Ask “Which peers did I select for this task?” Compare the reply with the attached choices. To confirm actual delegation later, look for a named tool invocation.

Open Usage to inspect recorded activity. A quota refresh can contact providers. Use Checks to investigate readiness before requesting paid work, and read the verification verdict separately from model eligibility.

## See the whole workspace

Ask “Call open_agy_bridge_command_center.” The full-page Command Center brings together recent usage, team defaults, model rankings and Colab activity. Copy a proposed command for inspection before running it. This view cannot attach context to a chat.

## Inspect saved files

Ask “Use open_agy_bridge_file_viewer to open the selected review artifact.” File Viewers are read-only. A `.council.json` file shows agreement and unique findings. A `.attest.json` file shows the overall verdict. A `.agy-profile.json` file shows model slot usage.

Choose a regular file within the workspace, at most 2 MiB. If the viewer rejects a symlink, select the original permitted file. Check sensitive fields yourself before sharing a screenshot.

**Undo / Reset** — Restore previous team choices, run `agy-bridge ui uninstall` and reload the host.
