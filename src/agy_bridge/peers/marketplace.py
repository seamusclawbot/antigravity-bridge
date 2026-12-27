"""Package and validate the self-contained Bridge Council Marketplace plugin."""
from __future__ import annotations

import importlib.resources
import json
import os
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from agy_bridge.attestation.evidence import redact_secrets
from agy_bridge.core.config import VERSION
from agy_bridge.core.fs_safe import safe_atomic_write_text
from agy_bridge.core.privacy import scan_text_for_secrets

PLUGIN_NAME = "bridge-council"
DISPLAY_NAME = "Bridge Council"
PLUGIN_SCHEMA = "https://antigravity.google/schemas/v1/plugin.json"
ALLOWED_LOGO_EXTS = frozenset({".png", ".svg", ".jpg", ".jpeg", ".webp"})
REQUIRED_MANIFEST_KEYS = ("name", "displayName", "version", "description", "logo")
SERVER_REL = "bin/bridge-council-server"
LOGO_REL = "assets/logo.svg"
SKILL_REL = "skills/bridge-council/SKILL.md"
AGY_VALIDATE_TIMEOUT_S = 15

_PLUGIN_README = """# Bridge Council

Multi-model adversarial code review, root-cause debugging hypotheses, two-layer DLP
screening, and hardware-TEE attestation preflight for Google Antigravity.

## Prerequisites

- Python 3.10+ with `agy-bridge` on `PATH` (install with `pip install agy-bridge`).
- Optional: `NEAR_AI_KEY` for NEAR AI models / Layer B TEE `privacy-filter`.
- Optional: `XAI_API_KEY` or `grok` CLI for Grok panel participation.

## Included MCP Tools (`council`)

- `council_review` — Run concurrent 2–4 model adversarial reviews (`review` or `debug-hypotheses` template) with an interactive inline **Consensus Issues vs. Unique Catches** card.
- `privacy_filter` — Run local Layer A regex/entropy DLP scanning and optional Layer B TEE semantic classification with an interactive inline sanitized preview card (zero raw secret echo).
- `tee_attestation_preflight` — Collect nonce- and TLS-bound NEAR AI TEE attestation evidence before routing sensitive work.

## Privacy & Trust Posture

- Evidence-only TEE reporting: `overall` remains `unverified` unless upstream cryptographic verification contracts pass.
- Inline cards use strict SHA-256 Content Security Policies and **explicit Attach** (`updateModelContext`) only — nothing is ever auto-sent.
- Set `AGY_WORKSPACE_TRUSTED=false` (or `--untrusted-workspace`) to block git diff execution and outside-cwd paths in `council_review`.

## Example Prompts

- *"Run a `tee-security` council review on my staged diff and highlight consensus vs. unique catches."*
- *"Use `council_review` with template `debug-hypotheses` on this sanitized failure log."*
- *"Scan this snippet with `privacy_filter` in `redact` mode before sharing it externally."*
"""

_SKILL_MD = """---
name: bridge-council
description: Run multi-model adversarial code reviews, ranked debug-hypotheses diagnostics, two-layer DLP checks, and TEE attestation preflight via the Bridge Council MCP server.
---

# Bridge Council

Use the `council` MCP server tools (bundled in the `bridge-council` plugin) when the user wants independent multi-model review,
root-cause debugging hypotheses, outbound secret screening, or TEE attestation checks.

## Tool Selection

1. **`council_review`**
   - Use `template: "review"` (default) for code, diff, or design reviews.
   - Use `template: "debug-hypotheses"` when stuck on a bug to collect ranked root-cause hypotheses with falsifying experiments and minimal repro steps.
   - Pass `tee_only: true` or `preset: "tee-security"` for sensitive code.
   - Pass `dlp_mode: "redact"` or `strict_dlp: true` when non-TEE models are in the panel.
   - In untrusted workspaces (`AGY_WORKSPACE_TRUSTED=false`), pass sanitized `text` instead of `staged` or `diff_range`.
2. **`privacy_filter`**
   - Run with `mode: "warn"`, `"redact"`, or `"block"` before pasting code or logs to external providers.
   - Set `use_tee_classifier: true` to add Layer B TEE semantic classification when NEAR AI credentials are available.
   - Never echo raw secret values back to the user.
3. **`tee_attestation_preflight`**
   - Call before sending confidential workloads to confirm gateway evidence and check status.
   - Report `overall_trust` accurately; do not claim hardware verification when status is `unverified`.

## Inline Card Etiquette

When inline cards render in chat, let the user review and click **Attach selected findings** or **Attach sanitized summary** manually. Do not assume findings are attached unless present in context.
"""


