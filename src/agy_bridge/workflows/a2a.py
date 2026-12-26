"""Read-only A2A Agent Card export and validation (`agy-bridge a2a`).

Stdlib-only module emitting sanitized, versioned A2A Agent Cards describing
scoped Antigravity Bridge capabilities, trust tiers, and auth requirements.
"""
from __future__ import annotations

import json
import os
import re
import stat
import sys
import urllib.parse
from pathlib import Path
from typing import Any, Iterable

from agy_bridge.core.config import VERSION
from agy_bridge.core.fs_safe import safe_atomic_write_text
from agy_bridge.core.launchers import _load_profile
from agy_bridge.core.privacy import scan_text_for_secrets
from agy_bridge.core.trust import compile_execution_plan

A2A_PROTOCOL_VERSION = "0.3.0"
A2A_CARD_SCHEMA_VERSION = 1
MAX_A2A_CARD_BYTES = 1 * 1024 * 1024  # 1 MiB
DEFAULT_STDIO_URL = "stdio://agy-bridge/mcp-serve"
DEFAULT_HTTP_URL = "http://127.0.0.1:8765/mcp"
DEFAULT_DOCUMENTATION_URL = "https://github.com/seamusclawbot/antigravity-bridge"
ATTESTATION_HONESTY_NOTE = (
    "Hardware attestation is evidence-only (overall: unverified) "
    "until upstream verification contracts are published."
)
OAUTH_BOUNDARY_NOTE = (
    "Antigravity OAuth 2.0 PKCE client support is not a Bridge authorization server; "
    "HTTP MCP requires a dedicated Bridge bearer token."
)

_LOCAL_HOME_PATH_RE = re.compile(
    r"(?:/Users/(?!you\b)[A-Za-z0-9._-]+|/home/(?!you\b|user\b)[A-Za-z0-9._-]+)"
)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


def _assert_sanitized_card(payload_text: str) -> None:
    """Fail closed if an Agent Card contains secrets, local home paths, or emails."""
    if scan_text_for_secrets(payload_text):
        raise ValueError("A2A Agent Card rejected: secret-like material detected")
    if _LOCAL_HOME_PATH_RE.search(payload_text):
        raise ValueError("A2A Agent Card rejected: local home path detected")
    if _EMAIL_RE.search(payload_text):
        raise ValueError("A2A Agent Card rejected: email address detected")


def _parse_skills_csv(raw: str | Iterable[str] | None) -> list[str] | None:
    if raw is None:
        return None
    if isinstance(raw, str):
        items = [part.strip() for part in raw.split(",") if part.strip()]
    else:
        items = [str(part).strip() for part in raw if str(part).strip()]
    return items if items else None


def _base_skill_defs() -> list[dict[str, Any]]:
    return [
        {
            "id": "tee_attestation_preflight",
            "name": "TEE Attestation Preflight",
            "description": (
                "Collect nonce- and TLS-bound hardware attestation evidence before routing sensitive work "
                "(evidence-only: overall remains unverified until upstream contracts are published)."
            ),
            "tags": ["tee", "attestation", "security", "read-only"],
            "inputModes": ["application/json"],
            "outputModes": ["application/json"],
            "x-trust-tier": "evidence_only",
        },
        {
            "id": "privacy_filter",
            "name": "Two-Layer DLP Privacy Filter",
            "description": (
                "Scan and optionally redact secrets/PII via local Layer-A regex/entropy scanning "
                "and opt-in Layer-B NEAR AI TEE semantic classification."
            ),
            "tags": ["dlp", "privacy", "security", "read-only"],
            "inputModes": ["application/json", "text/plain"],
            "outputModes": ["application/json"],
            "x-trust-tier": "local_or_tee",
        },
        {
            "id": "council_review",
            "name": "Multi-Model Council Review",
            "description": (
                "Run concurrent 2-4 model adversarial reviews synthesizing Consensus Issues vs. "
                "Unique Catches with DLP enforcement and optional debug-hypotheses template."
            ),
            "tags": ["code-review", "council", "multi-model", "read-only"],
            "inputModes": ["application/json", "text/plain"],
            "outputModes": ["text/markdown", "application/json"],
            "x-trust-tier": "mixed_or_tee",
        },
    ]


