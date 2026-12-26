"""Offline CLI, session accounting, compatibility and loopback regression tests."""
from __future__ import annotations

import argparse
import http.server
import json
import os
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from agy_bridge.cli.main import build_parser
from agy_bridge.core import ledger
from agy_bridge.core.catalog import probe_one
from agy_bridge.core.proxy import GatewayProxy, _cap_output_tokens_in_payload
from agy_bridge.core.router import ModelRoute, RouteTable, SpendFuse, UpstreamTarget
from agy_bridge.workflows import statusline


def test_all_help_and_alias():
    def visit(parser):
        assert parser.format_help()
        for action in parser._actions:
            if isinstance(action, argparse._SubParsersAction):
                for sub in action.choices.values():
                    visit(sub)

    parser = build_parser()
    visit(parser)
    assert parser.parse_args(["ledger", "--window", "24h"]).since == "24h"
    assert parser.parse_args(["statusline", "--show-model"]).show_model
    cli = Path(sys.executable).with_name("agy-bridge")
    if cli.is_file():
        cmd = [str(cli), "--help"]
        env = None
    else:
        cmd = [sys.executable, "-m", "agy_bridge.cli.main", "--help"]
        env = dict(os.environ)
        existing_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{_SRC}{os.pathsep}{existing_pp}" if existing_pp else str(_SRC)
    result = subprocess.run(cmd, capture_output=True, text=True, env=env)
    assert result.returncode == 0, result.stderr
    assert "context %" in result.stdout


@pytest.fixture
def upstream(tmp_path, monkeypatch):
    calls = []
    replies = []
    monkeypatch.setattr(ledger, "LEDGER_PATH", tmp_path / "ledger.jsonl")
    monkeypatch.setattr(ledger, "load_config", lambda: {})
    monkeypatch.setattr(ledger, "load_catalog", lambda *a, **kw: {"models": []})

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            calls.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            status, body = replies.pop(0) if replies else (200, {"choices": []})
            if isinstance(body, str):
                body = {"error": {"message": body}}
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", calls, replies
        finally:
            server.shutdown()
            thread.join()


def gateway(url, router, fuse, log=None):
    price = Decimal("0.001")
    table = None
    if router:
        target = UpstreamTarget(name="ext", preset="openrouter", base_url=url,
                                peer="openrouter", transport_class="external", api_key="test")
        route = ModelRoute(
            virtual_model_id="test", upstream_name="ext", physical_model_id="physical",
            policy="general", effective_trust="external", e2ee=False, tools=True,
            streaming=True, context_length=8192, max_output_tokens=64,
            prompt_price=price, completion_price=price, free=False, fallback_models=(),
        )
        table = RouteTable(targets={"ext": target}, active_routes={"test": route},
                           _lower_to_id={"test": "test"})
    return GatewayProxy(url, "test", route_table=table, spend_fuse=fuse,
                        model_pricing_map={"test": (price, price, 8192, 64)}, debug_log_path=log)


