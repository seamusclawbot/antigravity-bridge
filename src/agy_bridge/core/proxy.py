"""Hardened loopback GatewayProxy for parameter normalization, streaming, and E2EE."""
from __future__ import annotations

import argparse
import contextlib
import copy
import getpass
import hmac
import http.client
import http.server
import io
import ipaddress
import json
import os
import posixpath
import random
import re
import socket
import secrets
import select
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional
from agy_bridge.attestation.evidence import redact_secrets
from agy_bridge.core.config import (
    _NO_REDIRECT_OPENER, _NoRedirectHandler, _append_private_line,
    _is_blocked_ip_host, _is_loopback_host, _is_private_lan_host,
    _validate_api_key, _validate_gateway_url, warn,
)
from agy_bridge.core.catalog import agy_effort_for
from agy_bridge.core.drift import check_model_identity_drift
from agy_bridge.core.gateway import infer_supports_thinking
from agy_bridge.core.ledger import record_ledger_entry
from agy_bridge.core.settings_sync import _clamp_token_limits
from agy_bridge.core.privacy import (
    DEFAULT_DLP_MODE,
    DEFAULT_PRIVACY_FILTER_MODEL,
    check_privacy_filter_tee,
    evaluate_router_fallback_allowed,
    extract_outbound_text,
    filter_fallback_chain,
    normalize_dlp_mode,
    scan_and_redact_payload,
)

# ---------------------------------------------------------------------------
# gateway proxy (loopback parameter normalizer)
# ---------------------------------------------------------------------------


MAX_PROXY_REQUEST_BODY = 10 * 1024 * 1024   # 10 MiB
MAX_PROXY_UPSTREAM_BODY = 32 * 1024 * 1024  # 32 MiB
MAX_PROXY_SSE_BYTES = 64 * 1024 * 1024      # 64 MiB
MAX_PROXY_SSE_SECONDS = 600
PROXY_UPSTREAM_TIMEOUT = 120
FALLBACK_HTTP_CODES = frozenset({429, 502, 503, 504})
MAX_ROUTER_ATTEMPTS = 4
ROUTER_QUEUE_TIMEOUT = 15.0
ROUTER_MAX_REQUEST_SECONDS = 300.0


@dataclass(frozen=True)
class AttemptPlan:
    """Immutable per-attempt execution context for router mode."""

    route: Any
    target: Any
    upstream_url: str
    api_key: str
    breaker_key: str
    effort_key: str
    effective_dlp_mode: str
    effective_timeout: float
    e2ee_transport: Any = None


class CircuitBreaker:
    """Lightweight thread-safe in-memory per-model circuit breaker."""

    def __init__(self, failure_threshold: int = 3, cooldown_seconds: float = 60.0):
        self.failure_threshold = max(1, int(failure_threshold))
        self.cooldown_seconds = max(0.0, float(cooldown_seconds))
        self._lock = threading.Lock()
        self._failures: dict[str, int] = {}
        self._opened_at: dict[str, float] = {}
        self._probing: set[str] = set()

    def is_open(self, model_id: str) -> bool:
        key = (model_id or "").strip().lower()
        if not key:
            return False
        with self._lock:
            opened = self._opened_at.get(key)
            if opened is None:
                return False
            if (time.monotonic() - opened) < self.cooldown_seconds:
                return True
            # Cooldown elapsed -> half-open probe allowed
            return False

    def allow_probe(self, model_id: str) -> bool:
        """Single-flight half-open gate: allow one concurrent probe after cooldown."""
        key = (model_id or "").strip().lower()
        if not key:
            return True
        with self._lock:
            opened = self._opened_at.get(key)
            if opened is None:
                return True
            if (time.monotonic() - opened) >= self.cooldown_seconds and key not in self._probing:
                self._probing.add(key)
                return True
            return False

    def state(self, model_id: str) -> str:
        key = (model_id or "").strip().lower()
        if not key:
            return "closed"
        with self._lock:
            opened = self._opened_at.get(key)
            if opened is None:
                return "closed"
            if (time.monotonic() - opened) < self.cooldown_seconds:
                return "open"
            return "half_open"

    def record_success(self, model_id: str) -> None:
        key = (model_id or "").strip().lower()
        if not key:
            return
        with self._lock:
            self._failures.pop(key, None)
            self._opened_at.pop(key, None)
            self._probing.discard(key)

    def record_failure(self, model_id: str) -> None:
        key = (model_id or "").strip().lower()
        if not key:
            return
        with self._lock:
            self._probing.discard(key)
            if key in self._opened_at:
                # Failed during half-open probe -> re-open immediately
                self._opened_at[key] = time.monotonic()
                return
            cnt = self._failures.get(key, 0) + 1
            self._failures[key] = cnt
            if cnt >= self.failure_threshold:
                self._opened_at[key] = time.monotonic()


class _UpstreamBodyTooLarge(Exception):
    pass


def _sanitize_header_value(value, default: str, max_len: int = 512) -> str:
    if not value or not isinstance(value, str):
        return default
    v = value.strip()
    if not v or len(v) > max_len or any(ord(c) < 0x20 or ord(c) == 0x7F for c in v):
        return default
    return v


def _read_bounded_stream(stream, max_bytes: int, deadline: float) -> bytes:
    chunks = []
    total = 0
    while True:
        if time.monotonic() >= deadline:
            raise TimeoutError("upstream response exceeded total deadline")
        chunk = stream.read(min(65536, max_bytes - total + 1))
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise _UpstreamBodyTooLarge()
        chunks.append(chunk)
    return b"".join(chunks)


def _reject_json_constant(val: str):
    raise ValueError("Invalid JSON constant: %s" % val)


def _reject_nonfinite_float(val: str) -> float:
    f = float(val)
    if not (f == f and abs(f) != float("inf")):
        raise ValueError("Non-finite JSON float: %s" % val)
    return f


def _strict_object_pairs_hook(pairs: list) -> dict:
    obj = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError("Duplicate JSON key: %s" % k)
        obj[k] = v
    return obj


def _strip_reasoning_effort(obj, depth: int = 0, max_depth: int = 16):
    if depth > max_depth:
        raise ValueError("JSON nesting depth exceeded")
    if isinstance(obj, dict):
        changed = False
        out = {}
        for k, v in obj.items():
            if isinstance(k, str) and k.lower() == "reasoning_effort":
                changed = True
                continue
            new_v, sub_changed = _strip_reasoning_effort(v, depth + 1, max_depth)
            out[k] = new_v
            changed = changed or sub_changed
        return out, changed
    if isinstance(obj, list):
        changed = False
        out = []
        for item in obj:
            new_item, sub_changed = _strip_reasoning_effort(item, depth + 1, max_depth)
            out.append(new_item)
            changed = changed or sub_changed
        return out, changed
    return obj, False


class _BoundedThreadingHTTPServer(http.server.ThreadingHTTPServer):
    """ThreadingHTTPServer bounded by a semaphore to prevent thread/FD exhaustion."""

    max_active_requests = 64
    request_queue_size = 64
    daemon_threads = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._sem = threading.BoundedSemaphore(self.max_active_requests)
        self._in_flight_lock = threading.Lock()
        self._in_flight_cond = threading.Condition(self._in_flight_lock)
        self._in_flight_requests = 0
        self._shutting_down = False

    @contextlib.contextmanager
    def track_in_flight_request(self):
        with self._in_flight_cond:
            self._in_flight_requests += 1
        try:
            yield
        finally:
            with self._in_flight_cond:
                self._in_flight_requests = max(0, self._in_flight_requests - 1)
                if self._in_flight_requests == 0:
                    self._in_flight_cond.notify_all()

    def wait_for_in_flight_requests(self, timeout: float = 5.0) -> bool:
        deadline = time.monotonic() + max(0.0, float(timeout))
        with self._in_flight_cond:
            while self._in_flight_requests > 0:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._in_flight_cond.wait(timeout=remaining)
            return True

    def process_request(self, request, client_address):
        if not self._sem.acquire(blocking=False):
            try:
                request.sendall(
                    b"HTTP/1.1 503 Service Unavailable\r\n"
                    b"Connection: close\r\nContent-Length: 0\r\n\r\n"
                )
            except OSError:
                pass
            finally:
                self.close_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._sem.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._sem.release()


def _create_e2ee_transport(upstream_url: str, upstream_key: str, e2ee_version: int = 4):
    """Lazily instantiate the optional E2EE v4 transport adapter."""
    try:
        from agy_bridge.attestation.verifiers.e2ee import E2EETransport
    except ImportError as exc:
        raise RuntimeError(
            "E2EE transport module unavailable (%s). Install optional extra: pip install 'agy-bridge[e2ee]'"
            % exc
        ) from exc
    return E2EETransport(upstream_url, upstream_key, e2ee_version=e2ee_version)


def _has_unsafe_path_segments(path: str) -> bool:
    """Iteratively decode percent-encoding and reject traversal/control chars."""
    if "\\" in path or any(ord(c) < 0x20 or ord(c) == 0x7F for c in path):
        return True
    prev = path
    for _ in range(3):
        cur = urllib.parse.unquote(prev)
        if "\\" in cur or any(ord(c) < 0x20 or ord(c) == 0x7F for c in cur):
            return True
        if any(seg in (".", "..") for seg in cur.split("/")):
            return True
        if cur == prev:
            break
        prev = cur
    return False


def _supports_e2ee_url(url: str) -> bool:
    raw = (url or "").strip()
    if not raw:
        return False
    parsed = urllib.parse.urlsplit(raw)
    raw_path = parsed.path or ""
    if _has_unsafe_path_segments(raw_path):
        return False
    decoded = urllib.parse.unquote(raw_path)
    norm = posixpath.normpath(decoded).rstrip("/").lower()
    return any(
        norm.endswith(sfx)
        for sfx in (
            "/chat/completions",
            "/responses",
            "/embeddings",
            "/rerank",
            "/score",
            "/images/generations",
        )
    )


def _build_target_endpoint_url(base_url: str, endpoint_suffix: str) -> Optional[str]:
    """Join an endpoint suffix onto a validated target base URL without traversal."""
    if not base_url or not endpoint_suffix:
        return None
    base = urllib.parse.urlsplit(base_url)
    if base.scheme not in ("http", "https") or not base.netloc:
        return None
    req_path = endpoint_suffix if endpoint_suffix.startswith("/") else "/" + endpoint_suffix
    if req_path == "/v1":
        req_path = "/"
    elif req_path.startswith("/v1/"):
        req_path = req_path[3:]
    if _has_unsafe_path_segments(req_path):
        return None
    base_prefix = base.path.rstrip("/")
    joined = posixpath.normpath(base_prefix + "/" + req_path.lstrip("/"))
    if base_prefix and not (joined == base_prefix or joined.startswith(base_prefix + "/")):
        return None
    if joined.startswith("//"):
        return None
    return urllib.parse.urlunsplit((base.scheme, base.netloc, joined, base.query, ""))


def _parse_usage_int(val: Any) -> Optional[int]:
    if val is None or isinstance(val, bool):
        return None
    try:
        parsed = int(val)
    except (TypeError, ValueError):
        return None
    return parsed if parsed >= 0 else None