def _swarm_skill_defs() -> list[dict[str, Any]]:
    return [
        {
            "id": "quota_status",
            "name": "Unified Quota Status",
            "description": "Read-only quota snapshot from sanctioned local CLIs and usage ledger (zero credentials).",
            "tags": ["quota", "telemetry", "read-only"],
            "inputModes": ["application/json"],
            "outputModes": ["application/json"],
            "x-trust-tier": "local",
        },
        {
            "id": "semantic_search",
            "name": "Root-Jailed Semantic Code Search",
            "description": (
                "Read-only SQLite vector search strictly root-jailed to server --search-root "
                "with TEE or explicit local embedding backend."
            ),
            "tags": ["search", "code", "root-jailed", "read-only"],
            "inputModes": ["application/json"],
            "outputModes": ["application/json"],
            "x-trust-tier": "local_index_tee_or_local_embed",
        },
    ]


def _build_virtual_router_skill(
    profile_name: str,
    profile_data: dict[str, Any],
) -> dict[str, Any]:
    plan = compile_execution_plan(
        profile_data,
        profile_name=profile_name,
        offline=True,
        allow_lan=False,
    )
    sanitized_routes = [
        {
            "virtual_model_id": r.virtual_id,
            "trust_tier": r.trust.execution_location,
            "eligibility": r.trust.eligibility,
            "attestation": r.trust.attestation,
            "data_policy": r.trust.data_policy,
        }
        for r in plan.routes
    ]
    return {
        "id": "virtual_router",
        "name": f"Virtual Router ({profile_name})",
        "description": (
            f"Sanitized route summary for Bridge profile '{profile_name}' "
            "(zero credentials, zero upstream URLs, zero local paths)."
        ),
        "tags": ["routing", "multi-provider", "trust-tiered", "read-only"],
        "inputModes": ["application/json"],
        "outputModes": ["application/json"],
        "x-trust-tier": "profile_policy",
        "x-attestation-required": bool(plan.attestation_required),
        "x-routes": sanitized_routes,
    }


