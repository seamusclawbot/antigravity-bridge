"""Phase 0 tests for SpendFuse parity (T0.1) and router-to-ledger cost reconciliation (T0.2)."""
from __future__ import annotations

import argparse
import http.server
import json
import threading
import urllib.error
import urllib.request
from decimal import Decimal
from pathlib import Path
from unittest import mock

import pytest

from agy_bridge.cli import main as cli_main
from agy_bridge.core import ledger as core_ledger
from agy_bridge.core.proxy import GatewayProxy
from agy_bridge.core.router import ModelRoute, RouteTable, SpendFuse, UpstreamTarget
from agy_bridge.peers import local as peers_local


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


def _make_usage_handler(prompt_tokens: int, completion_tokens: int, *, model_id: str = "acme/priced"):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(n).decode("utf-8"))
            resp = json.dumps({
                "id": "resp-1",
                "model": model_id or body.get("model"),
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}}],
                "usage": {
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                },
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self.wfile.write(resp)

    return Handler


def test_standard_proxy_spend_fuse_allows_under_cap_and_settles():
    """Live non-router GatewayProxy allows a request under cap and settles actual token cost."""
    srv, th, url = _start_fake_server(_make_usage_handler(100, 50, model_id="acme/priced"))
    try:
        pp = Decimal("0.0001")
        cp = Decimal("0.0002")
        fuse = SpendFuse(Decimal("1.00"))
        pricing_map = {"acme/priced": (pp, cp, 8192, 512)}
        with GatewayProxy(
            url,
            "sk-test",
            spend_fuse=fuse,
            model_pricing_map=pricing_map,
        ) as proxy:
            status, body = _post_json(
                f"{proxy.gateway_url}/chat/completions",
                proxy.session_token,
                {
                    "model": "acme/priced",
                    "messages": [{"role": "user", "content": "hello"}],
                    "max_tokens": 128,
                },
            )
            assert status == 200
            assert body["choices"][0]["message"]["content"] == "ok"
            expected_actual = (Decimal(100) * pp) + (Decimal(50) * cp)
            snap = fuse.snapshot()
            assert Decimal(str(snap["committed_usd"])) == expected_actual
            assert Decimal(str(snap["outstanding_reserved_usd"])) == Decimal("0")
    finally:
        _stop_fake_server(srv, th)


def test_standard_proxy_spend_fuse_blocks_over_cap_429():
    """Live non-router GatewayProxy returns HTTP 429 once SpendFuse budget is exhausted."""
    srv, th, url = _start_fake_server(_make_usage_handler(10, 10, model_id="acme/priced"))
    try:
        pp = Decimal("0.01")
        cp = Decimal("0.01")
        fuse = SpendFuse(Decimal("0.50"))
        pricing_map = {"acme/priced": (pp, cp, 4096, 100)}
        with GatewayProxy(
            url,
            "sk-test",
            spend_fuse=fuse,
            model_pricing_map=pricing_map,
        ) as proxy:
            status, body = _post_json(
                f"{proxy.gateway_url}/chat/completions",
                proxy.session_token,
                {
                    "model": "acme/priced",
                    "messages": [{"role": "user", "content": "hi"}],
                    "max_tokens": 100,
                },
            )
            assert status == 429
            assert "spend fuse" in json.dumps(body).lower()
    finally:
        _stop_fake_server(srv, th)


def test_standard_proxy_spend_fuse_fails_closed_unknown_pricing_503():
    """Model missing from model_pricing_map fails closed with HTTP 503 under active SpendFuse."""
    srv, th, url = _start_fake_server(_make_usage_handler(10, 10, model_id="acme/unpriced"))
    try:
        fuse = SpendFuse(Decimal("5.00"))
        with GatewayProxy(
            url,
            "sk-test",
            spend_fuse=fuse,
            model_pricing_map={"acme/other": (Decimal("0.001"), Decimal("0.002"), 4096, 512)},
        ) as proxy:
            status, body = _post_json(
                f"{proxy.gateway_url}/chat/completions",
                proxy.session_token,
                {
                    "model": "acme/unpriced",
                    "messages": [{"role": "user", "content": "hi"}],
                },
            )
            assert status == 503
            assert "pricing unavailable" in json.dumps(body).lower()
    finally:
        _stop_fake_server(srv, th)


