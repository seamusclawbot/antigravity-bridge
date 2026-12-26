"""Watch-status opt-in Streamable HTTP MCP transport (`--transport http`).

Stdlib-only hardened HTTP wrapper around ``McpServer``. ``stdio`` remains the
default local-only transport. This transport refuses to start without:
1. Explicit opt-in (``opt_in_acknowledged=True`` / ``--allow-http-mcp``).
2. A dedicated high-entropy Bridge bearer token (>= 32 chars).
3. ``caller_role == "external"`` and ``enable_ui is False``.
4. Safe bind host (loopback by default; RFC1918/Tailnet only with ``allow_http_lan=True``).

Antigravity's OAuth 2.0 PKCE client support is NOT a Bridge authorization server.
"""
from __future__ import annotations

import hmac
import http.server
import ipaddress
import json
import os
import re
import secrets
import stat
import threading
import urllib.parse
from pathlib import Path
from typing import Any

from agy_bridge.core.fs_safe import safe_atomic_write_text
from agy_bridge.workflows.mcp_server import MAX_MCP_LINE_BYTES, McpServer

HTTP_MCP_WATCH_STATUS = "watch_opt_in_only"
HTTP_MCP_AUTH_NOTE = (
    "Dedicated Bridge bearer token authentication required. "
    "Antigravity's OAuth 2.0 PKCE client is NOT a Bridge authorization server."
)
MIN_HTTP_TOKEN_LENGTH = 32
MAX_TOKEN_FILE_BYTES = 4096
DEFAULT_HTTP_HOST = "127.0.0.1"
DEFAULT_HTTP_PORT = 8765
MCP_HTTP_PATH = "/mcp"
HEALTH_HTTP_PATH = "/healthz"

_ENV_VAR_RE = re.compile(r"^[A-Z_][A-Z0-9_]*$")
_TAILNET_CGNAT = ipaddress.ip_network("100.64.0.0/10")
_LOOPBACK_NAMES = frozenset({"localhost", "127.0.0.1", "::1"})
_MAX_SESSIONS = 256


def _has_control_or_ws(value: str) -> bool:
    return any(ord(ch) < 0x20 or ord(ch) == 0x7F or ch.isspace() for ch in value)


def validate_http_bind_host(host: str, *, allow_http_lan: bool = False) -> tuple[str, str]:
    """Validate HTTP MCP bind host; return ``(normalized_host, scope)``."""
    raw = (host or "").strip().lower()
    if raw.startswith("[") and raw.endswith("]"):
        raw = raw[1:-1]
    if not raw:
        raise ValueError("HTTP MCP bind host must not be empty")
    if raw in ("0.0.0.0", "::", "::0"):
        raise ValueError(
            "Wildcard bind addresses (0.0.0.0 / ::) are forbidden for HTTP MCP; "
            "bind to 127.0.0.1, ::1, or an explicit private LAN/Tailnet IP with --allow-http-lan."
        )
    if raw == "localhost":
        return "127.0.0.1", "loopback"

    try:
        ip = ipaddress.ip_address(raw)
    except ValueError as exc:
        raise ValueError(
            f"HTTP MCP bind host must be localhost or an explicit IP address, got {host!r}"
        ) from exc

    if ip.is_loopback:
        return str(ip), "loopback"
    if ip.is_unspecified or ip.is_link_local or ip.is_multicast:
        raise ValueError(
            f"Forbidden HTTP MCP bind address {ip}: unspecified, link-local, and multicast addresses are rejected"
        )
    is_tailnet = isinstance(ip, ipaddress.IPv4Address) and ip in _TAILNET_CGNAT
    is_lan = ip.is_private and not ip.is_reserved
    if is_lan or is_tailnet:
        if not allow_http_lan:
            raise ValueError(
                f"Non-loopback bind address {ip} requires explicit --allow-http-lan opt-in "
                "(use Tailscale/WireGuard or a TLS-terminating proxy)"
            )
        return str(ip), "lan_or_tailnet"
    raise ValueError(
        f"Public routable bind address {ip} is forbidden for HTTP MCP; "
        "bind to loopback or a private LAN/Tailnet IP behind TLS."
    )


