"""Tests for v2.4 Phase 2.4: TTFT telemetry, Dec 18 TEE allowlists, and E2EE opt-in retries."""
from __future__ import annotations

import http.server
import json
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from agy_bridge.attestation.verifiers import e2ee
from agy_bridge.core import ledger, proxy, router
from agy_bridge.workflows import council


class _MockUpstreamHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        return

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or "0")
        raw = self.rfile.read(length) if length else b"{}"
        payload = json.loads(raw.decode("utf-8"))
        if payload.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            first = {
                "id": "chatcmpl-1",
                "model": payload.get("model", "test-model"),
                "choices": [{"index": 0, "delta": {"content": "hi"}}],
            }
            self.wfile.write(("data: " + json.dumps(first) + "\n\n").encode("utf-8"))
            self.wfile.flush()
            time.sleep(0.01)
            final = {
                "id": "chatcmpl-1",
                "model": payload.get("model", "test-model"),
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 4},
            }
            self.wfile.write(("data: " + json.dumps(final) + "\n\ndata: [DONE]\n\n").encode("utf-8"))
            self.wfile.flush()
            return

        resp = {
            "id": "chatcmpl-json",
            "model": payload.get("model", "test-model"),
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        }
        body = json.dumps(resp).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _post_json(url: str, token: str, payload: dict) -> bytes:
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
    with urllib.request.urlopen(req, timeout=5) as resp:
        return resp.read()


