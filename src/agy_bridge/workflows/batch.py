"""Asynchronous non-TEE batch offload client (`agy-bridge batch`).

Zero runtime dependencies (Python 3.10+ stdlib only). Supports
``submit | status | fetch | cancel`` against provider-registered asynchronous
batch APIs (starting with Google Gemini ``v1beta`` ``batchGenerateContent``).

Security & billing invariants:
- Mandatory Layer-A DLP pre-flight scan (``--dlp block|redact``, default ``block``;
  ``off`` and ``warn`` are rejected).
- Fail-closed rejection of symlinks, oversized files, NUL/binary bytes, and
  uninspectable inline media / opaque base64 blobs.
- Explicit non-TEE disclosure banner and ``--tee-only`` refusal.
- Trusted-origin verification before sending ``x-goog-api-key`` (never ``?key=``).
- ``0o600`` atomic local job manifests and ``ArtifactSink`` ``0o600`` output files.
- Deterministic SHA-256 idempotency preventing blind resubmission.
- Gemini ``:cancel`` guard refusing to cancel ``succeeded`` jobs unless ``--force``
  is passed (prevents accidental purging of completed ``inlinedResponses``).
- Honest billing metadata (``pricing_status: "unknown"``, ``spend_fuse_enforced: False``,
  ``cancellation_semantics: "best_effort_async"``).
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import secrets
import stat
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from agy_bridge.attestation.evidence import redact_secrets
from agy_bridge.core.ack import ArtifactSink, build_tiny_ack, emit_tiny_ack
from agy_bridge.core.config import (
    CACHE_DIR,
    ID_RE,
    _NO_REDIRECT_OPENER,
    _read_http_bounded,
    _validate_api_key,
    _validate_gateway_url,
    _validate_safe_name,
)
from agy_bridge.core.fs_safe import safe_atomic_write_text
from agy_bridge.core.privacy import redact_text_secrets, scan_text_for_secrets
from agy_bridge.core.providers import ProviderDescriptor, get_provider
from agy_bridge.core.trust import classify_route_trust

BATCH_SCHEMA_VERSION = 1
DEFAULT_BATCH_PROVIDER = "gemini"
DEFAULT_GEMINI_BATCH_MODEL = "gemini-2.5-flash"
MAX_BATCH_INPUT_BYTES = 16 * 1024 * 1024  # 16 MiB
ALLOWED_BATCH_DLP_MODES: tuple[str, ...] = ("block", "redact")
DEFAULT_BATCH_MANIFEST_DIR: Path = CACHE_DIR / "batch_jobs"

NON_TEE_BATCH_DISCLOSURE = (
    "NON-TEE EXTERNAL BATCH: provider={provider} (external/ineligible). "
    "Async batch jobs are billed under provider batch pricing (unknown to Bridge), "
    "are NOT gated by per-request SpendFuse, and cancellation is best-effort."
)

_TERMINAL_RETRYABLE_STATES = frozenset({"failed", "cancelled", "expired"})
_REMOTE_JOB_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,127}$")
_BINARY_MEDIA_KEYS = frozenset({
    "inline_data",
    "inlineData",
    "file_data",
    "fileData",
    "image_url",
    "audio",
    "input_audio",
    "video",
    "bytesBase64Encoded",
})
_DATA_URI_BASE64_RE = re.compile(
    r"data:[a-zA-Z0-9.+_-]+/[a-zA-Z0-9.+_-]+;base64,",
    re.IGNORECASE,
)
_OPAQUE_BASE64_RE = re.compile(r"^[A-Za-z0-9+/=_-]{512,}$")

_STATE_MAP: dict[str, str] = {
    "BATCH_STATE_PENDING": "pending",
    "JOB_STATE_PENDING": "pending",
    "PENDING": "pending",
    "BATCH_STATE_RUNNING": "running",
    "JOB_STATE_RUNNING": "running",
    "RUNNING": "running",
    "BATCH_STATE_SUCCEEDED": "succeeded",
    "JOB_STATE_SUCCEEDED": "succeeded",
    "SUCCEEDED": "succeeded",
    "BATCH_STATE_FAILED": "failed",
    "JOB_STATE_FAILED": "failed",
    "FAILED": "failed",
    "BATCH_STATE_CANCELLED": "cancelled",
    "BATCH_STATE_CANCELED": "cancelled",
    "JOB_STATE_CANCELLED": "cancelled",
    "JOB_STATE_CANCELED": "cancelled",
    "CANCELLED": "cancelled",
    "CANCELED": "cancelled",
    "BATCH_STATE_EXPIRED": "expired",
    "JOB_STATE_EXPIRED": "expired",
    "EXPIRED": "expired",
}

BatchHttpTransport = Callable[
    [str, str, dict[str, str], bytes | None, float],
    tuple[int, bytes],
]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalize_batch_state(raw_state: str | None) -> str:
    if not raw_state or not isinstance(raw_state, str):
        return "unknown"
    return _STATE_MAP.get(raw_state.strip().upper(), "unknown")


def _validate_batch_dlp_mode(mode: str | None) -> str:
    cleaned = (mode or "block").strip().lower()
    if cleaned not in ALLOWED_BATCH_DLP_MODES:
        raise ValueError(
            f"Unsupported batch DLP mode {mode!r} "
            f"(mandatory pre-upload scan allows only {', '.join(ALLOWED_BATCH_DLP_MODES)})"
        )
    return cleaned


def _validate_remote_job_name(name: str) -> str:
    cleaned = (name or "").strip()
    if not cleaned or ".." in cleaned or not _REMOTE_JOB_NAME_RE.match(cleaned):
        raise ValueError(f"Unsafe remote batch job name: {name!r}")
    return cleaned.lstrip("/")


def _validate_model_id(model: str) -> str:
    cleaned = (model or "").strip()
    if not cleaned or not ID_RE.match(cleaned):
        raise ValueError(f"Invalid batch model ID: {model!r}")
    return cleaned


def _require_batch_provider(provider_id: str) -> ProviderDescriptor:
    desc = get_provider(provider_id)
    if desc is None or not desc.batch_protocol or not desc.batch_api_base:
        raise ValueError(
            f"Provider {provider_id!r} does not have an asynchronous batch adapter registered."
        )
    return desc


def _assert_trusted_origin(url: str, desc: ProviderDescriptor) -> str:
    validated = _validate_gateway_url(url)
    if desc.trusted_origin is None:
        raise ValueError(f"Provider {desc.provider_id!r} lacks trusted_origin configuration")
    parsed = urllib.parse.urlsplit(validated)
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    actual = (parsed.scheme.lower(), (parsed.hostname or "").lower(), port)
    if actual != desc.trusted_origin:
        raise ValueError(
            f"Refusing to send API key to untrusted origin {actual!r} "
            f"(expected {desc.trusted_origin!r})"
        )
    return validated


def _make_default_transport(desc: ProviderDescriptor) -> BatchHttpTransport:
    def _transport(
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes | None,
        timeout: float,
    ) -> tuple[int, bytes]:
        safe_url = _assert_trusted_origin(url, desc)
        req = urllib.request.Request(safe_url, data=body, headers=headers, method=method)
        try:
            with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as resp:
                status = int(getattr(resp, "status", 200))
                data = _read_http_bounded(resp, MAX_BATCH_INPUT_BYTES)
                return status, data
        except urllib.error.HTTPError as exc:
            err_body = _read_http_bounded(exc, 256 * 1024)
            detail = redact_secrets(err_body.decode("utf-8", "replace"))[:400]
            raise ValueError(f"Batch API HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
            raise ValueError(
                f"Batch API transport error: {redact_secrets(str(exc))[:300]}"
            ) from exc

    return _transport


def _contains_binary_or_media(value: Any, *, depth: int = 0) -> str | None:
    if depth > 32:
        return "nesting depth exceeded"
    if isinstance(value, str):
        if _DATA_URI_BASE64_RE.search(value):
            return "inline base64 data URI detected"
        stripped = value.strip()
        if len(stripped) >= 512 and _OPAQUE_BASE64_RE.match(stripped):
            return "large opaque base64 payload detected"
        return None
    if isinstance(value, list):
        for item in value:
            reason = _contains_binary_or_media(item, depth=depth + 1)
            if reason:
                return reason
        return None
    if isinstance(value, dict):
        for k, v in value.items():
            if str(k) in _BINARY_MEDIA_KEYS:
                return f"prohibited binary/media field {k!r}"
            reason = _contains_binary_or_media(v, depth=depth + 1)
            if reason:
                return reason
        return None
    return None


def _sanitize_value(
    value: Any,
    *,
    dlp_mode: str,
    findings: list[dict[str, Any]],
    item_index: int,
    depth: int = 0,
) -> Any:
    if depth > 32:
        return value
    if isinstance(value, str):
        if dlp_mode == "redact":
            cleaned, hits = redact_text_secrets(value)
            for hit in hits:
                findings.append({
                    "item_index": item_index,
                    "kind": hit["kind"],
                    "match": hit["match"],
                })
            return cleaned
        hits = scan_text_for_secrets(value)
        for hit in hits:
            findings.append({
                "item_index": item_index,
                "kind": hit["kind"],
                "match": hit["match"],
            })
        return value
    if isinstance(value, list):
        return [
            _sanitize_value(item, dlp_mode=dlp_mode, findings=findings, item_index=item_index, depth=depth + 1)
            for item in value
        ]
    if isinstance(value, dict):
        return {
            k: _sanitize_value(v, dlp_mode=dlp_mode, findings=findings, item_index=item_index, depth=depth + 1)
            for k, v in value.items()
        }
    return value


def _normalize_gemini_request(item: dict[str, Any], idx: int) -> tuple[str, dict[str, Any]]:
    raw_key = item.get("key") or item.get("custom_id") or f"item-{idx}"
    if not isinstance(raw_key, str) or not raw_key.strip():
        raise ValueError(f"Batch item #{idx} has invalid key/custom_id")
    key = raw_key.strip()[:128]

    if isinstance(item.get("request"), dict) and "contents" in item["request"]:
        return key, dict(item["request"])
    if isinstance(item.get("contents"), list):
        req: dict[str, Any] = {"contents": item["contents"]}
        if "generationConfig" in item:
            req["generationConfig"] = item["generationConfig"]
        if "systemInstruction" in item:
            req["systemInstruction"] = item["systemInstruction"]
        return key, req
    if isinstance(item.get("prompt"), str) and item["prompt"].strip():
        return key, {
            "contents": [
                {"role": "user", "parts": [{"text": item["prompt"]}]},
            ]
        }
    if isinstance(item.get("messages"), list) and item["messages"]:
        contents: list[dict[str, Any]] = []
        system_parts: list[dict[str, str]] = []
        for msg in item["messages"]:
            if not isinstance(msg, dict):
                raise ValueError(f"Batch item #{idx} messages entry must be a dict")
            role = str(msg.get("role") or "user").strip().lower()
            content = msg.get("content")
            if not isinstance(content, str):
                raise ValueError(f"Batch item #{idx} message content must be a plain string")
            if role == "system":
                system_parts.append({"text": content})
            else:
                g_role = "model" if role == "assistant" else "user"
                contents.append({"role": g_role, "parts": [{"text": content}]})
        if not contents:
            raise ValueError(f"Batch item #{idx} messages contain no user/model turn")
        req = {"contents": contents}
        if system_parts:
            req["systemInstruction"] = {"parts": system_parts}
        return key, req

    raise ValueError(
        f"Batch item #{idx} must contain 'request' (with 'contents'), 'contents', 'prompt', or 'messages'"
    )


def _load_and_sanitize_batch_jsonl(
    input_path: Path,
    *,
    dlp_mode: str,
) -> tuple[list[dict[str, Any]], str, int]:
    """Read, validate, binary-reject, and DLP-scan a UTF-8 JSONL batch input file.

    Returns ``(sanitized_items, input_sha256, dlp_findings_redacted)``.
    """
    norm_dlp = _validate_batch_dlp_mode(dlp_mode)
    raw_path = Path(input_path).expanduser()
    try:
        st = os.lstat(raw_path)
    except OSError as exc:
        raise ValueError(f"Cannot inspect batch input file {raw_path}: {exc}") from exc
    if stat.S_ISLNK(st.st_mode):
        raise ValueError(f"Refusing to read symlink batch input file: {raw_path}")
    if not stat.S_ISREG(st.st_mode):
        raise ValueError(f"Batch input path is not a regular file: {raw_path}")
    if st.st_size > MAX_BATCH_INPUT_BYTES:
        raise ValueError(
            f"Batch input exceeds {MAX_BATCH_INPUT_BYTES} byte limit"
        )

    raw_bytes = raw_path.read_bytes()
    if len(raw_bytes) > MAX_BATCH_INPUT_BYTES:
        raise ValueError(f"Batch input exceeds {MAX_BATCH_INPUT_BYTES} byte limit")
    if b"\x00" in raw_bytes:
        raise ValueError("Batch input rejected: binary NUL byte detected")

    # Reject files with excessive non-whitespace control bytes.
    ctrl_bytes = sum(1 for b in raw_bytes if b < 0x20 and b not in (9, 10, 13))
    if raw_bytes and (ctrl_bytes / len(raw_bytes)) > 0.01:
        raise ValueError("Batch input rejected: binary/control-byte content detected")

    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("Batch input rejected: file is not valid UTF-8 text") from exc

    findings: list[dict[str, Any]] = []
    items: list[dict[str, Any]] = []
    item_idx = 0
    for lineno, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            parsed = json.loads(stripped)
        except ValueError as exc:
            raise ValueError(f"Invalid JSONL at line {lineno}: {exc}") from exc
        if not isinstance(parsed, dict):
            raise ValueError(f"Batch JSONL line {lineno} must be a JSON object")
        media_reason = _contains_binary_or_media(parsed)
        if media_reason:
            raise ValueError(f"Batch item #{item_idx} (line {lineno}) rejected: {media_reason}")
        sanitized = _sanitize_value(
            parsed,
            dlp_mode=norm_dlp,
            findings=findings,
            item_index=item_idx,
        )
        key, req = _normalize_gemini_request(sanitized, item_idx)
        items.append({"key": key, "request": req})
        item_idx += 1

    if not items:
        raise ValueError("Batch input file contains no requests")

    if norm_dlp == "block" and findings:
        kinds = sorted({f["kind"] for f in findings})
        raise ValueError(
            f"Layer-A DLP blocked batch upload: {len(findings)} secret finding(s) "
            f"(kinds: {', '.join(kinds)}). Remove secrets or pass --dlp redact."
        )

    input_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    redacted_count = len(findings) if norm_dlp == "redact" else 0
    return items, input_sha256, redacted_count


def compute_idempotency_key(
    provider: str,
    model: str,
    dlp_mode: str,
    sanitized_items: list[dict[str, Any]],
) -> str:
    """Compute a deterministic SHA-256 idempotency key over sanitized batch inputs."""
    canonical = json.dumps(
        {
            "provider": provider.strip().lower(),
            "model": model.strip(),
            "dlp_mode": dlp_mode.strip().lower(),
            "items": sanitized_items,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


class GeminiBatchAdapter:
    """Stdlib REST adapter for Google Gemini ``v1beta`` asynchronous Batch API."""

    def submit(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        items: list[dict[str, Any]],
        display_name: str,
        transport: BatchHttpTransport,
        timeout: float,
    ) -> dict[str, Any]:
        url = f"{base_url.rstrip('/')}/models/{model}:batchGenerateContent"
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "x-goog-api-key": api_key,
        }
        payload = {
            "batch": {
                "display_name": display_name,
                "input_config": {
                    "requests": {
                        "requests": [
                            {"request": it["request"], "metadata": {"key": it["key"]}}
                            for it in items
                        ]
                    }
                },
            }
        }
        status_code, resp_bytes = transport(
            "POST",
            url,
            headers,
            json.dumps(payload).encode("utf-8"),
            timeout,
        )
        if status_code >= 400:
            detail = redact_secrets(resp_bytes.decode("utf-8", "replace"))[:400]
            raise ValueError(f"Batch submit HTTP {status_code}: {detail}")
        try:
            data = json.loads(resp_bytes.decode("utf-8"))
        except ValueError as exc:
            raise ValueError(f"Batch submit returned invalid JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("Batch submit returned non-object JSON response")

        remote_name = _validate_remote_job_name(str(data.get("name") or ""))
        meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        raw_state = str(meta.get("state") or data.get("state") or "BATCH_STATE_PENDING")
        return {
            "remote_job_name": remote_name,
            "raw_state": raw_state,
            "state": _normalize_batch_state(raw_state),
            "create_time": meta.get("createTime") or data.get("createTime") or _utc_now_iso(),
            "update_time": meta.get("updateTime") or data.get("updateTime") or _utc_now_iso(),
            "batch_stats": meta.get("batchStats") or data.get("batchStats") or {},
        }

    def status(
        self,
        *,
        base_url: str,
        api_key: str,
        remote_job_name: str,
        transport: BatchHttpTransport,
        timeout: float,
    ) -> dict[str, Any]:
        safe_name = _validate_remote_job_name(remote_job_name)
        url = f"{base_url.rstrip('/')}/{safe_name}"
        headers = {
            "Accept": "application/json",
            "x-goog-api-key": api_key,
        }
        status_code, resp_bytes = transport("GET", url, headers, None, timeout)
        if status_code >= 400:
            detail = redact_secrets(resp_bytes.decode("utf-8", "replace"))[:400]
            raise ValueError(f"Batch status HTTP {status_code}: {detail}")
        try:
            data = json.loads(resp_bytes.decode("utf-8"))
        except ValueError as exc:
            raise ValueError(f"Batch status returned invalid JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("Batch status returned non-object JSON response")

        meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        raw_state = str(meta.get("state") or data.get("state") or "")
        return {
            "remote_job_name": safe_name,
            "raw_state": raw_state,
            "state": _normalize_batch_state(raw_state),
            "batch_stats": meta.get("batchStats") or data.get("batchStats") or {},
            "update_time": meta.get("updateTime") or data.get("updateTime") or _utc_now_iso(),
            "_raw": data,
        }

    def _extract_response_text(self, resp_obj: dict[str, Any]) -> str:
        candidates = resp_obj.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            return ""
        first = candidates[0] if isinstance(candidates[0], dict) else {}
        content = first.get("content") if isinstance(first.get("content"), dict) else {}
        parts = content.get("parts")
        if not isinstance(parts, list):
            return ""
        texts = [str(p.get("text")) for p in parts if isinstance(p, dict) and p.get("text") is not None]
        return "".join(texts)

    def _normalize_result_entry(self, entry: dict[str, Any], idx: int) -> dict[str, Any]:
        meta = entry.get("metadata") if isinstance(entry.get("metadata"), dict) else {}
        key = str(entry.get("key") or meta.get("key") or f"item-{idx}")
        if "error" in entry and entry["error"]:
            err_msg = redact_secrets(json.dumps(entry["error"]) if isinstance(entry["error"], dict) else str(entry["error"]))
            return {"key": key, "status": "error", "text": "", "error": err_msg[:500]}
        resp_obj = entry.get("response") if isinstance(entry.get("response"), dict) else {}
        return {
            "key": key,
            "status": "ok",
            "text": self._extract_response_text(resp_obj),
            "error": "",
        }

    def fetch(
        self,
        *,
        base_url: str,
        api_key: str,
        remote_job_name: str,
        transport: BatchHttpTransport,
        timeout: float,
    ) -> list[dict[str, Any]]:
        st = self.status(
            base_url=base_url,
            api_key=api_key,
            remote_job_name=remote_job_name,
            transport=transport,
            timeout=timeout,
        )
        if st["state"] != "succeeded":
            raise ValueError(
                f"Batch job {remote_job_name!r} is not ready to fetch (state={st['state']}, raw={st['raw_state']})"
            )
        raw = st["_raw"]
        resp_root = raw.get("response") if isinstance(raw.get("response"), dict) else {}
        dest_root = raw.get("dest") if isinstance(raw.get("dest"), dict) else {}

        inlined_list: list[Any] | None = None
        inlined_wrap = resp_root.get("inlinedResponses")
        if isinstance(inlined_wrap, dict) and isinstance(inlined_wrap.get("inlinedResponses"), list):
            inlined_list = inlined_wrap["inlinedResponses"]
        elif isinstance(inlined_wrap, list):
            inlined_list = inlined_wrap
        elif isinstance(dest_root.get("inlinedResponses"), list):
            inlined_list = dest_root["inlinedResponses"]

        if inlined_list is not None:
            return [
                self._normalize_result_entry(item if isinstance(item, dict) else {}, idx)
                for idx, item in enumerate(inlined_list)
            ]

        responses_file = resp_root.get("responsesFile") or dest_root.get("fileName")
        if isinstance(responses_file, str) and responses_file.strip():
            safe_file = _validate_remote_job_name(responses_file)
            dl_url = f"{base_url.rstrip('/')}/{safe_file}:download?alt=media"
            headers = {"x-goog-api-key": api_key}
            dl_status, dl_bytes = transport("GET", dl_url, headers, None, timeout)
            if dl_status >= 400:
                detail = redact_secrets(dl_bytes.decode("utf-8", "replace"))[:400]
                raise ValueError(f"Batch result download HTTP {dl_status}: {detail}")
            results: list[dict[str, Any]] = []
            for idx, line in enumerate(dl_bytes.decode("utf-8", "replace").splitlines()):
                s = line.strip()
                if not s:
                    continue
                parsed = json.loads(s)
                results.append(self._normalize_result_entry(parsed if isinstance(parsed, dict) else {}, idx))
            return results

        return []

    def cancel(
        self,
        *,
        base_url: str,
        api_key: str,
        remote_job_name: str,
        transport: BatchHttpTransport,
        timeout: float,
    ) -> dict[str, Any]:
        safe_name = _validate_remote_job_name(remote_job_name)
        url = f"{base_url.rstrip('/')}/{safe_name}:cancel"
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "x-goog-api-key": api_key,
        }
        status_code, resp_bytes = transport("POST", url, headers, b"{}", timeout)
        if status_code >= 400:
            detail = redact_secrets(resp_bytes.decode("utf-8", "replace"))[:400]
            raise ValueError(f"Batch cancel HTTP {status_code}: {detail}")
        return {"remote_job_name": safe_name, "cancelled": True}


BATCH_ADAPTERS: dict[str, GeminiBatchAdapter] = {
    "gemini": GeminiBatchAdapter(),
}


def _ensure_manifest_dir(manifest_dir: Path) -> Path:
    d = Path(manifest_dir).expanduser()
    d.mkdir(parents=True, mode=0o700, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    return d


def _manifest_path(manifest_dir: Path, job_id: str) -> Path:
    safe_id = _validate_safe_name(job_id, "batch job_id")
    return manifest_dir / f"{safe_id}.json"


def _save_manifest(manifest_dir: Path, manifest: dict[str, Any]) -> Path:
    _ensure_manifest_dir(manifest_dir)
    dest = _manifest_path(manifest_dir, str(manifest["job_id"]))
    text = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    return safe_atomic_write_text(dest, text, mode=0o600, allowed_root=manifest_dir)


def _load_manifest_by_id(manifest_dir: Path, job_id: str) -> dict[str, Any] | None:
    try:
        path = _manifest_path(manifest_dir, job_id)
    except ValueError:
        return None
    if not path.is_file() or path.is_symlink():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _find_manifest_by_remote_name(manifest_dir: Path, remote_name: str) -> dict[str, Any] | None:
    if not manifest_dir.is_dir():
        return None
    for path in sorted(manifest_dir.glob("*.json")):
        if path.is_symlink():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("remote_job_name") == remote_name:
            return data
    return None


def _find_active_by_idempotency_key(
    manifest_dir: Path,
    idempotency_key: str,
) -> dict[str, Any] | None:
    if not manifest_dir.is_dir():
        return None
    for path in sorted(manifest_dir.glob("*.json")):
        if path.is_symlink():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if (
            isinstance(data, dict)
            and data.get("idempotency_key") == idempotency_key
            and str(data.get("state") or "") not in _TERMINAL_RETRYABLE_STATES
        ):
            return data
    return None


def _resolve_api_key(desc: ProviderDescriptor, api_key: str | None) -> str:
    raw = api_key if api_key is not None else os.environ.get(desc.api_key_env, "")
    cleaned = _validate_api_key(raw)
    if not cleaned:
        raise ValueError(
            f"Missing API key for provider {desc.provider_id!r}: set {desc.api_key_env} in your environment."
        )
    return cleaned


def _resolve_job_target(job_id_or_name: str, manifest_dir: Path) -> tuple[dict[str, Any] | None, str]:
    manifest = _load_manifest_by_id(manifest_dir, job_id_or_name)
    if manifest is not None and manifest.get("remote_job_name"):
        return manifest, _validate_remote_job_name(str(manifest["remote_job_name"]))
    remote_name = _validate_remote_job_name(job_id_or_name)
    manifest = _find_manifest_by_remote_name(manifest_dir, remote_name)
    return manifest, remote_name


def submit_batch(
    input_path: Path,
    *,
    provider: str = DEFAULT_BATCH_PROVIDER,
    model: str = DEFAULT_GEMINI_BATCH_MODEL,
    dlp_mode: str = "block",
    display_name: str | None = None,
    idempotency_key: str | None = None,
    manifest_dir: Path = DEFAULT_BATCH_MANIFEST_DIR,
    force_resubmit: bool = False,
    dry_run: bool = False,
    tee_only: bool = False,
    api_key: str | None = None,
    transport: BatchHttpTransport | None = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Validate, DLP-scan, deduplicate, and submit an asynchronous batch job."""
    desc = _require_batch_provider(provider)
    if tee_only:
        raise ValueError(
            f"Cannot submit batch job with --tee-only: provider {desc.provider_id!r} "
            "is external/non-TEE."
        )
    safe_model = _validate_model_id(model)
    norm_dlp = _validate_batch_dlp_mode(dlp_mode)
    items, input_sha256, redacted_count = _load_and_sanitize_batch_jsonl(
        Path(input_path),
        dlp_mode=norm_dlp,
    )

    idem_key = (
        _validate_safe_name(idempotency_key, "idempotency_key")
        if idempotency_key
        else compute_idempotency_key(desc.provider_id, safe_model, norm_dlp, items)
    )
    mdir = Path(manifest_dir).expanduser()
    disclosure = NON_TEE_BATCH_DISCLOSURE.format(provider=desc.provider_id)
    trust = classify_route_trust(
        trust_tier="external",
        transport_class="remote_https",
        data_policy="sanitized",
    ).to_dict()

    if not force_resubmit:
        existing = _find_active_by_idempotency_key(mdir, idem_key)
        if existing is not None:
            result = dict(existing)
            result["reused_existing"] = True
            return result

    if dry_run:
        return {
            "schema_version": BATCH_SCHEMA_VERSION,
            "dry_run": True,
            "reused_existing": False,
            "provider": desc.provider_id,
            "model": safe_model,
            "item_count": len(items),
            "input_sha256": input_sha256,
            "idempotency_key": idem_key,
            "dlp_mode": norm_dlp,
            "dlp_findings_redacted": redacted_count,
            "billing_model": "provider_async_batch",
            "pricing_status": "unknown",
            "spend_fuse_enforced": False,
            "cancellation_semantics": "best_effort_async",
            "trust": trust,
            "disclosure": disclosure,
        }

    resolved_key = _resolve_api_key(desc, api_key)
    adapter = BATCH_ADAPTERS[desc.batch_protocol]
    active_transport = transport or _make_default_transport(desc)
    disp = (display_name or f"agy-bridge-{idem_key[:12]}").strip()[:64]
    submit_res = adapter.submit(
        base_url=desc.batch_api_base,
        api_key=resolved_key,
        model=safe_model,
        items=items,
        display_name=disp,
        transport=active_transport,
        timeout=float(timeout),
    )

    now_iso = _utc_now_iso()
    job_id = f"{desc.provider_id}-{idem_key[:10]}-{secrets.token_hex(3)}"
    manifest: dict[str, Any] = {
        "schema_version": BATCH_SCHEMA_VERSION,
        "job_id": job_id,
        "idempotency_key": idem_key,
        "provider": desc.provider_id,
        "model": safe_model,
        "remote_job_name": submit_res["remote_job_name"],
        "state": submit_res["state"],
        "raw_state": submit_res["raw_state"],
        "item_count": len(items),
        "input_sha256": input_sha256,
        "dlp_mode": norm_dlp,
        "dlp_findings_redacted": redacted_count,
        "created_at": submit_res.get("create_time") or now_iso,
        "updated_at": submit_res.get("update_time") or now_iso,
        "output_path": None,
        "output_sha256": None,
        "billing_model": "provider_async_batch",
        "pricing_status": "unknown",
        "spend_fuse_enforced": False,
        "cancellation_semantics": "best_effort_async",
        "trust": trust,
        "disclosure": disclosure,
    }
    _save_manifest(mdir, manifest)
    out = dict(manifest)
    out["reused_existing"] = False
    return out


