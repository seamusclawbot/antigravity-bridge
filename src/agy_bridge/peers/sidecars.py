"""Desktop-App sidecar.json and advisory fail-open hooks.json generators.

Scope note: ``sidecar.json`` entries are managed by the Antigravity Desktop App
(NOT ``agy --hub`` or headless remote daemons).

Security note: User/workspace Antigravity hooks FAIL OPEN on errors, timeouts,
or malformed JSON since CLI 1.5.25. Generated hooks are defense-in-depth only
and are NEVER the authoritative DLP boundary.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path
from typing import Any

from agy_bridge.core.config import _validate_safe_name
from agy_bridge.core.fs_safe import safe_atomic_write_text

SIDECAR_TEMPLATES = ("bridge-proxy", "bridge-health-digest", "bridge-council-audit")
DESKTOP_APP_SCOPE_NOTE = (
    "Managed by Antigravity Desktop App only (not agy --hub or headless remote daemons)."
)
FAIL_OPEN_HOOK_WARNING = (
    "ADVISORY ONLY: User/workspace Antigravity hooks FAIL OPEN on errors, timeouts, "
    "or malformed JSON since CLI 1.5.25. Defense-in-depth only; NEVER the authoritative DLP boundary."
)
_TZ_RE = re.compile(r"^[A-Za-z0-9_+./-]{1,64}$")
_CRON_RE = re.compile(r"^[0-9*/,\-A-Za-z ]{5,64}$")
_PRETOOL_MATCHER = "run_command|call_mcp_tool|mcp_.*"


def _sidecars_root(target_dir: str | Path | None = None) -> Path:
    root = Path(
        target_dir
        or os.environ.get("AGY_BRIDGE_SIDECARS_DIR")
        or (Path.home() / ".gemini" / "config" / "sidecars")
    ).expanduser()
    if root.is_symlink():
        raise ValueError(f"Unsafe sidecars directory (symlink): {root}")
    return root


def _validate_cron_and_tz(cron: str, tz: str) -> tuple[str, str]:
    clean_cron = " ".join((cron or "").strip().split())
    if not clean_cron or not _CRON_RE.match(clean_cron) or len(clean_cron.split()) != 5:
        raise ValueError(f"Invalid 5-field cron expression: {cron!r}")
    clean_tz = (tz or "").strip()
    if not clean_tz or ".." in clean_tz or not _TZ_RE.match(clean_tz):
        raise ValueError(f"Invalid timezone identifier: {tz!r}")
    return clean_cron, clean_tz


def render_sidecar_json(
    template: str,
    *,
    profile: str = "swarm-tee",
    cron: str = "0 9 * * 1-5",
    tz: str = "UTC",
    workspace_uri: str | None = None,
) -> dict[str, Any]:
    """Render a Desktop-App ``sidecar.json`` dictionary for one of ``SIDECAR_TEMPLATES``."""
    tpl = (template or "").strip()
    if tpl not in SIDECAR_TEMPLATES:
        raise ValueError(
            f"Unknown sidecar template {template!r} (expected one of {', '.join(SIDECAR_TEMPLATES)})"
        )
    safe_profile = _validate_safe_name(profile, "profile")

    if tpl == "bridge-proxy":
        spec: dict[str, Any] = {
            "name": tpl,
            "display_name": f"Bridge Proxy ({safe_profile})",
            "description": f"Persistent loopback GatewayProxy for profile '{safe_profile}'. {DESKTOP_APP_SCOPE_NOTE}",
            "command": os.path.abspath(sys.executable),
            "args": ["-m", "agy_bridge.cli.main", "run", safe_profile],
            "restart_policy": "on-failure",
        }
    elif tpl == "bridge-health-digest":
        clean_cron, clean_tz = _validate_cron_and_tz(cron, tz)
        prompt = (
            "Run `agy-bridge watchdog digest --offline --json` and summarize any "
            "findings, expired Colab leases, or model drift in a short note."
        )
        spec = {
            "name": tpl,
            "display_name": "Bridge Health Digest",
            "description": f"Scheduled zero-LLM health, lease, and drift digest. {DESKTOP_APP_SCOPE_NOTE}",
            "builtin": "schedule",
            "restart_policy": "always",
            "args": [f"CRON_TZ={clean_tz} {clean_cron}", "agentapi", "new-conversation", prompt],
            "agent_permissions": {"allow_commands": ["agy-bridge watchdog digest"]},
        }
    else:
        clean_cron, clean_tz = _validate_cron_and_tz(cron, tz)
        prompt = (
            "Run `agy-bridge watchdog council-audit --staged --preset tee-security "
            "--out ./out/council-audit.md --delegation-receipt` (draft-only, read-only on git)."
        )
        spec = {
            "name": tpl,
            "display_name": "Bridge Council Audit",
            "description": f"Scheduled draft-only read-only git council audit. {DESKTOP_APP_SCOPE_NOTE}",
            "builtin": "schedule",
            "restart_policy": "always",
            "args": [f"CRON_TZ={clean_tz} {clean_cron}", "agentapi", "new-conversation", prompt],
            "agent_permissions": {"allow_commands": ["agy-bridge watchdog council-audit"]},
        }

    if workspace_uri:
        spec["workspace_uri"] = str(workspace_uri).strip()
    return spec


def render_advisory_hooks_json(*, script_path: str) -> dict[str, Any]:
    """Render an advisory ``hooks.json`` template using ``PreToolUse`` with ``timeout: 5``."""
    clean_script = str(script_path or "").strip()
    if not clean_script:
        raise ValueError("script_path must not be empty")
    python_bin = shlex.quote(os.path.abspath(sys.executable))
    script_arg = shlex.quote(clean_script)
    return {
        "_advisory": FAIL_OPEN_HOOK_WARNING,
        "hooks": {
            "PreToolUse": [
                {
                    "matcher": _PRETOOL_MATCHER,
                    "hooks": [
                        {
                            "type": "command",
                            "command": f"{python_bin} {script_arg}",
                            "timeout": 5,
                        }
                    ],
                }
            ]
        },
    }


def render_dlp_hook_script() -> str:
    """Render an executable Python PreToolUse advisory DLP hook script (always fails open)."""
    return '''#!/usr/bin/env python3
"""Advisory Antigravity PreToolUse DLP scanner.

