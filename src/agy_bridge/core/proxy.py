"""Hardened loopback GatewayProxy for parameter normalization, streaming, and E2EE."""
from __future__ import annotations

import argparse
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
from pathlib import Path
from agy_bridge.attestation.evidence import redact_secrets
from agy_bridge.core.config import (
    _NO_REDIRECT_OPENER, _NoRedirectHandler, _append_private_line,
    _is_blocked_ip_host, _is_loopback_host, _is_private_lan_host,
    _validate_api_key, _validate_gateway_url, warn,
)
from agy_bridge.core.catalog import agy_effort_for

# ---------------------------------------------------------------------------
# gateway proxy (loopback parameter normalizer)
# ---------------------------------------------------------------------------


MAX_PROXY_REQUEST_BODY = 10 * 1024 * 1024   # 10 MiB
MAX_PROXY_UPSTREAM_BODY = 32 * 1024 * 1024  # 32 MiB
MAX_PROXY_SSE_BYTES = 64 * 1024 * 1024      # 64 MiB
MAX_PROXY_SSE_SECONDS = 600
PROXY_UPSTREAM_TIMEOUT = 120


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
            "E2EE transport module unavailable (%s). Install optional extra: pip install 'nearai-antigravity[e2ee]'"
            % exc
        ) from exc
    return E2EETransport(upstream_url, upstream_key, e2ee_version=e2ee_version)


def _supports_e2ee_url(url: str) -> bool:
    raw = (url or "").strip()
    if not raw:
        return False
    parsed = urllib.parse.urlsplit(raw)
    decoded = urllib.parse.unquote(parsed.path or "")
    if "\\" in decoded or any(seg in (".", "..") for seg in decoded.split("/")):
        return False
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
        if len(cl_values) > 1 or not cl_values[0].strip().isdigit():
            self._reject(400, "Invalid Content-Length")
            return None
        n = int(cl_values[0].strip())
        if n > MAX_PROXY_REQUEST_BODY:
            self._reject(413, "Request payload too large")
            return None
        raw = self.rfile.read(n)
        if len(raw) != n:
            self._reject(400, "Incomplete request body")
            return None
        return raw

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

        decoded = urllib.parse.unquote(req_path)
        if "\\" in req_path or "\\" in decoded or any(ord(c) < 0x20 or ord(c) == 0x7F for c in decoded):
            return None
        if any(seg in (".", "..") for seg in decoded.split("/")):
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

    def _forward(self, method: str, body_bytes: bytes = None, meta: dict = None, _allow_effort_retry: bool = True):
        self._response_started = False
        t0 = time.monotonic()
        meta = meta or {}
        host_vals = self.headers.get_all("Host") or []
        if len(host_vals) != 1 or not host_vals[0].strip():
            return self._reject(400, "Missing or duplicate Host header")

        url = self._build_upstream_url()
        if not url:
            return self._reject(400, "Invalid request path")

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
        req = urllib.request.Request(url, data=body_bytes, headers=headers, method=method)
        try:
            with _NO_REDIRECT_OPENER.open(req, timeout=PROXY_UPSTREAM_TIMEOUT) as resp:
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
                    read_fn = getattr(resp, "read1", None) or resp.read
                    while time.monotonic() < deadline:
                        chunk = read_fn(4096)
                        if not chunk:
                            break
                        streamed += len(chunk)
                        if streamed > MAX_PROXY_SSE_BYTES:
                            break
                        self.wfile.write(chunk)
                        self.wfile.flush()
                    self._debug_log({
                        "method": method, "path": self.path, "status": resp.status,
                        "sse_bytes": streamed, "ms": int((time.monotonic() - t0) * 1000), **meta,
                    })
                else:
                    data = _read_bounded_stream(
                        resp, MAX_PROXY_UPSTREAM_BODY, time.monotonic() + PROXY_UPSTREAM_TIMEOUT
                    )
                    self.send_response(resp.status)
                    self.send_header("Content-Type", ct)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    self._debug_log({
                        "method": method, "path": self.path, "status": resp.status,
                        "bytes": len(data), "ms": int((time.monotonic() - t0) * 1000), **meta,
                    })
        except urllib.error.HTTPError as exc:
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
            if (
                _allow_effort_retry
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
                    return self._forward(method, retry_body, meta=retry_meta, _allow_effort_retry=False)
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
            self._debug_log({
                "method": method, "path": self.path, "status": 502,
                "error": "%s: %s" % (type(exc).__name__, str(exc)[:200]),
                "ms": int((time.monotonic() - t0) * 1000), **meta,
            })
            if not getattr(self, "_response_started", False):
                self._reject(502, "Bad Gateway: upstream request failed")
            else:
                self.close_connection = True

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
        e2ee_meta = dict(meta)
        e2ee_meta["e2ee"] = True
        chunks = None
        try:
            status, raw_ct, chunks = transport.send(
                method, url, headers=headers, body=body_bytes, timeout=PROXY_UPSTREAM_TIMEOUT
            )
            ct = _sanitize_header_value(raw_ct, "application/json")
            if status >= 400:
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
                if (
                    _allow_effort_retry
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
                for chunk in chunks:
                    if time.monotonic() >= deadline:
                        break
                    streamed += len(chunk)
                    if streamed > MAX_PROXY_SSE_BYTES:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
                self._debug_log({
                    "method": method, "path": self.path, "status": status,
                    "sse_bytes": streamed, "ms": int((time.monotonic() - t0) * 1000), **e2ee_meta,
                })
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
                self.send_response(status)
                self.send_header("Content-Type", ct)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                self._debug_log({
                    "method": method, "path": self.path, "status": status,
                    "bytes": len(data), "ms": int((time.monotonic() - t0) * 1000), **e2ee_meta,
                })
        except _UpstreamBodyTooLarge:
            if not getattr(self, "_response_started", False):
                self._reject(502, "Upstream response too large")
            else:
                self.close_connection = True
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception as exc:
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

    def do_GET(self):
        if not self._authorized():
            return self._reject(403, "Forbidden: invalid loopback session token")
        if self._reject_unexpected_body():
            return
        self._forward("GET")

    def do_HEAD(self):
        if not self._authorized():
            return self._reject(403, "Forbidden: invalid loopback session token")
        if self._reject_unexpected_body():
            return
        self._forward("HEAD")

    def do_POST(self):
        if not self._authorized():
            return self._reject(403, "Forbidden: invalid loopback session token")
        raw = self._read_request_body()
        if raw is None:
            return
        normalized, err, meta = self._normalize_post_body(
            raw, force_strip=bool(getattr(self.server, "force_strip_effort", False))
        )
        if err:
            self._debug_log({"method": "POST", "path": self.path, "status": 400, "error": err})
            return self._reject(400, err)
        self._forward("POST", normalized, meta=meta)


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
    ):
        self.upstream_url = _validate_gateway_url(upstream_url, allow_lan=allow_lan).rstrip("/")
        self.upstream_parts = urllib.parse.urlsplit(self.upstream_url)
        if not _is_loopback_host(host):
            raise ValueError("GatewayProxy host must be loopback, got: %r" % host)
        self.upstream_key = _validate_api_key(upstream_key) if upstream_key else ""
        self.allow_lan = bool(allow_lan)
        self.force_strip_effort = bool(force_strip_effort)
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
        if self.e2ee and self._e2ee_transport is None:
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
        self.server.effort_cache_lock = threading.Lock()
        self.server.strip_effort_models = set()
        self.server.inject_effort_models = {}
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self

    def shutdown(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
        if self.thread:
            self.thread.join(timeout=5)
            self.thread = None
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