def get_batch_status(
    job_id_or_name: str,
    *,
    provider: str = DEFAULT_BATCH_PROVIDER,
    manifest_dir: Path = DEFAULT_BATCH_MANIFEST_DIR,
    api_key: str | None = None,
    transport: BatchHttpTransport | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Poll remote status for a batch job and update local ``0o600`` manifest if tracked."""
    mdir = Path(manifest_dir).expanduser()
    manifest, remote_name = _resolve_job_target(job_id_or_name, mdir)
    prov_id = str((manifest or {}).get("provider") or provider)
    desc = _require_batch_provider(prov_id)
    resolved_key = _resolve_api_key(desc, api_key)
    adapter = BATCH_ADAPTERS[desc.batch_protocol]
    active_transport = transport or _make_default_transport(desc)

    live = adapter.status(
        base_url=desc.batch_api_base,
        api_key=resolved_key,
        remote_job_name=remote_name,
        transport=active_transport,
        timeout=float(timeout),
    )

    if manifest is not None:
        manifest["state"] = live["state"]
        manifest["raw_state"] = live["raw_state"]
        manifest["updated_at"] = live["update_time"]
        manifest["batch_stats"] = live["batch_stats"]
        _save_manifest(mdir, manifest)
        return dict(manifest)

    return {
        "schema_version": BATCH_SCHEMA_VERSION,
        "job_id": None,
        "provider": desc.provider_id,
        "remote_job_name": remote_name,
        "state": live["state"],
        "raw_state": live["raw_state"],
        "batch_stats": live["batch_stats"],
        "updated_at": live["update_time"],
        "billing_model": "provider_async_batch",
        "pricing_status": "unknown",
        "spend_fuse_enforced": False,
        "cancellation_semantics": "best_effort_async",
        "trust": classify_route_trust(
            trust_tier="external",
            transport_class="remote_https",
            data_policy="sanitized",
        ).to_dict(),
        "disclosure": NON_TEE_BATCH_DISCLOSURE.format(provider=desc.provider_id),
    }


def fetch_batch_results(
    job_id_or_name: str,
    output_path: Path,
    *,
    provider: str = DEFAULT_BATCH_PROVIDER,
    manifest_dir: Path = DEFAULT_BATCH_MANIFEST_DIR,
    api_key: str | None = None,
    transport: BatchHttpTransport | None = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Fetch completed batch results and write JSONL atomically (``0o600``) via ``ArtifactSink``."""
    mdir = Path(manifest_dir).expanduser()
    manifest, remote_name = _resolve_job_target(job_id_or_name, mdir)
    prov_id = str((manifest or {}).get("provider") or provider)
    desc = _require_batch_provider(prov_id)
    resolved_key = _resolve_api_key(desc, api_key)
    adapter = BATCH_ADAPTERS[desc.batch_protocol]
    active_transport = transport or _make_default_transport(desc)

    rows = adapter.fetch(
        base_url=desc.batch_api_base,
        api_key=resolved_key,
        remote_job_name=remote_name,
        transport=active_transport,
        timeout=float(timeout),
    )

    out_path = Path(output_path).expanduser()
    with ArtifactSink(out_path, mode=0o600, overwrite=True) as sink:
        for row in rows:
            sink.write_chunk(json.dumps(row, ensure_ascii=False) + "\n")
        written_path, bytes_written = sink.commit()
        output_sha256 = sink.sha256_hex

    ok_count = sum(1 for r in rows if r.get("status") == "ok")
    err_count = len(rows) - ok_count

    if manifest is not None:
        manifest["state"] = "succeeded"
        manifest["output_path"] = str(written_path)
        manifest["output_sha256"] = output_sha256
        manifest["updated_at"] = _utc_now_iso()
        _save_manifest(mdir, manifest)

    return {
        "schema_version": BATCH_SCHEMA_VERSION,
        "job_id": (manifest or {}).get("job_id"),
        "provider": desc.provider_id,
        "remote_job_name": remote_name,
        "output_path": str(written_path),
        "output_sha256": output_sha256,
        "bytes_written": bytes_written,
        "result_count": len(rows),
        "ok_count": ok_count,
        "error_count": err_count,
        "billing_model": "provider_async_batch",
        "pricing_status": "unknown",
        "spend_fuse_enforced": False,
        "disclosure": NON_TEE_BATCH_DISCLOSURE.format(provider=desc.provider_id),
    }


def cancel_batch(
    job_id_or_name: str,
    *,
    provider: str = DEFAULT_BATCH_PROVIDER,
    manifest_dir: Path = DEFAULT_BATCH_MANIFEST_DIR,
    force: bool = False,
    api_key: str | None = None,
    transport: BatchHttpTransport | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Cancel an in-flight batch job, guarding against purging succeeded Gemini outputs."""
    mdir = Path(manifest_dir).expanduser()
    manifest, remote_name = _resolve_job_target(job_id_or_name, mdir)
    prov_id = str((manifest or {}).get("provider") or provider)
    desc = _require_batch_provider(prov_id)
    resolved_key = _resolve_api_key(desc, api_key)
    adapter = BATCH_ADAPTERS[desc.batch_protocol]
    active_transport = transport or _make_default_transport(desc)

    live = adapter.status(
        base_url=desc.batch_api_base,
        api_key=resolved_key,
        remote_job_name=remote_name,
        transport=active_transport,
        timeout=float(timeout),
    )
    if live["state"] == "succeeded" and not force:
        raise ValueError(
            f"Refusing to cancel already-succeeded batch job {remote_name!r}: "
            "cancelling a completed Gemini batch can overwrite its status and purge "
            "inlinedResponses. Fetch results instead, or pass --force to override."
        )

    adapter.cancel(
        base_url=desc.batch_api_base,
        api_key=resolved_key,
        remote_job_name=remote_name,
        transport=active_transport,
        timeout=float(timeout),
    )

    now_iso = _utc_now_iso()
    if manifest is not None:
        manifest["state"] = "cancelled"
        manifest["raw_state"] = "BATCH_STATE_CANCELLED"
        manifest["updated_at"] = now_iso
        _save_manifest(mdir, manifest)

    return {
        "schema_version": BATCH_SCHEMA_VERSION,
        "job_id": (manifest or {}).get("job_id"),
        "provider": desc.provider_id,
        "remote_job_name": remote_name,
        "state": "cancelled",
        "cancellation_semantics": "best_effort_async",
        "warning": (
            "Cancellation is best-effort async; requests already processed by the "
            "provider may still be billed."
        ),
        "pricing_status": "unknown",
        "spend_fuse_enforced": False,
        "updated_at": now_iso,
    }


def cmd_batch(args) -> int:
    """CLI handler for ``agy-bridge batch {submit,status,fetch,cancel}``."""
    subcmd = getattr(args, "batch_command", None)
    json_out = bool(getattr(args, "json_out", False))
    manifest_dir = Path(getattr(args, "manifest_dir", None) or DEFAULT_BATCH_MANIFEST_DIR)

    try:
        if subcmd == "submit":
            res = submit_batch(
                Path(args.input),
                provider=getattr(args, "provider", DEFAULT_BATCH_PROVIDER),
                model=getattr(args, "model", DEFAULT_GEMINI_BATCH_MODEL),
                dlp_mode=getattr(args, "dlp", "block"),
                display_name=getattr(args, "display_name", None),
                idempotency_key=getattr(args, "idempotency_key", None),
                manifest_dir=manifest_dir,
                force_resubmit=bool(getattr(args, "force_resubmit", False)),
                dry_run=bool(getattr(args, "dry_run", False)),
                tee_only=bool(getattr(args, "tee_only", False)),
                timeout=float(getattr(args, "timeout", 60.0)),
            )
            if json_out:
                print(json.dumps(res, indent=2))
            else:
                print(res["disclosure"])
                if res.get("dry_run"):
                    print(
                        f"batch submit (dry-run): {res['item_count']} item(s) "
                        f"provider={res['provider']} model={res['model']} "
                        f"dlp={res['dlp_mode']} redacted={res['dlp_findings_redacted']}"
                    )
                elif res.get("reused_existing"):
                    print(
                        f"batch submit (reused existing): job_id={res['job_id']} "
                        f"remote={res['remote_job_name']} state={res['state']}"
                    )
                else:
                    print(
                        f"batch submit: job_id={res['job_id']} "
                        f"remote={res['remote_job_name']} state={res['state']} "
                        f"items={res['item_count']} pricing_status={res['pricing_status']}"
                    )
            return 0

        if subcmd == "status":
            res = get_batch_status(
                args.job,
                provider=getattr(args, "provider", DEFAULT_BATCH_PROVIDER),
                manifest_dir=manifest_dir,
                timeout=float(getattr(args, "timeout", 30.0)),
            )
            if json_out:
                print(json.dumps(res, indent=2))
            else:
                print(
                    f"batch status: remote={res['remote_job_name']} "
                    f"state={res['state']} ({res.get('raw_state', '')}) "
                    f"pricing_status={res['pricing_status']} "
                    f"spend_fuse_enforced={res['spend_fuse_enforced']}"
                )
            return 0

        if subcmd == "fetch":
            res = fetch_batch_results(
                args.job,
                Path(args.out),
                provider=getattr(args, "provider", DEFAULT_BATCH_PROVIDER),
                manifest_dir=manifest_dir,
                timeout=float(getattr(args, "timeout", 60.0)),
            )
            if bool(getattr(args, "ack_json", False)):
                ack = build_tiny_ack(
                    status="ok",
                    command="batch fetch",
                    artifact=res["output_path"],
                    bytes_written=res["bytes_written"],
                    summary=(
                        f"Fetched {res['result_count']} batch result(s) "
                        f"({res['ok_count']} ok, {res['error_count']} error)."
                    ),
                    metrics={
                        "provider": res["provider"],
                        "result_count": res["result_count"],
                        "ok_count": res["ok_count"],
                        "error_count": res["error_count"],
                        "pricing_status": res["pricing_status"],
                    },
                )
                emit_tiny_ack(ack)
            elif json_out:
                print(json.dumps(res, indent=2))
            else:
                print(
                    f"batch fetch: wrote {res['result_count']} result(s) "
                    f"({res['ok_count']} ok, {res['error_count']} error) -> {res['output_path']} "
                    f"(sha256={res['output_sha256'][:12]}...)"
                )
            return 0

        if subcmd == "cancel":
            res = cancel_batch(
                args.job,
                provider=getattr(args, "provider", DEFAULT_BATCH_PROVIDER),
                manifest_dir=manifest_dir,
                force=bool(getattr(args, "force", False)),
                timeout=float(getattr(args, "timeout", 30.0)),
            )
            if json_out:
                print(json.dumps(res, indent=2))
            else:
                print(
                    f"batch cancel: remote={res['remote_job_name']} state={res['state']} "
                    f"semantics={res['cancellation_semantics']}"
                )
                print(f"  warning: {res['warning']}")
            return 0
    except (OSError, ValueError) as exc:
        msg = redact_secrets(str(exc))
        if json_out:
            print(json.dumps({"error": msg}))
        else:
            sys.stderr.write(f"agy-bridge batch: {msg}\n")
        return 2

    sys.stderr.write(f"agy-bridge batch: unknown subcommand {subcmd!r}\n")
    return 2