def post(proxy, **params):
    payload = {"model": "test", "messages": [{"role": "user", "content": "hello"}], **params}
    request = urllib.request.Request(
        proxy.gateway_url + "/chat/completions", data=json.dumps(payload).encode(),
        headers={"Authorization": "Bearer " + proxy.session_token, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as exc:
        return exc.code, json.load(exc)


@pytest.mark.parametrize("code", [400, 429, 500, 502, 503, 504])
def test_rejection_then_success(upstream, code):
    url, calls, replies = upstream
    replies.extend([(code, "rejected"), (200, {"usage": {"prompt_tokens": 3, "completion_tokens": 2}})])
    fuse = SpendFuse("0.5")
    with gateway(url, False, fuse) as proxy:
        assert post(proxy)[0] == code
        assert post(proxy)[0] == 200
    assert Decimal(fuse.snapshot()["committed_usd"]) == Decimal("0.005")
    assert len(calls) == 2


@pytest.mark.parametrize("retry", [False, True])
def test_missing_usage_keeps_reservation(upstream, retry):
    url, calls, replies = upstream
    if retry:
        replies.append((400, "max_tokens not supported, use max_completion_tokens"))
    fuse = SpendFuse("0.5")
    with gateway(url, False, fuse) as proxy:
        assert post(proxy)[0] == 200
        assert post(proxy)[0] == 429
    assert len(calls) == 1 + retry
    assert Decimal(fuse.snapshot()["committed_usd"]) > 0


@pytest.mark.parametrize("router", [False, True])
@pytest.mark.parametrize("source,target,error", [
    ("max_tokens", "max_completion_tokens", "max_tokens not supported, use 'max_completion_tokens'"),
    ("max_completion_tokens", "max_tokens", "unknown field max_completion_tokens"),
    ("parallel_tool_calls", None, "unsupported parallel_tool_calls"),
])
def test_learned_retry(upstream, router, source, target, error):
    url, calls, replies = upstream
    replies.append((400, error))
    fuse = SpendFuse("1")
    with gateway(url, router, fuse) as proxy:
        for count in (2, 3):
            assert post(proxy, **{source: 500 if target else True})[0] == 200
            assert len(calls) == count
    assert source in calls[0]
    for body in calls[1:]:
        assert source not in body
        assert body[target or "max_tokens"] == 64


@pytest.mark.parametrize("router", [False, True])
def test_actionable_rejection(upstream, router, tmp_path):
    url, calls, _ = upstream
    log = tmp_path / "debug"
    with gateway(url, router, SpendFuse("0.01"), log) as proxy:
        code, body = post(proxy)
    assert code == 429 and not calls
    msg = body["error"]["message"]
    assert msg.startswith("Session spend fuse exceeded")
    for part in ("remaining $0.01", "cap $0.01", "estimated max attempt $", "committed $",
                 "reserved $", "max_completion_tokens", "--max-spend-usd"):
        assert part in msg
    records = list(map(json.loads, log.read_text().splitlines()))
    assert any(r.get("error") == "spend_fuse_exceeded" and r["status"] == 429 for r in records)


@pytest.mark.parametrize("model,modern", [
    ("openai/gpt-6.3-astra", True), ("o3-mini", True), ("GPT-5", True),
    ("gpt-4", False), ("openai/gpt-4o", False), ("openai/gpt-4.1", False),
    ("openai/gpt-3.5-turbo", False), ("Qwen/Qwen3.8-27B", False),
])
def test_clamp(model, modern):
    payload = {}
    _cap_output_tokens_in_payload(payload, 32, model)
    assert payload == {("max_completion_tokens" if modern else "max_tokens"): 32}
    for key in ("max_tokens", "max_completion_tokens"):
        payload = {key: 128}
        _cap_output_tokens_in_payload(payload, 32, model)
        assert payload == {key: 32}


def test_state_and_status(tmp_path, monkeypatch):
    path = tmp_path / "session.json"
    fuse = SpendFuse("2", state_file=path)

    def check(count):
        assert path.stat().st_mode & 0o777 == 0o600
        state = json.loads(path.read_text())
        assert datetime.fromisoformat(state.pop("updated_at").replace("Z", "+00:00")).tzinfo
        assert state == fuse.snapshot()
        assert int(state["active_reservations"]) == count

    check(0)
    reservation = fuse.reserve(Decimal("1"))
    check(1)
    fuse.settle(reservation, Decimal("0.42"))
    check(0)
    monkeypatch.setattr(statusline, "load_ledger_entries", lambda **kw: [{"cost_usd": 1}])
    monkeypatch.setattr(statusline, "get_colab_lease_status", lambda **kw: {})
    env = {"AGY_BRIDGE_SPEND_FILE": str(path), "AGY_BRIDGE_SPEND_CAP_USD": "3"}
    result = statusline.render_statusline({}, active_route_env=env)
    assert "$0.42/$2.00" in result["line"]
    assert result["fields"]["spend_source"] == "session_fuse"
    assert "$1.00/$4.00" in statusline.render_statusline({}, active_route_env=env, cap_usd=4)["line"]
    path.write_text('{"committed_usd":"NaN","max_spend_usd":2}')
    result = statusline.render_statusline({}, active_route_env=env)
    assert "$1.00/$3.00" in result["line"]
    assert result["fields"]["spend_source"] == "ledger"
    path.write_text('{"committed_usd":"0.12","max_spend_usd":"2.00"}')
    link = tmp_path / "session_link.json"
    link.symlink_to(path)
    result = statusline.render_statusline({}, active_route_env={"AGY_BRIDGE_SPEND_FILE": str(link)})
    assert result["fields"]["spend_source"] == "ledger"


def test_quota_and_model():
    stamp = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat().replace("+00:00", "Z")
    bucket = {"bucket": "pro", "remaining_percentage": 44, "reset_time": stamp}
    groups = [{"buckets": [{"remaining_fraction": .9}]}, {"buckets": [bucket]}]
    for data in ({"quota": bucket}, {"groups": groups}, {"command": {"data": {"groups": groups}}}):
        name, fraction, seconds = statusline._extract_min_quota(data)
        assert (name, fraction) == ("pro", .44)
        assert 3590 < seconds <= 3600
    assert statusline._extract_min_quota({"quota": {"bucket": "x", "remaining_fraction": .2}}) == ("x", .2, None)
    opts = dict(show_model=True, ledger_entries=[], colab_leases={}, active_route_env={})
    model = "DeepSeek-V4.1-Flash-1017-long"
    result = statusline.render_statusline({"model": {"id": "deepseek-ai/" + model}}, **opts)
    assert result["line"].split(" | ")[1] == model[:24]
    secret = "AIza" + "A" * 35
    for data in ({"model": {"id": secret}}, {"quota": dict(bucket, bucket=secret)}):
        result = statusline.render_statusline(data, **opts)
        assert result["line"] == statusline.REDACTED_LINE
        assert secret not in json.dumps(result)


@pytest.mark.parametrize("key", ["reasoning_effort", "max_completion_tokens", "parallel_tool_calls"])
def test_probe_hint(upstream, key):
    url, _, replies = upstream
    replies.append((400, key))
    result = probe_one(url, "test", "test", validate_tools=True)
    assert result == dict(ok=False, code=400, error=key, verdict=True, tool_call_ok=False,
                          tool_call_error=key, shim_recoverable=True)


@pytest.mark.parametrize("router", [False, True])
def test_each_retry_class_used_once(upstream, router):
    url, calls, replies = upstream
    replies.extend([
        (400, "max_tokens unsupported, use max_completion_tokens"),
        (400, "parallel_tool_calls unsupported"),
        (400, "max_completion_tokens unknown field"),
    ])
    fuse = SpendFuse("0.5")
    with gateway(url, router, fuse) as proxy:
        assert post(proxy, max_tokens=15, parallel_tool_calls=True)[0] == 400
    assert len(calls) == 3
    assert calls[1]["max_completion_tokens"] == calls[2]["max_completion_tokens"] == 15
    assert "parallel_tool_calls" not in calls[2]
    assert Decimal(fuse.snapshot()["committed_usd"]) == 0


def test_encrypted_transport_retries_and_settlement(upstream):
    url, calls, _ = upstream

    class Transport:
        def send(self, method, url, *, body, **kwargs):
            calls.append(json.loads(body))
            code, message = [
                (429, "unavailable"), (400, "max_tokens not supported"),
                (400, "unsupported parallel_tool_calls"), (200, "ok"),
            ][len(calls) - 1]
            return code, "application/json", iter([json.dumps({"message": message}).encode()])

    fuse = SpendFuse("0.5")
    price = Decimal("0.001")
    with GatewayProxy(url, "test", e2ee_transport=Transport(), spend_fuse=fuse,
                      model_pricing_map={"test": (price, price, 8192, 64)}) as proxy:
        assert post(proxy)[0] == 429
        assert post(proxy, max_tokens=99, parallel_tool_calls=True)[0] == 200
    assert len(calls) == 4
    assert calls[-1]["max_completion_tokens"] == 64
    assert "parallel_tool_calls" not in calls[-1]
    assert Decimal(fuse.snapshot()["committed_usd"]) > 0


def test_session_cleanup_on_exception(monkeypatch, tmp_path):
    from agy_bridge.cli import main as cli

    monkeypatch.setattr(cli, "CACHE_DIR", tmp_path)
    env = {}
    with pytest.raises(RuntimeError, match="child exited"):
        with cli._session_fuse(env, Decimal("2"), "local") as fuse:
            path = Path(env["AGY_BRIDGE_SPEND_FILE"])
            assert path == tmp_path / "sessions" / "spend_local.json"
            assert path.parent.stat().st_mode & 0o777 == 0o700
            assert env["AGY_BRIDGE_SPEND_CAP_USD"] == "2"
            assert path.is_file() and fuse is not None
            raise RuntimeError("child exited")
    assert not path.exists()


def test_snapshot_io_is_unlocked_and_best_effort(monkeypatch, tmp_path):
    from agy_bridge.core import router

    fuse = SpendFuse("2", state_file=tmp_path / "balance.json")
    writes = []

    def fail(path, text, **kwargs):
        assert not fuse._lock.locked()
        writes.append(json.loads(text))
        raise OSError("disk full")

    monkeypatch.setattr(router, "safe_atomic_write_text", fail)
    reservation = fuse.reserve(Decimal("1"))
    fuse.settle(reservation, None)
    assert [entry["active_reservations"] for entry in writes] == ["1", "0"]
    assert fuse.snapshot()["committed_usd"] == "1"
