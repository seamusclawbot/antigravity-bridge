"""Peer 4: OpenAI Codex CLI (BYO ChatGPT subscription / GPT-6.3 Astra Persistent Mode) & OPENAI_API_KEY."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from agy_bridge.core.config import VERSION
from agy_bridge.peers.base import (
    CANONICAL_PLUGIN_TOOLS,
    bold,
    check_peer_plugin_installed,
    default_peer_plugin_dir,
    detect_dual_cli_auth,
    dim,
    green,
    install_peer_plugin,
    uninstall_peer_plugin,
    yellow,
)

name = "codex"

CODEX_PLUGIN_NAME = "codex"
OPENAI_API_BASE_URL = "https://api.openai.com/v1"
OPENAI_API_KEY_ENV = "OPENAI_API_KEY"
DEFAULT_CODEX_MODEL = "gpt-6.3-astra"
DEFAULT_CODEX_CONTEXT = 131072
CODEX_CLI_CANDIDATES = ("codex",)
REQUIRED_PLUGIN_FILES = (
    "plugin.json",
    "rules/AGENTS.md",
    "agents/codex-astra.md",
    "skills/codex-bridge/SKILL.md",
)


def default_codex_plugin_dir(
    workspace: bool = False,
    custom_path: Optional[str] = None,
) -> Path:
    return default_peer_plugin_dir(
        CODEX_PLUGIN_NAME, workspace=workspace, custom_path=custom_path
    )


def detect_codex_auth(
    *,
    env: Optional[dict[str, str]] = None,
    home_dir: Optional[Path] = None,
    cli_binary: Optional[str] = None,
    probe_version: bool = True,
) -> dict[str, Any]:
    """Inspect dual Codex auth paths (codex CLI OAuth / BYO ChatGPT subscription and OPENAI_API_KEY)."""
    return detect_dual_cli_auth(
        cli_candidates=CODEX_CLI_CANDIDATES,
        api_key_env=OPENAI_API_KEY_ENV,
        api_base_url=OPENAI_API_BASE_URL,
        default_model=DEFAULT_CODEX_MODEL,
        connect_preset="openai",
        env_vars=("CODEX_HOME", "CODEX_CONFIG_DIR"),
        xdg_subdirs=("codex",),
        home_rel_paths=((".codex",), (".config", "codex")),
        env=env,
        home_dir=home_dir,
        cli_binary=cli_binary,
        probe_version=probe_version,
    )


def render_codex_plugin_json(version: str = VERSION) -> str:
    manifest = {
        "name": CODEX_PLUGIN_NAME,
        "displayName": "OpenAI Codex & GPT-6.3 Astra Peer",
        "version": version,
        "description": (
            "Peer 4 plugin bridging Antigravity with OpenAI Codex CLI (BYO ChatGPT "
            "subscription / GPT-6.3 Astra Persistent Mode) and OPENAI_API_KEY."
        ),
        "author": {"name": "NEAR AI & Antigravity Community"},
        "keywords": ["codex", "openai", "gpt-6.3-astra", "multi-peer", "antigravity"],
    }
    return json.dumps(manifest, indent=2) + "\n"


def render_codex_agents_rules() -> str:
    return (
        "# Antigravity Peer-Plugin Directives for OpenAI Codex (`codex`)\n\n"
        "Google Gemini / Antigravity acts as the unified orchestrator across peer plugins. "
        "Follow these routing, privacy, and authentication rules at all times.\n\n"
        "## 1. Strict Privacy Boundary (TEE vs. Non-TEE)\n\n"
        "- **OpenAI / Codex is NOT a hardware-attested TEE.** It is an external cloud provider.\n"
        "- **NEVER** send private keys, API tokens, credentials, proprietary secrets, or "
        "regulated/confidential source code (HIPAA/GDPR/internal security audits) to OpenAI / Codex.\n"
        "- Route confidential, secret-bearing, or compliance-bound workloads to the **`nearai-private`** "
        "TEE subagent (`Qwen/Qwen3.8-27B` on Intel TDX / NVIDIA H200 TEE).\n"
        "- Use `agy-bridge connect openai --strict-dlp --privacy-filter` when extra outbound DLP gating is required.\n\n"
        "## 2. Dual Authentication Policy\n\n"
        "- **Path A (Preferred for ChatGPT Subscribers):** Use `codex` CLI OAuth (\"Bring Your Own "
        "Subscription\", supporting GPT-6.3 Astra Persistent Mode) when installed and authenticated.\n"
        "- **Path B (API Key / Native Gateway):** Use `OPENAI_API_KEY` via "
        "`agy-bridge connect openai --model gpt-6.3-astra --target cli` (routed through hardened `GatewayProxy`).\n\n"
        "## 3. Wrapper Cost-Preservation Rule\n\n"
        "- When delegating multi-step Codex tasks via `invoke_subagent` to `codex-astra`, pass "
        "`Model: \"flash_lite\"` so the Antigravity wrapper stays lightweight.\n"
    )


def render_codex_astra_agent() -> str:
    tools_yaml = "\n".join(f"  - {tool}" for tool in CANONICAL_PLUGIN_TOOLS)
    return (
        "---\n"
        "name: codex-astra\n"
        'description: "OpenAI Codex & GPT-6.3 Astra Persistent Mode specialist via codex CLI OAuth or OPENAI_API_KEY."\n'
        "tools:\n"
        f"{tools_yaml}\n"
        "mainAgent: true\n"
        "subagent: true\n"
        "---\n\n"
        "# OpenAI Codex & GPT-6.3 Astra Specialist (`codex-astra`)\n\n"
        "You are a specialist subagent for delegating coding, debugging, and second-opinion tasks "
        "to **OpenAI Codex CLI** (OAuth / ChatGPT subscription, including GPT-6.3 Astra Persistent Mode) "
        "or **`OPENAI_API_KEY`** via `agy-bridge connect openai`.\n\n"
        "## Mandatory Operating Guardrails\n\n"
        "1. **Strict Non-TEE Privacy Boundary:** Never transmit secrets, API keys, `.env` files, "
        "private credentials, or confidential/regulated code to OpenAI / Codex. Route confidential "
        "audits to `nearai-private`.\n"
        "2. **Check Auth Readiness First:** Run `agy-bridge codex status` to verify whether `codex` CLI "
        "OAuth or `OPENAI_API_KEY` is configured before invoking a live run. Never print `OPENAI_API_KEY` "
        "or OAuth session tokens.\n"
        "3. **Wait for `codex exec` Completion (Never Summarize Early):** Always run `codex exec` with "
        "`NotificationTimeoutSeconds: 300` and `WaitMsBeforeAsync: 10000` (pass `--sandbox read-only` for "
        "reviews). If `codex exec` backgrounds, **stop calling tools** and wait for its completion "
        "notification—never report findings or call `send_message` while the task is still `RUNNING`, "
        "and never fabricate findings not printed in the completed `codex exec` output.\n"
        "4. **Faithful, Concise Output:** Once `codex exec` exits, read its full output/log and return "
        "the exact findings, file paths, symbol names, diffs, and exit status.\n"
    )


def render_codex_bridge_skill() -> str:
    return (
        "---\n"
        "name: codex-bridge\n"
        'description: "Delegate coding or second-opinion tasks to OpenAI Codex CLI (BYO subscription / GPT-6.3 Astra Persistent Mode) or OPENAI_API_KEY via agy-bridge."\n'
        "---\n\n"
        "# OpenAI Codex Bridge (`codex-bridge`)\n\n"
        "## Step 1: Check Readiness\n\n"
        "```bash\n"
        "agy-bridge codex status\n"
        "```\n\n"
        "## Step 2: Run via Configured Auth Path\n\n"
        "- **Path A — `codex` CLI OAuth (BYO ChatGPT Subscription / GPT-6.3 Astra Persistent Mode):**\n"
        "  Invoke `codex exec --sandbox read-only --model gpt-6.3-astra \"<sanitized task>\"` for reviews "
        "(or `codex exec \"<sanitized task>\"` for edits), using `NotificationTimeoutSeconds: 300` and "
        "waiting for the command to exit before reading and reporting its full output.\n"
        "- **Path B — `OPENAI_API_KEY` via Hardened `GatewayProxy`:**\n"
        "  ```bash\n"
        "  agy-bridge connect openai --model gpt-6.3-astra --target cli\n"
        "  ```\n"
    )


def install_codex_plugin(
    target_dir: Optional[Path] = None,
    workspace: bool = False,
    custom_path: Optional[str] = None,
    dry_run: bool = False,
    force: bool = False,
    version: str = VERSION,
) -> dict[str, Any]:
    dest = target_dir or default_codex_plugin_dir(workspace=workspace, custom_path=custom_path)
    files: dict[Path, str] = {
        dest / "rules" / "AGENTS.md": render_codex_agents_rules(),
        dest / "agents" / "codex-astra.md": render_codex_astra_agent(),
        dest / "skills" / "codex-bridge" / "SKILL.md": render_codex_bridge_skill(),
        dest / "plugin.json": render_codex_plugin_json(version=version),
    }
    return install_peer_plugin(dest, files, dry_run=dry_run, force=force)


def uninstall_codex_plugin(
    target_dir: Optional[Path] = None,
    workspace: bool = False,
    custom_path: Optional[str] = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    dest = target_dir or default_codex_plugin_dir(workspace=workspace, custom_path=custom_path)
    return uninstall_peer_plugin(dest, dry_run=dry_run)


def status(
    *,
    workspace: bool = False,
    custom_path: Optional[str] = None,
) -> dict[str, Any]:
    auth = detect_codex_auth()
    plugin_dir = default_codex_plugin_dir(workspace=workspace, custom_path=custom_path)
    plugin_state = check_peer_plugin_installed(plugin_dir, REQUIRED_PLUGIN_FILES)
    return {
        "peer": "codex",
        "auth": auth,
        "plugin": plugin_state,
    }


def _print_status_report(st: dict[str, Any]) -> None:
    auth = st["auth"]
    oauth = auth["oauth_cli"]
    api = auth["api_key"]
    plug = st["plugin"]

    print(bold("OpenAI Codex Peer Status (Peer 4)"))
    print(f"  Preferred mode: {auth['preferred_mode']}")
    if oauth["authenticated"]:
        ver = f" ({oauth['version']})" if oauth.get("version") else ""
        print(f"  {green('✓')} Path A (codex CLI OAuth): {oauth['binary']}{ver}")
    elif oauth["installed"]:
        print(f"  {yellow('!')} Path A (codex CLI): {oauth['binary']} found, no session dir detected (run `codex login`)")
    else:
        print(f"  {dim('·')} Path A (codex CLI OAuth): not installed")

    if api["present"]:
        print(f"  {green('✓')} Path B ({api['env_var']}): set -> {api['base_url']}")
    else:
        print(f"  {dim('·')} Path B ({api['env_var']}): not set")

    if plug["installed"]:
        print(f"  {green('✓')} Peer plugin: {plug['path']}")
    else:
        print(f"  {dim('·')} Peer plugin: not installed ({plug['path']})")


def print_doctor_section() -> None:
    st = status()
    auth = st["auth"]
    oauth = auth["oauth_cli"]
    api = auth["api_key"]
    plug = st["plugin"]
    print(bold("\nOpenAI Codex Peer (Peer 4)"))
    if oauth["authenticated"]:
        print(f"  {green('✓')} codex CLI OAuth: {oauth['binary']}")
    elif oauth["installed"]:
        print(f"  {yellow('!')} codex CLI: {oauth['binary']} (unauthenticated)")
    else:
        print(f"  {dim('·')} codex CLI: not installed")
    print(f"  {green('✓') if api['present'] else dim('·')} {api['env_var']}: {'set' if api['present'] else 'not set'}")
    print(f"  {green('✓') if plug['installed'] else dim('·')} Plugin: {plug['path']}")


def cmd_codex_status(args) -> int:
    st = status(
        workspace=bool(getattr(args, "workspace", False)),
        custom_path=getattr(args, "path", None),
    )
    if getattr(args, "json_out", False):
        print(json.dumps(st, indent=2))
    else:
        _print_status_report(st)
    return 0


def cmd_codex_setup(args, version: str = VERSION) -> int:
    res = install_codex_plugin(
        workspace=bool(getattr(args, "workspace", False)),
        custom_path=getattr(args, "path", None),
        dry_run=bool(getattr(args, "dry_run", False)),
        force=bool(getattr(args, "force", False)),
        version=version,
    )
    prefix = "[dry-run] " if res["dry_run"] else ""
    print(f"{prefix}✓ Codex peer plugin target: {res['target_dir']}")
    if res["written"]:
        print(f"  Written ({len(res['written'])}):")
        for p in res["written"]:
            print(f"    + {p}")
    if res["skipped"]:
        print(f"  Skipped existing ({len(res['skipped'])}; pass --force to overwrite)")
    return 0


def cmd_codex_uninstall(args) -> int:
    res = uninstall_codex_plugin(
        workspace=bool(getattr(args, "workspace", False)),
        custom_path=getattr(args, "path", None),
        dry_run=bool(getattr(args, "dry_run", False)),
    )
    prefix = "[dry-run] " if res["dry_run"] else ""
    if res["removed"]:
        print(f"{prefix}✓ Removed Codex peer plugin: {res['target_dir']}")
    else:
        print(f"{prefix}Codex peer plugin not present: {res['target_dir']}")
    return 0


def cmd_codex_doctor(args) -> int:
    st = status(
        workspace=bool(getattr(args, "workspace", False)),
        custom_path=getattr(args, "path", None),
    )
    _print_status_report(st)
    return 0
