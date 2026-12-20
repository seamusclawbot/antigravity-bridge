"""Peer 5: Claude Code CLI (BYO Claude subscription) & ANTHROPIC_API_KEY."""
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

name = "claude"

CLAUDE_PLUGIN_NAME = "claude-code"
ANTHROPIC_API_BASE_URL = "https://api.anthropic.com/v1"
ANTHROPIC_API_KEY_ENV = "ANTHROPIC_API_KEY"
DEFAULT_CLAUDE_MODEL = "claude-sonnet-5-5"
DEFAULT_CLAUDE_CONTEXT = 200000
CLAUDE_CLI_CANDIDATES = ("claude",)
REQUIRED_PLUGIN_FILES = (
    "plugin.json",
    "rules/AGENTS.md",
    "agents/claude-code.md",
    "skills/claude-code-bridge/SKILL.md",
)


def default_claude_plugin_dir(
    workspace: bool = False,
    custom_path: Optional[str] = None,
) -> Path:
    return default_peer_plugin_dir(
        CLAUDE_PLUGIN_NAME, workspace=workspace, custom_path=custom_path
    )


def detect_claude_auth(
    *,
    env: Optional[dict[str, str]] = None,
    home_dir: Optional[Path] = None,
    cli_binary: Optional[str] = None,
    probe_version: bool = True,
) -> dict[str, Any]:
    """Inspect dual Claude auth paths (claude CLI OAuth / BYO Claude subscription and ANTHROPIC_API_KEY)."""
    return detect_dual_cli_auth(
        cli_candidates=CLAUDE_CLI_CANDIDATES,
        api_key_env=ANTHROPIC_API_KEY_ENV,
        api_base_url=ANTHROPIC_API_BASE_URL,
        default_model=DEFAULT_CLAUDE_MODEL,
        connect_preset="anthropic",
        env_vars=("CLAUDE_CONFIG_DIR",),
        xdg_subdirs=("claude",),
        home_rel_paths=((".claude",), (".config", "claude")),
        env=env,
        home_dir=home_dir,
        cli_binary=cli_binary,
        probe_version=probe_version,
    )


def render_claude_plugin_json(version: str = VERSION) -> str:
    manifest = {
        "name": CLAUDE_PLUGIN_NAME,
        "displayName": "Claude Code & Anthropic Peer",
        "version": version,
        "description": (
            "Peer 5 plugin bridging Antigravity with Claude Code CLI (BYO Claude "
            "subscription) and ANTHROPIC_API_KEY."
        ),
        "author": {"name": "NEAR AI & Antigravity Community"},
        "keywords": ["claude", "claude-code", "anthropic", "multi-peer", "antigravity"],
    }
    return json.dumps(manifest, indent=2) + "\n"


def render_claude_agents_rules() -> str:
    return (
        "# Antigravity Peer-Plugin Directives for Claude Code (`claude-code`)\n\n"
        "Google Gemini / Antigravity acts as the unified orchestrator across peer plugins. "
        "Follow these routing, privacy, and authentication rules at all times.\n\n"
        "## 1. Strict Privacy Boundary (TEE vs. Non-TEE)\n\n"
        "- **Anthropic / Claude Code is NOT a hardware-attested TEE.** It is an external cloud provider.\n"
        "- **NEVER** send private keys, API tokens, credentials, proprietary secrets, or "
        "regulated/confidential source code (HIPAA/GDPR/internal security audits) to Anthropic / Claude.\n"
        "- Route confidential, secret-bearing, or compliance-bound workloads to the **`nearai-private`** "
        "TEE subagent (`Qwen/Qwen3.8-27B` on Intel TDX / NVIDIA H200 TEE).\n"
        "- Use `agy-bridge connect anthropic --strict-dlp --privacy-filter` when extra outbound DLP gating is required.\n\n"
        "## 2. Dual Authentication Policy\n\n"
        "- **Path A (Preferred for Claude Subscribers):** Use `claude` CLI OAuth (\"Bring Your Own "
        "Subscription\") when installed and authenticated.\n"
        "- **Path B (API Key / Native Gateway):** Use `ANTHROPIC_API_KEY` via "
        "`agy-bridge connect anthropic --model claude-sonnet-5-5 --target cli` (routed through hardened `GatewayProxy`).\n\n"
        "## 3. Wrapper Cost-Preservation Rule\n\n"
        "- When delegating multi-step Claude Code tasks via `invoke_subagent` to `claude-code`, pass "
        "`Model: \"flash_lite\"` so the Antigravity wrapper stays lightweight.\n"
    )