WARNING: User/workspace Antigravity hooks FAIL OPEN on errors, timeouts, or
malformed JSON since CLI 1.5.25. This script is defense-in-depth ONLY and is
NEVER the authoritative DLP boundary. Always enforce DLP in GatewayProxy /
``--strict-dlp`` / ``privacy validate``.
"""
from __future__ import annotations

import json
import sys

MAX_STDIN_BYTES = 256 * 1024


def _collect_strings(obj: object, out: list[str], depth: int = 0) -> None:
    if depth > 8 or len(out) >= 256:
        return
    if isinstance(obj, str):
        if obj:
            out.append(obj)
    elif isinstance(obj, dict):
        for val in obj.values():
            _collect_strings(val, out, depth + 1)
    elif isinstance(obj, list):
        for item in obj:
            _collect_strings(item, out, depth + 1)


def main() -> int:
    try:
        raw = sys.stdin.read(MAX_STDIN_BYTES + 1)
        if len(raw) > MAX_STDIN_BYTES or not raw.strip():
            print(json.dumps({"decision": "allow"}))
            return 0
        payload = json.loads(raw)
        parts: list[str] = []
        _collect_strings(payload, parts)
        combined = "\\n".join(parts)

        from agy_bridge.core.privacy import scan_text_for_secrets

        findings = scan_text_for_secrets(combined)
        if findings:
            kinds = sorted({str(f.get("kind") or "secret") for f in findings if isinstance(f, dict)})
            reason = (
                f"Advisory DLP hook detected {len(findings)} potential secret(s) "
                f"(kinds: {', '.join(kinds)}). Hooks fail open since CLI 1.5.25."
            )
            print(json.dumps({"decision": "ask", "reason": reason}))
        else:
            print(json.dumps({"decision": "allow"}))
    except Exception:
        print(json.dumps({"decision": "allow"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def list_sidecars(target_dir: str | Path | None = None) -> dict[str, Any]:
    """List known sidecar templates and their installation status under ``target_dir``."""
    root = _sidecars_root(target_dir)
    installed: list[dict[str, Any]] = []
    if root.is_dir():
        for tpl in SIDECAR_TEMPLATES:
            tpl_dir = root / tpl
            cfg_path = tpl_dir / "sidecar.json"
            if tpl_dir.is_symlink() or cfg_path.is_symlink():
                installed.append({"template": tpl, "installed": False, "path": str(cfg_path), "unsafe_symlink": True})
            elif cfg_path.is_file():
                installed.append({"template": tpl, "installed": True, "path": str(cfg_path)})
            else:
                installed.append({"template": tpl, "installed": False, "path": str(cfg_path)})
    else:
        for tpl in SIDECAR_TEMPLATES:
            installed.append({"template": tpl, "installed": False, "path": str(root / tpl / "sidecar.json")})
    return {
        "target_dir": str(root),
        "scope": DESKTOP_APP_SCOPE_NOTE,
        "templates": list(SIDECAR_TEMPLATES),
        "sidecars": installed,
    }


def install_sidecar(
    template: str,
    *,
    target_dir: str | Path | None = None,
    force: bool = False,
    dry_run: bool = False,
    profile: str = "swarm-tee",
    cron: str = "0 9 * * 1-5",
    tz: str = "UTC",
    workspace_uri: str | None = None,
) -> dict[str, Any]:
    """Install one Desktop-App ``sidecar.json`` atomically with symlink rejection."""
    root = _sidecars_root(target_dir)
    tpl = (template or "").strip()
    spec = render_sidecar_json(
        tpl,
        profile=profile,
        cron=cron,
        tz=tz,
        workspace_uri=workspace_uri,
    )
    tpl_dir = root / tpl
    dest = tpl_dir / "sidecar.json"
    if tpl_dir.is_symlink() or dest.is_symlink():
        raise ValueError(f"Unsafe sidecar destination (symlink): {dest}")

    written: list[str] = []
    skipped: list[str] = []
    if dest.exists() and not force:
        skipped.append(str(dest))
    else:
        if not dry_run:
            safe_atomic_write_text(
                dest,
                json.dumps(spec, indent=2) + "\n",
                mode=0o600,
                allowed_root=root,
                overwrite=force,
            )
        written.append(str(dest))

    return {
        "target_dir": str(root),
        "template": tpl,
        "written": written,
        "skipped": skipped,
        "dry_run": bool(dry_run),
        "scope": DESKTOP_APP_SCOPE_NOTE,
    }


def uninstall_sidecar(
    template: str,
    *,
    target_dir: str | Path | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Remove a bridge-managed ``sidecar.json`` after verifying its ``name`` matches ``template``."""
    tpl = (template or "").strip()
    if tpl not in SIDECAR_TEMPLATES:
        raise ValueError(
            f"Unknown sidecar template {template!r} (expected one of {', '.join(SIDECAR_TEMPLATES)})"
        )
    root = _sidecars_root(target_dir)
    tpl_dir = root / tpl
    dest = tpl_dir / "sidecar.json"
    if tpl_dir.is_symlink() or dest.is_symlink():
        raise ValueError(f"Unsafe sidecar destination (symlink): {dest}")
    exists = dest.is_file()
    if not exists and dest.exists():
        raise ValueError(f"Refusing to remove non-file sidecar entry: {dest}")
    if exists:
        try:
            metadata = json.loads(dest.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            raise ValueError("Unrecognized sidecar manifest") from exc
        if not isinstance(metadata, dict) or metadata.get("name") != tpl:
            raise ValueError("Unrecognized sidecar manifest")
        if not dry_run:
            dest.unlink()
            if tpl_dir.is_dir() and not tpl_dir.is_symlink() and not any(tpl_dir.iterdir()):
                tpl_dir.rmdir()
    return {
        "target_dir": str(root),
        "template": tpl,
        "removed": exists,
        "dry_run": bool(dry_run),
    }
