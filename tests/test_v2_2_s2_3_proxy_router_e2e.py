"""Phase S2.3 end-to-end tests for GatewayProxy router mode (R01, R05-R10, R16, R17)."""
from __future__ import annotations

import http.client
import http.server
import json
import socket
import threading
import time
import urllib.error
import urllib.request
from decimal import Decimal

import pytest

from agy_bridge.core.proxy import CircuitBreaker, GatewayProxy
from agy_bridge.core.router import ModelRoute, RouteTable, SpendFuse, UpstreamTarget


def _start_fake_server(handler_cls):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    server.daemon_threads = True
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, f"http://127.0.0.1:{port}/v1"


def _stop_fake_server(server, thread):
    server.shutdown()
    server.server_close()
    thread.join(timeout=3)


def _post_json(url: str, token: str, payload: dict, *, timeout: float = 10.0):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        try:
            parsed = json.loads(body)
        except ValueError:
            parsed = {"raw": body}
        return exc.code, parsed


def _make_route_table(targets: list[UpstreamTarget], routes: list[ModelRoute]) -> RouteTable:
    return RouteTable(
        targets={t.name: t for t in targets},
        active_routes={r.virtual_model_id: r for r in routes},
        _lower_to_id={r.virtual_model_id.lower(): r.virtual_model_id for r in routes},
    )


def _basic_route(
    virtual_id: str,
    upstream_name: str,
    physical_id: str,
    *,
    effective_trust: str = "local",
    policy: str = "general",
    e2ee: bool = False,
    free: bool = True,
    prompt_price: Decimal | None = None,
    completion_price: Decimal | None = None,
    context_length: int = 8192,
    max_output_tokens: int = 1024,
    fallbacks: tuple[str, ...] = (),
) -> ModelRoute:
    return ModelRoute(
        virtual_model_id=virtual_id,
        upstream_name=upstream_name,
        physical_model_id=physical_id,
        policy=policy,
        effective_trust=effective_trust,
        e2ee=e2ee,
        tools=True,
        streaming=True,
        context_length=context_length,
        max_output_tokens=max_output_tokens,
        prompt_price=prompt_price,
        completion_price=completion_price,
        free=free,
        fallback_models=fallbacks,
    )


def test_r01_concurrent_distinct_upstreams_isolated():
    """R01: 20 parallel requests to 2 distinct upstreams keep tokens and payloads strictly isolated."""
    lock = threading.Lock()
    seen_a = []
    seen_b = []

    def _make_handler(bucket, label):
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(n).decode("utf-8"))
                auth = self.headers.get("Authorization", "")
                with lock:
                    bucket.append((auth, body.get("model"), body.get("messages")))
                time.sleep(0.01)
                resp = json.dumps({
                    "id": f"resp-{label}",
                    "model": body.get("model"),
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": label}}],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 2},
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)

        return Handler

    srv_a, thr_a, url_a = _start_fake_server(_make_handler(seen_a, "A"))
    srv_b, thr_b, url_b = _start_fake_server(_make_handler(seen_b, "B"))
    try:
        t_a = UpstreamTarget(
            name="up_a", preset="ollama", base_url=url_a, peer="local",
            transport_class="loopback", api_key="token-A",
        )
        t_b = UpstreamTarget(
            name="up_b", preset="ollama", base_url=url_b, peer="local",
            transport_class="loopback", api_key="token-B",
        )
        rt = _make_route_table(
            [t_a, t_b],
            [
                _basic_route("v/a", "up_a", "phys-a"),
                _basic_route("v/b", "up_b", "phys-b"),
            ],
        )
        with GatewayProxy(url_a, "", route_table=rt) as proxy:
            barrier = threading.Barrier(20)
            results = []
            res_lock = threading.Lock()

            def worker(idx: int):
                is_a = (idx % 2 == 0)
                model = "v/a" if is_a else "v/b"
                tag = f"payload-{'A' if is_a else 'B'}-{idx}"
                barrier.wait(timeout=5)
                code, data = _post_json(
                    f"{proxy.gateway_url}/chat/completions",
                    proxy.session_token,
                    {"model": model, "messages": [{"role": "user", "content": tag}]},
                )
                with res_lock:
                    results.append((is_a, code, data))

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(20)]
            for th in threads:
                th.start()
            for th in threads:
                th.join(timeout=10)

            assert len(results) == 20
            for is_a, code, data in results:
                assert code == 200
                assert data["choices"][0]["message"]["content"] == ("A" if is_a else "B")

            assert len(seen_a) == 10
            assert len(seen_b) == 10
            for auth, model, msgs in seen_a:
                assert auth == "Bearer token-A"
                assert model == "phys-a"
                assert "payload-A-" in msgs[0]["content"]
            for auth, model, msgs in seen_b:
                assert auth == "Bearer token-B"
                assert model == "phys-b"
                assert "payload-B-" in msgs[0]["content"]
    finally:
        _stop_fake_server(srv_a, thr_a)
        _stop_fake_server(srv_b, thr_b)