def _validate_bearer_token(token: str, source_label: str) -> str:
    if len(token) < MIN_HTTP_TOKEN_LENGTH:
        raise ValueError(
            f"HTTP MCP bearer token from {source_label} must be at least {MIN_HTTP_TOKEN_LENGTH} characters"
        )
    if _has_control_or_ws(token):
        raise ValueError(
            f"HTTP MCP bearer token from {source_label} must not contain whitespace or control characters"
        )
    return token


def resolve_http_auth_token(
    *,
    token_env: str | None = None,
    token_file: Path | str | None = None,
    ephemeral: bool = False,
    write_ephemeral_to: Path | str | None = None,
) -> tuple[str, str]:
    """Resolve exactly one dedicated HTTP MCP bearer token source.

    Returns ``(token, safe_source_label)`` where ``safe_source_label`` never contains the token.
    """
    selected = sum(
        [
            bool(token_env and str(token_env).strip()),
            bool(token_file and str(token_file).strip()),
            bool(ephemeral),
        ]
    )
    if selected == 0:
        raise ValueError(
            "HTTP MCP requires a dedicated bearer token source: provide exactly one of "
            "--http-auth-token-env, --http-auth-token-file, or --ephemeral-http-token. "
            + HTTP_MCP_AUTH_NOTE
        )
    if selected > 1:
        raise ValueError(
            "Specify only one HTTP MCP bearer token source "
            "(--http-auth-token-env, --http-auth-token-file, or --ephemeral-http-token)."
        )

    if token_env and str(token_env).strip():
        env_name = str(token_env).strip()
        if not _ENV_VAR_RE.match(env_name):
            raise ValueError(f"Invalid --http-auth-token-env variable name: {env_name!r}")
        raw = os.environ.get(env_name, "").strip()
        if not raw:
            raise ValueError(f"Environment variable {env_name} is empty or unset for HTTP MCP auth")
        return _validate_bearer_token(raw, f"env:{env_name}"), f"env:{env_name}"

    if token_file and str(token_file).strip():
        path = Path(token_file).expanduser()
        try:
            st = os.lstat(path)
        except OSError as exc:
            raise ValueError(f"Cannot stat --http-auth-token-file: {exc}") from exc
        if stat.S_ISLNK(st.st_mode):
            raise ValueError("Refusing to read HTTP MCP auth token from a symlink")
        if not stat.S_ISREG(st.st_mode):
            raise ValueError("HTTP MCP auth token file must be a regular file")
        if st.st_size > MAX_TOKEN_FILE_BYTES:
            raise ValueError(f"HTTP MCP auth token file exceeds {MAX_TOKEN_FILE_BYTES} bytes")
        if os.name == "posix" and (stat.S_IMODE(st.st_mode) & 0o077) != 0:
            raise ValueError(
                "HTTP MCP auth token file permissions are too open; require chmod 600 or stricter"
            )
        try:
            raw = path.read_text(encoding="utf-8").rstrip("\r\n")
        except (OSError, UnicodeDecodeError) as exc:
            raise ValueError(f"Cannot read --http-auth-token-file: {exc}") from exc
        return _validate_bearer_token(raw, "token_file"), "token_file"

    token = secrets.token_urlsafe(32)
    if write_ephemeral_to and str(write_ephemeral_to).strip():
        dest = Path(write_ephemeral_to).expanduser()
        safe_atomic_write_text(dest, token + "\n", mode=0o600)
        return token, "ephemeral_file"
    return token, "ephemeral"


class _BoundedMcpThreadingHTTPServer(http.server.ThreadingHTTPServer):
    """Semaphore-bounded ThreadingHTTPServer preventing thread/FD exhaustion."""

    max_active_requests = 32
    request_queue_size = 32
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address, handler_cls):
        super().__init__(server_address, handler_cls)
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


