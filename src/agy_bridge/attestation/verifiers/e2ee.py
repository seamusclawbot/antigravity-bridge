"""Optional NEAR AI E2EE v4 transport adapter backed by nearai-inference-sdk>=0.5.0.

This module is strictly optional so core nearai_agy.py remains Python 3.9+
stdlib-only. Install with:

    pip install 'antigravity-bridge[e2ee]'   # requires Python 3.12+
"""
from __future__ import annotations

import asyncio
import ipaddress
import posixpath
import threading
import time
import urllib.parse
from typing import Dict, Iterator, Optional, Tuple


_INSTALL_HINT = (
    "E2EE v4 requires optional package 'nearai-inference-sdk>=0.5.0' (Python 3.12+).\n"
    "  Install with: pip install 'antigravity-bridge[e2ee]'  (or: pip install 'nearai-inference-sdk>=0.5.0')"
)

E2EE_SUPPORTED_SUFFIXES = (
    "/chat/completions",
    "/responses",
    "/embeddings",
    "/rerank",
    "/score",
    "/images/generations",
)

MAX_E2EE_SSE_SECONDS = 600.0
MAX_E2EE_RESPONSE_BYTES = 32 * 1024 * 1024  # 32 MiB


def _validate_e2ee_url(url: str) -> str:
    """Validate that an E2EE URL is https:// (or loopback http://) without userinfo/control chars."""
    u = (url or "").strip()
    if not u or any(ord(c) <= 0x20 or ord(c) == 0x7F for c in u):
        raise ValueError("E2EE URL must be non-empty without whitespace or control characters")
    p = urllib.parse.urlsplit(u)
    if p.scheme not in ("https", "http") or not p.hostname:
        raise ValueError("E2EE URL must use https:// (or loopback http://)")
    if p.username is not None or p.password is not None or p.fragment:
        raise ValueError("E2EE URL must not contain userinfo or fragment")
    host = p.hostname.strip().lower()
    is_loopback = host in ("localhost", "127.0.0.1", "::1")
    if not is_loopback:
        try:
            ip = ipaddress.ip_address(host)
            if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
                ip = ip.ipv4_mapped
            is_loopback = ip.is_loopback
            if ip.is_link_local or ip.is_unspecified or ip.is_multicast:
                raise ValueError("E2EE URL host is a blocked link-local, unspecified, or multicast address")
        except ValueError as exc:
            if "blocked" in str(exc):
                raise
            is_loopback = False
    if p.scheme == "http" and not is_loopback:
        raise ValueError("E2EE URL requires https:// (http:// is only permitted for loopback hosts)")
    return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path.rstrip("/"), p.query, ""))


def is_e2ee_available() -> bool:
    """Return True if nearai-inference-sdk and httpx are importable."""
    try:
        import httpx  # noqa: F401
        import nearai_inference_sdk  # noqa: F401
        return True
    except ImportError:
        return False


def e2ee_sdk_version() -> str:
    """Return installed nearai-inference-sdk version string, or empty string."""
    try:
        import importlib.metadata
        return importlib.metadata.version("nearai-inference-sdk")
    except Exception:
        return ""


def supports_e2ee_path(url: str) -> bool:
    """Return True if the normalized upstream URL path is an E2EE-capable inference endpoint."""
    raw = (url or "").strip()
    if not raw:
        return False
    parsed = urllib.parse.urlsplit(raw)
    decoded = urllib.parse.unquote(parsed.path or "")
    if "\\" in decoded or any(seg in (".", "..") for seg in decoded.split("/")):
        return False
    norm = posixpath.normpath(decoded).rstrip("/").lower()
    return any(norm.endswith(sfx) for sfx in E2EE_SUPPORTED_SUFFIXES)


class E2EEUnavailableError(RuntimeError):
    """Raised when E2EE is requested without nearai-inference-sdk installed."""


