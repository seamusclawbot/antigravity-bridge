"""Stdlib-only outbound stdio MCP server (`agy-bridge mcp-serve`).

Exposes NEAR AI TEE attestation preflight, two-layer DLP (`privacy_filter`),
and multi-model adversarial review (`council_review`) over JSON-RPC 2.0 stdio
for external coding tools (Codex CLI, Claude Code, Cursor, Zed, Antigravity).
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
import stat
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Iterable, TextIO

from agy_bridge import __version__
from agy_bridge.attestation.evidence import (
    build_verification_summary,
    collect_evidence,
    redact_secrets,
)
from agy_bridge.core.catalog import load_catalog, resolve_api_key
from agy_bridge.core.config import DEFAULT_GATEWAY, _validate_gateway_url, load_config
from agy_bridge.core.ledger import record_ledger_entry
from agy_bridge.core.privacy import (
    DEFAULT_PRIVACY_FILTER_MODEL,
    check_privacy_filter_tee,
    normalize_dlp_mode,
    redact_text_secrets,
    scan_text_for_secrets,
)
from agy_bridge.core.quota import collect_quota_snapshot
from agy_bridge.workflows.council import (
    COUNCIL_PRESETS,
    COUNCIL_TEMPLATES,
    EVIDENCE_KINDS,
    MAX_COUNCIL_INPUT_CHARS,
    collect_review_input,
    format_council_markdown,
    require_tee_model,
    resolve_council_panel,
    run_council,
    sanitize_inline_runtime_evidence,
)
from agy_bridge.workflows.search import (
    DEFAULT_EMBED_MODEL,
    DEFAULT_INDEX_FILENAME,
    DEFAULT_LOCAL_EMBED_MODEL,
    DEFAULT_RERANK_MODEL,
    cosine_similarity,
    fetch_embeddings,
    fetch_local_embeddings,
    rerank_documents,
)

MCP_PROTOCOL_VERSION = "2024-11-05"
SUPPORTED_PROTOCOL_VERSIONS = frozenset({"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"})
MAX_MCP_LINE_BYTES = 4 * 1024 * 1024  # 4 MiB per JSON-RPC message
MAX_MCP_INDEX_BYTES = 50 * 1024 * 1024  # 50 MiB SQLite index cap
MAX_MCP_INDEX_CHUNKS = 10_000
MAX_MCP_SEARCH_RESPONSE_BYTES = 32 * 1024  # 32 KiB returned payload cap

# JSON-RPC 2.0 standard error codes + Bridge server-side auth error code
_ERR_PARSE = -32700
_ERR_INVALID_REQUEST = -32600
_ERR_METHOD_NOT_FOUND = -32601
_ERR_INVALID_PARAMS = -32602
_ERR_INTERNAL = -32603
_ERR_UNAUTHORIZED = -32003

VALID_CALLER_ROLES: frozenset[str] = frozenset({"host", "external"})


def _is_app_only_tool(tool_def: dict[str, Any]) -> bool:
    """Return True when a tool declares ``_meta.ui.visibility == ['app']``."""
    meta = tool_def.get("_meta")
    if not isinstance(meta, dict):
        return False
    ui_meta = meta.get("ui")
    if not isinstance(ui_meta, dict):
        return False
    vis = ui_meta.get("visibility")
    return isinstance(vis, list) and vis == ["app"]


def _parse_allow_tools_csv(raw: str | Iterable[str] | None) -> frozenset[str] | None:
    if raw is None:
        return None
    if isinstance(raw, str):
        items = [part.strip() for part in raw.split(",") if part.strip()]
    else:
        items = [str(part).strip() for part in raw if str(part).strip()]
    if not items:
        raise ValueError("allowed_tools must contain at least one non-empty tool name")
    return frozenset(items)


class _InvalidParamsError(ValueError):
    """Raised when tool or RPC parameters fail schema validation."""


def _tool_text_result(
    payload: Any,
    *,
    is_error: bool = False,
    structured_content: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Wrap a string or JSON-serializable object into an MCP tool call result."""
    if isinstance(payload, str):
        text = payload
    else:
        text = json.dumps(payload, indent=2, sort_keys=True)
    result: dict[str, Any] = {
        "content": [{"type": "text", "text": text}],
        "isError": bool(is_error),
    }
    if structured_content is not None:
        result["structuredContent"] = structured_content
    return result


_NET_RO_ANNOTATIONS = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": True,
}


def _require_bool(args: dict[str, Any], key: str, default: bool = False) -> bool:
    if key not in args or args[key] is None:
        return default
    val = args[key]
    if not isinstance(val, bool):
        raise _InvalidParamsError(f"'{key}' must be a boolean")
    return val


def _effective_origin(url: str) -> tuple[str, str, int]:
    import urllib.parse

    parsed = urllib.parse.urlsplit(url)
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").lower().rstrip(".")
    port = parsed.port or (443 if scheme == "https" else 80)
    return scheme, host, port


def _is_trusted_nearai_host(url: str, configured_url: str) -> bool:
    """Allow credentialed requests only to the exact configured origin or https://*.near.ai:443."""
    scheme, host, port = _effective_origin(url)
    cfg_scheme, cfg_host, cfg_port = _effective_origin(configured_url)
    if not host:
        return False
    if (scheme, host, port) == (cfg_scheme, cfg_host, cfg_port):
        return True
    if scheme == "https" and port == 443 and (host == "near.ai" or host.endswith(".near.ai")):
        return True
    return False


def _resolve_gateway(
    raw_gateway: str | None,
    default_gateway: str | None = None,
    *,
    require_trusted_host: bool = False,
) -> str:
    try:
        cfg = load_config()
    except (Exception, SystemExit):
        cfg = {}
    configured = (default_gateway or "").strip() or str(cfg.get("gateway_url") or DEFAULT_GATEWAY)
    candidate = (raw_gateway or "").strip() or configured
    validated = _validate_gateway_url(str(candidate))
    if require_trusted_host and raw_gateway and raw_gateway.strip():
        if not _is_trusted_nearai_host(validated, configured):
            raise ValueError(
                "client-supplied 'gateway' host is not allowed for credentialed requests; "
                "configure the server with --gateway instead"
            )
    return validated


def _resolve_optional_api_key() -> str:
    try:
        cfg = load_config()
        return resolve_api_key(cfg, prompt=False)
    except (Exception, SystemExit):
        return ""


def _load_offline_catalog() -> dict[str, Any]:
    try:
        cfg = load_config()
        return load_catalog(cfg, offline=True)
    except (Exception, SystemExit):
        return {"models": []}


# ---------------------------------------------------------------------------
# Tool Definitions (MCP tools/list)
# ---------------------------------------------------------------------------

def _require_int(args: dict[str, Any], key: str, default: int, lo: int, hi: int) -> int:
    if key not in args or args[key] is None:
        return default
    val = args[key]
    if isinstance(val, bool) or not isinstance(val, int):
        raise _InvalidParamsError(f"'{key}' must be an integer")
    return max(lo, min(hi, val))


def _require_timeout(args: dict[str, Any], key: str, default: float, lo: float, hi: float) -> float:
    if key not in args or args[key] is None:
        return default
    val = args[key]
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise _InvalidParamsError(f"'{key}' must be a number")
    fval = float(val)
    if not math.isfinite(fval):
        raise _InvalidParamsError(f"'{key}' must be a finite number")
    return max(lo, min(hi, fval))