def build_a2a_skills(
    *,
    enable_swarm_tools: bool = False,
    profile_name: str | None = None,
    profile_data: dict[str, Any] | None = None,
    skills: str | Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    """Build sanitized A2A skill descriptors, applying strict allowlist filtering."""
    catalog: list[dict[str, Any]] = _base_skill_defs()
    if enable_swarm_tools:
        catalog.extend(_swarm_skill_defs())

    if profile_name or profile_data is not None:
        eff_name = (profile_name or "custom").strip() or "custom"
        eff_data = profile_data if profile_data is not None else _load_profile(eff_name)
        catalog.append(_build_virtual_router_skill(eff_name, eff_data))

    requested = _parse_skills_csv(skills)
    if requested is None:
        return catalog

    by_id = {entry["id"]: entry for entry in catalog}
    unknown = sorted(set(requested) - set(by_id.keys()))
    if unknown:
        raise ValueError(
            f"Unknown or disabled A2A skill(s): {', '.join(unknown)}"
        )
    filtered = [by_id[sid] for sid in dict.fromkeys(requested)]
    if not filtered:
        raise ValueError("A2A Agent Card must include at least one skill")
    return filtered


def _validate_card_url(url: str, transport: str) -> str:
    clean = (url or "").strip()
    if not clean:
        raise ValueError("A2A Agent Card 'url' must not be empty")
    parsed = urllib.parse.urlsplit(clean)
    scheme = (parsed.scheme or "").lower()
    if parsed.username or parsed.password or "@" in parsed.netloc:
        raise ValueError("A2A Agent Card 'url' must not contain embedded credentials")
    if transport == "stdio":
        if scheme != "stdio":
            raise ValueError(
                f"transport='stdio' requires a stdio:// URL, got {clean!r}"
            )
    elif transport == "http":
        if scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError(
                f"transport='http' requires an http:// or https:// URL, got {clean!r}"
            )
    else:
        raise ValueError(f"Unsupported transport: {transport!r} (expected 'stdio' or 'http')")
    return clean


def export_a2a_agent_card(
    *,
    name: str = "Antigravity Bridge",
    description: str = (
        "Scoped multi-provider AI governance, two-layer DLP filtering, "
        "evidence-only TEE attestation preflight, and multi-model council review."
    ),
    transport: str = "stdio",
    url: str | None = None,
    enable_swarm_tools: bool = False,
    enable_ui: bool = False,
    skills: str | Iterable[str] | None = None,
    profile_name: str | None = None,
    profile_data: dict[str, Any] | None = None,
    out_path: Path | str | None = None,
) -> dict[str, Any]:
    """Generate, validate, sanitize, and optionally write a read-only A2A Agent Card."""
    clean_transport = (transport or "stdio").strip().lower()
    if clean_transport not in ("stdio", "http"):
        raise ValueError(
            f"Unsupported transport: {transport!r} (expected 'stdio' or 'http')"
        )

    default_url = DEFAULT_STDIO_URL if clean_transport == "stdio" else DEFAULT_HTTP_URL
    card_url = _validate_card_url(url if url is not None else default_url, clean_transport)
    skill_list = build_a2a_skills(
        enable_swarm_tools=enable_swarm_tools,
        profile_name=profile_name,
        profile_data=profile_data,
        skills=skills,
    )

    if clean_transport == "http":
        security_schemes: dict[str, Any] = {
            "bridgeBearer": {
                "type": "http",
                "scheme": "bearer",
                "bearerFormat": "bridge-opaque-token",
                "description": OAUTH_BOUNDARY_NOTE,
            }
        }
        security: list[dict[str, list[str]]] = [{"bridgeBearer": []}]
        auth_model = "dedicated_bridge_bearer_token"
    else:
        security_schemes = {}
        security = []
        auth_model = "local_stdio_process_boundary"

    meta: dict[str, Any] = {
        "schema_version": A2A_CARD_SCHEMA_VERSION,
        "read_only_export": True,
        "transport": clean_transport,
        "http_mcp_status": "watch_opt_in_only",
        "auth_model": auth_model,
        "oauth_note": OAUTH_BOUNDARY_NOTE,
        "trust_posture": {
            "attestation": "evidence_only_unverified",
            "note": ATTESTATION_HONESTY_NOTE,
            "tee_downgrade_allowed": False,
            "external_peers_are_non_tee": True,
        },
    }
    if enable_ui:
        meta["ui_enabled_note"] = (
            "visibility: ['app'] is a presentation hint only; "
            "external and HTTP callers are blocked from app-only tools server-side."
        )

    card: dict[str, Any] = {
        "protocolVersion": A2A_PROTOCOL_VERSION,
        "name": (name or "").strip(),
        "description": (description or "").strip(),
        "version": VERSION,
        "url": card_url,
        "provider": {
            "organization": "antigravity-bridge (independent community project)",
            "url": DEFAULT_DOCUMENTATION_URL,
        },
        "documentationUrl": DEFAULT_DOCUMENTATION_URL,
        "capabilities": {
            "streaming": False,
            "pushNotifications": False,
            "stateTransitionHistory": False,
        },
        "defaultInputModes": ["application/json", "text/plain"],
        "defaultOutputModes": ["application/json", "text/markdown"],
        "securitySchemes": security_schemes,
        "security": security,
        "skills": skill_list,
        "x-agy-bridge": meta,
    }

    report = validate_agent_card(card)
    if not report["valid"]:
        raise ValueError("Invalid generated A2A Agent Card: " + "; ".join(report["errors"]))

    serialized = json.dumps(card, indent=2, sort_keys=True)
    _assert_sanitized_card(serialized)

    if out_path is not None:
        safe_atomic_write_text(Path(out_path).expanduser(), serialized + "\n", mode=0o600)

    return card


def validate_agent_card(card: Any) -> dict[str, Any]:
    """Validate A2A Agent Card schema, HTTP auth requirements, and secret/path hygiene."""
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(card, dict):
        return {
            "valid": False,
            "errors": ["Agent Card must be a JSON object"],
            "warnings": [],
            "skill_count": 0,
            "transport": "unknown",
            "authenticated_http": False,
        }

    for field in ("protocolVersion", "name", "description", "version", "url"):
        val = card.get(field)
        if not isinstance(val, str) or not val.strip():
            errors.append(f"Missing or empty required string field: {field}")

    raw_url = card.get("url") if isinstance(card.get("url"), str) else ""
    parsed = urllib.parse.urlsplit(raw_url.strip())
    scheme = (parsed.scheme or "").lower()
    transport = "http" if scheme in ("http", "https") else ("stdio" if scheme == "stdio" else "unknown")
    if raw_url.strip():
        if parsed.username or parsed.password or "@" in parsed.netloc:
            errors.append("Card 'url' must not contain embedded credentials/userinfo")
        if scheme not in ("stdio", "http", "https"):
            errors.append(f"Unsupported URL scheme {scheme!r} (expected stdio, http, or https)")
        if scheme in ("http", "https") and not parsed.netloc:
            errors.append("HTTP/HTTPS card URL must include a host")

    schemes = card.get("securitySchemes")
    sec_reqs = card.get("security")
    authenticated_http = False
    if scheme in ("http", "https"):
        if not isinstance(schemes, dict) or not schemes:
            errors.append("HTTP/HTTPS Agent Card must define non-empty 'securitySchemes'")
        if not isinstance(sec_reqs, list) or not sec_reqs:
            errors.append("HTTP/HTTPS Agent Card must define non-empty 'security' requirements")
        if isinstance(schemes, dict) and isinstance(sec_reqs, list) and schemes and sec_reqs:
            referenced = []
            for req in sec_reqs:
                if not isinstance(req, dict) or not req:
                    errors.append("Each entry in 'security' must be a non-empty object")
                    continue
                for s_name in req.keys():
                    if s_name not in schemes:
                        errors.append(f"Security requirement references undefined scheme: {s_name}")
                    else:
                        referenced.append(s_name)
            authenticated_http = bool(referenced)
    else:
        if schemes is not None and not isinstance(schemes, dict):
            errors.append("'securitySchemes' must be an object when present")
        if sec_reqs is not None and not isinstance(sec_reqs, list):
            errors.append("'security' must be an array when present")

    caps = card.get("capabilities")
    if not isinstance(caps, dict):
        errors.append("Missing or invalid 'capabilities' object")
    else:
        for k, v in caps.items():
            if not isinstance(v, bool):
                errors.append(f"capability '{k}' must be a boolean")

    for mode_field in ("defaultInputModes", "defaultOutputModes"):
        modes = card.get(mode_field)
        if not isinstance(modes, list) or not modes or not all(isinstance(m, str) and m.strip() for m in modes):
            errors.append(f"'{mode_field}' must be a non-empty list of strings")

    skills = card.get("skills")
    seen_ids: set[str] = set()
    skill_count = 0
    if not isinstance(skills, list) or not skills:
        errors.append("'skills' must be a non-empty list")
    else:
        for idx, entry in enumerate(skills):
            if not isinstance(entry, dict):
                errors.append(f"skills[{idx}] must be an object")
                continue
            skill_count += 1
            for req_str in ("id", "name", "description"):
                v = entry.get(req_str)
                if not isinstance(v, str) or not v.strip():
                    errors.append(f"skills[{idx}].{req_str} must be a non-empty string")
            sid = entry.get("id")
            if isinstance(sid, str) and sid.strip():
                if sid in seen_ids:
                    errors.append(f"Duplicate skill id: {sid}")
                seen_ids.add(sid)
            tags = entry.get("tags")
            if not isinstance(tags, list) or not tags or not all(isinstance(t, str) and t.strip() for t in tags):
                errors.append(f"skills[{idx}].tags must be a non-empty list of strings")

    try:
        serialized = json.dumps(card, sort_keys=True)
        _assert_sanitized_card(serialized)
    except ValueError as exc:
        errors.append(str(exc))

    if scheme == "http" and parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
        warnings.append("Non-loopback HTTP card URL should be served over HTTPS/TLS or Tailscale")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "skill_count": skill_count,
        "transport": transport,
        "authenticated_http": authenticated_http,
    }