def render_claude_code_agent() -> str:
    tools_yaml = "\n".join(f"  - {tool}" for tool in CANONICAL_PLUGIN_TOOLS)
    return (
        "---\n"
        "name: claude-code\n"
        'description: "Claude Code & Anthropic specialist via claude CLI OAuth or ANTHROPIC_API_KEY."\n'
        "tools:\n"
        f"{tools_yaml}\n"
        "mainAgent: true\n"
        "subagent: true\n"
        "---\n\n"
        "# Claude Code Specialist (`claude-code`)\n\n"
        "You are a specialist subagent for delegating multi-file refactoring, architecture review, "
        "and coding tasks to **Claude Code CLI** (OAuth / Claude subscription) or **`ANTHROPIC_API_KEY`** "
        "via `agy-bridge connect anthropic`.\n\n"
        "## Mandatory Operating Guardrails\n\n"
        "1. **Strict Non-TEE Privacy Boundary:** Never transmit secrets, API keys, `.env` files, "
        "private credentials, or confidential/regulated code to Anthropic / Claude. Route confidential "
        "audits to `nearai-private`.\n"
        "2. **Check Auth Readiness First:** Run `agy-bridge claude status` to verify whether `claude` CLI "
        "OAuth or `ANTHROPIC_API_KEY` is configured before invoking a live run. Never print `ANTHROPIC_API_KEY` "
        "or OAuth session tokens.\n"
        "3. **Concise Output:** Return verified diffs, test results, and concrete next actions.\n"
    )


def render_claude_bridge_skill() -> str:
    return (
        "---\n"
        "name: claude-code-bridge\n"
        'description: "Delegate refactoring or review tasks to Claude Code CLI (BYO subscription) or ANTHROPIC_API_KEY via agy-bridge."\n'
        "---\n\n"
        "# Claude Code Bridge (`claude-code-bridge`)\n\n"
        "## Step 1: Check Readiness\n\n"
        "```bash\n"
        "agy-bridge claude status\n"
        "```\n\n"
        "## Step 2: Run via Configured Auth Path\n\n"
        "- **Path A — `claude` CLI OAuth (BYO Claude Subscription):**\n"
        "  Invoke `claude -p \"<sanitized task>\"` directly.\n"
        "- **Path B — `ANTHROPIC_API_KEY` via Hardened `GatewayProxy`:**\n"
        "  ```bash\n"
        "  agy-bridge connect anthropic --model claude-sonnet-5-5 --target cli\n"
        "  ```\n"
    )


def install_claude_plugin(
    target_dir: Optional[Path] = None,
    workspace: bool = False,
    custom_path: Optional[str] = None,
    dry_run: bool = False,
    force: bool = False,
    version: str = VERSION,
) -> dict[str, Any]:
    dest = target_dir or default_claude_plugin_dir(workspace=workspace, custom_path=custom_path)
    files: dict[Path, str] = {
        dest / "rules" / "AGENTS.md": render_claude_agents_rules(),
        dest / "agents" / "claude-code.md": render_claude_code_agent(),
        dest / "skills" / "claude-code-bridge" / "SKILL.md": render_claude_bridge_skill(),
        dest / "plugin.json": render_claude_plugin_json(version=version),
    }
    return install_peer_plugin(dest, files, dry_run=dry_run, force=force)