_BASE_TOOL_DEFS: list[dict[str, Any]] = [
    {
        "name": "tee_attestation_preflight",
        "annotations": dict(_NET_RO_ANNOTATIONS),
        "description": (
            "Verify NEAR AI Cloud TEE hardware attestation (nonce-bound report, "
            "TLS SPKI fingerprint, OHTTP signature, and optional cryptographic "
            "Intel TDX / NVIDIA NRAS verification) before sending sensitive code or prompts."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "model": {
                    "type": "string",
                    "description": "Optional model ID to attest (e.g. 'Qwen/Qwen3.8-27B').",
                },
                "provider": {
                    "type": "string",
                    "description": "Optional provider hint ('vllm', 'chutes', 'tinfoil').",
                },
                "gateway": {
                    "type": "string",
                    "description": "Optional NEAR AI gateway URL override.",
                },
                "verify_crypto": {
                    "type": "boolean",
                    "default": False,
                    "description": "Run full cryptographic Intel TDX / NVIDIA NRAS verification (requires verifiers extras).",
                },
                "allow_out_of_date_tcb": {
                    "type": "boolean",
                    "default": False,
                    "description": "Accept OutOfDate Intel TDX TCB status during cryptographic verification.",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "privacy_filter",
        "annotations": dict(_NET_RO_ANNOTATIONS),
        "description": (
            "Scan and optionally redact secrets or PII in text/diffs using agy-bridge's "
            "two-layer DLP guardrail: Layer A (local regex + Shannon entropy scanner) and "
            "optional Layer B (NEAR AI TEE openai/privacy-filter semantic classifier)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "Prompt, code snippet, or diff to scan.",
                },
                "mode": {
                    "type": "string",
                    "enum": ["warn", "redact", "block"],
                    "default": "warn",
                    "description": "DLP action mode: 'warn' (report), 'redact' (mask), or 'block' (flag as blocked).",
                },
                "use_tee_classifier": {
                    "type": "boolean",
                    "default": False,
                    "description": "Also run Layer B TEE semantic classification via NEAR AI openai/privacy-filter.",
                },
                "gateway": {
                    "type": "string",
                    "description": "Optional NEAR AI gateway URL override for Layer B.",
                },
            },
            "required": ["text"],
            "additionalProperties": False,
        },
    },
    {
        "name": "council_review",
        "annotations": dict(_NET_RO_ANNOTATIONS),
        "description": (
            "Run a multi-model adversarial review (agy-bridge council) across 2-4 frontier or TEE "
            "models concurrently, synthesizing Consensus Issues vs. Unique Catches with automatic "
            "DLP and optional TEE privacy-filter enforcement."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "Code, diff, or design text to review (provide this or staged/diff_range).",
                },
                "staged": {
                    "type": "boolean",
                    "default": False,
                    "description": "Review staged git diff in cwd.",
                },
                "diff_range": {
                    "type": "string",
                    "description": "Git diff range to review (e.g. 'HEAD~1..HEAD').",
                },
                "cwd": {
                    "type": "string",
                    "description": "Working directory for git diff (defaults to server cwd).",
                },
                "preset": {
                    "type": "string",
                    "enum": sorted(COUNCIL_PRESETS.keys()),
                    "default": "frontier",
                    "description": "Panel preset when 'panel' is omitted.",
                },
                "panel": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 2,
                    "maxItems": 4,
                    "description": "Explicit list of 2-4 model IDs.",
                },
                "tee_only": {
                    "type": "boolean",
                    "default": False,
                    "description": "Reject any non-TEE model in the panel.",
                },
                "dlp_mode": {
                    "type": "string",
                    "enum": ["off", "warn", "redact", "block"],
                    "default": "warn",
                    "description": "Local Layer A DLP mode.",
                },
                "strict_dlp": {
                    "type": "boolean",
                    "default": False,
                    "description": "Upgrade DLP mode to 'block'.",
                },
                "privacy_filter": {
                    "type": "boolean",
                    "default": False,
                    "description": "Run Layer B TEE privacy-filter before sending to non-TEE models.",
                },
                "timeout": {
                    "type": "number",
                    "default": 90.0,
                    "description": "Workflow deadline in seconds (clamped 1.0-300.0).",
                },
                "format": {
                    "type": "string",
                    "enum": ["markdown", "json"],
                    "default": "markdown",
                    "description": "Return synthesized Markdown or structured JSON.",
                },
                "template": {
                    "type": "string",
                    "enum": list(COUNCIL_TEMPLATES),
                    "default": "review",
                    "description": "Review template: 'review' (default) or 'debug-hypotheses'.",
                },
                "evidence_text": {
                    "type": "string",
                    "description": "Optional inline sanitized runtime evidence (max 64 KiB, Layer-A redacted).",
                },
                "evidence_kind": {
                    "type": "string",
                    "enum": list(EVIDENCE_KINDS),
                    "default": "log",
                    "description": "Kind of inline runtime evidence provided in 'evidence_text'.",
                },
            },
            "additionalProperties": False,
        },
    },
]