class E2EETransport:
    """Thread-safe synchronous bridge over nearai_inference_sdk.InferenceClient.

    Owns a dedicated daemon asyncio event-loop thread so GatewayProxy (threaded
    HTTPServer) and cmd_pro_exec (sync CLI) can transparently send E2EE v4
    requests and stream decrypted SSE responses without ever blocking the
    asyncio event loop.
    """

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        e2ee_version: int = 4,
        signing_algo: str = "ed25519",
        timeout: float = 120.0,
        max_retries: int = 0,
    ):
        if not is_e2ee_available():
            raise E2EEUnavailableError(_INSTALL_HINT)
        if e2ee_version not in (3, 4):
            raise ValueError("e2ee_version must be 3 or 4, got: %r" % (e2ee_version,))
        if isinstance(max_retries, bool) or not isinstance(max_retries, int) or max_retries < 0:
            raise ValueError("max_retries must be a non-negative integer, got: %r" % (max_retries,))
        self.base_url = _validate_e2ee_url(base_url).rstrip("/")
        self._base_parts = urllib.parse.urlsplit(self.base_url)
        self.e2ee_version = int(e2ee_version)
        self.signing_algo = signing_algo
        self.timeout = float(timeout)
        self.max_retries = max_retries

        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="nearai-e2ee-loop",
            daemon=True,
        )
        self._thread.start()
        self._client = None
        self._http = None
        self._closed = False
        try:
            self._init_client(api_key)
        except BaseException:
            self.close()
            raise

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    def _init_client(self, api_key: str) -> None:
        async def _create():
            from nearai_inference_sdk import InferenceClient
            client = InferenceClient(
                api_key=api_key,
                base_url=self.base_url,
                e2ee=True,
                e2ee_version=self.e2ee_version,
                signing_algo=self.signing_algo,
            )
            return client, client.http_client

        fut = asyncio.run_coroutine_threadsafe(_create(), self._loop)
        self._client, self._http = fut.result(timeout=30.0)

    def send(
        self,
        method: str,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        body: Optional[bytes] = None,
        timeout: Optional[float] = None,
    ) -> Tuple[int, str, Iterator[bytes]]:
        """Send an HTTP request through InferenceClient(e2ee=True).

        Returns (status_code, content_type, chunk_iterator).
        Callers should close the returned generator (e.g. via try/finally: chunks.close())
        on early exit so the underlying asyncio task and upstream stream cancel cleanly.
        """
        if self._closed:
            raise RuntimeError("E2EETransport is closed")
        safe_url = _validate_e2ee_url(url)
        req_parts = urllib.parse.urlsplit(safe_url)
        if (req_parts.scheme, req_parts.netloc) != (self._base_parts.scheme, self._base_parts.netloc):
            raise ValueError("E2EE request URL origin does not match configured base_url")
        if not supports_e2ee_path(safe_url):
            raise ValueError("E2EE request path is not an E2EE-capable endpoint: %s" % req_parts.path)

        req_timeout = float(timeout if timeout is not None else self.timeout)
        req_headers = {
            k: v
            for k, v in (headers or {}).items()
            if k.lower() not in ("authorization", "host")
        }

        async def _start_stream():
            import httpx
            chunk_q: asyncio.Queue = asyncio.Queue(maxsize=64)
            meta_fut: asyncio.Future = self._loop.create_future()

            async def _drive():
                resp = None
                try:
                    req = httpx.Request(
                        method=method,
                        url=safe_url,
                        headers=req_headers,
                        content=body if body is not None else b"",
                    )
                    resp = await asyncio.wait_for(self._client.send(req), timeout=req_timeout)
                    ct = resp.headers.get("content-type") or "application/json"
                    if not meta_fut.done():
                        meta_fut.set_result((int(resp.status_code), ct))

                    if "text/event-stream" in ct.lower():
                        sse_deadline = time.monotonic() + MAX_E2EE_SSE_SECONDS
                        ait = resp.aiter_bytes().__aiter__()
                        while True:
                            rem = sse_deadline - time.monotonic()
                            if rem <= 0:
                                raise TimeoutError("E2EE SSE stream exceeded maximum duration")
                            try:
                                chunk = await asyncio.wait_for(
                                    ait.__anext__(), timeout=min(req_timeout, rem)
                                )
                            except StopAsyncIteration:
                                break
                            if chunk:
                                await chunk_q.put((bytes(chunk), None))
                    else:
                        deadline = time.monotonic() + req_timeout
                        buf = bytearray()
                        ait = resp.aiter_bytes().__aiter__()
                        while True:
                            rem = deadline - time.monotonic()
                            if rem <= 0:
                                raise TimeoutError("E2EE response read exceeded timeout")
                            try:
                                chunk = await asyncio.wait_for(ait.__anext__(), timeout=rem)
                            except StopAsyncIteration:
                                break
                            if chunk:
                                if len(buf) + len(chunk) > MAX_E2EE_RESPONSE_BYTES:
                                    raise ValueError("E2EE response exceeded %d-byte limit" % MAX_E2EE_RESPONSE_BYTES)
                                buf.extend(chunk)
                        if buf:
                            await chunk_q.put((bytes(buf), None))
                except asyncio.CancelledError:
                    raise
                except BaseException as exc:
                    if not meta_fut.done():
                        meta_fut.set_exception(exc)
                    else:
                        try:
                            await asyncio.wait_for(chunk_q.put((None, exc)), timeout=5.0)
                        except Exception:
                            pass
                finally:
                    if resp is not None:
                        try:
                            await resp.aclose()
                        except Exception:
                            pass
                    try:
                        await asyncio.wait_for(chunk_q.put((None, None)), timeout=5.0)
                    except Exception:
                        pass

            task = self._loop.create_task(_drive())
            status_code, content_type = await meta_fut
            return status_code, content_type, chunk_q, task

        # Opt-in retries apply ONLY before response headers arrive; never replay once
        # status/headers or stream chunks have started.
        attempts = self.max_retries + 1
        last_exc: Optional[BaseException] = None
        status_code = 0
        content_type = ""
        chunk_q = None
        task = None
        for attempt_idx in range(attempts):
            start_fut = asyncio.run_coroutine_threadsafe(_start_stream(), self._loop)
            try:
                status_code, content_type, chunk_q, task = start_fut.result(timeout=req_timeout + 5.0)
                last_exc = None
                break
            except Exception as exc:
                last_exc = exc
                if attempt_idx + 1 >= attempts:
                    raise
        if last_exc is not None:
            raise last_exc

        def _iter_chunks() -> Iterator[bytes]:
            try:
                while True:
                    get_fut = asyncio.run_coroutine_threadsafe(chunk_q.get(), self._loop)
                    data, exc = get_fut.result(timeout=req_timeout + 5.0)
                    if exc is not None:
                        raise exc
                    if data is None:
                        break
                    yield data
            finally:
                if not self._closed and not self._loop.is_closed():
                    try:
                        self._loop.call_soon_threadsafe(task.cancel)
                    except RuntimeError:
                        pass

        return status_code, content_type, _iter_chunks()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            async def _shutdown():
                current = asyncio.current_task()
                pending = [t for t in asyncio.all_tasks() if t is not current and not t.done()]
                for t in pending:
                    t.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)
                if self._http is not None:
                    try:
                        await self._http.aclose()
                    except Exception:
                        pass
                if self._client is not None:
                    try:
                        await self._client.aclose()
                    except Exception:
                        pass

            if not self._loop.is_closed() and self._thread.is_alive():
                fut = asyncio.run_coroutine_threadsafe(_shutdown(), self._loop)
                fut.result(timeout=10.0)
        except Exception:
            pass
        try:
            if not self._loop.is_closed():
                self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=5.0)
            if not self._thread.is_alive() and not self._loop.is_closed():
                self._loop.close()
        except Exception:
            pass

    def __enter__(self) -> "E2EETransport":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()