def uninstall_claude_plugin(
    target_dir: Optional[Path] = None,
    workspace: bool = False,
    custom_path: Optional[str] = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    dest = target_dir or default_claude_plugin_dir(workspace=workspace, custom_path=custom_path)
    return uninstall_peer_plugin(dest, dry_run=dry_run)


def status(
    *,
    workspace: bool = False,
    custom_path: Optional[str] = None,
) -> dict[str, Any]:
    auth = detect_claude_auth()
    plugin_dir = default_claude_plugin_dir(workspace=workspace, custom_path=custom_path)
    plugin_state = check_peer_plugin_installed(plugin_dir, REQUIRED_PLUGIN_FILES)
    return {
        "peer": "claude",
        "auth": auth,
        "plugin": plugin_state,
    }


def _print_status_report(st: dict[str, Any]) -> None:
    auth = st["auth"]
    oauth = auth["oauth_cli"]
    api = auth["api_key"]
    plug = st["plugin"]

    print(bold("Claude Code Peer Status (Peer 5)"))
    print(f"  Preferred mode: {auth['preferred_mode']}")
    if oauth["authenticated"]:
        ver = f" ({oauth['version']})" if oauth.get("version") else ""
        print(f"  {green('✓')} Path A (claude CLI OAuth): {oauth['binary']}{ver}")
    elif oauth["installed"]:
        print(f"  {yellow('!')} Path A (claude CLI): {oauth['binary']} found, no session dir detected (run `claude login`)")
    else:
        print(f"  {dim('·')} Path A (claude CLI OAuth): not installed")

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
    print(bold("\nClaude Code Peer (Peer 5)"))
    if oauth["authenticated"]:
        print(f"  {green('✓')} claude CLI OAuth: {oauth['binary']}")
    elif oauth["installed"]:
        print(f"  {yellow('!')} claude CLI: {oauth['binary']} (unauthenticated)")
    else:
        print(f"  {dim('·')} claude CLI: not installed")
    print(f"  {green('✓') if api['present'] else dim('·')} {api['env_var']}: {'set' if api['present'] else 'not set'}")
    print(f"  {green('✓') if plug['installed'] else dim('·')} Plugin: {plug['path']}")


def cmd_claude_status(args) -> int:
    st = status(
        workspace=bool(getattr(args, "workspace", False)),
        custom_path=getattr(args, "path", None),
    )
    if getattr(args, "json_out", False):
        print(json.dumps(st, indent=2))
    else:
        _print_status_report(st)
    return 0


def cmd_claude_setup(args, version: str = VERSION) -> int:
    res = install_claude_plugin(
        workspace=bool(getattr(args, "workspace", False)),
        custom_path=getattr(args, "path", None),
        dry_run=bool(getattr(args, "dry_run", False)),
        force=bool(getattr(args, "force", False)),
        version=version,
    )
    prefix = "[dry-run] " if res["dry_run"] else ""
    print(f"{prefix}✓ Claude Code peer plugin target: {res['target_dir']}")
    if res["written"]:
        print(f"  Written ({len(res['written'])}):")
        for p in res["written"]:
            print(f"    + {p}")
    if res["skipped"]:
        print(f"  Skipped existing ({len(res['skipped'])}; pass --force to overwrite)")
    return 0


def cmd_claude_uninstall(args) -> int:
    res = uninstall_claude_plugin(
        workspace=bool(getattr(args, "workspace", False)),
        custom_path=getattr(args, "path", None),
        dry_run=bool(getattr(args, "dry_run", False)),
    )
    prefix = "[dry-run] " if res["dry_run"] else ""
    if res["removed"]:
        print(f"{prefix}✓ Removed Claude Code peer plugin: {res['target_dir']}")
    else:
        print(f"{prefix}Claude Code peer plugin not present: {res['target_dir']}")
    return 0


def cmd_claude_doctor(args) -> int:
    st = status(
        workspace=bool(getattr(args, "workspace", False)),
        custom_path=getattr(args, "path", None),
    )
    _print_status_report(st)
    return 0