_SWARM_TOOL_DEFS: list[dict[str, Any]] = [
    {
        "name": "quota_status",
        "annotations": dict(_NET_RO_ANNOTATIONS),
        "description": (
            "Read-only unified quota and local usage ledger snapshot from sanctioned CLIs "
            "(agy, colab, grok) and optional local endpoints. Exposes zero credentials or raw stderr."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_local": {
                    "type": "boolean",
                    "default": False,
                    "description": "Probe configured local OpenAI-compatible endpoints.",
                },
                "offline": {
                    "type": "boolean",
                    "default": False,
                    "description": "Skip external CLI/network probes and return offline ledger stats only.",
                },
                "timeout": {
                    "type": "number",
                    "default": 8.0,
                    "description": "Total probe deadline in seconds (clamped 1.0-15.0).",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "semantic_search",
        "annotations": dict(_NET_RO_ANNOTATIONS),
        "description": (
            "Query a pre-built local SQLite semantic code index (read-only on disk, strictly "
            "root-jailed to server --search-root) using a remote NEAR AI TEE embedding call "
            "and opt-in TEE reranking. Note: makes a billable remote TEE API call."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 2000,
                    "description": "Semantic search query (1-2000 characters).",
                },
                "subpath": {
                    "type": "string",
                    "default": ".",
                    "description": "Relative directory inside --search-root containing .agy_search_index.sqlite.",
                },
                "top_k": {
                    "type": "integer",
                    "default": 5,
                    "minimum": 1,
                    "maximum": 20,
                    "description": "Maximum results to return (clamped 1-20).",
                },
                "candidates": {
                    "type": "integer",
                    "default": 20,
                    "minimum": 1,
                    "maximum": 50,
                    "description": "Top cosine candidates considered before optional rerank (clamped 1-50).",
                },
                "use_rerank": {
                    "type": "boolean",
                    "default": False,
                    "description": "Opt-in TEE reranking (additional billable TEE API call).",
                },
                "max_chunk_chars": {
                    "type": "integer",
                    "default": 1200,
                    "minimum": 100,
                    "maximum": 4000,
                    "description": "Maximum characters per chunk before rerank/return (clamped 100-4000).",
                },
                "timeout": {
                    "type": "number",
                    "default": 30.0,
                    "description": "Remote TEE request timeout in seconds (clamped 1.0-60.0).",
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
]

# Backwards-compatible alias for the default 3-tool surface.
_TOOL_DEFS: list[dict[str, Any]] = list(_BASE_TOOL_DEFS)


# ---------------------------------------------------------------------------
# Tool Handlers
# ---------------------------------------------------------------------------


def _handle_tee_attestation_preflight(
    args: dict[str, Any],
    *,
    default_gateway: str | None = None,
    **_unused: Any,
) -> dict[str, Any]:
    raw_gateway = args.get("gateway")
    if raw_gateway is not None and not isinstance(raw_gateway, str):
        raise _InvalidParamsError("'gateway' must be a string")
    try:
        gateway = _resolve_gateway(raw_gateway, default_gateway)
    except ValueError as exc:
        raise _InvalidParamsError(f"invalid gateway URL: {exc}") from exc

    model = args.get("model") or ""
    provider = args.get("provider") or ""
    if not isinstance(model, str) or not isinstance(provider, str):
        raise _InvalidParamsError("'model' and 'provider' must be strings")

    verify_crypto = _require_bool(args, "verify_crypto", False)
    allow_out_of_date = _require_bool(args, "allow_out_of_date_tcb", False)
    accepted_tcb = {"UpToDate", "OutOfDate"} if allow_out_of_date else None

    try:
        result = collect_evidence(
            gateway=gateway,
            model=model.strip(),
            provider=provider.strip(),
            include_tls_fingerprint=True,
            verify_crypto=verify_crypto,
            accepted_tcb_statuses=accepted_tcb,
        )
    except Exception as exc:
        return _tool_text_result(
            {
                "ok": False,
                "gateway": gateway.rstrip("/"),
                "status": "unverified",
                "errors": [redact_secrets(str(exc))],
            }
        )

    summary = result.get("verification_summary") or build_verification_summary(result)
    validation = result.get("validation") or {}
    val_ok = validation.get("valid") is True
    crypto_ok = True
    if verify_crypto:
        gw_q = result.get("gateway_quote_verification")
        if isinstance(gw_q, dict) and gw_q.get("verified") is not True:
            crypto_ok = False
        for mq in result.get("model_quote_verifications") or ():
            if isinstance(mq, dict) and (mq.get("result") or {}).get("verified") is not True:
                crypto_ok = False
        for gq in result.get("gpu_verifications") or ():
            if isinstance(gq, dict) and (gq.get("result") or {}).get("verified") is not True:
                crypto_ok = False

    ok = (not result.get("errors")) and val_ok and crypto_ok
    payload = {
        "ok": ok,
        "gateway": gateway.rstrip("/"),
        "model": model.strip() or None,
        "status": result.get("status", "unverified"),
        "overall_trust": summary.get("overall", "unverified"),
        "checks": validation.get("checks") or {},
        "verification_summary": summary,
        "errors": redact_secrets(result.get("errors") or []),
    }
    return _tool_text_result(payload)


def _handle_privacy_filter(
    args: dict[str, Any],
    *,
    default_gateway: str | None = None,
    **_unused: Any,
) -> dict[str, Any]:
    text = args.get("text")
    if not isinstance(text, str):
        raise _InvalidParamsError("'text' is required and must be a string")

    raw_mode = args.get("mode", "warn")
    if not isinstance(raw_mode, str):
        raise _InvalidParamsError("'mode' must be a string")
    try:
        mode = normalize_dlp_mode(raw_mode)
    except ValueError as exc:
        raise _InvalidParamsError(str(exc)) from exc
    if mode == "off":
        raise _InvalidParamsError("'mode' for privacy_filter must be 'warn', 'redact', or 'block'")

    use_tee = _require_bool(args, "use_tee_classifier", False)

    if mode == "redact":
        redacted_text, local_findings = redact_text_secrets(text)
    else:
        local_findings = scan_text_for_secrets(text)
        redacted_text = None

    tee_result: dict[str, Any] | None = None
    if use_tee:
        raw_gateway = args.get("gateway")
        if raw_gateway is not None and not isinstance(raw_gateway, str):
            raise _InvalidParamsError("'gateway' must be a string")
        try:
            gateway = _resolve_gateway(raw_gateway, default_gateway, require_trusted_host=True)
        except ValueError as exc:
            raise _InvalidParamsError(f"invalid gateway URL: {exc}") from exc
        nearai_key = _resolve_optional_api_key()
        scan_input = redacted_text if redacted_text is not None else text
        tee_result = check_privacy_filter_tee(
            gateway,
            nearai_key,
            scan_input,
            model=DEFAULT_PRIVACY_FILTER_MODEL,
        )

    tee_flagged = bool(tee_result and tee_result.get("flagged"))
    has_findings = bool(local_findings) or tee_flagged
    blocked = mode == "block" and has_findings

    response: dict[str, Any] = {
        "safe": not has_findings,
        "blocked": blocked,
        "mode": mode,
        "local_findings_count": len(local_findings),
        "local_findings": [
            {
                "kind": f["kind"],
                "start": f["start"],
                "end": f["end"],
                "preview": f["match"],
            }
            for f in local_findings
        ],
    }
    if redacted_text is not None:
        response["redacted_text"] = redacted_text
    if tee_result is not None:
        response["tee_classifier"] = tee_result

    kind_counts: dict[str, int] = {}
    for f in local_findings:
        k = str(f.get("kind") or "secret")
        kind_counts[k] = kind_counts.get(k, 0) + 1
    action = "block" if blocked else ("redact" if mode == "redact" else ("warn" if has_findings else "allow"))
    structured: dict[str, Any] = {
        "mode": mode,
        "action": action,
        "safe": not has_findings,
        "blocked": blocked,
        "input_length": len(text),
        "local_findings_count": len(local_findings),
        "finding_kinds": kind_counts,
        "redacted_preview_length": len(redacted_text) if redacted_text is not None else 0,
    }
    if redacted_text is not None:
        structured["redacted_text"] = redacted_text[:8000]
    if tee_result is not None:
        structured["tee_classifier"] = {
            "checked": bool(tee_result.get("checked")),
            "flagged": bool(tee_result.get("flagged")),
            "categories": [str(c) for c in (tee_result.get("categories") or [])],
        }
    return _tool_text_result(response, structured_content=structured)


def _sanitize_council_finding(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": redact_secrets(str(item.get("title") or "")),
        "severity": str(item.get("severity") or "medium"),
        "location": redact_secrets(str(item.get("location") or "general")),
        "description": redact_secrets(str(item.get("description") or "")),
        "recommendation": redact_secrets(str(item.get("recommendation") or "")),
        "agreed_by": [str(m) for m in (item.get("agreed_by") or [])],
        "agreement_count": int(item.get("agreement_count") or len(item.get("agreed_by") or [])),
    }


def _build_council_structured_content(report: dict[str, Any], template: str) -> dict[str, Any]:
    consensus = [_sanitize_council_finding(i) for i in (report.get("consensus_issues") or []) if isinstance(i, dict)]
    unique = [_sanitize_council_finding(i) for i in (report.get("unique_catches") or []) if isinstance(i, dict)]
    by_severity: dict[str, int] = {}
    for issue in consensus + unique:
        sev = issue["severity"]
        by_severity[sev] = by_severity.get(sev, 0) + 1
    priv = report.get("privacy") if isinstance(report.get("privacy"), dict) else {}
    raw_ev = report.get("runtime_evidence") if isinstance(report.get("runtime_evidence"), list) else []
    ev_manifest = [
        {
            "kind": str(e.get("kind") or "log"),
            "label": redact_secrets(str(e.get("label") or "")),
            "bytes": int(e.get("bytes") or 0),
            "truncated": bool(e.get("truncated", False)),
            "dlp_redactions": int(e.get("dlp_redactions") or 0),
        }
        for e in raw_ev
        if isinstance(e, dict)
    ]
    ev_mode = (
        "runtime_evidence_attached"
        if report.get("evidence_mode") == "runtime_evidence_attached" and ev_manifest
        else "static_review_only"
    )
    return {
        "template": str(report.get("template") or template),
        "evidence_mode": ev_mode,
        "runtime_evidence": ev_manifest,
        "panel": [str(m) for m in (report.get("panel") or [])],
        "succeeded": int(report.get("succeeded") or 0),
        "failed": int(report.get("failed") or 0),
        "privacy": {
            "has_non_tee": bool(priv.get("has_non_tee")),
            "dlp_mode": str(priv.get("dlp_mode") or "warn"),
            "dlp_hits": int(priv.get("dlp_hits") or priv.get("local_findings") or 0),
            "privacy_filter_checked": bool(priv.get("privacy_filter_checked") or priv.get("tee_checked")),
        },
        "counts": {
            "consensus": len(consensus),
            "unique": len(unique),
            "by_severity": by_severity,
        },
        "consensus_issues": consensus,
        "unique_catches": unique,
    }


_COUNCIL_ALLOWED_KEYS = frozenset({
    "text",
    "staged",
    "diff_range",
    "cwd",
    "preset",
    "panel",
    "tee_only",
    "dlp_mode",
    "strict_dlp",
    "privacy_filter",
    "timeout",
    "format",
    "template",
    "evidence_text",
    "evidence_kind",
})


def _handle_council_review(
    args: dict[str, Any],
    *,
    default_gateway: str | None = None,
    local_url: str | None = None,
    allow_lan: bool = False,
    untrusted_workspace: bool = False,
    **_unused: Any,
) -> dict[str, Any]:
    extra = sorted(set(args.keys()) - _COUNCIL_ALLOWED_KEYS)
    if extra:
        raise _InvalidParamsError(f"Unexpected parameter(s) for council_review: {', '.join(extra)}")
    text = args.get("text")
    if text is not None and not isinstance(text, str):
        raise _InvalidParamsError("'text' must be a string")
    raw_ev_text = args.get("evidence_text")
    if raw_ev_text is not None and not isinstance(raw_ev_text, str):
        raise _InvalidParamsError("'evidence_text' must be a string")
    raw_ev_kind = args.get("evidence_kind", "log")
    if not isinstance(raw_ev_kind, str):
        raise _InvalidParamsError("'evidence_kind' must be a string")
    evidence_kind = raw_ev_kind.strip().lower()
    if evidence_kind not in EVIDENCE_KINDS:
        raise _InvalidParamsError(
            f"'evidence_kind' must be one of: {', '.join(EVIDENCE_KINDS)}"
        )
    staged = _require_bool(args, "staged", False)
    diff_range = args.get("diff_range")
    if diff_range is not None and not isinstance(diff_range, str):
        raise _InvalidParamsError("'diff_range' must be a string")
    raw_cwd = args.get("cwd")
    if raw_cwd is not None and not isinstance(raw_cwd, str):
        raise _InvalidParamsError("'cwd' must be a string")
    raw_template = args.get("template", "review")
    if not isinstance(raw_template, str):
        raise _InvalidParamsError("'template' must be a string")
    template = raw_template.strip().lower()
    if template not in COUNCIL_TEMPLATES:
        raise _InvalidParamsError(
            f"'template' must be one of: {', '.join(COUNCIL_TEMPLATES)}"
        )

    if untrusted_workspace:
        if staged or (diff_range and diff_range.strip()):
            return _tool_text_result(
                {
                    "error": (
                        "Untrusted workspace guard blocked git diff execution "
                        "('staged'/'diff_range'); provide explicit sanitized 'text' instead."
                    )
                },
                is_error=True,
            )
        if raw_cwd and raw_cwd.strip():
            server_cwd = Path.cwd().resolve()
            target_cwd = Path(raw_cwd).expanduser().resolve()
            try:
                target_cwd.relative_to(server_cwd)
            except ValueError:
                return _tool_text_result(
                    {
                        "error": (
                            "Untrusted workspace guard blocked 'cwd' outside "
                            "server working directory."
                        )
                    },
                    is_error=True,
                )

    cwd_path = Path(raw_cwd).expanduser() if raw_cwd else None

    raw_panel = args.get("panel")
    models_csv: str | None = None
    if raw_panel is not None:
        if not isinstance(raw_panel, list) or not all(isinstance(m, str) for m in raw_panel):
            raise _InvalidParamsError("'panel' must be an array of model ID strings")
        models_csv = ",".join(m.strip() for m in raw_panel if m.strip())

    preset = args.get("preset", "frontier")
    if not isinstance(preset, str):
        raise _InvalidParamsError("'preset' must be a string")
    tee_only = _require_bool(args, "tee_only", False)

    raw_dlp = args.get("dlp_mode")
    if raw_dlp is not None and not isinstance(raw_dlp, str):
        raise _InvalidParamsError("'dlp_mode' must be a string")
    strict_dlp = _require_bool(args, "strict_dlp", False)
    privacy_filter = _require_bool(args, "privacy_filter", False)

    raw_timeout = args.get("timeout", 90.0)
    try:
        timeout = max(1.0, min(300.0, float(raw_timeout)))
    except (TypeError, ValueError) as exc:
        raise _InvalidParamsError("'timeout' must be a number") from exc

    out_format = str(args.get("format", "markdown")).strip().lower()
    if out_format not in ("markdown", "json"):
        raise _InvalidParamsError("'format' must be 'markdown' or 'json'")

    catalog = _load_offline_catalog()
    try:
        panel = resolve_council_panel(
            preset=preset,
            models_csv=models_csv,
            tee_only=tee_only,
            catalog=catalog,
        )
    except ValueError as exc:
        raise _InvalidParamsError(str(exc)) from exc

    use_diff = bool(staged or diff_range)
    if not (text and text.strip()) and not use_diff:
        raise _InvalidParamsError("Provide 'text', 'staged=true', or 'diff_range'")

    try:
        review_text, _meta = collect_review_input(
            prompt=text or "",
            use_diff=use_diff,
            staged=staged,
            range_spec=diff_range,
            cwd=cwd_path,
        )
    except Exception as exc:
        raise _InvalidParamsError(redact_secrets(str(exc))) from exc

    runtime_evidence_manifest: list[dict[str, Any]] | None = None
    if raw_ev_text and raw_ev_text.strip():
        try:
            ev_section, ev_entry = sanitize_inline_runtime_evidence(raw_ev_text, evidence_kind)
        except ValueError as exc:
            raise _InvalidParamsError(str(exc)) from exc
        combined = review_text + "\n\n" + ev_section
        if len(combined) > MAX_COUNCIL_INPUT_CHARS:
            combined = combined[:MAX_COUNCIL_INPUT_CHARS] + "\n\n[... truncated for council context budget ...]"
            ev_entry["truncated"] = True
        review_text = combined
        runtime_evidence_manifest = [ev_entry]

    try:
        gateway_url = _resolve_gateway(None, default_gateway)
    except ValueError as exc:
        raise _InvalidParamsError(f"invalid gateway URL: {exc}") from exc

    need_nearai_key = any(not m.lower().startswith("local:") for m in panel) or privacy_filter
    nearai_key = _resolve_optional_api_key() if need_nearai_key else ""

    try:
        report = run_council(
            review_text=review_text,
            panel=panel,
            gateway_url=gateway_url,
            nearai_key=nearai_key,
            local_url=local_url,
            allow_lan=allow_lan,
            timeout=timeout,
            dlp_mode=raw_dlp,
            strict_dlp=strict_dlp,
            privacy_filter=privacy_filter,
            catalog=catalog,
            template=template,
            runtime_evidence=runtime_evidence_manifest,
        )
    except Exception as exc:
        return _tool_text_result(
            {"error": redact_secrets(str(exc))},
            is_error=True,
        )

    structured = _build_council_structured_content(report, template)
    if out_format == "json":
        return _tool_text_result(report, structured_content=structured)
    return _tool_text_result(format_council_markdown(report), structured_content=structured)


_QUOTA_ALLOWED_KEYS = frozenset({"include_local", "offline", "timeout"})
_SEARCH_ALLOWED_KEYS = frozenset({
    "query",
    "subpath",
    "top_k",
    "candidates",
    "use_rerank",
    "max_chunk_chars",
    "timeout",
})
_EXPECTED_CHUNK_COLUMNS = frozenset({"path", "start_line", "end_line", "content", "embedding_json"})


def _handle_quota_status(
    args: dict[str, Any],
    **_unused: Any,
) -> dict[str, Any]:
    extra = sorted(set(args.keys()) - _QUOTA_ALLOWED_KEYS)
    if extra:
        raise _InvalidParamsError(f"Unexpected parameter(s) for quota_status: {', '.join(extra)}")
    include_local = _require_bool(args, "include_local", False)
    offline = _require_bool(args, "offline", False)
    timeout = _require_timeout(args, "timeout", 8.0, 1.0, 15.0)
    snapshot = collect_quota_snapshot(
        include_local=include_local,
        offline=offline,
        timeout=timeout,
    )
    return _tool_text_result(snapshot)


def _resolve_jailed_index_db(search_root: Path | None, raw_subpath: str) -> Path:
    if "\x00" in raw_subpath:
        raise _InvalidParamsError("'subpath' must not contain null bytes")
    sub = raw_subpath.strip() or "."
    if sub.startswith(("/", "\\")) or Path(sub).is_absolute():
        raise _InvalidParamsError("'subpath' must be a relative path inside --search-root")

    # Check both POSIX and native path parts to block '..' traversal.
    parts = [p for p in Path(sub).parts if p not in ("", ".")]
    if any(p == ".." for p in parts) or ".." in sub.replace("\\", "/").split("/"):
        raise _InvalidParamsError("'subpath' must not contain '..' traversal segments")

    root = (search_root or Path.cwd()).expanduser().resolve()
    cur = root
    for part in parts:
        cur = cur / part
        if cur.is_symlink():
            raise _InvalidParamsError("'subpath' must not traverse symlinks")

    resolved_dir = cur.resolve()
    try:
        resolved_dir.relative_to(root)
    except ValueError as exc:
        raise _InvalidParamsError("'subpath' resolves outside --search-root") from exc

    if not resolved_dir.is_dir():
        raise _InvalidParamsError("Target search directory does not exist")

    db_path = resolved_dir / DEFAULT_INDEX_FILENAME
    try:
        st = os.lstat(db_path)
    except FileNotFoundError as exc:
        raise _InvalidParamsError(
            f"Search index not found ({DEFAULT_INDEX_FILENAME}); run `agy-bridge search index` first"
        ) from exc
    except OSError as exc:
        raise _InvalidParamsError(f"Unable to access search index: {redact_secrets(str(exc))}") from exc

    if stat.S_ISLNK(st.st_mode):
        raise _InvalidParamsError("Search index must not be a symlink")
    if not stat.S_ISREG(st.st_mode):
        raise _InvalidParamsError("Search index must be a regular file")
    if st.st_size > MAX_MCP_INDEX_BYTES:
        raise _InvalidParamsError(
            f"Search index exceeds {MAX_MCP_INDEX_BYTES // (1024 * 1024)} MiB MCP safety limit"
        )
    return db_path


def _cap_search_response_payload(payload: dict[str, Any], max_bytes: int = MAX_MCP_SEARCH_RESPONSE_BYTES) -> str:
    text = json.dumps(payload, indent=2, sort_keys=True)
    if len(text.encode("utf-8")) <= max_bytes:
        return text

    results = list(payload.get("results") or [])
    trimmed = dict(payload)
    trimmed["results"] = results
    trimmed["response_truncated"] = True

    # First drop trailing results until under budget.
    while results and len(json.dumps(trimmed, indent=2, sort_keys=True).encode("utf-8")) > max_bytes:
        results.pop()

    # If a single remaining result is still too large, shrink its content.
    if results and len(json.dumps(trimmed, indent=2, sort_keys=True).encode("utf-8")) > max_bytes:
        item = dict(results[0])
        content = str(item.get("content") or "")
        while content and len(json.dumps(trimmed, indent=2, sort_keys=True).encode("utf-8")) > max_bytes:
            content = content[: max(0, len(content) // 2)]
            item["content"] = content
            item["truncated"] = True
            results[0] = item

    text = json.dumps(trimmed, indent=2, sort_keys=True)
    if len(text.encode("utf-8")) > max_bytes:
        results.clear()
        text = json.dumps(trimmed, indent=2, sort_keys=True)
    return text


def _handle_semantic_search(
    args: dict[str, Any],
    *,
    default_gateway: str | None = None,
    local_url: str | None = None,
    allow_lan: bool = False,
    search_root: Path | None = None,
    **_unused: Any,
) -> dict[str, Any]:
    extra = sorted(set(args.keys()) - _SEARCH_ALLOWED_KEYS)
    if extra:
        raise _InvalidParamsError(f"Unexpected parameter(s) for semantic_search: {', '.join(extra)}")

    raw_query = args.get("query")
    if not isinstance(raw_query, str):
        raise _InvalidParamsError("'query' is required and must be a string")
    clean_query = raw_query.strip()
    if not clean_query or len(clean_query) > 2000:
        raise _InvalidParamsError("'query' must be between 1 and 2000 characters")

    raw_subpath = args.get("subpath", ".")
    if not isinstance(raw_subpath, str):
        raise _InvalidParamsError("'subpath' must be a string")

    top_k = _require_int(args, "top_k", 5, 1, 20)
    candidates = _require_int(args, "candidates", 20, 1, 50)
    use_rerank = _require_bool(args, "use_rerank", False)
    max_chunk_chars = _require_int(args, "max_chunk_chars", 1200, 100, 4000)
    timeout = _require_timeout(args, "timeout", 30.0, 1.0, 60.0)

    # 1–2. Root-jail subpath and stat DB (symlink/type/size) BEFORE SQLite or network.
    db_path = _resolve_jailed_index_db(search_root, raw_subpath)

    # 3–4. Open SQLite strictly read-only, validate schema, and enforce row cap BEFORE fetchall/network.
    uri = f"file:{urllib.parse.quote(str(db_path), safe='/')}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        raise _InvalidParamsError(f"Unable to open search index read-only: {redact_secrets(str(exc))}") from exc

    try:
        try:
            cols = {row[1] for row in conn.execute("PRAGMA table_info(chunks)").fetchall()}
        except sqlite3.Error as exc:
            raise _InvalidParamsError(f"Invalid search index database: {redact_secrets(str(exc))}") from exc
        if not _EXPECTED_CHUNK_COLUMNS.issubset(cols):
            raise _InvalidParamsError("Search index is missing required 'chunks' table schema")

        row_count = int(conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0])
        if row_count > MAX_MCP_INDEX_CHUNKS:
            raise _InvalidParamsError(
                f"Search index has {row_count} chunks, exceeding MCP limit of {MAX_MCP_INDEX_CHUNKS}"
            )

        # Read index metadata (if present) BEFORE any network call to honor local vs. TEE backend.
        meta: dict[str, str] = {}
        try:
            meta = {str(k): str(v) for k, v in conn.execute("SELECT key, value FROM meta").fetchall()}
        except sqlite3.Error:
            meta = {}
        index_backend = (meta.get("backend") or "tee").strip().lower()
        index_embed_model = (meta.get("embed_model") or "").strip()
        if index_backend not in ("tee", "local"):
            raise _InvalidParamsError(f"Unsupported search index backend: {index_backend!r}")

        if index_backend == "local":
            if not local_url or not str(local_url).strip():
                raise _InvalidParamsError(
                    "Local search index requires an explicit local embedding endpoint; "
                    "start `agy-bridge mcp-serve --local-url <url>`."
                )
            try:
                eff_local_url = _validate_gateway_url(str(local_url).strip(), allow_lan=allow_lan)
            except ValueError as exc:
                raise _InvalidParamsError(f"invalid local_url: {exc}") from exc
            resolved_embed = index_embed_model or DEFAULT_LOCAL_EMBED_MODEL
            resolved_rerank = ""
            gateway_url = ""
            catalog = {"models": []}
        else:
            # 5. Validate trusted gateway & TEE models BEFORE any remote network call.
            try:
                gateway_url = _resolve_gateway(None, default_gateway, require_trusted_host=True)
            except ValueError as exc:
                raise _InvalidParamsError(f"invalid gateway URL: {exc}") from exc

            catalog = _load_offline_catalog()
            try:
                resolved_embed = require_tee_model(
                    index_embed_model or DEFAULT_EMBED_MODEL, catalog, purpose="private semantic search (embed)"
                )
                resolved_rerank = require_tee_model(
                    DEFAULT_RERANK_MODEL, catalog, purpose="private semantic search (rerank)"
                )
            except ValueError as exc:
                raise _InvalidParamsError(str(exc)) from exc
            eff_local_url = ""

        rows = conn.execute(
            "SELECT path, start_line, end_line, content, embedding_json FROM chunks"
        ).fetchall()
    finally:
        conn.close()

    t0 = time.monotonic()
    req_timeout = max(1, int(math.ceil(timeout)))
    if index_backend == "local":
        nearai_key = ""
        q_vecs, q_tokens = fetch_local_embeddings(
            [clean_query],
            model=resolved_embed,
            local_url=eff_local_url,
            allow_lan=allow_lan,
            timeout=req_timeout,
        )
        try:
            record_ledger_entry(resolved_embed, q_tokens, 0, caller="mcp semantic_search", peer="local")
        except Exception:
            pass
    else:
        nearai_key = _resolve_optional_api_key()
        q_vecs, q_tokens = fetch_embeddings(
            [clean_query],
            model=resolved_embed,
            gateway=gateway_url,
            api_key=nearai_key,
            timeout=req_timeout,
            catalog=catalog,
        )
        try:
            record_ledger_entry(resolved_embed, q_tokens, 0, caller="mcp semantic_search", peer="nearai")
        except Exception:
            pass
    q_vec = q_vecs[0]

    scored: list[dict[str, Any]] = []
    for path_s, s_line, e_line, content, emb_json in rows:
        try:
            vec = json.loads(emb_json)
        except (TypeError, json.JSONDecodeError):
            continue
        sim = cosine_similarity(q_vec, vec)
        scored.append({
            "path": str(path_s),
            "start_line": int(s_line),
            "end_line": int(e_line),
            "content": str(content),
            "cosine_score": round(sim, 6),
            "score": round(sim, 6),
        })

    scored.sort(key=lambda r: r["cosine_score"], reverse=True)
    top_cands = scored[:candidates]

    # 6. Bound chunk content BEFORE optional reranking.
    for item in top_cands:
        if len(item["content"]) > max_chunk_chars:
            item["content"] = item["content"][:max_chunk_chars]
            item["truncated"] = True

    reranked = False
    rerank_warning = ""
    if index_backend == "tee" and use_rerank and top_cands:
        docs = [f"{c['path']}:{c['start_line']}-{c['end_line']}\n{c['content']}" for c in top_cands]
        try:
            ranked_pairs, rerank_tokens = rerank_documents(
                clean_query,
                docs,
                model=resolved_rerank,
                top_n=top_k,
                gateway=gateway_url,
                api_key=nearai_key,
                timeout=req_timeout,
                catalog=catalog,
            )
            if ranked_pairs:
                reranked = True
                try:
                    record_ledger_entry(
                        resolved_rerank, rerank_tokens, 0, caller="mcp semantic_search rerank", peer="nearai"
                    )
                except Exception:
                    pass
                reordered: list[dict[str, Any]] = []
                for idx, rel_score in ranked_pairs:
                    item = dict(top_cands[idx])
                    item["rerank_score"] = round(rel_score, 6)
                    item["score"] = round(rel_score, 6)
                    reordered.append(item)
                top_cands = reordered
        except RuntimeError as exc:
            rerank_warning = redact_secrets(str(exc))

    payload: dict[str, Any] = {
        "ok": True,
        "query": clean_query,
        "backend": index_backend,
        "embed_model": resolved_embed,
        "rerank_model": resolved_rerank if reranked else None,
        "reranked": reranked,
        "rerank_warning": rerank_warning or None,
        "tee": index_backend == "tee",
        "total_chunks_searched": len(rows),
        "results": top_cands[:top_k],
        "elapsed_s": round(time.monotonic() - t0, 3),
    }
    return _tool_text_result(_cap_search_response_payload(payload))


_BASE_TOOL_HANDLERS: dict[str, Callable[..., dict[str, Any]]] = {
    "tee_attestation_preflight": _handle_tee_attestation_preflight,
    "privacy_filter": _handle_privacy_filter,
    "council_review": _handle_council_review,
}

_SWARM_TOOL_HANDLERS: dict[str, Callable[..., dict[str, Any]]] = {
    "quota_status": _handle_quota_status,
    "semantic_search": _handle_semantic_search,
}

_TOOL_HANDLERS: dict[str, Callable[..., dict[str, Any]]] = dict(_BASE_TOOL_HANDLERS)


# ---------------------------------------------------------------------------
# JSON-RPC 2.0 / MCP Stdio Server
# ---------------------------------------------------------------------------


class McpServer:
    """Minimal, zero-dependency JSON-RPC 2.0 stdio MCP server."""

    def __init__(
        self,
        *,
        stdin: TextIO | None = None,
        stdout: TextIO | None = None,
        stderr: TextIO | None = None,
        default_gateway: str | None = None,
        local_url: str | None = None,
        allow_lan: bool = False,
        enable_ui: bool = False,
        ui_html_path: str | None = None,
        enable_swarm_tools: bool = False,
        search_root: Path | None = None,
        untrusted_workspace: bool = False,
        allowed_tools: Iterable[str] | None = None,
        caller_role: str = "host",
        tool_handlers: dict[str, Callable[..., dict[str, Any]]] | None = None,
    ) -> None:
        if caller_role not in VALID_CALLER_ROLES:
            raise ValueError(
                f"Invalid caller_role: {caller_role!r} (expected one of: {', '.join(sorted(VALID_CALLER_ROLES))})"
            )
        self.caller_role = caller_role
        self.stdin = stdin if stdin is not None else sys.stdin
        self.stdout = stdout if stdout is not None else sys.stdout
        self.stderr = stderr if stderr is not None else sys.stderr
        self.default_gateway = default_gateway
        self.local_url = local_url
        self.allow_lan = allow_lan
        self.enable_swarm_tools = bool(enable_swarm_tools)
        self.search_root = Path(search_root).expanduser().resolve() if search_root is not None else None
        self.untrusted_workspace = bool(untrusted_workspace) or (
            os.environ.get("AGY_WORKSPACE_TRUSTED", "").strip().lower() == "false"
        )
        if tool_handlers is not None:
            self.tool_handlers = tool_handlers
        elif self.enable_swarm_tools:
            self.tool_handlers = {**_BASE_TOOL_HANDLERS, **_SWARM_TOOL_HANDLERS}
        else:
            self.tool_handlers = dict(_BASE_TOOL_HANDLERS)
        self.enable_ui = enable_ui
        self.ui_html_path = ui_html_path
        # Copy dicts so attaching inline _meta when enable_ui=True never mutates module globals.
        self._tool_defs = [dict(t) for t in _BASE_TOOL_DEFS]
        if self.enable_swarm_tools:
            self._tool_defs.extend(dict(t) for t in _SWARM_TOOL_DEFS)
        if enable_ui:
            from .mcp_app import (
                COUNCIL_CARD_URI,
                PRIVACY_CARD_URI,
                UI_HANDLERS,
                UI_TOOL_DEFS,
            )
            inline_uris = {
                "council_review": COUNCIL_CARD_URI,
                "privacy_filter": PRIVACY_CARD_URI,
            }
            for tool_def in self._tool_defs:
                card_uri = inline_uris.get(tool_def.get("name", ""))
                if card_uri:
                    tool_def["_meta"] = {"ui": {"resourceUri": card_uri}}
            self._tool_defs.extend(UI_TOOL_DEFS)
            self.tool_handlers = {**self.tool_handlers, **UI_HANDLERS}

        enabled_names = frozenset(t["name"] for t in self._tool_defs)
        self._app_only_tools = frozenset(
            t["name"] for t in self._tool_defs if _is_app_only_tool(t)
        )
        parsed_allowed = _parse_allow_tools_csv(allowed_tools)
        if parsed_allowed is not None:
            unknown = sorted(parsed_allowed - enabled_names)
            if unknown:
                raise ValueError(
                    f"Unknown or disabled tool(s) in allowed_tools: {', '.join(unknown)}"
                )
        self.allowed_tools: frozenset[str] | None = parsed_allowed
        authorized = set(enabled_names)
        if self.caller_role == "external":
            authorized -= set(self._app_only_tools)
        if self.allowed_tools is not None:
            authorized &= set(self.allowed_tools)
        self._authorized_tool_names: frozenset[str] = frozenset(authorized)

        self._handlers = self.tool_handlers
        self.initialized = False

    def _write_message(self, payload: dict[str, Any]) -> bool:
        line = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
        try:
            self.stdout.write(line + "\n")
            self.stdout.flush()
            return True
        except (BrokenPipeError, OSError):
            return False

    @staticmethod
    def _error_response(req_id: Any, code: int, message: str) -> dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": code, "message": message},
        }

    def handle_request(self, msg: Any) -> dict[str, Any] | None:
        """Process one decoded JSON-RPC message; return response dict or None for notifications."""
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
            req_id = msg.get("id") if isinstance(msg, dict) else None
            return self._error_response(req_id, _ERR_INVALID_REQUEST, "Invalid JSON-RPC 2.0 request")

        has_id = "id" in msg
        req_id = msg.get("id")
        method = msg.get("method")
        if not isinstance(method, str) or not method:
            if not has_id:
                return None
            return self._error_response(req_id, _ERR_INVALID_REQUEST, "Missing or invalid 'method'")

        params = msg.get("params")
        if params is None:
            params = {}
        elif not isinstance(params, dict):
            if not has_id:
                return None
            return self._error_response(req_id, _ERR_INVALID_PARAMS, "'params' must be an object")

        # Notifications (no id) must never produce a response.
        if not has_id:
            if method == "notifications/initialized":
                self.initialized = True
            return None

        if method == "initialize":
            client_ver = params.get("protocolVersion")
            proto_ver = client_ver if client_ver in SUPPORTED_PROTOCOL_VERSIONS else MCP_PROTOCOL_VERSION
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": proto_ver,
                    "capabilities": {
                        "tools": {"listChanged": False},
                        **({"resources": {}} if self.enable_ui else {}),
                    },
                    "serverInfo": {"name": "agy-bridge", "version": __version__},
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}

        if self.enable_ui and method in ("resources/list", "resources/read"):
            if self.caller_role == "external":
                return self._error_response(
                    req_id,
                    _ERR_UNAUTHORIZED,
                    "UI resources are restricted to authorized local host callers",
                )
            from .mcp_app import (
                UI_RESOURCES,
                UI_RESOURCE_MIME,
                UI_RESOURCE_URI,
                UIHtmlError,
                load_ui_resource_html,
            )
            if method == "resources/list":
                listed = [
                    {
                        "uri": uri,
                        "mimeType": UI_RESOURCE_MIME,
                        "name": name,
                        "description": desc,
                        "_meta": {"ui": {"prefersBorder": False}},
                    }
                    for uri, (_filename, name, desc) in UI_RESOURCES.items()
                ]
                result = {"resources": listed}
            else:
                req_uri = params.get("uri")
                entry = UI_RESOURCES.get(req_uri) if isinstance(req_uri, str) else None
                if entry is None:
                    return self._error_response(req_id, _ERR_INVALID_PARAMS, "Unknown UI resource")
                filename, _name, _desc = entry
                resource = {
                    "uri": req_uri,
                    "mimeType": UI_RESOURCE_MIME,
                    "_meta": {"ui": {"prefersBorder": False}},
                }
                try:
                    resource["text"] = load_ui_resource_html(req_uri, self.ui_html_path)
                except (OSError, ValueError, ImportError, KeyError) as exc:
                    label = "Assistant HTML" if req_uri == UI_RESOURCE_URI else f"UI resource {filename}"
                    reason = f"Cannot read {label}"
                    if isinstance(exc, FileNotFoundError):
                        reason = f"Missing {filename} bundle"
                    elif isinstance(exc, UnicodeDecodeError):
                        reason = f"{label} contains invalid UTF-8"
                    elif isinstance(exc, UIHtmlError):
                        reason = str(exc)
                    return self._error_response(
                        req_id, _ERR_INTERNAL, f"{reason}. Rebuild the UI or pass a valid file via --ui-html."
                    )
                result = {"contents": [resource]}
            return {"jsonrpc": "2.0", "id": req_id, "result": result}

        if method == "tools/list":
            visible_tools = [
                t for t in self._tool_defs if t["name"] in self._authorized_tool_names
            ]
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": visible_tools}}

        if method == "tools/call":
            tool_name = params.get("name")
            if not isinstance(tool_name, str) or not tool_name:
                return self._error_response(req_id, _ERR_INVALID_PARAMS, "Missing tool 'name'")
            if not self.enable_swarm_tools and tool_name in _SWARM_TOOL_HANDLERS:
                return self._error_response(req_id, _ERR_INVALID_PARAMS, f"Unknown tool: {tool_name}")
            if not self.enable_ui and (
                tool_name in (
                    "open_agy_bridge_assistant",
                    "open_agy_bridge_command_center",
                    "open_agy_bridge_file_viewer",
                )
                or tool_name.startswith("ui_")
            ):
                return self._error_response(req_id, _ERR_INVALID_PARAMS, f"Unknown tool: {tool_name}")
            handler = self.tool_handlers.get(tool_name)
            if handler is None:
                return self._error_response(req_id, _ERR_INVALID_PARAMS, f"Unknown tool: {tool_name}")
            if self.caller_role == "external" and tool_name in self._app_only_tools:
                return self._error_response(
                    req_id,
                    _ERR_UNAUTHORIZED,
                    f"Unauthorized tool '{tool_name}': app-only tool requires authorized host caller (visibility hint is not authorization)",
                )
            if self.allowed_tools is not None and tool_name not in self.allowed_tools:
                return self._error_response(
                    req_id,
                    _ERR_UNAUTHORIZED,
                    f"Unauthorized tool scope: '{tool_name}' is not in server allowed_tools",
                )

            tool_args = params.get("arguments")
            if tool_args is None:
                tool_args = {}
            elif not isinstance(tool_args, dict):
                return self._error_response(req_id, _ERR_INVALID_PARAMS, "'arguments' must be an object")

            try:
                result = handler(
                    tool_args,
                    default_gateway=self.default_gateway,
                    local_url=self.local_url,
                    allow_lan=self.allow_lan,
                    search_root=self.search_root,
                    untrusted_workspace=self.untrusted_workspace,
                )
            except _InvalidParamsError as exc:
                return self._error_response(req_id, _ERR_INVALID_PARAMS, str(exc))
            except Exception as exc:
                return self._error_response(req_id, _ERR_INTERNAL, redact_secrets(str(exc)))
            return {"jsonrpc": "2.0", "id": req_id, "result": result}

        return self._error_response(req_id, _ERR_METHOD_NOT_FOUND, f"Method not found: {method}")

    def serve(self) -> int:
        """Run the blocking stdio JSON-RPC loop until EOF."""
        while True:
            raw_line = self.stdin.readline(MAX_MCP_LINE_BYTES + 1)
            if not raw_line:
                break
            if len(raw_line.encode("utf-8", errors="replace")) > MAX_MCP_LINE_BYTES:
                # Drain the remainder of the oversized line up to the next newline
                # so the stream does not desynchronize or emit multiple errors.
                while raw_line and not raw_line.endswith("\n"):
                    raw_line = self.stdin.readline(MAX_MCP_LINE_BYTES + 1)
                if not self._write_message(
                    self._error_response(None, _ERR_INVALID_REQUEST, "Message exceeds 4 MiB limit")
                ):
                    break
                continue
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                msg = json.loads(stripped)
            except ValueError as exc:
                if not self._write_message(self._error_response(None, _ERR_PARSE, f"Parse error: {exc}")):
                    break
                continue

            response = self.handle_request(msg)
            if response is not None:
                if not self._write_message(response):
                    break
        return 0


def format_mcp_client_config(
    *,
    enable_swarm_tools: bool = False,
    enable_ui: bool = False,
    ui_html: str | None = None,
    search_root: str | None = None,
    allow_tools: list[str] | None = None,
    caller_role: str = "host",
    transport: str = "stdio",
    http_url: str | None = None,
    http_auth_token_env: str | None = None,
) -> dict[str, Any]:
    """Return a ready-to-paste MCP server configuration snippet (zero literal secrets)."""
    if transport == "http":
        from .mcp_http import DEFAULT_HTTP_HOST, DEFAULT_HTTP_PORT, HTTP_MCP_AUTH_NOTE, MCP_HTTP_PATH

        env_name = (http_auth_token_env or "AGY_BRIDGE_MCP_TOKEN").strip() or "AGY_BRIDGE_MCP_TOKEN"
        target_url = (http_url or f"http://{DEFAULT_HTTP_HOST}:{DEFAULT_HTTP_PORT}{MCP_HTTP_PATH}").strip()
        return {
            "mcpServers": {
                "agy-bridge": {
                    "transport": "streamable-http",
                    "url": target_url,
                    "headers": {"Authorization": f"Bearer ${{{env_name}}}"},
                    "watchStatus": "opt-in-only",
                    "authNote": HTTP_MCP_AUTH_NOTE,
                }
            }
        }

    args = ["mcp-serve"]
    if enable_ui:
        args.append("--enable-ui")
        if ui_html:
            args.extend(["--ui-html", str(ui_html)])
    if enable_swarm_tools:
        args.append("--enable-swarm-tools")
        if search_root:
            args.extend(["--search-root", str(search_root)])
    if caller_role == "external":
        args.extend(["--caller-role", "external"])
    if allow_tools:
        cleaned = [t.strip() for t in allow_tools if t and t.strip()]
        if cleaned:
            args.extend(["--allow-tools", ",".join(cleaned)])
    return {
        "mcpServers": {
            "agy-bridge": {
                "command": "agy-bridge",
                "args": args,
            }
        }
    }


def cmd_mcp_serve(args) -> int:
    """CLI handler for `agy-bridge mcp-serve`."""
    enable_swarm_tools = bool(getattr(args, "enable_swarm_tools", False))
    enable_ui = bool(getattr(args, "enable_ui", False))
    raw_search_root = getattr(args, "search_root", None)
    search_root_str = str(raw_search_root).strip() if raw_search_root else None
    transport = str(getattr(args, "transport", "stdio") or "stdio").strip().lower()
    raw_allow_tools = getattr(args, "allow_tools", None)
    allow_tools_list = (
        [t.strip() for t in str(raw_allow_tools).split(",") if t.strip()]
        if raw_allow_tools
        else None
    )
    raw_caller_role = getattr(args, "caller_role", None)
    effective_role = (
        str(raw_caller_role).strip().lower()
        if raw_caller_role
        else ("external" if transport == "http" else "host")
    )

    if getattr(args, "print_config", False):
        http_host = str(getattr(args, "http_host", "127.0.0.1") or "127.0.0.1").strip()
        http_port = int(getattr(args, "http_port", 8765) or 8765)
        host_fmt = f"[{http_host}]" if ":" in http_host and not http_host.startswith("[") else http_host
        http_url = f"http://{host_fmt}:{http_port}/mcp"
        print(
            json.dumps(
                format_mcp_client_config(
                    enable_swarm_tools=enable_swarm_tools,
                    enable_ui=enable_ui,
                    ui_html=getattr(args, "ui_html", None),
                    search_root=search_root_str,
                    allow_tools=allow_tools_list,
                    caller_role=effective_role,
                    transport=transport,
                    http_url=http_url,
                    http_auth_token_env=getattr(args, "http_auth_token_env", None),
                ),
                indent=2,
            )
        )
        return 0

    raw_gateway = getattr(args, "gateway", None)
    if raw_gateway:
        try:
            _validate_gateway_url(raw_gateway)
        except ValueError as exc:
            print(f"error: invalid --gateway URL: {exc}", file=sys.stderr)
            return 2

    if transport == "http":
        from .mcp_http import (
            DEFAULT_HTTP_HOST,
            DEFAULT_HTTP_PORT,
            HTTP_MCP_AUTH_NOTE,
            McpHttpServer,
            resolve_http_auth_token,
            validate_http_bind_host,
        )

        if not bool(getattr(args, "allow_http_mcp", False)):
            print(
                "error: --transport http is Watch-status opt-in only. "
                "Keep stdio as the default local-only transport, or pass --allow-http-mcp "
                "together with a dedicated Bridge bearer token.",
                file=sys.stderr,
            )
            return 2
        if enable_ui:
            print(
                "error: --enable-ui is not permitted with --transport http; "
                "MCP Apps UI resources are local-host stdio only.",
                file=sys.stderr,
            )
            return 2
        if raw_caller_role and effective_role != "external":
            print(
                "error: --transport http requires caller_role='external' (cannot use --caller-role host).",
                file=sys.stderr,
            )
            return 2

        http_host = str(getattr(args, "http_host", DEFAULT_HTTP_HOST) or DEFAULT_HTTP_HOST).strip()
        http_port = int(getattr(args, "http_port", DEFAULT_HTTP_PORT))
        allow_http_lan = bool(getattr(args, "allow_http_lan", False))
        try:
            bound_host, net_scope = validate_http_bind_host(http_host, allow_http_lan=allow_http_lan)
            auth_token, token_source = resolve_http_auth_token(
                token_env=getattr(args, "http_auth_token_env", None),
                token_file=getattr(args, "http_auth_token_file", None),
                ephemeral=bool(getattr(args, "ephemeral_http_token", False)),
                write_ephemeral_to=getattr(args, "ephemeral_token_file", None),
            )
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2

        search_root_path = Path(search_root_str).expanduser().resolve() if search_root_str else None
        try:
            mcp_srv = McpServer(
                default_gateway=raw_gateway,
                local_url=getattr(args, "local_url", None),
                allow_lan=bool(getattr(args, "allow_lan", False)),
                enable_swarm_tools=enable_swarm_tools,
                enable_ui=False,
                search_root=search_root_path,
                untrusted_workspace=bool(getattr(args, "untrusted_workspace", False)),
                allowed_tools=allow_tools_list,
                caller_role="external",
            )
            http_srv = McpHttpServer(
                mcp_srv,
                host=bound_host,
                port=http_port,
                auth_token=auth_token,
                opt_in_acknowledged=True,
                allow_http_lan=allow_http_lan,
            )
        except (OSError, ValueError) as exc:
            print(f"error: failed to start HTTP MCP server: {exc}", file=sys.stderr)
            return 2

        print(
            f"[agy-bridge] Watch-status Streamable HTTP MCP listening on {http_srv.url} "
            f"(scope={net_scope}, auth={token_source}; {HTTP_MCP_AUTH_NOTE})",
            file=sys.stderr,
        )
        if net_scope == "lan_or_tailnet":
            print(
                "[agy-bridge] WARNING: Binding non-loopback HTTP MCP without built-in TLS; "
                "use Tailscale/WireGuard or a TLS-terminating reverse proxy.",
                file=sys.stderr,
            )
        try:
            http_srv.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            http_srv.close()
        return 0

    search_root_path = Path(search_root_str).expanduser().resolve() if search_root_str else None
    try:
        server = McpServer(
            default_gateway=raw_gateway,
            local_url=getattr(args, "local_url", None),
            allow_lan=bool(getattr(args, "allow_lan", False)),
            enable_swarm_tools=enable_swarm_tools,
            enable_ui=enable_ui,
            ui_html_path=getattr(args, "ui_html", None),
            search_root=search_root_path,
            untrusted_workspace=bool(getattr(args, "untrusted_workspace", False)),
            allowed_tools=allow_tools_list,
            caller_role=effective_role,
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return server.serve()