def _load_packaged_logo() -> str:
    return (
        importlib.resources.files("agy_bridge.resources")
        .joinpath("assets", "logo.svg")
        .read_text(encoding="utf-8")
    )


def _check_safe_plugin_tree(root: Path) -> None:
    for candidate in (
        root,
        root / "assets",
        root / "bin",
        root / "skills",
        root / "skills" / "bridge-council",
    ):
        if candidate.is_symlink():
            raise ValueError("Unsafe plugin directory")


def build_bridge_council_plugin(
    out_dir: Path | str,
    *,
    force: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Generate the self-contained `Bridge Council` Marketplace plugin bundle."""
    root = Path(out_dir).expanduser()
    _check_safe_plugin_tree(root)

    manifest = {
        "$schema": PLUGIN_SCHEMA,
        "name": PLUGIN_NAME,
        "displayName": DISPLAY_NAME,
        "version": VERSION,
        "description": (
            "Multi-model adversarial code review, ranked debug hypotheses, "
            "two-layer DLP filtering, and TEE attestation preflight for Antigravity."
        ),
        "logo": LOGO_REL,
        "suggestedPrompts": [
            "Run a tee-security council review on my staged diff",
            "Generate ranked debug hypotheses for this failure log",
            "Scan this snippet with privacy_filter in redact mode",
        ],
    }
    mcp_config = {
        "mcpServers": {
            "council": {
                "command": "bash",
                "args": [f"${{PLUGIN_ROOT}}/{SERVER_REL}"],
            }
        }
    }
    server_script = (
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        'exec agy-bridge mcp-serve --enable-ui "$@"\n'
    )

    files: dict[str, tuple[str, int]] = {
        "plugin.json": (json.dumps(manifest, indent=2) + "\n", 0o644),
        "README.md": (_PLUGIN_README, 0o644),
        LOGO_REL: (_load_packaged_logo(), 0o644),
        "mcp_config.json": (json.dumps(mcp_config, indent=2) + "\n", 0o644),
        SERVER_REL: (server_script, 0o755),
        SKILL_REL: (_SKILL_MD, 0o644),
    }

    written: list[str] = []
    skipped: list[str] = []
    for rel, (content, mode) in files.items():
        dest = root / rel
        if dest.is_symlink():
            raise ValueError(f"Refusing to overwrite symlink: {dest}")
        if dest.exists() and not force:
            skipped.append(str(dest))
            continue
        if not dry_run:
            safe_atomic_write_text(
                dest,
                content,
                mode=mode,
                allowed_root=root,
                overwrite=force,
            )
        written.append(str(dest))

    return {
        "name": PLUGIN_NAME,
        "displayName": DISPLAY_NAME,
        "version": VERSION,
        "target_dir": str(root),
        "written": written,
        "skipped": skipped,
        "dry_run": bool(dry_run),
    }


def _parse_yaml_frontmatter(text: str) -> dict[str, str] | None:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    fields: dict[str, str] = {}
    for idx in range(1, len(lines)):
        line = lines[idx]
        if line.strip() == "---":
            return fields
        if ":" not in line or line.startswith((" ", "\t")):
            continue
        key, val = line.split(":", 1)
        clean_key = key.strip()
        clean_val = val.strip().strip('"').strip("'")
        if clean_key:
            fields[clean_key] = clean_val
    return None


def _is_within_root(path: Path, root_real: Path) -> bool:
    try:
        path.resolve(strict=False).relative_to(root_real)
        return True
    except ValueError:
        return False


def _validate_svg_logo(svg_text: str) -> str | None:
    try:
        tree = ET.fromstring(svg_text)
    except ET.ParseError as exc:
        return f"Invalid SVG XML: {exc}"
    if tree.tag.split("}")[-1].lower() != "svg":
        return "Logo SVG root element must be <svg>"
    for node in tree.iter():
        tag = node.tag.split("}")[-1].lower()
        if tag in ("script", "foreignobject"):
            return f"Disallowed SVG element <{tag}> in logo"
        for attr_k, attr_v in node.attrib.items():
            if attr_k.split("}")[-1].lower() == "href" and not attr_v.strip().startswith("#"):
                return "External href is not allowed in logo SVG"
    return None


def validate_plugin_dir(
    plugin_dir: Path | str,
    *,
    run_agy_cli: bool = True,
) -> dict[str, Any]:
    """Validate a Marketplace plugin bundle with stdlib checks and optional `agy plugin validate --strict`."""
    raw_dir = Path(plugin_dir).expanduser()
    errors: list[str] = []
    warnings: list[str] = []
    checks: dict[str, bool] = {}
    plugin_name: str | None = None

    if raw_dir.is_symlink():
        return {
            "valid": False,
            "plugin_dir": str(raw_dir),
            "name": None,
            "checks": {"safe_dir": False},
            "errors": ["Plugin directory must not be a symlink"],
            "warnings": [],
            "agy_cli": None,
        }
    if not raw_dir.is_dir():
        return {
            "valid": False,
            "plugin_dir": str(raw_dir),
            "name": None,
            "checks": {"safe_dir": False},
            "errors": [f"Plugin directory not found: {raw_dir}"],
            "warnings": [],
            "agy_cli": None,
        }

    root_real = raw_dir.resolve()
    checks["safe_dir"] = True

    # 1. plugin.json validation
    manifest_path = raw_dir / "plugin.json"
    manifest: dict[str, Any] | None = None
    if manifest_path.is_symlink() or not manifest_path.is_file():
        errors.append("Missing or non-regular plugin.json")
        checks["manifest"] = False
    else:
        try:
            loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            errors.append(f"Invalid plugin.json: {exc}")
            checks["manifest"] = False
        else:
            if not isinstance(loaded, dict):
                errors.append("plugin.json must be a JSON object")
                checks["manifest"] = False
            else:
                manifest = loaded
                missing = [
                    k for k in REQUIRED_MANIFEST_KEYS
                    if not isinstance(manifest.get(k), str) or not str(manifest.get(k)).strip()
                ]
                if missing:
                    errors.append(f"plugin.json missing required string key(s): {', '.join(missing)}")
                prompts = manifest.get("suggestedPrompts")
                if prompts is not None:
                    if (
                        not isinstance(prompts, list)
                        or not (1 <= len(prompts) <= 3)
                        or not all(isinstance(p, str) and p.strip() for p in prompts)
                    ):
                        errors.append("plugin.json suggestedPrompts must be 1-3 non-empty strings")
                plugin_name = manifest.get("name") if isinstance(manifest.get("name"), str) else None
                checks["manifest"] = not missing and (
                    prompts is None
                    or (
                        isinstance(prompts, list)
                        and 1 <= len(prompts) <= 3
                        and all(isinstance(p, str) and p.strip() for p in prompts)
                    )
                )

    # 2. Logo validation
    logo_ok = False
    if manifest and isinstance(manifest.get("logo"), str):
        logo_rel = manifest["logo"].strip()
        logo_path_obj = Path(logo_rel)
        if logo_path_obj.is_absolute() or ".." in logo_path_obj.parts or logo_path_obj.suffix.lower() not in ALLOWED_LOGO_EXTS:
            errors.append(f"Invalid plugin.json logo path: {logo_rel}")
        else:
            logo_file = raw_dir / logo_path_obj
            if logo_file.is_symlink() or not logo_file.is_file() or not _is_within_root(logo_file, root_real):
                errors.append(f"Logo file missing or unsafe: {logo_rel}")
            elif logo_file.stat().st_size == 0:
                errors.append(f"Logo file is empty: {logo_rel}")
            elif logo_file.suffix.lower() == ".svg":
                svg_err = _validate_svg_logo(logo_file.read_text(encoding="utf-8", errors="replace"))
                if svg_err:
                    errors.append(svg_err)
                else:
                    logo_ok = True
            else:
                logo_ok = True
    checks["logo"] = logo_ok

    # 3. mcp_config.json and bin/ executable validation
    bin_ok = True
    mcp_cfg_path = raw_dir / "mcp_config.json"
    if mcp_cfg_path.exists() or mcp_cfg_path.is_symlink():
        if mcp_cfg_path.is_symlink() or not mcp_cfg_path.is_file():
            errors.append("mcp_config.json must be a regular non-symlink file")
            bin_ok = False
        else:
            try:
                mcp_data = json.loads(mcp_cfg_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                errors.append(f"Invalid mcp_config.json: {exc}")
                bin_ok = False
            else:
                servers = mcp_data.get("mcpServers") if isinstance(mcp_data, dict) else None
                if not isinstance(servers, dict) or not servers:
                    errors.append("mcp_config.json must define a non-empty mcpServers object")
                    bin_ok = False
                else:
                    for srv_name, srv_cfg in servers.items():
                        if not isinstance(srv_cfg, dict):
                            errors.append(f"mcpServers.{srv_name} must be an object")
                            bin_ok = False
                            continue
                        for arg in srv_cfg.get("args") or ():
                            if isinstance(arg, str) and arg.startswith("${PLUGIN_ROOT}/"):
                                rel = arg[len("${PLUGIN_ROOT}/"):]
                                target = raw_dir / rel
                                if target.is_symlink() or not target.is_file() or not _is_within_root(target, root_real):
                                    errors.append(f"Referenced MCP script missing or unsafe: {rel}")
                                    bin_ok = False
                                elif rel.startswith("bin/") and not os.access(target, os.X_OK):
                                    errors.append(f"Referenced MCP script is not executable: {rel}")
                                    bin_ok = False

    bin_dir = raw_dir / "bin"
    if bin_dir.is_symlink():
        errors.append("bin/ must not be a symlink")
        bin_ok = False
    elif bin_dir.is_dir():
        for entry in sorted(bin_dir.iterdir()):
            if entry.is_symlink() or not entry.is_file():
                errors.append(f"bin/ entry must be a regular non-symlink file: {entry.name}")
                bin_ok = False
            elif not os.access(entry, os.X_OK):
                errors.append(f"bin/ script is not executable: {entry.name}")
                bin_ok = False
    checks["mcp_and_bin"] = bin_ok

    # 4. Skills frontmatter validation
    skills_ok = True
    skills_dir = raw_dir / "skills"
    if skills_dir.is_symlink():
        errors.append("skills/ must not be a symlink")
        skills_ok = False
    elif skills_dir.is_dir():
        skill_dirs = [p for p in sorted(skills_dir.iterdir()) if p.is_dir() or p.is_symlink()]
        for sdir in skill_dirs:
            if sdir.is_symlink():
                errors.append(f"Skill directory must not be a symlink: {sdir.name}")
                skills_ok = False
                continue
            skill_md = sdir / "SKILL.md"
            if skill_md.is_symlink() or not skill_md.is_file():
                errors.append(f"Missing or unsafe SKILL.md in skills/{sdir.name}")
                skills_ok = False
                continue
            fm = _parse_yaml_frontmatter(skill_md.read_text(encoding="utf-8", errors="replace"))
            if not fm or not fm.get("name") or not fm.get("description"):
                errors.append(f"Invalid YAML frontmatter in skills/{sdir.name}/SKILL.md (need name and description)")
                skills_ok = False
    checks["skills"] = skills_ok

    # 5. Secret hygiene scan across all text files in the bundle
    secrets_found: list[str] = []
    for path in sorted(raw_dir.rglob("*")):
        if path.is_symlink() or not path.is_file() or not _is_within_root(path, root_real):
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        hits = scan_text_for_secrets(content)
        if hits:
            kinds = sorted({str(h.get("kind") or "secret") for h in hits})
            rel = str(path.relative_to(raw_dir))
            secrets_found.append(f"{rel} ({', '.join(kinds)})")
    if secrets_found:
        errors.append(f"Potential secret(s) detected in plugin bundle: {', '.join(secrets_found)}")
    checks["no_secrets"] = not secrets_found

    # 6. Optional `agy plugin validate --strict --json`
    agy_cli_result: dict[str, Any] | None = None
    if run_agy_cli:
        agy_bin = shutil.which("agy")
        if agy_bin:
            try:
                proc = subprocess.run(
                    [agy_bin, "plugin", "validate", "--strict", "--json", str(root_real)],
                    capture_output=True,
                    text=True,
                    timeout=AGY_VALIDATE_TIMEOUT_S,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                agy_cli_result = {"ran": False, "error": redact_secrets(str(exc))}
                warnings.append(f"agy plugin validate could not run: {redact_secrets(str(exc))}")
            else:
                parsed: dict[str, Any] | None = None
                try:
                    raw_parsed = json.loads(proc.stdout) if proc.stdout.strip() else None
                    if isinstance(raw_parsed, dict):
                        parsed = raw_parsed
                except ValueError:
                    parsed = None
                findings = (parsed or {}).get("findings") or []
                agy_cli_result = {
                    "ran": True,
                    "returncode": proc.returncode,
                    "findings": findings,
                }
                for finding in findings:
                    if not isinstance(finding, dict):
                        continue
                    sev = str(finding.get("severity") or "").lower()
                    f_file = str(finding.get("file") or "")
                    f_msg = str(finding.get("message") or "")
                    entry_text = f"agy plugin validate [{f_file}]: {f_msg}" if f_file else f"agy plugin validate: {f_msg}"
                    if sev == "error":
                        errors.append(entry_text)
                    elif sev == "warning":
                        warnings.append(entry_text)
                if proc.returncode != 0 and not any(
                    isinstance(f, dict) and str(f.get("severity") or "").lower() in ("error", "warning")
                    for f in findings
                ):
                    detail = redact_secrets((proc.stderr or proc.stdout).strip())[:240]
                    errors.append(f"agy plugin validate --strict exited {proc.returncode}: {detail}")
        else:
            agy_cli_result = {"ran": False, "reason": "agy not on PATH"}

    return {
        "valid": not errors and (agy_cli_result is None or agy_cli_result.get("returncode", 0) == 0),
        "plugin_dir": str(raw_dir),
        "name": plugin_name,
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
        "agy_cli": agy_cli_result,
    }


def cmd_marketplace(args) -> int:
    """CLI handler for `agy-bridge marketplace build-council|validate`."""
    subcmd = getattr(args, "marketplace_command", None)
    json_out = bool(getattr(args, "json_out", False))

    if subcmd == "build-council":
        out_dir = getattr(args, "out", None)
        if not out_dir:
            msg = "agy-bridge marketplace build-council: --out is required"
            if json_out:
                print(json.dumps({"error": msg}))
            else:
                print(msg)
            return 2
        try:
            result = build_bridge_council_plugin(
                out_dir,
                force=bool(getattr(args, "force", False)),
                dry_run=bool(getattr(args, "dry_run", False)),
            )
        except (OSError, ValueError, FileExistsError) as exc:
            msg = redact_secrets(str(exc))
            if json_out:
                print(json.dumps({"error": msg}))
            else:
                print(f"agy-bridge marketplace build-council: {msg}")
            return 2
        if json_out:
            print(json.dumps(result, indent=2))
        else:
            print(
                f"Built {result['displayName']} ({result['name']} v{result['version']}) "
                f"at {result['target_dir']} "
                f"(written={len(result['written'])}, skipped={len(result['skipped'])}, dry_run={result['dry_run']})"
            )
        return 0

    if subcmd == "validate":
        target_dir = getattr(args, "dir", None)
        if not target_dir:
            msg = "agy-bridge marketplace validate: --dir is required"
            if json_out:
                print(json.dumps({"error": msg}))
            else:
                print(msg)
            return 2
        result = validate_plugin_dir(
            target_dir,
            run_agy_cli=not bool(getattr(args, "no_agy_cli", False)),
        )
        if json_out:
            print(json.dumps(result, indent=2))
        else:
            status = "VALID" if result["valid"] else "INVALID"
            print(f"Plugin {result['name'] or result['plugin_dir']}: {status}")
            for err_msg in result["errors"]:
                print(f"  ERROR: {err_msg}")
            for warn_msg in result["warnings"]:
                print(f"  WARN: {warn_msg}")
        return 0 if result["valid"] else 1

    return 0