def _read_card_file_safe(path: Path) -> Any:
    try:
        st = os.lstat(path)
    except OSError as exc:
        raise ValueError(f"Cannot stat Agent Card file: {exc}") from exc
    if stat.S_ISLNK(st.st_mode):
        raise ValueError("Refusing to read Agent Card from a symlink")
    if not stat.S_ISREG(st.st_mode):
        raise ValueError("Agent Card path must be a regular file")
    if st.st_size > MAX_A2A_CARD_BYTES:
        raise ValueError(f"Agent Card exceeds {MAX_A2A_CARD_BYTES} bytes limit")
    try:
        raw = path.read_text(encoding="utf-8")
        return json.loads(raw)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise ValueError(f"Invalid Agent Card JSON: {exc}") from exc


def cmd_a2a(args) -> int:
    """CLI handler for `agy-bridge a2a {export,validate}`."""
    subcmd = getattr(args, "a2a_command", None)
    if subcmd == "export":
        try:
            card = export_a2a_agent_card(
                name=getattr(args, "name", "Antigravity Bridge"),
                description=getattr(
                    args,
                    "description",
                    "Scoped multi-provider AI governance, two-layer DLP filtering, "
                    "evidence-only TEE attestation preflight, and multi-model council review.",
                ),
                transport=getattr(args, "transport", "stdio"),
                url=getattr(args, "url", None),
                enable_swarm_tools=bool(getattr(args, "enable_swarm_tools", False)),
                enable_ui=bool(getattr(args, "enable_ui", False)),
                skills=getattr(args, "skills", None),
                profile_name=getattr(args, "profile", None),
                out_path=getattr(args, "out", None),
            )
        except (ValueError, SystemExit) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2

        if getattr(args, "out", None) and not getattr(args, "json_out", False):
            print(f"Exported sanitized A2A Agent Card ({len(card['skills'])} skills) to {args.out}")
        else:
            print(json.dumps(card, indent=2, sort_keys=True))
        return 0

    if subcmd == "validate":
        target = Path(getattr(args, "path", "")).expanduser()
        try:
            data = _read_card_file_safe(target)
        except ValueError as exc:
            report = {
                "valid": False,
                "errors": [str(exc)],
                "warnings": [],
                "skill_count": 0,
                "transport": "unknown",
                "authenticated_http": False,
            }
            if getattr(args, "json_out", False):
                print(json.dumps(report, indent=2, sort_keys=True))
            else:
                print(f"INVALID: {exc}", file=sys.stderr)
            return 2

        report = validate_agent_card(data)
        if getattr(args, "json_out", False):
            print(json.dumps(report, indent=2, sort_keys=True))
        elif report["valid"]:
            print(
                f"VALID A2A Agent Card (transport={report['transport']}, "
                f"skills={report['skill_count']}, authenticated_http={report['authenticated_http']})"
            )
            for warn in report["warnings"]:
                print(f"warning: {warn}", file=sys.stderr)
        else:
            print("INVALID A2A Agent Card:", file=sys.stderr)
            for err in report["errors"]:
                print(f"  - {err}", file=sys.stderr)
        return 0 if report["valid"] else 2

    print("error: specify an a2a subcommand: export or validate", file=sys.stderr)
    return 2