def _extract_usage_tokens(data: bytes, is_sse: bool) -> Optional[tuple[int, int]]:
    """Extract ``(prompt_tokens, completion_tokens)`` if explicitly present in JSON/SSE."""
    if not data:
        return None
    if not is_sse:
        try:
            payload = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return None
        if not isinstance(payload, dict):
            return None
        usage = payload.get("usage")
        if not isinstance(usage, dict):
            return None
        raw_p = usage.get("prompt_tokens") if "prompt_tokens" in usage else usage.get("input_tokens")
        raw_c = usage.get("completion_tokens") if "completion_tokens" in usage else usage.get("output_tokens")
        ptok = _parse_usage_int(raw_p)
        ctok = _parse_usage_int(raw_c)
        if ptok is None and ctok is None:
            return None
        return (ptok or 0, ctok or 0)

    text = data.decode("utf-8", "replace")
    for line in reversed(text.splitlines()):
        line = line.strip()
        if not line.startswith("data:"):
            continue
        raw = line[5:].strip()
        if not raw or raw == "[DONE]":
            continue
        try:
            payload = json.loads(raw)
        except ValueError:
            continue
        if isinstance(payload, dict) and isinstance(payload.get("usage"), dict):
            usage = payload["usage"]
            raw_p = usage.get("prompt_tokens") if "prompt_tokens" in usage else usage.get("input_tokens")
            raw_c = usage.get("completion_tokens") if "completion_tokens" in usage else usage.get("output_tokens")
            ptok = _parse_usage_int(raw_p)
            ctok = _parse_usage_int(raw_c)
            if ptok is None and ctok is None:
                return None
            return (ptok or 0, ctok or 0)
    return None


def _compute_route_cost(route: Any, ptok: int, ctok: int) -> Optional[Decimal]:
    """Compute exact USD cost from ``route`` schedule (never upstream response model)."""
    if getattr(route, "free", False):
        return Decimal("0")
    pp = getattr(route, "prompt_price", None)
    cp = getattr(route, "completion_price", None)
    if pp is None or cp is None:
        return None
    return (Decimal(ptok) * pp) + (Decimal(ctok) * cp)


def _cap_output_tokens_in_payload(payload: dict[str, Any], eff_max_out: int, model_id: str = "") -> None:
    """Clamp requested output token fields to ``eff_max_out`` under an active SpendFuse."""
    has_cap = False
    for key in ("max_completion_tokens", "max_tokens"):
        if key in payload and payload[key] is not None:
            val = payload[key]
            if not isinstance(val, bool) and isinstance(val, int):
                payload[key] = min(max(1, val), eff_max_out)
                has_cap = True
    if not has_cap:
        low = model_id.lower()
        is_legacy_gpt = bool(re.search(r"(?:^|/)gpt-[34](?:[-._o]|$)", low))
        modern = (
            (low.startswith("openai/") and not is_legacy_gpt)
            or bool(re.match(r"^(?:gpt-[56]|o[134])(?:[-._]|$)", low))
        )
        payload["max_completion_tokens" if modern else "max_tokens"] = eff_max_out


def _extract_requested_max_output(payload: dict[str, Any]) -> Optional[int]:
    for key in ("max_completion_tokens", "max_tokens"):
        val = payload.get(key)
        if val is not None and not isinstance(val, bool) and isinstance(val, int):
            return val
    return None


def _format_spend_fuse_exceeded(spend_fuse, max_cost: Decimal) -> str:
    state = spend_fuse.snapshot()
    return (
        f"Session spend fuse exceeded: remaining ${state['remaining_usd']}, "
        f"cap ${state['max_spend_usd']}, estimated max attempt ${max_cost:f}, "
        f"committed ${state['committed_usd']}, reserved ${state['outstanding_reserved_usd']} USD. "
        "Lower max_tokens/max_completion_tokens or raise --max-spend-usd."
    )


class GatewayProxyHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 10

    def log_message(self, *a):
        # Keep agy terminal clean
        pass

    def send_response(self, code, message=None):
        self._response_started = True
        super().send_response(code, message)

    def _authorized(self) -> bool:
        vals = self.headers.get_all("Authorization") or []
        if len(vals) != 1:
            return False
        expected = "Bearer " + self.server.session_token
        return hmac.compare_digest(vals[0].encode("utf-8"), expected.encode("utf-8"))

    def _reject(self, code: int, message: str, *, close: bool = True):
        msg = json.dumps({"error": {"message": message}}).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(msg)))
        if close:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(msg)

    def _reject_unexpected_body(self) -> bool:
        cl_vals = self.headers.get_all("Content-Length") or []
        if self.headers.get_all("Transfer-Encoding") or len(cl_vals) > 1 or any(v.strip() != "0" for v in cl_vals):
            self._reject(400, "Request body not allowed for this method")
            return True
        return False

    def _read_request_body(self):
        if self.headers.get_all("Transfer-Encoding"):
            self._reject(400, "Unsupported Transfer-Encoding")
            return None
        cl_values = self.headers.get_all("Content-Length") or []
        if len(cl_values) == 0:
            self._reject(411, "Content-Length required")
            return None
        cl_str = cl_values[0].strip() if len(cl_values) == 1 else ""
        if len(cl_values) > 1 or not re.fullmatch(r"[0-9]+", cl_str):
            self._reject(400, "Invalid Content-Length")
            return None
        n = int(cl_str)
        if n > MAX_PROXY_REQUEST_BODY:
            self._reject(413, "Request payload too large")
            return None
        deadline = time.monotonic() + 30.0
        buf = bytearray()
        while len(buf) < n:
            if time.monotonic() >= deadline:
                self._reject(408, "Request body read timed out")
                return None
            chunk = self.rfile.read(min(65536, n - len(buf)))
            if not chunk:
                break
            buf.extend(chunk)
        if len(buf) != n:
            self._reject(400, "Incomplete request body")
            return None
        return bytes(buf)

    def _debug_log(self, event: dict):
        log_path = getattr(self.server, "debug_log_path", None)
        if not log_path:
            return
        try:
            rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            rec.update(event)
            if isinstance(rec.get("path"), str):
                rec["path"] = urllib.parse.urlsplit(rec["path"]).path
            line = json.dumps(redact_secrets(rec), separators=(",", ":"), ensure_ascii=False) + "\n"
            _append_private_line(Path(log_path), line, chmod_parent=False)
        except Exception:
            pass

    def _observed_model_drift_fields(self, data: bytes, ct: str, requested_model: str) -> dict[str, Any]:
        if not getattr(self.server, "debug_log_path", None) or not requested_model:
            return {}
        if "application/json" not in (ct or "").lower():
            return {}
        try:
            payload = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return {}
        if not isinstance(payload, dict):
            return {}
        observed = payload.get("model")
        if not isinstance(observed, str):
            return {}
        check = check_model_identity_drift(requested_model, observed)
        if check["drifted"]:
            return {"model_identity_drifted": True, "observed_model": check["observed"]}
        return {}

    def _reject_spend(self, spend_fuse, max_cost):
        msg = _format_spend_fuse_exceeded(spend_fuse, max_cost)
        self._debug_log({
            "method": "POST", "path": self.path, "status": 429,
            "error": "spend_fuse_exceeded", "estimated_max_attempt_usd": str(max_cost),
            **spend_fuse.snapshot(),
        })
        return self._reject_with_retry_after(429, msg)

    def _apply_param_rules(self, payload, key):
        if not key or not hasattr(self.server, "token_param_models"):
            return False
        with self.server.effort_cache_lock:
            target = self.server.token_param_models.get(key)
            strip = key in self.server.strip_parallel_tools_models
        changed = False
        if target:
            source = "max_tokens" if target == "max_completion_tokens" else "max_completion_tokens"
            if source in payload:
                payload.setdefault(target, payload.pop(source))
                changed = True
        if strip and "parallel_tool_calls" in payload:
            del payload["parallel_tool_calls"]
            changed = True
        return changed

    def _learn_param_retry(self, payload, key, error):
        if not key or self._response_started:
            return False
        retries = getattr(self, "_param_retries", None)
        if retries is None:
            retries = set()
            self._param_retries = retries
        low = error.lower()
        short, long = "max_tokens", "max_completion_tokens"
        target = None
        if "token_param" not in retries:
            rejected = any(word in low for word in (
                "unknown", "unrecognized", "unsupported", "not supported", "not permitted",
                "additional properties", "unexpected", "extra inputs", "invalid parameter",
            ))
            prefer_long = re.search(r"\buse\W+max_completion_tokens", low)
            if long in payload and long in low and rejected and not prefer_long and (
                short not in payload or short not in low or low.index(long) < low.index(short)
            ):
                target = short
            elif short in payload and (prefer_long or (short in low and (long in low or rejected))):
                target = long
        parallel = "parallel_tool_calls"
        if target:
            kind = "token_param"
        elif parallel in payload and parallel in low and "parallel_tools" not in retries:
            kind = "parallel_tools"
        else:
            return False
        retries.add(kind)
        with self.server.effort_cache_lock:
            if target:
                cache = self.server.token_param_models
                if len(cache) >= 256 and key not in cache:
                    cache.pop(next(iter(cache)))
                cache[key] = target
            else:
                models = self.server.strip_parallel_tools_models
                if len(models) >= 256 and key not in models:
                    models.pop()
                models.add(key)
        return True

    def _param_retry_body(self, body, meta, error):
        key = (meta.get("model") or "").lower()
        payload = json.loads(body)
        if self._learn_param_retry(payload, key, error) and self._apply_param_rules(payload, key):
            return json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        return None

    def _record_effort_policy(self, model_lower: str, *, strip: bool = False, inject: Optional[str] = None):
        if not model_lower:
            return
        lock = getattr(self.server, "effort_cache_lock", None)
        strip_set = getattr(self.server, "strip_effort_models", None)
        inject_map = getattr(self.server, "inject_effort_models", None)
        if lock is None or strip_set is None or inject_map is None:
            return
        with lock:
            if strip:
                inject_map.pop(model_lower, None)
                if len(strip_set) >= 256 and model_lower not in strip_set:
                    strip_set.clear()
                strip_set.add(model_lower)
            elif inject:
                strip_set.discard(model_lower)
                if len(inject_map) >= 256 and model_lower not in inject_map:
                    inject_map.clear()
                inject_map[model_lower] = inject

    def _normalize_post_body(self, raw: bytes, force_strip: bool = False, inject_effort: Optional[str] = None):
        if not raw:
            return raw, None, {}
        try:
            payload = json.loads(
                raw.decode("utf-8"),
                parse_constant=_reject_json_constant,
                parse_float=_reject_nonfinite_float,
                object_pairs_hook=_strict_object_pairs_hook,
            )
        except (UnicodeDecodeError, ValueError):
            return None, "Invalid JSON request body", {}
        if not isinstance(payload, dict):
            return None, "JSON request body must be an object", {}
        model = payload.get("model")
        model_str = model.strip() if isinstance(model, str) else ""
        model_lower = model_str.lower()
        if self._apply_param_rules(payload, model_lower):
            raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        meta = {
            "model": model_str,
            "stream": bool(payload.get("stream", False)),
            "stripped_effort": False,
            "injected_effort": "",
        }
        lock = getattr(self.server, "effort_cache_lock", None)
        if lock is not None:
            with lock:
                learned_inject = (getattr(self.server, "inject_effort_models", {}) or {}).get(model_lower)
                learned_strip = model_lower in (getattr(self.server, "strip_effort_models", set()) or set())
        else:
            learned_inject = (getattr(self.server, "inject_effort_models", {}) or {}).get(model_lower)
            learned_strip = model_lower in (getattr(self.server, "strip_effort_models", set()) or set())

        eff_to_inject = inject_effort or (learned_inject if model_lower else None)
        if eff_to_inject and not force_strip:
            existing_keys = [k for k in list(payload.keys()) if isinstance(k, str) and k.lower() == "reasoning_effort"]
            cur = payload.get(existing_keys[0]) if existing_keys else None
            if cur is None or (isinstance(cur, str) and cur.lower() == "none"):
                for ek in existing_keys:
                    payload.pop(ek, None)
                payload["reasoning_effort"] = eff_to_inject
                meta["injected_effort"] = eff_to_inject
                return json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8"), None, meta
        should_strip = (
            force_strip
            or model_lower.startswith("anthropic/")
            or (bool(model_lower) and learned_strip)
        )
        if should_strip:
            try:
                cleaned, changed = _strip_reasoning_effort(payload)
            except ValueError as exc:
                return None, str(exc), meta
            if changed:
                meta["stripped_effort"] = True
                return json.dumps(cleaned, separators=(",", ":"), ensure_ascii=False).encode("utf-8"), None, meta
        return raw, None, meta

    def _build_upstream_url(self):
        raw_target = self.path or ""
        if any(ord(c) < 0x20 or ord(c) == 0x7F for c in raw_target):
            return None
        parts = urllib.parse.urlsplit(raw_target)
        if parts.scheme or parts.netloc or parts.fragment or not parts.path.startswith("/"):
            return None

        req_path = parts.path
        if req_path == "/v1":
            req_path = "/"
        elif req_path.startswith("/v1/"):
            req_path = req_path[3:]

        if _has_unsafe_path_segments(req_path):
            return None

        base = self.server.upstream_parts
        base_prefix = base.path.rstrip("/")
        trailing = "/" if req_path.endswith("/") and req_path != "/" else ""
        joined = posixpath.normpath(base_prefix + "/" + req_path.lstrip("/")) + trailing
        if base_prefix and not (joined == base_prefix or joined.startswith(base_prefix + "/")):
            return None
        if joined.startswith("//"):
            return None

        query = parts.query or base.query
        return urllib.parse.urlunsplit((base.scheme, base.netloc, joined, query, ""))

    def _candidate_fallbacks(self, primary_model: str) -> list[str]:
        if not primary_model:
            return []
        trust_map = getattr(self.server, "model_trust_map", None) or {}
        chains = getattr(self.server, "fallback_chains", None) or {}
        raw = chains.get(primary_model.lower())
        if raw is None:
            raw = getattr(self.server, "default_fallbacks", None) or []
        if not raw:
            return []
        return filter_fallback_chain(primary_model, list(raw), trust_map)

    def _rewrite_body_model(self, raw_body: bytes, target_model: str):
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return None, {}
        if not isinstance(payload, dict):
            return None, {}
        payload["model"] = target_model
        rebuilt = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        normalized, err, meta = self._normalize_post_body(
            rebuilt, force_strip=bool(getattr(self.server, "force_strip_effort", False))
        )
        if err:
            return None, {}
        return normalized, meta

    def _apply_dlp_and_privacy_filter(self, body_bytes: bytes, meta: dict):
        """Enforce Layer A (local DLP) and Layer B (TEE privacy-filter) on non-TEE routes."""
        dlp_mode = getattr(self.server, "dlp_mode", DEFAULT_DLP_MODE)
        pf_enabled = bool(getattr(self.server, "privacy_filter", False))
        if dlp_mode == "off" and not pf_enabled:
            return body_bytes, True

        model_str = (meta or {}).get("model") or ""
        model_lower = model_str.lower()
        trust_map = getattr(self.server, "model_trust_map", None) or {}
        model_trust = trust_map.get(model_lower, "unknown")

        # TEE routes stay inside the hardware enclave; do not redact/block them.
        if model_trust == "tee":
            return body_bytes, True

        try:
            payload = json.loads(body_bytes.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return body_bytes, True
        if not isinstance(payload, dict):
            return body_bytes, True

        out_bytes = body_bytes
        if dlp_mode != "off":
            scanned_payload, findings = scan_and_redact_payload(payload, dlp_mode)
            if findings:
                kinds = sorted({f["kind"] for f in findings})
                self._debug_log({
                    "method": "POST",
                    "path": self.path,
                    "model": model_str,
                    "dlp_mode": dlp_mode,
                    "dlp_findings": len(findings),
                    "dlp_kinds": kinds,
                })
                if dlp_mode == "block":
                    self._reject(
                        403,
                        "Blocked by local DLP guardrail (%s): detected %s in outbound non-TEE request"
                        % (dlp_mode, ", ".join(kinds)),
                    )
                    return None, False
                if dlp_mode == "redact":
                    payload = scanned_payload
                    out_bytes = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
                    warn("DLP redacted %d secret(s) (%s) before non-TEE model %s" % (len(findings), ", ".join(kinds), model_str or "<default>"))
                elif dlp_mode == "warn":
                    warn("DLP warning: detected %d potential secret(s) (%s) in outbound non-TEE request to %s" % (len(findings), ", ".join(kinds), model_str or "<default>"))

        if pf_enabled:
            pf_gw = getattr(self.server, "privacy_filter_gateway", "") or self.server.upstream_url
            pf_key = getattr(self.server, "privacy_filter_key", "") or self.server.upstream_key
            pf_model = getattr(self.server, "privacy_filter_model", DEFAULT_PRIVACY_FILTER_MODEL)
            text = extract_outbound_text(payload)
            if text.strip():
                res = check_privacy_filter_tee(pf_gw, pf_key, text, model=pf_model)
                self._debug_log({
                    "method": "POST",
                    "path": self.path,
                    "model": model_str,
                    "privacy_filter_checked": bool(res.get("checked")),
                    "privacy_filter_flagged": bool(res.get("flagged")),
                    "privacy_filter_categories": res.get("categories") or [],
                })
                if res.get("error"):
                    self._reject(502, "TEE privacy-filter pre-flight failed: %s" % res["error"])
                    return None, False
                if res.get("flagged"):
                    cats = ", ".join(res.get("categories") or ["sensitive"])
                    self._reject(
                        403,
                        "Blocked by TEE privacy-filter (%s): sensitive content detected before non-TEE peer" % cats,
                    )
                    return None, False
        return out_bytes, True

    def _forward(self, method: str, body_bytes: bytes = None, meta: dict = None,
                 _allow_effort_retry: bool = True, _allow_fallback: bool = True):
        self._response_started = False
        self._last_forward_zero_cost = False
        t0 = time.monotonic()
        meta = meta or {}
        host_vals = self.headers.get_all("Host") or []
        if len(host_vals) != 1 or not host_vals[0].strip():
            return self._reject(400, "Missing or duplicate Host header")

        url = self._build_upstream_url()
        if not url:
            return self._reject(400, "Invalid request path")

        breaker = getattr(self.server, "circuit_breaker", None)
        primary_model = meta.get("model") or ""
        if (
            _allow_fallback
            and breaker is not None
            and method == "POST"
            and body_bytes
            and primary_model
            and not breaker.allow_probe(primary_model)
        ):
            for cand in self._candidate_fallbacks(primary_model):
                if not breaker.allow_probe(cand):
                    continue
                fb_body, fb_meta = self._rewrite_body_model(body_bytes, cand)
                if fb_body is not None:
                    self._debug_log({
                        "method": method, "path": self.path, "action": "circuit_breaker_skip",
                        "from_model": primary_model, "to_model": cand,
                    })
                    return self._forward(
                        method, fb_body, meta=fb_meta,
                        _allow_effort_retry=_allow_effort_retry, _allow_fallback=False,
                    )

        headers = {
            "Accept": _sanitize_header_value(self.headers.get("Accept"), "*/*"),
            "Accept-Encoding": "identity",
        }
        if body_bytes is not None:
            headers["Content-Type"] = "application/json"

        e2ee_transport = getattr(self.server, "e2ee_transport", None)
        if e2ee_transport is not None and (method == "POST" or body_bytes):
            if not _supports_e2ee_url(url):
                return self._reject(403, "E2EE mode does not permit plaintext requests to non-E2EE endpoints")
            return self._forward_e2ee(
                e2ee_transport, method, url, headers, body_bytes, meta, t0, _allow_effort_retry
            )

        if self.server.upstream_key:
            headers["Authorization"] = "Bearer " + self.server.upstream_key

        def _try_fallback(reason: str) -> bool:
            if not (_allow_fallback and method == "POST" and body_bytes and primary_model and not getattr(self, "_response_started", False)):
                return False
            if breaker is not None:
                breaker.record_failure(primary_model)
            for cand in self._candidate_fallbacks(primary_model):
                if breaker is not None and breaker.is_open(cand):
                    continue
                fb_body, fb_meta = self._rewrite_body_model(body_bytes, cand)
                if fb_body is None:
                    continue
                self._debug_log({
                    "method": method, "path": self.path, "action": "fallback",
                    "from_model": primary_model, "to_model": cand, "reason": reason,
                })
                self._forward(
                    method, fb_body, meta=fb_meta,
                    _allow_effort_retry=_allow_effort_retry, _allow_fallback=False,
                )
                return True
            return False

        req = urllib.request.Request(url, data=body_bytes, headers=headers, method=method)
        received_headers = False
        try:
            with _NO_REDIRECT_OPENER.open(req, timeout=PROXY_UPSTREAM_TIMEOUT) as resp:
                received_headers = True
                if breaker is not None and primary_model:
                    breaker.record_success(primary_model)
                ct = _sanitize_header_value(resp.headers.get("Content-Type"), "application/json")
                if method == "HEAD":
                    up_cl = resp.headers.get("Content-Length") or "0"
                    cl_out = up_cl.strip() if up_cl.strip().isdigit() else "0"
                    self.send_response(resp.status)
                    self.send_header("Content-Type", ct)
                    self.send_header("Content-Length", cl_out)
                    self.end_headers()
                    self._debug_log({
                        "method": method, "path": self.path, "status": resp.status,
                        "ms": int((time.monotonic() - t0) * 1000), **meta,
                    })
                    return
                if "text/event-stream" in ct.lower():
                    self.close_connection = True
                    self.send_response(resp.status)
                    self.send_header("Content-Type", ct)
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    deadline = time.monotonic() + MAX_PROXY_SSE_SECONDS
                    streamed = 0
                    ttft_ms: Optional[int] = None
                    sse_tail = bytearray()
                    read_fn = getattr(resp, "read1", None) or resp.read
                    while time.monotonic() < deadline:
                        chunk = read_fn(4096)
                        if not chunk:
                            break
                        if ttft_ms is None:
                            ttft_ms = int((time.monotonic() - t0) * 1000)
                        streamed += len(chunk)
                        if streamed > MAX_PROXY_SSE_BYTES:
                            break
                        if getattr(self.server, "ledger_peer", "") or getattr(self.server, "spend_fuse", None) is not None:
                            sse_tail.extend(chunk)
                            if len(sse_tail) > 16384:
                                del sse_tail[: len(sse_tail) - 16384]
                        self.wfile.write(chunk)
                        self.wfile.flush()
                    sse_bytes = bytes(sse_tail)
                    self._record_proxy_usage_sse(sse_bytes, meta, ttft_ms=ttft_ms)
                    if getattr(self.server, "spend_fuse", None) is not None:
                        self._capture_forward_usage(sse_bytes, meta, is_sse=True)
                    log_rec = {
                        "method": method, "path": self.path, "status": resp.status,
                        "sse_bytes": streamed, "ms": int((time.monotonic() - t0) * 1000), **meta,
                    }
                    if ttft_ms is not None:
                        log_rec["ttft_ms"] = ttft_ms
                    self._debug_log(log_rec)
                else:
                    data = _read_bounded_stream(
                        resp, MAX_PROXY_UPSTREAM_BODY, time.monotonic() + PROXY_UPSTREAM_TIMEOUT
                    )
                    ttft_ms = int((time.monotonic() - t0) * 1000)
                    if method == "POST" and "application/json" in ct.lower():
                        if getattr(self.server, "spend_fuse", None) is not None:
                            self._capture_forward_usage(data, meta, is_sse=False)
                            self._settle_active_spend_fuse()
                    self.send_response(resp.status)
                    self.send_header("Content-Type", ct)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    if method == "POST" and "application/json" in ct.lower():
                        self._record_proxy_usage_json(data, meta, ttft_ms=ttft_ms)
                    log_rec = {
                        "method": method, "path": self.path, "status": resp.status,
                        "bytes": len(data), "ms": ttft_ms, "ttft_ms": ttft_ms, **meta,
                    }
                    log_rec.update(self._observed_model_drift_fields(data, ct, meta.get("model") or ""))
                    self._debug_log(log_rec)
        except urllib.error.HTTPError as exc:
            self._last_forward_zero_cost = not self._response_started and (
                400 <= exc.code < 500 or exc.code == 500 or exc.code in FALLBACK_HTTP_CODES
            )
            try:
                try:
                    err_data = _read_bounded_stream(exc, MAX_PROXY_UPSTREAM_BODY, time.monotonic() + 30)
                except _UpstreamBodyTooLarge:
                    self._debug_log({
                        "method": method, "path": self.path, "status": 502,
                        "error": "upstream error response too large", "ms": int((time.monotonic() - t0) * 1000), **meta,
                    })
                    return self._reject(502, "Upstream error response too large")
                err_text = err_data.decode("utf-8", "replace")
                raw_ct = exc.headers.get("Content-Type") if exc.headers else None
                exc_code = exc.code
            finally:
                try:
                    exc.close()
                except Exception:
                    pass
            if exc_code == 400 and method == "POST" and body_bytes and not self._response_started:
                retry = self._param_retry_body(body_bytes, meta, err_text)
                if retry:
                    return self._forward(method, retry, meta, _allow_effort_retry, _allow_fallback)
            if (
                not self._response_started and _allow_effort_retry
                and exc_code == 400
                and method == "POST"
                and body_bytes
                and "reasoning_effort" in err_text.lower()
            ):
                retry_body, retry_meta, action = self._decide_effort_retry(body_bytes, err_text)
                if retry_body is not None:
                    self._debug_log({
                        "method": method, "path": self.path, "status": 400,
                        "action": action, "error": "upstream_400_effort_retry", **retry_meta,
                    })
                    return self._forward(method, retry_body, meta=retry_meta, _allow_effort_retry=False, _allow_fallback=_allow_fallback)
            if exc_code in FALLBACK_HTTP_CODES and _try_fallback("http_%d" % exc_code):
                return
            if breaker is not None and primary_model and exc_code not in FALLBACK_HTTP_CODES:
                breaker.record_success(primary_model)
            self._debug_log({
                "method": method, "path": self.path, "status": exc_code,
                "error": "upstream_http_%d" % exc_code, "ms": int((time.monotonic() - t0) * 1000), **meta,
            })
            ct = _sanitize_header_value(raw_ct, "application/json")
            if not ct.lower().startswith(("application/json", "text/plain")):
                ct = "text/plain; charset=utf-8"
            self.send_response(exc_code)
            self.send_header("Content-Type", ct)
            self.send_header("Content-Length", str(len(err_data)))
            self.send_header("Connection", "close")
            self.close_connection = True
            self.end_headers()
            if method != "HEAD":
                self.wfile.write(err_data)
        except _UpstreamBodyTooLarge:
            self._debug_log({
                "method": method, "path": self.path, "status": 502,
                "error": "upstream response too large", "ms": int((time.monotonic() - t0) * 1000), **meta,
            })
            if not getattr(self, "_response_started", False):
                self._reject(502, "Upstream response too large")
            else:
                self.close_connection = True
        except (BrokenPipeError, ConnectionResetError) as exc:
            self._debug_log({
                "method": method, "path": self.path, "error": type(exc).__name__,
                "ms": int((time.monotonic() - t0) * 1000), **meta,
            })
            self.close_connection = True
        except Exception as exc:
            reason = getattr(exc, "reason", exc)
            if not received_headers and not self._response_started and isinstance(reason, (ConnectionRefusedError, socket.gaierror)):
                self._last_forward_zero_cost = True
            if _try_fallback(type(exc).__name__):
                return
            self._debug_log({
                "method": method, "path": self.path, "status": 502,
                "error": "%s: %s" % (type(exc).__name__, str(exc)[:200]),
                "ms": int((time.monotonic() - t0) * 1000), **meta,
            })
            if not getattr(self, "_response_started", False):
                self._reject(502, "Bad Gateway: upstream request failed")
            else:
                self.close_connection = True

    @staticmethod
    def _safe_int(val) -> int:
        try:
            return int(val or 0)
        except (TypeError, ValueError):
            return 0

    def _capture_forward_usage(self, data: bytes, meta: dict, *, is_sse: bool) -> None:
        usage = _extract_usage_tokens(data, is_sse=is_sse)
        if usage is None:
            return
        ptok, ctok = usage
        used_model = str(meta.get("model") or "").strip()
        if not is_sse:
            try:
                payload = json.loads(data.decode("utf-8"))
                if isinstance(payload, dict) and payload.get("model"):
                    used_model = str(payload["model"]).strip()
            except (UnicodeDecodeError, ValueError):
                pass
        else:
            text = data.decode("utf-8", "replace")
            for line in reversed(text.splitlines()):
                line = line.strip()
                if not line.startswith("data:"):
                    continue
                raw = line[5:].strip()
                if not raw or raw == "[DONE]":
                    continue
                try:
                    payload = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(payload, dict) and isinstance(payload.get("usage"), dict):
                    if payload.get("model"):
                        used_model = str(payload["model"]).strip()
                    break
        self._last_forward_usage = (ptok, ctok, used_model)

    def _settle_active_spend_fuse(self) -> None:
        active = getattr(self, "_active_spend_reservation", None)
        if active is None:
            return
        self._active_spend_reservation = None
        spend_fuse, reservation, pricing_map, model = active
        actual_cost: Optional[Decimal] = None
        last_usage = getattr(self, "_last_forward_usage", None)
        if last_usage is not None:
            ptok, ctok, used_model = last_usage
            used_pricing = pricing_map.get((used_model or model).lower())
            if used_pricing is not None:
                u_pp, u_cp, _, _ = used_pricing
                actual_cost = (Decimal(ptok) * u_pp) + (Decimal(ctok) * u_cp)
        elif getattr(self, "_last_forward_zero_cost", False):
            actual_cost = Decimal("0")
        spend_fuse.settle(reservation, actual_cost)

    def _record_proxy_usage_json(self, data: bytes, meta: dict, *, ttft_ms: Optional[int] = None) -> None:
        peer = getattr(self.server, "ledger_peer", "")
        if not peer:
            return
        try:
            payload = json.loads(data.decode("utf-8"))
        except Exception:
            return
        if not isinstance(payload, dict):
            return
        usage = payload.get("usage")
        if not isinstance(usage, dict):
            return
        ptok = self._safe_int(usage.get("prompt_tokens") or usage.get("input_tokens"))
        ctok = self._safe_int(usage.get("completion_tokens") or usage.get("output_tokens"))
        model = str(payload.get("model") or meta.get("model") or "").strip()
        if model and (ptok or ctok):
            caller = getattr(self.server, "ledger_caller", "") or "connect"
            record_ledger_entry(model, ptok, ctok, caller=caller, peer=peer, ttft_ms=ttft_ms)

    def _record_proxy_usage_sse(self, tail: bytes, meta: dict, *, ttft_ms: Optional[int] = None) -> None:
        peer = getattr(self.server, "ledger_peer", "")
        if not peer or not tail:
            return
        text = tail.decode("utf-8", "replace")
        for line in reversed(text.splitlines()):
            line = line.strip()
            if not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if not raw or raw == "[DONE]":
                continue
            try:
                payload = json.loads(raw)
            except Exception:
                continue
            if isinstance(payload, dict) and isinstance(payload.get("usage"), dict):
                usage = payload["usage"]
                ptok = self._safe_int(usage.get("prompt_tokens") or usage.get("input_tokens"))
                ctok = self._safe_int(usage.get("completion_tokens") or usage.get("output_tokens"))
                model = str(payload.get("model") or meta.get("model") or "").strip()
                if model and (ptok or ctok):
                    caller = getattr(self.server, "ledger_caller", "") or "connect"
                    record_ledger_entry(model, ptok, ctok, caller=caller, peer=peer, ttft_ms=ttft_ms)
                return

    def _decide_effort_retry(self, body_bytes: bytes, err_text: str):
        err_low = err_text.lower()
        if "does not support 'none'" in err_low or 'does not support "none"' in err_low:
            injected, inj_err, retry_meta = self._normalize_post_body(body_bytes, inject_effort="low")
            if not inj_err and retry_meta.get("injected_effort"):
                self._record_effort_policy((retry_meta.get("model") or "").lower(), inject="low")
                return injected, retry_meta, "retry_with_reasoning_effort_low"
        stripped, strip_err, retry_meta = self._normalize_post_body(body_bytes, force_strip=True)
        if not strip_err and retry_meta.get("stripped_effort"):
            self._record_effort_policy((retry_meta.get("model") or "").lower(), strip=True)
            return stripped, retry_meta, "retry_without_reasoning_effort"
        return None, {}, ""

    def _forward_e2ee(self, transport, method: str, url: str, headers: dict, body_bytes: bytes,
                      meta: dict, t0: float, _allow_effort_retry: bool):
        self._last_forward_zero_cost = False
        e2ee_meta = dict(meta)
        e2ee_meta["e2ee"] = True
        chunks = None
        try:
            status, raw_ct, chunks = transport.send(
                method, url, headers=headers, body=body_bytes, timeout=PROXY_UPSTREAM_TIMEOUT
            )
            ct = _sanitize_header_value(raw_ct, "application/json")
            if status >= 400:
                self._last_forward_zero_cost = not self._response_started and (
                    status <= 500 or status in FALLBACK_HTTP_CODES
                )
                err_buf = bytearray()
                err_deadline = time.monotonic() + 30.0
                for chunk in chunks:
                    if time.monotonic() >= err_deadline:
                        raise TimeoutError("E2EE error body exceeded deadline")
                    if len(err_buf) + len(chunk) > MAX_PROXY_UPSTREAM_BODY:
                        return self._reject(502, "Upstream error response too large")
                    err_buf.extend(chunk)
                err_data = bytes(err_buf)
                err_text = err_data.decode("utf-8", "replace")
                if status == 400 and method == "POST" and body_bytes and not self._response_started:
                    retry = self._param_retry_body(body_bytes, meta, err_text)
                    if retry:
                        return self._forward_e2ee(
                            transport, method, url, headers, retry, meta, t0, _allow_effort_retry
                        )
                if (
                    not self._response_started and _allow_effort_retry
                    and status == 400
                    and body_bytes
                    and "reasoning_effort" in err_text.lower()
                ):
                    retry_body, retry_meta, action = self._decide_effort_retry(body_bytes, err_text)
                    if retry_body is not None:
                        self._debug_log({
                            "method": method, "path": self.path, "status": 400,
                            "action": action, "error": "upstream_400_effort_retry", **retry_meta, "e2ee": True,
                        })
                        return self._forward_e2ee(
                            transport, method, url, headers, retry_body, retry_meta, t0, False
                        )
                self._debug_log({
                    "method": method, "path": self.path, "status": status,
                    "error": "upstream_http_%d" % status, "ms": int((time.monotonic() - t0) * 1000), **e2ee_meta,
                })
                if not ct.lower().startswith(("application/json", "text/plain")):
                    ct = "text/plain; charset=utf-8"
                self.send_response(status)
                self.send_header("Content-Type", ct)
                self.send_header("Content-Length", str(len(err_data)))
                self.send_header("Connection", "close")
                self.close_connection = True
                self.end_headers()
                self.wfile.write(err_data)
                return

            if "text/event-stream" in ct.lower():
                self.close_connection = True
                self.send_response(status)
                self.send_header("Content-Type", ct)
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self.end_headers()
                deadline = time.monotonic() + MAX_PROXY_SSE_SECONDS
                streamed = 0
                ttft_ms: Optional[int] = None
                sse_tail = bytearray()
                track_usage = getattr(self.server, "spend_fuse", None) is not None
                for chunk in chunks:
                    if time.monotonic() >= deadline:
                        break
                    if chunk and ttft_ms is None:
                        ttft_ms = int((time.monotonic() - t0) * 1000)
                    streamed += len(chunk)
                    if streamed > MAX_PROXY_SSE_BYTES:
                        break
                    if track_usage:
                        sse_tail.extend(chunk)
                        if len(sse_tail) > 16384:
                            del sse_tail[: len(sse_tail) - 16384]
                    self.wfile.write(chunk)
                    self.wfile.flush()
                if track_usage:
                    self._capture_forward_usage(bytes(sse_tail), meta, is_sse=True)
                log_rec = {
                    "method": method, "path": self.path, "status": status,
                    "sse_bytes": streamed, "ms": int((time.monotonic() - t0) * 1000), **e2ee_meta,
                }
                if ttft_ms is not None:
                    log_rec["ttft_ms"] = ttft_ms
                self._debug_log(log_rec)
            else:
                buf = bytearray()
                body_deadline = time.monotonic() + PROXY_UPSTREAM_TIMEOUT
                for chunk in chunks:
                    if time.monotonic() >= body_deadline:
                        raise TimeoutError("E2EE response body exceeded deadline")
                    if len(buf) + len(chunk) > MAX_PROXY_UPSTREAM_BODY:
                        raise _UpstreamBodyTooLarge()
                    buf.extend(chunk)
                data = bytes(buf)
                ttft_ms = int((time.monotonic() - t0) * 1000)
                if (
                    method == "POST"
                    and 200 <= status < 300
                    and "application/json" in ct.lower()
                    and getattr(self.server, "spend_fuse", None) is not None
                ):
                    self._capture_forward_usage(data, meta, is_sse=False)
                    self._settle_active_spend_fuse()
                self.send_response(status)
                self.send_header("Content-Type", ct)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                log_rec = {
                    "method": method, "path": self.path, "status": status,
                    "bytes": len(data), "ms": ttft_ms, "ttft_ms": ttft_ms, **e2ee_meta,
                }
                log_rec.update(self._observed_model_drift_fields(data, ct, e2ee_meta.get("model") or ""))
                self._debug_log(log_rec)
        except _UpstreamBodyTooLarge:
            if not getattr(self, "_response_started", False):
                self._reject(502, "Upstream response too large")
            else:
                self.close_connection = True
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception as exc:
            reason = getattr(exc, "reason", exc)
            if chunks is None and not self._response_started and isinstance(reason, (ConnectionRefusedError, socket.gaierror)):
                self._last_forward_zero_cost = True
            self._debug_log({
                "method": method, "path": self.path, "status": 502,
                "error": "%s: %s" % (type(exc).__name__, str(exc)[:200]),
                "ms": int((time.monotonic() - t0) * 1000), **e2ee_meta,
            })
            if not getattr(self, "_response_started", False):
                self._reject(502, "Bad Gateway: E2EE upstream request failed")
            else:
                self.close_connection = True
        finally:
            if chunks is not None and hasattr(chunks, "close"):
                try:
                    chunks.close()
                except Exception:
                    pass

    def _normalize_router_path(self) -> Optional[str]:
        raw_target = self.path or ""
        if any(ord(c) < 0x20 or ord(c) == 0x7F for c in raw_target):
            return None
        parts = urllib.parse.urlsplit(raw_target)
        if parts.scheme or parts.netloc or parts.fragment or not parts.path.startswith("/"):
            return None
        if _has_unsafe_path_segments(parts.path):
            return None
        return parts.path.rstrip("/") or "/"

    def _reject_with_retry_after(self, code: int, message: str, retry_after: int = 5):
        msg = json.dumps({"error": {"message": message}}).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Retry-After", str(retry_after))
        self.send_header("Content-Length", str(len(msg)))
        self.send_header("Connection", "close")
        self.close_connection = True
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(msg)

    def _handle_router_models(self, head_only: bool = False):
        host_vals = self.headers.get_all("Host") or []
        if len(host_vals) != 1 or not host_vals[0].strip():
            return self._reject(400, "Missing or duplicate Host header")
        route_table = self.server.route_table
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        fmt = (query.get("format") or [""])[0].strip().lower()
        if fmt == "antigravity":
            models = []
            for route in route_table.active_routes.values():
                target = route_table.targets.get(route.upstream_name)
                ctx, max_out = _clamp_token_limits(route.context_length, route.max_output_tokens)
                models.append({
                    "modelId": route.virtual_model_id,
                    "displayName": route.virtual_model_id,
                    "provider": target.peer if target is not None else route.upstream_name,
                    "maxTokens": ctx,
                    "maxOutputTokens": max_out,
                    "supportsThinking": bool(infer_supports_thinking(route.physical_model_id)),
                })
            body = json.dumps({"models": models}, separators=(",", ":")).encode("utf-8")
        else:
            data = []
            for route in route_table.active_routes.values():
                target = route_table.targets.get(route.upstream_name)
                data.append({
                    "id": route.virtual_model_id,
                    "object": "model",
                    "created": 0,
                    "owned_by": target.peer if target is not None else route.upstream_name,
                })
            body = json.dumps({"object": "list", "data": data}, separators=(",", ":")).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if not head_only:
            self.wfile.write(body)

    def _apply_router_effort_normalization(
        self,
        payload: dict[str, Any],
        *,
        effort_key: str,
        physical_model: str,
        force_strip: bool = False,
        inject_effort: Optional[str] = None,
    ):
        model_lower = physical_model.strip().lower()
        cache_key = effort_key.strip().lower()
        self._apply_param_rules(payload, cache_key)
        meta = {
            "model": physical_model,
            "stream": bool(payload.get("stream", False)),
            "stripped_effort": False,
            "injected_effort": "",
        }
        lock = getattr(self.server, "effort_cache_lock", None)
        if lock is not None:
            with lock:
                learned_inject = (getattr(self.server, "inject_effort_models", {}) or {}).get(cache_key)
                learned_strip = cache_key in (getattr(self.server, "strip_effort_models", set()) or set())
        else:
            learned_inject = (getattr(self.server, "inject_effort_models", {}) or {}).get(cache_key)
            learned_strip = cache_key in (getattr(self.server, "strip_effort_models", set()) or set())

        eff_to_inject = inject_effort or (learned_inject if cache_key else None)
        if eff_to_inject and not force_strip:
            existing_keys = [k for k in list(payload.keys()) if isinstance(k, str) and k.lower() == "reasoning_effort"]
            cur = payload.get(existing_keys[0]) if existing_keys else None
            if cur is None or (isinstance(cur, str) and cur.lower() == "none"):
                for ek in existing_keys:
                    payload.pop(ek, None)
                payload["reasoning_effort"] = eff_to_inject
                meta["injected_effort"] = eff_to_inject
                return payload, None, meta

        should_strip = (
            force_strip
            or model_lower.startswith("anthropic/")
            or (bool(cache_key) and learned_strip)
        )
        if should_strip:
            try:
                cleaned, changed = _strip_reasoning_effort(payload)
            except ValueError as exc:
                return None, str(exc), meta
            if changed:
                meta["stripped_effort"] = True
                return cleaned, None, meta
        return payload, None, meta

    def _apply_dlp_and_privacy_filter_for_target(
        self,
        body_bytes: bytes,
        *,
        model_str: str,
        effective_trust: str,
        dlp_mode: str,
    ):
        """Per-candidate DLP & TEE privacy-filter screening in router mode."""
        pf_enabled = bool(getattr(self.server, "privacy_filter", False))
        if effective_trust == "tee":
            return body_bytes, True
        if dlp_mode == "off" and not pf_enabled:
            return body_bytes, True

        try:
            payload = json.loads(body_bytes.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return body_bytes, True
        if not isinstance(payload, dict):
            return body_bytes, True

        out_bytes = body_bytes
        if dlp_mode != "off":
            scanned_payload, findings = scan_and_redact_payload(payload, dlp_mode)
            if findings:
                kinds = sorted({f["kind"] for f in findings})
                self._debug_log({
                    "method": "POST",
                    "path": self.path,
                    "model": model_str,
                    "dlp_mode": dlp_mode,
                    "dlp_findings": len(findings),
                    "dlp_kinds": kinds,
                })
                if dlp_mode == "block":
                    self._reject(
                        403,
                        "Blocked by local DLP guardrail (%s): detected %s in outbound non-TEE request"
                        % (dlp_mode, ", ".join(kinds)),
                    )
                    return None, False
                if dlp_mode == "redact":
                    payload = scanned_payload
                    out_bytes = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
                    warn(
                        "DLP redacted %d secret(s) (%s) before non-TEE model %s"
                        % (len(findings), ", ".join(kinds), model_str or "<default>")
                    )
                elif dlp_mode == "warn":
                    warn(
                        "DLP warning: detected %d potential secret(s) (%s) in outbound non-TEE request to %s"
                        % (len(findings), ", ".join(kinds), model_str or "<default>")
                    )

        if pf_enabled:
            pf_gw = getattr(self.server, "privacy_filter_gateway", "") or self.server.upstream_url
            pf_key = getattr(self.server, "privacy_filter_key", "") or self.server.upstream_key
            pf_model = getattr(self.server, "privacy_filter_model", DEFAULT_PRIVACY_FILTER_MODEL)
            text = extract_outbound_text(payload)
            if text.strip():
                res = check_privacy_filter_tee(pf_gw, pf_key, text, model=pf_model)
                self._debug_log({
                    "method": "POST",
                    "path": self.path,
                    "model": model_str,
                    "privacy_filter_checked": bool(res.get("checked")),
                    "privacy_filter_flagged": bool(res.get("flagged")),
                    "privacy_filter_categories": res.get("categories") or [],
                })
                if res.get("error"):
                    self._reject(502, "TEE privacy-filter pre-flight failed: %s" % res["error"])
                    return None, False
                if res.get("flagged"):
                    cats = ", ".join(res.get("categories") or ["sensitive"])
                    self._reject(
                        403,
                        "Blocked by TEE privacy-filter (%s): sensitive content detected before non-TEE peer" % cats,
                    )
                    return None, False
        return out_bytes, True

    def _record_router_ledger(
        self,
        plan: AttemptPlan,
        ptok: int,
        ctok: int,
        *,
        cost_usd: Optional[Decimal] = None,
        ttft_ms: Optional[int] = None,
    ) -> None:
        if not (ptok or ctok):
            return
        caller = getattr(self.server, "ledger_caller", "") or "router"
        session_id = getattr(self.server, "session_id", "") or None
        record_ledger_entry(
            plan.route.physical_model_id,
            ptok,
            ctok,
            caller=caller,
            peer=plan.target.peer,
            session_id=session_id,
            virtual_model=plan.route.virtual_model_id,
            cost_usd=float(cost_usd) if cost_usd is not None else None,
            ttft_ms=ttft_ms,
        )

    def _execute_single_attempt(
        self,
        plan: AttemptPlan,
        body_bytes: bytes,
        meta: dict[str, Any],
        request_deadline: float,
    ) -> dict[str, Any]:
        """Execute exactly one HTTP/SSE or E2EE attempt without recursing or retrying."""
        t0 = time.monotonic()
        rem = request_deadline - t0
        if rem <= 0:
            return {"status": "error", "error_msg": "Request deadline exceeded", "response_started": False, "usage": None}
        eff_timeout = max(0.5, min(float(plan.effective_timeout), rem))
        headers = {
            "Accept": _sanitize_header_value(self.headers.get("Accept"), "*/*"),
            "Accept-Encoding": "identity",
            "Content-Type": "application/json",
        }
        e2ee_meta = dict(meta)
        e2ee_meta["virtual_model"] = plan.route.virtual_model_id
        e2ee_meta["upstream"] = plan.target.name

        if plan.e2ee_transport is not None:
            e2ee_meta["e2ee"] = True
            if not _supports_e2ee_url(plan.upstream_url):
                return {
                    "status": "http_error",
                    "http_code": 403,
                    "err_text": "E2EE mode does not permit plaintext requests to non-E2EE endpoints",
                    "err_data": json.dumps(
                        {"error": {"message": "E2EE mode does not permit plaintext requests to non-E2EE endpoints"}}
                    ).encode("utf-8"),
                    "err_ct": "application/json",
                    "response_started": False,
                    "usage": None,
                }
            chunks = None
            try:
                status, raw_ct, chunks = plan.e2ee_transport.send(
                    "POST", plan.upstream_url, headers=headers, body=body_bytes, timeout=eff_timeout
                )
                ct = _sanitize_header_value(raw_ct, "application/json")
                if status >= 400:
                    err_buf = bytearray()
                    err_deadline = min(request_deadline, time.monotonic() + 30.0)
                    for chunk in chunks:
                        if time.monotonic() >= err_deadline:
                            raise TimeoutError("E2EE error body exceeded deadline")
                        if len(err_buf) + len(chunk) > MAX_PROXY_UPSTREAM_BODY:
                            return {"status": "too_large", "error_msg": "Upstream error response too large", "response_started": False, "usage": None}
                        err_buf.extend(chunk)
                    err_data = bytes(err_buf)
                    if not ct.lower().startswith(("application/json", "text/plain")):
                        ct = "text/plain; charset=utf-8"
                    return {
                        "status": "http_error",
                        "http_code": status,
                        "err_text": err_data.decode("utf-8", "replace"),
                        "err_data": err_data,
                        "err_ct": ct,
                        "response_started": False,
                        "usage": None,
                    }
                if "text/event-stream" in ct.lower():
                    self.close_connection = True
                    self.send_response(status)
                    self.send_header("Content-Type", ct)
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    sse_deadline = min(request_deadline, time.monotonic() + MAX_PROXY_SSE_SECONDS)
                    streamed = 0
                    ttft_ms: Optional[int] = None
                    sse_tail = bytearray()
                    for chunk in chunks:
                        if time.monotonic() >= sse_deadline:
                            break
                        if chunk and ttft_ms is None:
                            ttft_ms = int((time.monotonic() - t0) * 1000)
                        streamed += len(chunk)
                        if streamed > MAX_PROXY_SSE_BYTES:
                            break
                        sse_tail.extend(chunk)
                        if len(sse_tail) > 16384:
                            del sse_tail[: len(sse_tail) - 16384]
                        self.wfile.write(chunk)
                        self.wfile.flush()
                    log_rec = {
                        "method": "POST", "path": self.path, "status": status,
                        "sse_bytes": streamed, "ms": int((time.monotonic() - t0) * 1000), **e2ee_meta,
                    }
                    if ttft_ms is not None:
                        log_rec["ttft_ms"] = ttft_ms
                    self._debug_log(log_rec)
                    return {
                        "status": "ok",
                        "response_started": True,
                        "usage": _extract_usage_tokens(bytes(sse_tail), is_sse=True),
                        "ttft_ms": ttft_ms,
                    }
                buf = bytearray()
                body_deadline = min(request_deadline, time.monotonic() + eff_timeout)
                for chunk in chunks:
                    if time.monotonic() >= body_deadline:
                        raise TimeoutError("E2EE response body exceeded deadline")
                    if len(buf) + len(chunk) > MAX_PROXY_UPSTREAM_BODY:
                        return {"status": "too_large", "error_msg": "Upstream response too large", "response_started": False, "usage": None}
                    buf.extend(chunk)
                data = bytes(buf)
                ttft_ms = int((time.monotonic() - t0) * 1000)
                self.send_response(status)
                self.send_header("Content-Type", ct)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                log_rec = {
                    "method": "POST", "path": self.path, "status": status,
                    "bytes": len(data), "ms": ttft_ms, "ttft_ms": ttft_ms, **e2ee_meta,
                }
                log_rec.update(self._observed_model_drift_fields(data, ct, plan.route.physical_model_id))
                self._debug_log(log_rec)
                return {
                    "status": "ok",
                    "response_started": True,
                    "usage": _extract_usage_tokens(data, is_sse=False) if "application/json" in ct.lower() else None,
                    "ttft_ms": ttft_ms,
                }
            except (BrokenPipeError, ConnectionResetError):
                return {"status": "client_disconnect", "response_started": getattr(self, "_response_started", False), "usage": None}
            except Exception as exc:
                self._debug_log({
                    "method": "POST", "path": self.path, "status": 502,
                    "error": "%s: %s" % (type(exc).__name__, str(exc)[:200]),
                    "ms": int((time.monotonic() - t0) * 1000), **e2ee_meta,
                })
                return {
                    "status": "error",
                    "error_msg": "Bad Gateway: E2EE upstream request failed",
                    "response_started": getattr(self, "_response_started", False),
                    "usage": None,
                }
            finally:
                if chunks is not None and hasattr(chunks, "close"):
                    try:
                        chunks.close()
                    except Exception:
                        pass

        if plan.api_key:
            headers["Authorization"] = "Bearer " + plan.api_key

        req = urllib.request.Request(plan.upstream_url, data=body_bytes, headers=headers, method="POST")
        try:
            with _NO_REDIRECT_OPENER.open(req, timeout=eff_timeout) as resp:
                ct = _sanitize_header_value(resp.headers.get("Content-Type"), "application/json")
                if "text/event-stream" in ct.lower():
                    self.close_connection = True
                    self.send_response(resp.status)
                    self.send_header("Content-Type", ct)
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    sse_deadline = min(request_deadline, time.monotonic() + MAX_PROXY_SSE_SECONDS)
                    streamed = 0
                    ttft_ms: Optional[int] = None
                    sse_tail = bytearray()
                    read_fn = getattr(resp, "read1", None) or resp.read
                    while time.monotonic() < sse_deadline:
                        chunk = read_fn(4096)
                        if not chunk:
                            break
                        if ttft_ms is None:
                            ttft_ms = int((time.monotonic() - t0) * 1000)
                        streamed += len(chunk)
                        if streamed > MAX_PROXY_SSE_BYTES:
                            break
                        sse_tail.extend(chunk)
                        if len(sse_tail) > 16384:
                            del sse_tail[: len(sse_tail) - 16384]
                        self.wfile.write(chunk)
                        self.wfile.flush()
                    log_rec = {
                        "method": "POST", "path": self.path, "status": resp.status,
                        "sse_bytes": streamed, "ms": int((time.monotonic() - t0) * 1000), **e2ee_meta,
                    }
                    if ttft_ms is not None:
                        log_rec["ttft_ms"] = ttft_ms
                    self._debug_log(log_rec)
                    return {
                        "status": "ok",
                        "response_started": True,
                        "usage": _extract_usage_tokens(bytes(sse_tail), is_sse=True),
                        "ttft_ms": ttft_ms,
                    }
                data = _read_bounded_stream(
                    resp, MAX_PROXY_UPSTREAM_BODY, min(request_deadline, time.monotonic() + eff_timeout)
                )
                ttft_ms = int((time.monotonic() - t0) * 1000)
                self.send_response(resp.status)
                self.send_header("Content-Type", ct)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                log_rec = {
                    "method": "POST", "path": self.path, "status": resp.status,
                    "bytes": len(data), "ms": ttft_ms, "ttft_ms": ttft_ms, **e2ee_meta,
                }
                log_rec.update(self._observed_model_drift_fields(data, ct, plan.route.physical_model_id))
                self._debug_log(log_rec)
                return {
                    "status": "ok",
                    "response_started": True,
                    "usage": _extract_usage_tokens(data, is_sse=False) if "application/json" in ct.lower() else None,
                    "ttft_ms": ttft_ms,
                }
        except urllib.error.HTTPError as exc:
            try:
                try:
                    err_data = _read_bounded_stream(
                        exc, MAX_PROXY_UPSTREAM_BODY, min(request_deadline, time.monotonic() + 30.0)
                    )
                except _UpstreamBodyTooLarge:
                    return {"status": "too_large", "error_msg": "Upstream error response too large", "response_started": False, "usage": None}
                err_text = err_data.decode("utf-8", "replace")
                raw_ct = exc.headers.get("Content-Type") if exc.headers else None
                exc_code = exc.code
            finally:
                try:
                    exc.close()
                except Exception:
                    pass
            ct = _sanitize_header_value(raw_ct, "application/json")
            if not ct.lower().startswith(("application/json", "text/plain")):
                ct = "text/plain; charset=utf-8"
            return {
                "status": "http_error",
                "http_code": exc_code,
                "err_text": err_text,
                "err_data": err_data,
                "err_ct": ct,
                "response_started": getattr(self, "_response_started", False),
                "usage": None,
            }
        except _UpstreamBodyTooLarge:
            return {
                "status": "too_large",
                "error_msg": "Upstream response too large",
                "response_started": getattr(self, "_response_started", False),
                "usage": None,
            }
        except (BrokenPipeError, ConnectionResetError):
            return {
                "status": "client_disconnect",
                "response_started": getattr(self, "_response_started", False),
                "usage": None,
            }
        except Exception as exc:
            self._debug_log({
                "method": "POST", "path": self.path, "status": 502,
                "error": "%s: %s" % (type(exc).__name__, str(exc)[:200]),
                "ms": int((time.monotonic() - t0) * 1000), **e2ee_meta,
            })
            return {
                "status": "error",
                "error_msg": "Bad Gateway: upstream request failed",
                "response_started": getattr(self, "_response_started", False),
                "usage": None,
            }

    def _send_upstream_error(self, code: int, ct: str, err_data: bytes):
        self.send_response(code)
        self.send_header("Content-Type", ct)
        self.send_header("Content-Length", str(len(err_data)))
        self.send_header("Connection", "close")
        self.close_connection = True
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(err_data)

    def _handle_router_post(self, raw_body: bytes):
        """Flat, non-recursive, request-scoped router execution loop."""
        self._response_started = False
        host_vals = self.headers.get_all("Host") or []
        if len(host_vals) != 1 or not host_vals[0].strip():
            return self._reject(400, "Missing or duplicate Host header")

        try:
            original_payload = json.loads(
                raw_body.decode("utf-8"),
                parse_constant=_reject_json_constant,
                parse_float=_reject_nonfinite_float,
                object_pairs_hook=_strict_object_pairs_hook,
            )
        except (UnicodeDecodeError, ValueError):
            return self._reject(400, "Invalid JSON request body")
        if not isinstance(original_payload, dict):
            return self._reject(400, "JSON request body must be an object")

        route_table = self.server.route_table
        virtual_model = original_payload.get("model")
        if not isinstance(virtual_model, str) or not virtual_model.strip():
            return self._reject(400, "Missing or invalid 'model' field")
        primary_route = route_table.get_route(virtual_model)
        if primary_route is None:
            return self._reject(404, "Unknown virtual model: %s" % virtual_model.strip()[:120])

        original_trust = primary_route.effective_trust
        original_e2ee = bool(primary_route.e2ee)
        allow_local_to_external = bool(getattr(primary_route, "allow_local_to_external", False))

        candidates = [primary_route]
        for fb in route_table.get_fallbacks(primary_route.virtual_model_id):
            if not evaluate_router_fallback_allowed(
                original_trust, fb.effective_trust, allow_local_to_external=allow_local_to_external
            ):
                continue
            if original_e2ee and not fb.e2ee:
                continue
            candidates.append(fb)

        breaker = getattr(self.server, "circuit_breaker", None)
        spend_fuse = getattr(self.server, "spend_fuse", None)
        dlp_mode = getattr(self.server, "dlp_mode", DEFAULT_DLP_MODE)
        target_e2ee_map = getattr(self.server, "target_e2ee_transports", None) or {}
        request_deadline = time.monotonic() + ROUTER_MAX_REQUEST_SECONDS

        total_attempts = 0
        last_error_code = 503
        last_error_msg = "No available upstream route"
        last_err_data: Optional[bytes] = None
        last_err_ct = "application/json"

        for cand_route in candidates:
            if total_attempts >= MAX_ROUTER_ATTEMPTS or time.monotonic() >= request_deadline:
                break
            target = route_table.targets.get(cand_route.upstream_name)
            if target is None:
                continue
            breaker_key = "%s:%s" % (target.name, cand_route.physical_model_id.lower())
            effort_key = breaker_key
            if breaker is not None and not breaker.allow_probe(breaker_key):
                continue
            upstream_url = _build_target_endpoint_url(target.base_url, "/chat/completions")
            if not upstream_url:
                last_error_code = 400
                last_error_msg = "Invalid upstream endpoint URL"
                continue
            e2ee_transport = target_e2ee_map.get(target.name) if cand_route.e2ee else None
            if cand_route.e2ee and e2ee_transport is None:
                last_error_code = 503
                last_error_msg = "E2EE transport unavailable for target %s" % target.name
                continue

            plan = AttemptPlan(
                route=cand_route,
                target=target,
                upstream_url=upstream_url,
                api_key=target.api_key,
                breaker_key=breaker_key,
                effort_key=effort_key,
                effective_dlp_mode=dlp_mode,
                effective_timeout=target.upstream_timeout,
                e2ee_transport=e2ee_transport,
            )

            pending_effort_inject: Optional[str] = None
            pending_effort_strip = False

            while True:
                if total_attempts >= MAX_ROUTER_ATTEMPTS or time.monotonic() >= request_deadline:
                    break
                attempt_payload = copy.deepcopy(original_payload)
                attempt_payload["model"] = cand_route.physical_model_id
                attempt_payload, eff_err, meta = self._apply_router_effort_normalization(
                    attempt_payload,
                    effort_key=plan.effort_key,
                    physical_model=cand_route.physical_model_id,
                    force_strip=(bool(target.force_strip_effort) or pending_effort_strip),
                    inject_effort=pending_effort_inject,
                )
                if eff_err:
                    return self._reject(400, eff_err)

                attempt_bytes = json.dumps(attempt_payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
                max_cost = Decimal("0")
                if spend_fuse is not None:
                    req_max_out = _extract_requested_max_output(attempt_payload)
                    try:
                        max_cost, eff_max_out = spend_fuse.estimate_max_attempt_cost(
                            cand_route, len(attempt_bytes), req_max_out
                        )
                    except ValueError as exc:
                        return self._reject(503, str(exc))
                    _cap_output_tokens_in_payload(attempt_payload, eff_max_out, cand_route.physical_model_id)
                    self._apply_param_rules(attempt_payload, plan.effort_key.lower())
                    attempt_bytes = json.dumps(attempt_payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")

                screened_bytes, allowed = self._apply_dlp_and_privacy_filter_for_target(
                    attempt_bytes,
                    model_str=cand_route.physical_model_id,
                    effective_trust=cand_route.effective_trust,
                    dlp_mode=plan.effective_dlp_mode,
                )
                if not allowed:
                    return

                if spend_fuse is not None and len(screened_bytes) > len(attempt_bytes):
                    req_max_out = _extract_requested_max_output(attempt_payload)
                    try:
                        max_cost, _ = spend_fuse.estimate_max_attempt_cost(
                            cand_route, len(screened_bytes), req_max_out
                        )
                    except ValueError as exc:
                        return self._reject(503, str(exc))

                sem = target.semaphore
                acquired = False
                if sem is not None:
                    rem_wait = max(0.05, min(ROUTER_QUEUE_TIMEOUT, request_deadline - time.monotonic()))
                    acquired = sem.acquire(timeout=rem_wait)
                    if not acquired:
                        last_error_code = 429
                        last_error_msg = "Upstream concurrency saturated"
                        break

                should_retry = False
                should_fallback = False
                try:
                    reservation = None
                    if spend_fuse is not None:
                        reservation = spend_fuse.reserve(max_cost)
                        if reservation is None:
                            return self._reject_spend(spend_fuse, max_cost)

                    settled_cost: Optional[Decimal] = None
                    total_attempts += 1
                    try:
                        outcome = self._execute_single_attempt(plan, screened_bytes, meta, request_deadline)
                        usage = outcome.get("usage")
                        if usage is not None:
                            ptok, ctok = usage
                            settled_cost = _compute_route_cost(cand_route, ptok, ctok)
                            self._record_router_ledger(
                                plan, ptok, ctok, cost_usd=settled_cost, ttft_ms=outcome.get("ttft_ms")
                            )

                        status_kind = outcome.get("status")
                        if status_kind == "ok":
                            if breaker is not None:
                                breaker.record_success(plan.breaker_key)
                            return

                        if (
                            status_kind == "client_disconnect"
                            or outcome.get("response_started")
                            or getattr(self, "_response_started", False)
                        ):
                            self.close_connection = True
                            return

                        if status_kind == "http_error":
                            code = int(outcome.get("http_code") or 502)
                            err_text = outcome.get("err_text") or ""
                            err_data = outcome.get("err_data") or b""
                            err_ct = outcome.get("err_ct") or "application/json"

                            if code == 400 and self._learn_param_retry(
                                attempt_payload, plan.effort_key.lower(), err_text
                            ):
                                settled_cost = Decimal("0")
                                should_retry = True
                            elif (
                                code == 400
                                and "effort" not in self._param_retries
                                and "reasoning_effort" in err_text.lower()
                            ):
                                err_low = err_text.lower()
                                if "does not support 'none'" in err_low or 'does not support "none"' in err_low:
                                    self._record_effort_policy(plan.effort_key, inject="low")
                                    pending_effort_inject = "low"
                                    pending_effort_strip = False
                                else:
                                    self._record_effort_policy(plan.effort_key, strip=True)
                                    pending_effort_inject = None
                                    pending_effort_strip = True
                                settled_cost = Decimal("0")
                                self._param_retries.add("effort")
                                should_retry = True
                            elif code in FALLBACK_HTTP_CODES:
                                if breaker is not None:
                                    breaker.record_failure(plan.breaker_key)
                                settled_cost = Decimal("0")
                                last_error_code = code
                                last_error_msg = "Upstream HTTP %d" % code
                                last_err_data = err_data
                                last_err_ct = err_ct
                                should_fallback = True
                            else:
                                if breaker is not None:
                                    breaker.record_success(plan.breaker_key)
                                if 400 <= code < 500:
                                    settled_cost = Decimal("0")
                                return self._send_upstream_error(code, err_ct, err_data)
                        else:
                            if breaker is not None:
                                breaker.record_failure(plan.breaker_key)
                            last_error_code = 502
                            last_error_msg = outcome.get("error_msg") or "Bad Gateway: upstream request failed"
                            last_err_data = None
                            should_fallback = True
                    finally:
                        if reservation is not None:
                            spend_fuse.settle(reservation, settled_cost)
                finally:
                    if acquired and sem is not None:
                        sem.release()

                if should_retry:
                    continue
                if should_fallback:
                    break
                break

        if last_error_code == 429 and last_err_data is None:
            return self._reject_with_retry_after(429, last_error_msg)
        if last_err_data is not None:
            return self._send_upstream_error(last_error_code, last_err_ct, last_err_data)
        return self._reject(last_error_code, last_error_msg)

    def _run_tracked_request(self, fn):
        tracker = getattr(self.server, "track_in_flight_request", None)
        with (tracker() if callable(tracker) else contextlib.nullcontext()):
            try:
                return fn()
            finally:
                if getattr(self.server, "_shutting_down", False):
                    self.close_connection = True

    def do_GET(self):
        return self._run_tracked_request(self._handle_get)

    def _handle_get(self):
        if not self._authorized():
            return self._reject(403, "Forbidden: invalid loopback session token")
        if self._reject_unexpected_body():
            return
        if getattr(self.server, "route_table", None) is not None:
            path = self._normalize_router_path()
            if path in ("/v1/models", "/models"):
                return self._handle_router_models(head_only=False)
            return self._reject(404, "Not found in router mode")
        self._forward("GET")

    def do_HEAD(self):
        return self._run_tracked_request(self._handle_head)

    def _handle_head(self):
        if not self._authorized():
            return self._reject(403, "Forbidden: invalid loopback session token")
        if self._reject_unexpected_body():
            return
        if getattr(self.server, "route_table", None) is not None:
            path = self._normalize_router_path()
            if path in ("/v1/models", "/models"):
                return self._handle_router_models(head_only=True)
            return self._reject(404, "Not found in router mode")
        self._forward("HEAD")

    def do_POST(self):
        return self._run_tracked_request(self._handle_post)

    def _handle_post(self):
        self._param_retries = set()
        self._last_forward_zero_cost = False
        if not self._authorized():
            return self._reject(403, "Forbidden: invalid loopback session token")
        raw = self._read_request_body()
        if raw is None:
            return
        if getattr(self.server, "route_table", None) is not None:
            path = self._normalize_router_path()
            if path in ("/v1/chat/completions", "/chat/completions"):
                return self._handle_router_post(raw)
            return self._reject(404, "Not found in router mode")
        normalized, err, meta = self._normalize_post_body(
            raw, force_strip=bool(getattr(self.server, "force_strip_effort", False))
        )
        if err:
            self._debug_log({"method": "POST", "path": self.path, "status": 400, "error": err})
            return self._reject(400, err)
        spend_fuse = getattr(self.server, "spend_fuse", None)
        if spend_fuse is None:
            screened, allowed = self._apply_dlp_and_privacy_filter(normalized, meta)
            if not allowed:
                return
            self._forward("POST", screened, meta=meta)
            return

        try:
            payload = json.loads(normalized.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return self._reject(400, "Invalid JSON request body")
        if not isinstance(payload, dict):
            return self._reject(400, "JSON request body must be an object")

        model = str(payload.get("model") or meta.get("model") or "").strip()
        pricing_map = getattr(self.server, "model_pricing_map", None) or {}
        pricing = pricing_map.get(model.lower())
        if pricing is None:
            return self._reject(
                503,
                f"Pricing unavailable for model {model!r} under active SpendFuse",
            )
        prompt_price, completion_price, ctx_len, max_out = pricing
        ctx_len = max(1, int(ctx_len))
        max_out = max(1, int(max_out))
        req_max_out = _extract_requested_max_output(payload)
        eff_max_out = min(max(1, req_max_out), max_out) if req_max_out is not None else max_out
        _cap_output_tokens_in_payload(payload, eff_max_out, model)
        self._apply_param_rules(payload, model.lower())
        normalized = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")

        screened, allowed = self._apply_dlp_and_privacy_filter(normalized, meta)
        if not allowed:
            return

        in_tok = min(ctx_len, max(1, (len(screened) // 2) + 256))
        max_cost = (Decimal(in_tok) * prompt_price) + (Decimal(eff_max_out) * completion_price)
        reservation = spend_fuse.reserve(max_cost)
        if reservation is None:
            return self._reject_spend(spend_fuse, max_cost)

        self._last_forward_usage = None
        self._active_spend_reservation = (spend_fuse, reservation, pricing_map, model)
        try:
            self._forward("POST", screened, meta=meta)
        finally:
            self._settle_active_spend_fuse()


class GatewayProxy:
    """Ephemeral stdlib bounded ThreadingHTTPServer loopback proxy normalizing parameters for agy."""

    def __init__(
        self,
        upstream_url: str,
        upstream_key: str = "",
        host: str = "127.0.0.1",
        port: int = 0,
        debug_log_path: Optional[Path] = None,
        e2ee: bool = False,
        e2ee_version: int = 4,
        e2ee_transport=None,
        allow_lan: bool = False,
        force_strip_effort: bool = False,
        model_trust_map: dict[str, str] = None,
        fallback_chains: dict[str, list[str]] = None,
        default_fallbacks: list[str] = None,
        circuit_breaker: CircuitBreaker = None,
        dlp_mode: str = DEFAULT_DLP_MODE,
        privacy_filter: bool = False,
        privacy_filter_gateway: str = "",
        privacy_filter_key: str = "",
        privacy_filter_model: str = DEFAULT_PRIVACY_FILTER_MODEL,
        ledger_peer: str = "",
        ledger_caller: str = "",
        route_table=None,
        spend_fuse=None,
        model_pricing_map: Optional[dict[str, tuple[Decimal, Decimal, int, int]]] = None,
        upstream_timeout: float = PROXY_UPSTREAM_TIMEOUT,
        session_id: str = "",
        target_e2ee_transports: Optional[dict[str, Any]] = None,
    ):
        self.upstream_url = _validate_gateway_url(upstream_url, allow_lan=allow_lan).rstrip("/")
        self.upstream_parts = urllib.parse.urlsplit(self.upstream_url)
        if not _is_loopback_host(host):
            raise ValueError("GatewayProxy host must be loopback, got: %r" % host)
        self.upstream_key = _validate_api_key(upstream_key) if upstream_key else ""
        self.allow_lan = bool(allow_lan)
        self.force_strip_effort = bool(force_strip_effort)
        self.model_trust_map = {str(k).lower(): str(v).lower() for k, v in (model_trust_map or {}).items()}
        self.fallback_chains = {str(k).lower(): list(v) for k, v in (fallback_chains or {}).items()}
        self.default_fallbacks = list(default_fallbacks or [])
        self.circuit_breaker = circuit_breaker if circuit_breaker is not None else CircuitBreaker()
        self.dlp_mode = normalize_dlp_mode(dlp_mode)
        self.privacy_filter = bool(privacy_filter)
        self.privacy_filter_gateway = (
            _validate_gateway_url(privacy_filter_gateway, allow_lan=allow_lan).rstrip("/")
            if privacy_filter_gateway else ""
        )
        self.privacy_filter_key = _validate_api_key(privacy_filter_key) if privacy_filter_key else ""
        self.privacy_filter_model = (privacy_filter_model or DEFAULT_PRIVACY_FILTER_MODEL).strip()
        self.ledger_peer = (ledger_peer or "").strip().lower()
        self.ledger_caller = (ledger_caller or "").strip()
        self.route_table = route_table
        self.spend_fuse = spend_fuse
        self.model_pricing_map = {
            str(k).lower(): v for k, v in (model_pricing_map or {}).items()
        }
        self.upstream_timeout = float(upstream_timeout)
        self.session_id = (session_id or "").strip()
        self.target_e2ee_transports = dict(target_e2ee_transports or {})
        self.host = host
        self.requested_port = port
        self.session_token = secrets.token_urlsafe(32)
        self.debug_log_path = Path(debug_log_path) if debug_log_path else None
        self.e2ee = bool(e2ee) or (e2ee_transport is not None)
        self.e2ee_version = int(e2ee_version)
        self._e2ee_transport = e2ee_transport
        self._owns_e2ee_transport = False
        self.server = None
        self.thread = None
        self.port = None

    def start(self):
        if self.route_table is None and self.e2ee and self._e2ee_transport is None:
            self._e2ee_transport = _create_e2ee_transport(
                self.upstream_url, self.upstream_key, e2ee_version=self.e2ee_version
            )
            self._owns_e2ee_transport = True
        self.server = _BoundedThreadingHTTPServer((self.host, self.requested_port), GatewayProxyHandler)
        self.server.upstream_url = self.upstream_url
        self.server.upstream_parts = self.upstream_parts
        self.server.upstream_key = self.upstream_key
        self.server.session_token = self.session_token
        self.server.debug_log_path = self.debug_log_path
        self.server.e2ee_transport = self._e2ee_transport
        self.server.force_strip_effort = self.force_strip_effort
        self.server.model_trust_map = self.model_trust_map
        self.server.fallback_chains = self.fallback_chains
        self.server.default_fallbacks = self.default_fallbacks
        self.server.circuit_breaker = self.circuit_breaker
        self.server.dlp_mode = self.dlp_mode
        self.server.privacy_filter = self.privacy_filter
        self.server.privacy_filter_gateway = self.privacy_filter_gateway
        self.server.privacy_filter_key = self.privacy_filter_key
        self.server.privacy_filter_model = self.privacy_filter_model
        self.server.ledger_peer = self.ledger_peer
        self.server.ledger_caller = self.ledger_caller
        self.server.route_table = self.route_table
        self.server.spend_fuse = self.spend_fuse
        self.server.model_pricing_map = self.model_pricing_map
        self.server.upstream_timeout = self.upstream_timeout
        self.server.session_id = self.session_id
        self.server.target_e2ee_transports = self.target_e2ee_transports
        self.server.effort_cache_lock = threading.Lock()
        self.server.strip_effort_models = set()
        self.server.inject_effort_models = {}
        self.server.token_param_models: dict[str, str] = {}
        self.server.strip_parallel_tools_models: set[str] = set()
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self

    def shutdown(self, drain_timeout: float = 5.0):
        server = self.server
        self.server = None
        if server is not None:
            server._shutting_down = True
            server.shutdown()
        if self.thread:
            self.thread.join(timeout=5)
            self.thread = None
        if server is not None:
            server.wait_for_in_flight_requests(timeout=drain_timeout)
            server.server_close()
        if self._owns_e2ee_transport and self._e2ee_transport is not None:
            try:
                self._e2ee_transport.close()
            except Exception:
                pass
            self._e2ee_transport = None
            self._owns_e2ee_transport = False

    def __enter__(self):
        return self.start()

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.shutdown()

    @property
    def gateway_url(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"http://{host}:{self.port}/v1"


# ---------------------------------------------------------------------------
# launcher rendering
# ---------------------------------------------------------------------------