def test_r05_fallback_to_external_blocked_by_dlp():
    """R05: Open primary breaker skips to external fallback, which DLP blocks with 403 and 0 hits."""
    ext_hits = []

    class ExtHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            ext_hits.append(self.path)
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

    srv_ext, thr_ext, url_ext = _start_fake_server(ExtHandler)
    try:
        t_prim = UpstreamTarget(
            name="prim", preset="ollama", base_url="http://127.0.0.1:1/v1",
            peer="local", transport_class="loopback",
        )
        t_ext = UpstreamTarget(
            name="ext", preset="openai", base_url=url_ext,
            peer="openai", transport_class="remote_https", api_key="ext-tok",
        )
        rt = _make_route_table(
            [t_prim, t_ext],
            [
                _basic_route(
                    "local/primary", "prim", "prim-model",
                    effective_trust="local", fallbacks=("ext/fallback",),
                ),
                _basic_route(
                    "ext/fallback", "ext", "ext-model",
                    effective_trust="external",
                ),
            ],
        )
        # Allow local -> external explicitly on primary so fallback is eligible for screening.
        rt.active_routes["local/primary"] = ModelRoute(
            **{**rt.active_routes["local/primary"].__dict__, "allow_local_to_external": True}
        )
        breaker = CircuitBreaker(failure_threshold=1, cooldown_seconds=60.0)
        breaker.record_failure("prim:prim-model")

        fake_aws = "AK" + "IA" + "0123456789ABCDEF"
        with GatewayProxy(url_ext, "", route_table=rt, circuit_breaker=breaker, dlp_mode="block") as proxy:
            code, data = _post_json(
                f"{proxy.gateway_url}/chat/completions",
                proxy.session_token,
                {"model": "local/primary", "messages": [{"role": "user", "content": f"key={fake_aws}"}]},
            )
            assert code == 403
            assert "dlp" in json.dumps(data).lower()
            assert ext_hits == []
    finally:
        _stop_fake_server(srv_ext, thr_ext)