class _McpHttpHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 15

    def log_message(self, *args: Any) -> None:  # pragma: no cover - quiet server
        pass

    def _send_json(
        self,
        status: int,
        payload: dict[str, Any],
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.send_header("Connection", "close")
        self.close_connection = True
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def _send_empty(
        self,
        status: int,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.send_header("Connection", "close")
        self.close_connection = True
        self.end_headers()

    def _check_host_header(self) -> bool:
        hosts = self.headers.get_all("Host") or []
        if len(hosts) != 1:
            return False
        raw_host = hosts[0].strip().lower()
        if not raw_host:
            return False
        # Parse host portion safely (handles IPv6 brackets and optional port).
        parsed = urllib.parse.urlsplit(f"//{raw_host}")
        req_hostname = (parsed.hostname or "").lower().rstrip(".")
        if not req_hostname:
            return False
        bound = self.server.bound_host.lower().rstrip(".")
        if self.server.net_scope == "loopback":
            return req_hostname in _LOOPBACK_NAMES or req_hostname == bound
        return req_hostname == bound

    def _check_origin_header(self) -> bool:
        origins = self.headers.get_all("Origin") or []
        if not origins:
            return True
        if len(origins) != 1:
            return False
        return origins[0].strip() in self.server.allowed_origins

    def _check_bearer_auth(self) -> bool:
        vals = self.headers.get_all("Authorization") or []
        if len(vals) != 1:
            return False
        expected = "Bearer " + self.server.auth_token
        return hmac.compare_digest(vals[0].encode("utf-8"), expected.encode("utf-8"))

    def _guard_common(self, *, require_auth: bool) -> bool:
        if not self._check_host_header():
            self._send_json(403, {"error": "Forbidden Host header"})
            return False
        if not self._check_origin_header():
            self._send_json(403, {"error": "Forbidden Origin header"})
            return False
        if require_auth and not self._check_bearer_auth():
            self._send_json(
                401,
                {"error": "Unauthorized: valid Bridge bearer token required"},
                extra_headers={"WWW-Authenticate": 'Bearer realm="agy-bridge-mcp"'},
            )
            return False
        return True

    def _request_path(self) -> str:
        return urllib.parse.urlsplit(self.path).path

    def do_GET(self) -> None:
        path = self._request_path()
        if path == HEALTH_HTTP_PATH:
            if not self._guard_common(require_auth=False):
                return
            self._send_json(
                200,
                {
                    "status": "ok",
                    "transport": "streamable-http",
                    "watch_status": HTTP_MCP_WATCH_STATUS,
                    "auth_required": True,
                },
            )
            return
        if path == MCP_HTTP_PATH:
            if not self._guard_common(require_auth=True):
                return
            self._send_json(405, {"error": "Use POST for JSON-RPC requests"}, {"Allow": "POST, DELETE"})
            return
        self._send_json(404, {"error": "Not found"})

    def do_DELETE(self) -> None:
        if self._request_path() != MCP_HTTP_PATH:
            self._send_json(404, {"error": "Not found"})
            return
        if not self._guard_common(require_auth=True):
            return
        sid = (self.headers.get("Mcp-Session-Id") or "").strip()
        if sid:
            self.server.drop_session(sid)
        self._send_empty(204)

    def do_POST(self) -> None:
        if self._request_path() != MCP_HTTP_PATH:
            self._send_json(404, {"error": "Not found"})
            return
        if not self._guard_common(require_auth=True):
            return

        ct = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if ct != "application/json":
            self._send_json(415, {"error": "Content-Type must be application/json"})
            return

        if self.headers.get_all("Transfer-Encoding"):
            self._send_json(400, {"error": "Unsupported Transfer-Encoding"})
            return
        cl_vals = self.headers.get_all("Content-Length") or []
        if len(cl_vals) == 0:
            self._send_json(411, {"error": "Content-Length required"})
            return
        cl_str = cl_vals[0].strip() if len(cl_vals) == 1 else ""
        if len(cl_vals) > 1 or not re.fullmatch(r"[0-9]+", cl_str):
            self._send_json(400, {"error": "Invalid Content-Length"})
            return
        length = int(cl_str)
        if length > MAX_MCP_LINE_BYTES:
            self._send_json(413, {"error": "Request body exceeds 4 MiB limit"})
            return

        raw_body = self.rfile.read(length) if length > 0 else b""
        try:
            msg = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            self._send_json(
                400,
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                },
            )
            return

        req_method = msg.get("method") if isinstance(msg, dict) else None
        sid_hdr = (self.headers.get("Mcp-Session-Id") or "").strip()
        if sid_hdr and req_method != "initialize":
            if not self.server.has_session(sid_hdr):
                self._send_json(404, {"error": "Unknown or expired Mcp-Session-Id"})
                return

        response = self.server.mcp_server.handle_request(msg)
        if response is None:
            self._send_empty(202)
            return

        extra_headers: dict[str, str] = {}
        if req_method == "initialize" and "result" in response:
            new_sid = self.server.mint_session()
            extra_headers["Mcp-Session-Id"] = new_sid
        self._send_json(200, response, extra_headers=extra_headers)


class McpHttpServer:
    """Hardened, opt-in Watch-status Streamable HTTP MCP server."""

    def __init__(
        self,
        mcp_server: McpServer,
        *,
        host: str = DEFAULT_HTTP_HOST,
        port: int = DEFAULT_HTTP_PORT,
        auth_token: str,
        opt_in_acknowledged: bool = False,
        allow_http_lan: bool = False,
        allowed_origins: frozenset[str] | set[str] | None = None,
    ) -> None:
        if not opt_in_acknowledged:
            raise ValueError(
                "HTTP MCP is Watch-status opt-in only; set opt_in_acknowledged=True / --allow-http-mcp"
            )
        if mcp_server.enable_ui:
            raise ValueError("HTTP MCP refuses enable_ui=True; MCP Apps UI is local-host stdio only")
        if mcp_server.caller_role != "external":
            raise ValueError("HTTP MCP requires mcp_server.caller_role == 'external'")

        bound_host, net_scope = validate_http_bind_host(host, allow_http_lan=allow_http_lan)
        validated_token = _validate_bearer_token(str(auth_token or ""), "server")

        self._session_lock = threading.Lock()
        self._sessions: list[str] = []
        self._thread: threading.Thread | None = None

        self._httpd = _BoundedMcpThreadingHTTPServer((bound_host, int(port)), _McpHttpHandler)
        self._httpd.mcp_server = mcp_server
        self._httpd.auth_token = validated_token
        self._httpd.bound_host = bound_host
        self._httpd.net_scope = net_scope
        self._httpd.allowed_origins = frozenset(allowed_origins or ())
        self._httpd.mint_session = self._mint_session
        self._httpd.has_session = self._has_session
        self._httpd.drop_session = self._drop_session

        self.bound_host = bound_host
        self.net_scope = net_scope
        self.port = int(self._httpd.server_address[1])

    def _mint_session(self) -> str:
        sid = secrets.token_hex(16)
        with self._session_lock:
            if len(self._sessions) >= _MAX_SESSIONS:
                self._sessions.pop(0)
            self._sessions.append(sid)
        return sid

    def _has_session(self, sid: str) -> bool:
        with self._session_lock:
            return sid in self._sessions

    def _drop_session(self, sid: str) -> None:
        with self._session_lock:
            if sid in self._sessions:
                self._sessions.remove(sid)

    @property
    def url(self) -> str:
        host_fmt = f"[{self.bound_host}]" if ":" in self.bound_host else self.bound_host
        return f"http://{host_fmt}:{self.port}{MCP_HTTP_PATH}"

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def serve_forever(self) -> None:
        self._httpd.serve_forever()

    def close(self) -> None:
        try:
            if self._thread is not None and self._thread.is_alive():
                self._httpd.shutdown()
                self._thread.join(timeout=3.0)
        finally:
            self._httpd.server_close()

    def __enter__(self) -> "McpHttpServer":
        self.start()
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()