class TestPhase2TTFTAndNearAI(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.ledger_path = self.tmp_dir / "usage_ledger.jsonl"

    def tearDown(self):
        self._tmp.cleanup()

    def test_ledger_records_optional_ttft_ms_and_preserves_legacy_entries(self):
        legacy = {
            "timestamp": time.time() - 10,
            "peer": "nearai",
            "model": "z-ai/glm-5.3-flash",
            "prompt_tokens": 100,
            "completion_tokens": 20,
            "cost_usd": 0.001,
            "caller": "pro exec",
        }
        self.ledger_path.write_text(json.dumps(legacy) + "\n", encoding="utf-8")

        with (
            mock.patch.object(ledger, "LEDGER_PATH", self.ledger_path),
            mock.patch.object(ledger, "load_config", return_value={}),
            mock.patch.object(ledger, "load_catalog", return_value={"models": []}),
        ):
            e_no_ttft = ledger.record_ledger_entry("test-model", 10, 5, peer="local")
            self.assertNotIn("ttft_ms", e_no_ttft)

            e_with_ttft = ledger.record_ledger_entry("test-model", 15, 7, peer="local", ttft_ms=123)
            self.assertEqual(e_with_ttft["ttft_ms"], 123)

            loaded = ledger.load_ledger_entries()

        self.assertEqual(len(loaded), 3)
        self.assertNotIn("ttft_ms", loaded[0])
        self.assertNotIn("ttft_ms", loaded[1])
        self.assertEqual(loaded[2]["ttft_ms"], 123)

    def test_proxy_captures_ttft_ms_on_sse_and_json_responses(self):
        upstream = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MockUpstreamHandler)
        up_thread = threading.Thread(target=upstream.serve_forever, daemon=True)
        up_thread.start()
        up_url = f"http://127.0.0.1:{upstream.server_address[1]}/v1"

        try:
            # 1. Non-router GatewayProxy (JSON + SSE)
            debug_non_router = self.tmp_dir / "proxy_non_router.jsonl"
            with (
                mock.patch.object(ledger, "LEDGER_PATH", self.ledger_path),
                mock.patch.object(ledger, "load_config", return_value={}),
                mock.patch.object(ledger, "load_catalog", return_value={"models": []}),
                proxy.GatewayProxy(
                    up_url,
                    debug_log_path=debug_non_router,
                    ledger_peer="local",
                    ledger_caller="test-non-router",
                ) as gw,
            ):
                _post_json(gw.gateway_url + "/chat/completions", gw.session_token, {"model": "m1", "stream": False})
                _post_json(gw.gateway_url + "/chat/completions", gw.session_token, {"model": "m1", "stream": True})

            dbg_lines = [json.loads(line) for line in debug_non_router.read_text(encoding="utf-8").splitlines() if line.strip()]
            self.assertEqual(len(dbg_lines), 2)
            for rec in dbg_lines:
                self.assertIn("ttft_ms", rec)
                self.assertIsInstance(rec["ttft_ms"], int)
                self.assertGreaterEqual(rec["ttft_ms"], 0)

            with mock.patch.object(ledger, "LEDGER_PATH", self.ledger_path):
                non_router_entries = ledger.load_ledger_entries()
            self.assertEqual(len(non_router_entries), 2)
            for entry in non_router_entries:
                self.assertIn("ttft_ms", entry)
                self.assertIsInstance(entry["ttft_ms"], int)

            # 2. Router-mode GatewayProxy (JSON + SSE)
            router_ledger_path = self.tmp_dir / "router_ledger.jsonl"
            debug_router = self.tmp_dir / "proxy_router.jsonl"
            target = router.UpstreamTarget(
                name="local",
                preset="ollama",
                base_url=up_url,
                peer="local",
                transport_class="loopback",
            )
            route = router.ModelRoute(
                virtual_model_id="local/test",
                upstream_name="local",
                physical_model_id="test-model",
                policy="local_restricted",
                effective_trust="local",
                e2ee=False,
                tools=True,
                streaming=True,
                context_length=4096,
                max_output_tokens=1024,
                prompt_price=None,
                completion_price=None,
                free=True,
                fallback_models=(),
            )
            rt = router.RouteTable(
                targets={"local": target},
                active_routes={"local/test": route},
                _lower_to_id={"local/test": "local/test"},
            )
            with (
                mock.patch.object(ledger, "LEDGER_PATH", router_ledger_path),
                mock.patch.object(ledger, "load_config", return_value={}),
                mock.patch.object(ledger, "load_catalog", return_value={"models": []}),
                proxy.GatewayProxy(
                    up_url,
                    debug_log_path=debug_router,
                    route_table=rt,
                    ledger_caller="test-router",
                ) as gw_router,
            ):
                _post_json(
                    gw_router.gateway_url + "/chat/completions",
                    gw_router.session_token,
                    {"model": "local/test", "stream": False},
                )
                _post_json(
                    gw_router.gateway_url + "/chat/completions",
                    gw_router.session_token,
                    {"model": "local/test", "stream": True},
                )

            r_dbg_lines = [json.loads(line) for line in debug_router.read_text(encoding="utf-8").splitlines() if line.strip()]
            self.assertEqual(len(r_dbg_lines), 2)
            for rec in r_dbg_lines:
                self.assertIn("ttft_ms", rec)
                self.assertIsInstance(rec["ttft_ms"], int)

            with mock.patch.object(ledger, "LEDGER_PATH", router_ledger_path):
                router_entries = ledger.load_ledger_entries()
            self.assertEqual(len(router_entries), 2)
            for entry in router_entries:
                self.assertIn("ttft_ms", entry)
                self.assertIsInstance(entry["ttft_ms"], int)
        finally:
            upstream.shutdown()
            upstream.server_close()
            up_thread.join(timeout=5)

    def test_e2ee_transport_opt_in_retries_defaults_to_zero(self):
        class _FakeResp:
            def __init__(self, chunks, status_code=200, ct="text/event-stream"):
                self.status_code = status_code
                self.headers = {"content-type": ct}
                self._chunks = chunks

            async def aiter_bytes(self):
                for c in self._chunks:
                    if isinstance(c, BaseException):
                        raise c
                    yield c

            async def aclose(self):
                return None

        class _FakeClient:
            def __init__(self, outcomes):
                self._outcomes = list(outcomes)
                self.calls = 0

            async def send(self, req):
                idx = self.calls
                self.calls += 1
                item = self._outcomes[idx]
                if isinstance(item, BaseException):
                    raise item
                return item

            async def aclose(self):
                return None

        fake_httpx = types.SimpleNamespace(
            Request=lambda method, url, headers, content: types.SimpleNamespace(
                method=method, url=url, headers=headers, content=content
            )
        )

        def _make_transport(outcomes, **kwargs):
            client = _FakeClient(outcomes)

            def _fake_init(self, api_key):
                self._client = client
                self._http = None

            with (
                mock.patch.object(e2ee, "is_e2ee_available", return_value=True),
                mock.patch.object(e2ee.E2EETransport, "_init_client", _fake_init),
            ):
                tr = e2ee.E2EETransport("https://cloud-api.near.ai/v1", "sk-test", **kwargs)
            return tr, client

        with mock.patch.dict(sys.modules, {"httpx": fake_httpx}):
            # Default max_retries == 0: does NOT retry pre-header error.
            tr0, client0 = _make_transport([RuntimeError("transient connect error")])
            try:
                self.assertEqual(tr0.max_retries, 0)
                with self.assertRaises(RuntimeError):
                    tr0.send("POST", "https://cloud-api.near.ai/v1/chat/completions", body=b"{}")
                self.assertEqual(client0.calls, 1)
            finally:
                tr0.close()

            # Opt-in max_retries=2: retries pre-header failure and succeeds.
            tr1, client1 = _make_transport(
                [RuntimeError("reset"), _FakeResp([b"data: ok\n\n"])],
                max_retries=2,
            )
            try:
                self.assertEqual(tr1.max_retries, 2)
                status, ct, chunks = tr1.send("POST", "https://cloud-api.near.ai/v1/chat/completions", body=b"{}")
                try:
                    self.assertEqual(status, 200)
                    self.assertEqual(ct, "text/event-stream")
                    self.assertEqual(list(chunks), [b"data: ok\n\n"])
                finally:
                    chunks.close()
                self.assertEqual(client1.calls, 2)
            finally:
                tr1.close()

            # NEVER replay once response headers/chunks have started.
            tr2, client2 = _make_transport(
                [_FakeResp([b"data: part1\n\n", RuntimeError("mid-stream break")])],
                max_retries=2,
            )
            try:
                status, _ct, chunks = tr2.send("POST", "https://cloud-api.near.ai/v1/chat/completions", body=b"{}")
                self.assertEqual(status, 200)
                try:
                    first = next(chunks)
                    self.assertEqual(first, b"data: part1\n\n")
                    with self.assertRaises(RuntimeError):
                        next(chunks)
                finally:
                    chunks.close()
                self.assertEqual(client2.calls, 1)
            finally:
                tr2.close()

        # Negative / bool max_retries rejected.
        with mock.patch.object(e2ee, "is_e2ee_available", return_value=True):
            with self.assertRaises(ValueError):
                e2ee.E2EETransport("https://cloud-api.near.ai/v1", "sk-test", max_retries=-1)
            with self.assertRaises(ValueError):
                e2ee.E2EETransport("https://cloud-api.near.ai/v1", "sk-test", max_retries=True)

    def test_verified_dec18_nearai_models_in_offline_tee_allowlists(self):
        expected = {
            "moonshotai/kimi-k3.1-pro",
            "moonshotai/kimi-k3.1-pro-abliterated",
            "deepseek-ai/deepseek-v4.1-flash-1214",
            "deepseek-ai/deepseek-v4.1-flash-1214-abliterated",
        }
        self.assertTrue(expected.issubset(router.KNOWN_TEE_MODELS_OFFLINE))
        self.assertTrue(expected.issubset(council.KNOWN_TEE_MODELS))


if __name__ == "__main__":
    unittest.main()