def test_r06_effort_retry_releases_semaphore_no_deadlock():
    """R06: max_concurrency=1 upstream returns 400 reasoning_effort then 200 without self-deadlock."""
    calls = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(n).decode("utf-8"))
            calls.append(body)
            if len(calls) == 1:
                err = json.dumps({"error": {"message": "Extra inputs are not permitted: reasoning_effort"}}).encode("utf-8")
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(err)))
                self.end_headers()
                self.wfile.write(err)
                return
            assert "reasoning_effort" not in body
            resp = json.dumps({
                "id": "ok-2",
                "model": body.get("model"),
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "retried-ok"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self.wfile.write(resp)

    srv, thr, url = _start_fake_server(Handler)
    try:
        t = UpstreamTarget(
            name="single", preset="ollama", base_url=url, peer="local",
            transport_class="loopback", max_concurrency=1,
            semaphore=threading.Semaphore(1),
        )
        rt = _make_route_table([t], [_basic_route("v/m", "single", "phys-m")])
        fuse = SpendFuse(Decimal("1.00"))
        with GatewayProxy(url, "", route_table=rt, spend_fuse=fuse) as proxy:
            code, data = _post_json(
                f"{proxy.gateway_url}/chat/completions",
                proxy.session_token,
                {"model": "v/m", "reasoning_effort": "medium", "messages": [{"role": "user", "content": "hi"}]},
                timeout=5.0,
            )
            assert code == 200
            assert data["choices"][0]["message"]["content"] == "retried-ok"
            assert len(calls) == 2
            # Semaphore must be fully released after completion (allow handler finally to run)
            assert t.semaphore.acquire(timeout=2.0)
            t.semaphore.release()
    finally:
        _stop_fake_server(srv, thr)


def test_r07_client_disconnect_mid_sse_releases_sem_and_retains_reservation():
    """R07: Mid-SSE client disconnect releases semaphore and retains SpendFuse conservative reservation."""
    chunk_sent = threading.Event()
    mode = {"stream": True}

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length", "0"))
            self.rfile.read(n)
            if mode["stream"]:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Connection", "close")
                self.end_headers()
                try:
                    self.wfile.write(b'data: {"choices":[{"delta":{"content":"part1"}}]}\n\n')
                    self.wfile.flush()
                    chunk_sent.set()
                    for _ in range(15):
                        time.sleep(0.05)
                        self.wfile.write(b'data: {"choices":[{"delta":{"content":"x"}}]}\n\n')
                        self.wfile.flush()
                except OSError:
                    pass
                return
            resp = json.dumps({
                "id": "after",
                "model": "phys-m",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "after-disconnect"}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self.wfile.write(resp)

    srv, thr, url = _start_fake_server(Handler)
    try:
        t = UpstreamTarget(
            name="sse1", preset="ollama", base_url=url, peer="local",
            transport_class="loopback", max_concurrency=1,
            semaphore=threading.Semaphore(1),
        )
        route = _basic_route(
            "v/sse", "sse1", "phys-m",
            free=False,
            prompt_price=Decimal("0.0001"),
            completion_price=Decimal("0.0001"),
            context_length=1000,
            max_output_tokens=100,
        )
        rt = _make_route_table([t], [route])
        fuse = SpendFuse(Decimal("10.00"))
        with GatewayProxy(url, "", route_table=rt, spend_fuse=fuse) as proxy:
            body = json.dumps({"model": "v/sse", "stream": True, "messages": [{"role": "user", "content": "hi"}]}).encode("utf-8")
            sock = socket.create_connection(("127.0.0.1", proxy.port), timeout=5.0)
            req = (
                f"POST /v1/chat/completions HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{proxy.port}\r\n"
                f"Authorization: Bearer {proxy.session_token}\r\n"
                f"Content-Type: application/json\r\n"
                f"Content-Length: {len(body)}\r\n"
                f"Connection: close\r\n\r\n"
            ).encode("utf-8") + body
            sock.sendall(req)
            assert chunk_sent.wait(timeout=5.0)
            sock.recv(256)
            sock.close()

            # Wait briefly for proxy handler thread to hit BrokenPipe/ConnectionReset and unwind
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                snap = fuse.snapshot()
                if Decimal(snap["committed_usd"]) > 0 and snap["active_reservations"] == "0":
                    break
                time.sleep(0.05)

            snap = fuse.snapshot()
            assert snap["active_reservations"] == "0"
            assert Decimal(snap["committed_usd"]) > 0

            # Subsequent request must succeed (semaphore released!)
            mode["stream"] = False
            code, data = _post_json(
                f"{proxy.gateway_url}/chat/completions",
                proxy.session_token,
                {"model": "v/sse", "messages": [{"role": "user", "content": "ping"}]},
                timeout=5.0,
            )
            assert code == 200
            assert data["choices"][0]["message"]["content"] == "after-disconnect"
    finally:
        _stop_fake_server(srv, thr)


def test_r08_no_fallback_after_sse_headers_started():
    """R08: Once SSE chunks are sent and upstream drops, proxy does NOT retry or call fallback."""
    prim_hits = []
    fb_hits = []

    class PrimHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            prim_hits.append(1)
            n = int(self.headers.get("Content-Length", "0"))
            self.rfile.read(n)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(b'data: {"choices":[{"delta":{"content":"c1"}}]}\n\n')
            self.wfile.flush()
            self.wfile.write(b'data: {"choices":[{"delta":{"content":"c2"}}]}\n\n')
            self.wfile.flush()
            # Drop connection abruptly without [DONE]

    class FbHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            fb_hits.append(1)
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

    srv_p, thr_p, url_p = _start_fake_server(PrimHandler)
    srv_f, thr_f, url_f = _start_fake_server(FbHandler)
    try:
        t_p = UpstreamTarget(name="p", preset="ollama", base_url=url_p, peer="local", transport_class="loopback")
        t_f = UpstreamTarget(name="f", preset="ollama", base_url=url_f, peer="local", transport_class="loopback")
        rt = _make_route_table(
            [t_p, t_f],
            [
                _basic_route("v/p", "p", "pm", fallbacks=("v/f",)),
                _basic_route("v/f", "f", "fm"),
            ],
        )
        with GatewayProxy(url_p, "", route_table=rt) as proxy:
            conn = http.client.HTTPConnection("127.0.0.1", proxy.port, timeout=5.0)
            body = json.dumps({"model": "v/p", "stream": True, "messages": [{"role": "user", "content": "hi"}]}).encode("utf-8")
            conn.request(
                "POST", "/v1/chat/completions", body=body,
                headers={"Authorization": f"Bearer {proxy.session_token}", "Content-Type": "application/json"},
            )
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8", "replace")
            conn.close()
            assert resp.status == 200
            assert "c1" in raw and "c2" in raw
            assert len(prim_hits) == 1
            assert len(fb_hits) == 0
    finally:
        _stop_fake_server(srv_p, thr_p)
        _stop_fake_server(srv_f, thr_f)


def test_r09_e2e_concurrent_spend_fuse_exactly_two_allowed():
    """R09 (E2E): 20 concurrent requests behind Barrier with budget for 2 -> 2 upstream hits, 18 HTTP 429."""
    hit_lock = threading.Lock()
    hits = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length", "0"))
            self.rfile.read(n)
            with hit_lock:
                hits.append(1)
            time.sleep(0.08)
            # Omit usage so reservation stays committed while others race
            resp = json.dumps({
                "id": "r09",
                "model": "phys-m",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}}],
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self.wfile.write(resp)

    srv, thr, url = _start_fake_server(Handler)
    try:
        t = UpstreamTarget(name="up", preset="ollama", base_url=url, peer="local", transport_class="loopback")
        # With context=1000, max_output_tokens=100, prompt_price=0, completion_price=0.0045 -> max_cost = $0.45
        route = _basic_route(
            "v/billed", "up", "phys-m",
            free=False,
            prompt_price=Decimal("0"),
            completion_price=Decimal("0.0045"),
            context_length=1000,
            max_output_tokens=100,
        )
        rt = _make_route_table([t], [route])
        fuse = SpendFuse(Decimal("1.00"))
        with GatewayProxy(url, "", route_table=rt, spend_fuse=fuse) as proxy:
            barrier = threading.Barrier(20)
            codes = []
            c_lock = threading.Lock()

            def worker():
                barrier.wait(timeout=5.0)
                code, _ = _post_json(
                    f"{proxy.gateway_url}/chat/completions",
                    proxy.session_token,
                    {"model": "v/billed", "messages": [{"role": "user", "content": "hi"}]},
                    timeout=10.0,
                )
                with c_lock:
                    codes.append(code)

            threads = [threading.Thread(target=worker) for _ in range(20)]
            for th in threads:
                th.start()
            for th in threads:
                th.join(timeout=12.0)

            assert codes.count(200) == 2
            assert codes.count(429) == 18
            assert len(hits) == 2
    finally:
        _stop_fake_server(srv, thr)


def test_r10_e2e_missing_usage_retains_conservative_reservation():
    """R10 (E2E): Upstream omits 'usage' -> SpendFuse retains conservative reservation."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length", "0"))
            self.rfile.read(n)
            resp = json.dumps({
                "id": "no-usage",
                "model": "phys-m",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "hi"}}],
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self.wfile.write(resp)

    srv, thr, url = _start_fake_server(Handler)
    try:
        t = UpstreamTarget(name="up", preset="ollama", base_url=url, peer="local", transport_class="loopback")
        route = _basic_route(
            "v/m", "up", "phys-m",
            free=False,
            prompt_price=Decimal("0"),
            completion_price=Decimal("0.005"),
            context_length=1000,
            max_output_tokens=100,
        )
        rt = _make_route_table([t], [route])
        fuse = SpendFuse(Decimal("1.00"))
        with GatewayProxy(url, "", route_table=rt, spend_fuse=fuse) as proxy:
            code, _ = _post_json(
                f"{proxy.gateway_url}/chat/completions",
                proxy.session_token,
                {"model": "v/m", "messages": [{"role": "user", "content": "hi"}]},
            )
            assert code == 200
            snap = fuse.snapshot()
            assert snap["active_reservations"] == "0"
            assert Decimal(snap["committed_usd"]) == Decimal("0.500")
            assert Decimal(snap["remaining_usd"]) == Decimal("0.500")
    finally:
        _stop_fake_server(srv, thr)


def test_r16_unknown_virtual_model_rejected_zero_upstream_hits():
    """R16: Unknown model ID (even matching a physical model name) returns 404 with 0 upstream hits."""
    hits = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            hits.append(1)
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

    srv, thr, url = _start_fake_server(Handler)
    try:
        t = UpstreamTarget(name="up", preset="ollama", base_url=url, peer="local", transport_class="loopback")
        rt = _make_route_table([t], [_basic_route("virtual/alias", "up", "real-physical-name")])
        with GatewayProxy(url, "", route_table=rt) as proxy:
            code, data = _post_json(
                f"{proxy.gateway_url}/chat/completions",
                proxy.session_token,
                {"model": "real-physical-name", "messages": [{"role": "user", "content": "hi"}]},
            )
            assert code == 404
            assert "unknown virtual model" in json.dumps(data).lower()
            assert hits == []

            # Unknown path also returns 404 with 0 upstream hits
            code2, _ = _post_json(
                f"{proxy.gateway_url}/embeddings",
                proxy.session_token,
                {"model": "virtual/alias", "input": "x"},
            )
            assert code2 == 404
            assert hits == []
    finally:
        _stop_fake_server(srv, thr)


def test_router_models_endpoint_auth_and_host():
    """GET/HEAD /v1/models enforces Bearer auth and Host header and lists active virtual models."""
    t = UpstreamTarget(name="up", preset="ollama", base_url="http://127.0.0.1:1/v1", peer="local", transport_class="loopback")
    rt = _make_route_table(
        [t],
        [
            _basic_route("v/one", "up", "p1"),
            _basic_route("v/two", "up", "p2"),
        ],
    )
    with GatewayProxy("http://127.0.0.1:1/v1", "", route_table=rt) as proxy:
        # Missing auth -> 403
        conn = http.client.HTTPConnection("127.0.0.1", proxy.port, timeout=5.0)
        conn.request("GET", "/v1/models")
        resp = conn.getresponse()
        resp.read()
        conn.close()
        assert resp.status == 403

        # Duplicate Host -> 400
        sock = socket.create_connection(("127.0.0.1", proxy.port), timeout=5.0)
        raw_req = (
            f"GET /v1/models HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{proxy.port}\r\n"
            f"Host: evil.example\r\n"
            f"Authorization: Bearer {proxy.session_token}\r\n"
            f"Connection: close\r\n\r\n"
        ).encode("utf-8")
        sock.sendall(raw_req)
        raw_resp = sock.recv(4096).decode("utf-8", "replace")
        sock.close()
        assert "400 " in raw_resp.splitlines()[0]

        # Valid GET /v1/models -> 200 with both virtual IDs
        conn = http.client.HTTPConnection("127.0.0.1", proxy.port, timeout=5.0)
        conn.request("GET", "/v1/models", headers={"Authorization": f"Bearer {proxy.session_token}"})
        resp = conn.getresponse()
        body = json.loads(resp.read().decode("utf-8"))
        conn.close()
        assert resp.status == 200
        ids = {item["id"] for item in body["data"]}
        assert ids == {"v/one", "v/two"}

        # Valid HEAD /v1/models -> 200 with empty body and Content-Length > 0
        conn = http.client.HTTPConnection("127.0.0.1", proxy.port, timeout=5.0)
        conn.request("HEAD", "/v1/models", headers={"Authorization": f"Bearer {proxy.session_token}"})
        resp = conn.getresponse()
        head_body = resp.read()
        cl = int(resp.getheader("Content-Length") or "0")
        conn.close()
        assert resp.status == 200
        assert head_body == b""
        assert cl > 0


def test_r17_legacy_single_upstream_unchanged():
    """R17: Legacy GatewayProxy(url, key) with route_table=None forwards unchanged."""
    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(n).decode("utf-8"))
            seen.append((self.headers.get("Authorization"), body.get("model")))
            resp = json.dumps({"id": "legacy", "model": body.get("model"), "choices": []}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self.wfile.write(resp)

    srv, thr, url = _start_fake_server(Handler)
    try:
        with GatewayProxy(url, "legacy-key") as proxy:
            assert proxy.route_table is None
            code, data = _post_json(
                f"{proxy.gateway_url}/chat/completions",
                proxy.session_token,
                {"model": "any-model", "messages": [{"role": "user", "content": "hi"}]},
            )
            assert code == 200
            assert data["id"] == "legacy"
            assert seen == [("Bearer legacy-key", "any-model")]
    finally:
        _stop_fake_server(srv, thr)
