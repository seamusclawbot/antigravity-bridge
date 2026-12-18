"""Stdlib-only outbound stdio MCP server (`agy-bridge mcp-serve`).

Exposes NEAR AI TEE attestation preflight, two-layer DLP (`privacy_filter`),
and multi-model adversarial review (`council_review`) over JSON-RPC 2.0 stdio
for external coding tools (Codex CLI, Claude Code, Cursor, Zed, Antigravity).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, TextIO

from agy_bridge import __version__
from agy_bridge.attestation.evidence import (
    build_verification_summary,
    collect_evidence,
    redact_secrets,
)
from agy_bridge.core.catalog import load_catalog, resolve_api_key
from agy_bridge.core.config import DEFAULT_GATEWAY, _validate_gateway_url, load_config
from agy_bridge.core.privacy import (
    DEFAULT_PRIVACY_FILTER_MODEL,
    check_privacy_filter_tee,
    normalize_dlp_mode,
    redact_text_secrets,
    scan_text_for_secrets,
)
from agy_bridge.workflows.council import (
    COUNCIL_PRESETS,
    collect_review_input,
    format_council_markdown,
    resolve_council_panel,
    run_council,
)

MCP_PROTOCOL_VERSION = "2024-11-05"
SUPPORTED_PROTOCOL_VERSIONS = frozenset({"2024-11-05", "2025-03-26"})
MAX_MCP_LINE_BYTES = 4 * 1024 * 1024  # 4 MiB per JSON-RPC message

# JSON-RPC 2.0 standard error codes
_ERR_PARSE = -32700
_ERR_INVALID_REQUEST = -32600
_ERR_METHOD_NOT_FOUND = -32601
_ERR_INVALID_PARAMS = -32602
_ERR_INTERNAL = -32603


class _InvalidParamsError(ValueError):
    """Raised when tool or RPC parameters fail schema validation."""


def _tool_text_result(payload: Any, *, is_error: bool = False) -> dict[str, Any]:
    """Wrap a string or JSON-serializable object into an MCP tool call result."""
    if isinstance(payload, str):
        text = payload
    else:
        text = json.dumps(payload, indent=2, sort_keys=True)
    return {
        "content": [{"type": "text", "text": text}],
        "isError": bool(is_error),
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

_TOOL_DEFS: list[dict[str, Any]] = [
    {
        "name": "tee_attestation_preflight",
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
            },
            "additionalProperties": False,
        },
    },
]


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
    return _tool_text_result(response)


def _handle_council_review(
    args: dict[str, Any],
    *,
    default_gateway: str | None = None,
    local_url: str | None = None,
    allow_lan: bool = False,
) -> dict[str, Any]:
    text = args.get("text")
    if text is not None and not isinstance(text, str):
        raise _InvalidParamsError("'text' must be a string")
    staged = _require_bool(args, "staged", False)
    diff_range = args.get("diff_range")
    if diff_range is not None and not isinstance(diff_range, str):
        raise _InvalidParamsError("'diff_range' must be a string")
    raw_cwd = args.get("cwd")
    if raw_cwd is not None and not isinstance(raw_cwd, str):
        raise _InvalidParamsError("'cwd' must be a string")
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
        )
    except Exception as exc:
        return _tool_text_result(
            {"error": redact_secrets(str(exc))},
            is_error=True,
        )

    if out_format == "json":
        return _tool_text_result(report)
    return _tool_text_result(format_council_markdown(report))


_TOOL_HANDLERS: dict[str, Callable[..., dict[str, Any]]] = {
    "tee_attestation_preflight": _handle_tee_attestation_preflight,
    "privacy_filter": _handle_privacy_filter,
    "council_review": _handle_council_review,
}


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
        tool_handlers: dict[str, Callable[..., dict[str, Any]]] | None = None,
    ) -> None:
        self.stdin = stdin if stdin is not None else sys.stdin
        self.stdout = stdout if stdout is not None else sys.stdout
        self.stderr = stderr if stderr is not None else sys.stderr
        self.default_gateway = default_gateway
        self.local_url = local_url
        self.allow_lan = allow_lan
        self.tool_handlers = tool_handlers if tool_handlers is not None else _TOOL_HANDLERS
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
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "agy-bridge", "version": __version__},
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}

        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": _TOOL_DEFS}}

        if method == "tools/call":
            tool_name = params.get("name")
            if not isinstance(tool_name, str) or not tool_name:
                return self._error_response(req_id, _ERR_INVALID_PARAMS, "Missing tool 'name'")
            handler = self.tool_handlers.get(tool_name)
            if handler is None:
                return self._error_response(req_id, _ERR_INVALID_PARAMS, f"Unknown tool: {tool_name}")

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


def format_mcp_client_config() -> dict[str, Any]:
    """Return a ready-to-paste MCP server configuration snippet."""
    return {
        "mcpServers": {
            "agy-bridge": {
                "command": "agy-bridge",
                "args": ["mcp-serve"],
            }
        }
    }


def cmd_mcp_serve(args) -> int:
    """CLI handler for `agy-bridge mcp-serve`."""
    if getattr(args, "print_config", False):
        print(json.dumps(format_mcp_client_config(), indent=2))
        return 0

    raw_gateway = getattr(args, "gateway", None)
    if raw_gateway:
        try:
            _validate_gateway_url(raw_gateway)
        except ValueError as exc:
            print(f"error: invalid --gateway URL: {exc}", file=sys.stderr)
            return 2

    server = McpServer(
        default_gateway=raw_gateway,
        local_url=getattr(args, "local_url", None),
        allow_lan=bool(getattr(args, "allow_lan", False)),
    )
    return server.serve()