def test_connect_and_local_model_reject_max_spend_usd_exit_2(capsys):
    """Both cmd_connect and cmd_local_model_run exit 2 with --max-spend-usd."""
    connect_args = argparse.Namespace(
        preset="ollama",
        url=None,
        model="qwen2.5:7b",
        api_key=None,
        api_key_env=None,
        context=4096,
        max_output=1024,
        summary_budget=None,
        fallback=None,
        allow_lan=False,
        direct=False,
        isolated=False,
        target="cli",
        dry_run=True,
        json=False,
        max_spend_usd="1.0",
        agy_args=[],
    )
    rc_connect = peers_local.cmd_connect(connect_args)
    assert rc_connect == 2
    err_connect = capsys.readouterr().err
    assert "not supported for connect/local-model without a pricing table" in err_connect

    local_args = argparse.Namespace(
        url="http://127.0.0.1:8080/v1",
        model="qwen2.5:7b",
        api_key=None,
        api_key_env=None,
        context=4096,
        max_output=1024,
        summary_budget=None,
        fallback=None,
        allow_lan=False,
        direct=False,
        isolated=False,
        target="cli",
        dry_run=True,
        json=False,
        max_spend_usd="1.0",
        agy_args=[],
    )
    rc_local = peers_local.cmd_local_model_run(local_args)
    assert rc_local == 2
    err_local = capsys.readouterr().err
    assert "not supported for connect/local-model without a pricing table" in err_local


def test_run_direct_with_max_spend_usd_still_exits_2(tmp_path, capsys):
    """cmd_run --direct combined with --max-spend-usd still exits 2."""
    args = argparse.Namespace(
        profile="frontier",
        target="cli",
        isolated=False,
        allow_unverified=False,
        allow_lan=False,
        direct=False,
        max_spend_usd=None,
        debug_proxy=False,
        proxy_log=None,
        e2ee=False,
        e2ee_version=None,
        dlp=None,
        strict_dlp=False,
        privacy_filter=False,
        refresh=False,
        offline=True,
        agy_args=["--direct", "--max-spend-usd", "2.0"],
    )
    rc = cli_main.cmd_run(args)
    assert rc == 2
    assert "--max-spend-usd cannot be combined with --direct" in capsys.readouterr().err


def test_router_ledger_records_settled_cost_for_non_catalog_external_route(tmp_path):
    """Non-catalog external route forwards exact settled_cost into usage_ledger.jsonl."""
    ledger_file = tmp_path / "usage_ledger.jsonl"
    srv, th, url = _start_fake_server(_make_usage_handler(200, 100, model_id="ext-model-x"))
    try:
        pp = Decimal("0.0005")
        cp = Decimal("0.0010")
        target = UpstreamTarget(
            name="ext_up",
            preset="openrouter",
            base_url=url,
            peer="openrouter",
            transport_class="external",
            api_key="sk-ext",
        )
        route = ModelRoute(
            virtual_model_id="ext/custom",
            upstream_name="ext_up",
            physical_model_id="ext-model-x",
            policy="general",
            effective_trust="external",
            e2ee=False,
            tools=True,
            streaming=True,
            context_length=8192,
            max_output_tokens=1024,
            prompt_price=pp,
            completion_price=cp,
            free=False,
            fallback_models=(),
        )
        route_table = RouteTable(
            targets={"ext_up": target},
            active_routes={"ext/custom": route},
            _lower_to_id={"ext/custom": "ext/custom"},
        )
        with (
            mock.patch.object(core_ledger, "LEDGER_PATH", ledger_file),
            mock.patch.object(core_ledger, "load_config", return_value={}),
            mock.patch.object(core_ledger, "load_catalog", return_value={"models": []}),
            GatewayProxy(url, "", route_table=route_table, spend_fuse=SpendFuse(Decimal("5.00"))) as proxy,
        ):
            status, _ = _post_json(
                f"{proxy.gateway_url}/chat/completions",
                proxy.session_token,
                {
                    "model": "ext/custom",
                    "messages": [{"role": "user", "content": "test cost"}],
                },
            )
            assert status == 200

        lines = ledger_file.read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 1
        entry = json.loads(lines[0])
        expected_cost = float((Decimal(200) * pp) + (Decimal(100) * cp))
        assert entry["model"] == "ext-model-x"
        assert entry["prompt_tokens"] == 200
        assert entry["completion_tokens"] == 100
        assert entry["cost_usd"] == pytest.approx(expected_cost)
        assert entry["cost_usd"] > 0.0
    finally:
        _stop_fake_server(srv, th)


def test_spend_fuse_multimodal_large_payload_clamps_to_context_length():
    """2 MiB simulated multimodal payload clamps in_tok at route.context_length and stays finite."""
    pp = Decimal("0.000003")
    cp = Decimal("0.000015")
    route = ModelRoute(
        virtual_model_id="mm/vision",
        upstream_name="ext",
        physical_model_id="mm-physical",
        policy="general",
        effective_trust="external",
        e2ee=False,
        tools=True,
        streaming=True,
        context_length=128000,
        max_output_tokens=4096,
        prompt_price=pp,
        completion_price=cp,
        free=False,
        fallback_models=(),
    )
    fuse = SpendFuse(Decimal("10.00"))
    two_mib = 2 * 1024 * 1024
    max_cost, eff_out = fuse.estimate_max_attempt_cost(route, two_mib, requested_max_output=1024)
    assert max_cost.is_finite()
    assert eff_out == 1024
    expected = (Decimal(128000) * pp) + (Decimal(1024) * cp)
    assert max_cost == expected
