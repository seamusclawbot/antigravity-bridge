"""Offline tests for v2.4 Phase 1: mobile fallback summary and MCP server-side authorization."""
from __future__ import annotations

import json
import urllib.request
from unittest.mock import Mock

import pytest

from agy_bridge.core import ui_state
from agy_bridge.workflows import mcp_app as app, mcp_server

pytestmark = pytest.mark.usefixtures("offline_ui_auth")

FAKE_SECRET = "sk" + "-" + "sample" * 6
FAKE_HOME = "/home/" + "example/secret-worktree"


def _rpc(server, method, **params):
    return server.handle_request({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})


def test_open_fallback_summary_contains_allowlisted_fields(tmp_path, monkeypatch):
    monkeypatch.setattr(ui_state, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(
        app,
        "_load_offline_catalog",
        lambda: {"models": [{"id": "tee-model"}, {"id": "ext-model"}]},
    )
    monkeypatch.setattr(app, "is_model_tee", lambda mid, catalog: mid == "tee-model")
    monkeypatch.setattr(app, "get_ledger_health", lambda: {"valid_entries": 4})
    monkeypatch.setattr("agy_bridge.core.readiness.LAUNCHER_DIR", tmp_path)

    entries = [
        {"model": "tee-model", "peer": "nearai", "cost_usd": 0.05, "prompt_tokens": 10, "completion_tokens": 5},
        {"model": "ext-model", "peer": "grok", "cost_usd": 0.07, "prompt_tokens": 12, "completion_tokens": 8},
        {"model": "ext-model", "peer": "grok", "cost_usd": 0.00, "prompt_tokens": 1, "completion_tokens": 1},
        {"model": "tee-model", "peer": "nearai", "cost_usd": 0.00, "prompt_tokens": 1, "completion_tokens": 1},
    ]
    monkeypatch.setattr(app, "load_ledger_entries", lambda since: entries)

    # First with unset budget target
    ui_state.save_ui_mode_default(
        "swarm",
        {
            "preset": "custom",
            "panel": ["tee-model", "ext-model"],
            "tee_only": False,
            "dlp_mode": "warn",
            "budget_target_usd": None,
        },
    )
    server = mcp_server.McpServer(enable_ui=True)
    res_unset = _rpc(server, "tools/call", name=app.OPEN, arguments={"tab": "team"})["result"]
    text_unset = res_unset["content"][0]["text"]
    assert not res_unset["isError"]
    assert len(text_unset) <= 320
    assert text_unset.startswith("Assistant opened on team.")
    assert "Team: 2 selected (1 TEE-eligible, 1 external; attestation: unchecked)." in text_unset
    assert "24h: 4 calls, $0.12 recorded (advisory target: unset)." in text_unset

    # Now with a configured budget target and local model included
    ui_state.save_ui_mode_default(
        "swarm",
        {
            "preset": "custom",
            "panel": ["tee-model", "local:coder", "ext-model"],
            "tee_only": False,
            "dlp_mode": "redact",
            "budget_target_usd": 2.0,
        },
    )
    res_set = _rpc(server, "tools/call", name=app.OPEN, arguments={"tab": "usage"})["result"]
    text_set = res_set["content"][0]["text"]
    assert len(text_set) <= 320
    assert text_set.startswith("Assistant opened on usage.")
    assert "Team: 3 selected (1 TEE-eligible, 1 local, 1 external; attestation: unchecked)." in text_set
    assert "24h: 4 calls, $0.12 recorded (advisory target: $2.00)." in text_set


def test_open_fallback_summary_excludes_paths_worktrees_and_secrets(tmp_path, monkeypatch):
    monkeypatch.setattr(ui_state, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(app, "_load_offline_catalog", lambda: {"models": [{"id": "tee-model"}]})
    monkeypatch.setattr(app, "is_model_tee", lambda mid, catalog: mid == "tee-model")
    monkeypatch.setattr(app, "get_ledger_health", lambda: {"path": FAKE_HOME, "valid_entries": 1})
    monkeypatch.setattr("agy_bridge.core.readiness.LAUNCHER_DIR", tmp_path)
    monkeypatch.setattr(
        app,
        "load_ledger_entries",
        lambda since: [
            {
                "model": "tee-model",
                "peer": "nearai",
                "cost_usd": 0.25,
                "prompt_tokens": 5,
                "completion_tokens": 5,
                "worktree": "my-secret-worktree-42",
                "account_id": "acct-99999",
                "error": f"boom {FAKE_SECRET} at {FAKE_HOME}",
            }
        ],
    )
    monkeypatch.setattr(
        app,
        "collect_swarm_readiness",
        lambda **kw: {
            "ready": False,
            "blocking_issues": [f"bad path {FAKE_HOME} {FAKE_SECRET}"],
            "checks": {
                "peers": {"nearai": {"plugin_dir": FAKE_HOME}},
                "custom_models_sync": {"missing_models": [FAKE_SECRET]},
            },
        },
    )

    server = mcp_server.McpServer(enable_ui=True)
    res = _rpc(server, "tools/call", name=app.OPEN, arguments={"tab": "checks"})["result"]
    text = res["content"][0]["text"]
    assert len(text) <= 320
    assert text.startswith("Assistant opened on checks.")
    for forbidden in (FAKE_HOME, FAKE_SECRET, "my-secret-worktree-42", "acct-99999", "boom", "plugin_dir"):
        assert forbidden not in text

    # If the scanner unexpectedly triggers on the formatted summary, redact completely
    monkeypatch.setattr(app, "scan_text_for_secrets", lambda s: [{"kind": "synthetic"}])
    redacted = app._format_open_fallback_summary(
        {"initial_tab": "team", "readiness": {}, "usage": {"calls": 3, "spend_usd": 1.0}, "team": {}}
    )
    assert redacted == "Assistant opened on team. Summary redacted."


def test_open_fallback_stays_zero_network(tmp_path, monkeypatch):
    monkeypatch.setattr(ui_state, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(app, "_load_offline_catalog", lambda: {"models": []})
    monkeypatch.setattr(app, "load_ledger_entries", lambda since: [])
    monkeypatch.setattr(app, "get_ledger_health", lambda: {})
    monkeypatch.setattr("agy_bridge.core.readiness.LAUNCHER_DIR", tmp_path)

    fail = Mock(side_effect=AssertionError("unexpected network or subprocess call"))
    monkeypatch.setattr(urllib.request, "urlopen", fail)
    monkeypatch.setattr(app, "collect_quota_snapshot", fail)
    monkeypatch.setattr(app, "collect_evidence", fail)
    monkeypatch.setattr("subprocess.Popen", fail)

    server = mcp_server.McpServer(enable_ui=True)
    res = _rpc(server, "tools/call", name=app.OPEN, arguments={})["result"]
    assert not res["isError"]
    assert res["content"][0]["text"].startswith("Assistant opened on team.")
    fail.assert_not_called()


def test_mcp_ui_tools_rejected_server_side_when_ui_disabled(tmp_path):
    server = mcp_server.McpServer(enable_ui=False, enable_swarm_tools=False)
    ui_tools = [t["name"] for t in app.UI_TOOL_DEFS]
    assert "open_agy_bridge_assistant" in ui_tools
    for tool_name in ui_tools:
        resp = server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": tool_name,
                    "arguments": {},
                    "_meta": {"ui": {"visibility": ["app"]}, "bypass": True},
                },
            }
        )
        assert resp["error"]["code"] == -32602
        assert f"Unknown tool: {tool_name}" in resp["error"]["message"]

    assert _rpc(server, "resources/list")["error"]["code"] == -32601
    assert _rpc(server, "resources/read", uri=app.UI_RESOURCE_URI)["error"]["code"] == -32601

    # semantic_search rejected when swarm tools are disabled
    resp_search_off = _rpc(server, "tools/call", name="semantic_search", arguments={"query": "hello"})
    assert resp_search_off["error"]["code"] == -32602
    assert "Unknown tool: semantic_search" in resp_search_off["error"]["message"]

    # Path traversal outside --search-root rejected even when swarm tools are enabled
    swarm_server = mcp_server.McpServer(enable_ui=False, enable_swarm_tools=True, search_root=tmp_path)
    resp_trav = _rpc(
        swarm_server,
        "tools/call",
        name="semantic_search",
        arguments={"query": "hello", "subpath": "../outside"},
    )
    assert resp_trav["error"]["code"] == -32602
    assert "traversal" in resp_trav["error"]["message"] or "outside" in resp_trav["error"]["message"]


def test_mcp_ui_team_save_enforces_revision_and_schema_from_cli_caller(tmp_path, monkeypatch):
    monkeypatch.setattr(ui_state, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(app, "_load_offline_catalog", lambda: {"models": [{"id": "tee-model"}]})
    monkeypatch.setattr(app, "is_model_tee", lambda mid, catalog: mid == "tee-model")
    server = mcp_server.McpServer(enable_ui=True, enable_swarm_tools=False)

    # Extra unknown key rejected server-side regardless of visibility=["app"] hint
    bad_schema = _rpc(
        server,
        "tools/call",
        name="ui_team_save",
        arguments={"mode": "swarm", "panel": ["tee-model"], "expected_revision": 0, "extra_field": 1},
    )["result"]
    assert bad_schema["isError"] is True
    assert not ui_state.ui_state_path().exists()

    # Missing, negative, or non-integer expected_revision rejected server-side
    for bad_args in (
        {"mode": "swarm", "panel": ["tee-model"]},
        {"mode": "swarm", "panel": ["tee-model"], "expected_revision": -1},
        {"mode": "swarm", "panel": ["tee-model"], "expected_revision": "0"},
        {"mode": "swarm", "panel": ["tee-model"], "expected_revision": True},
    ):
        res = _rpc(server, "tools/call", name="ui_team_save", arguments=bad_args)["result"]
        assert res["isError"] is True
        assert not ui_state.ui_state_path().exists()

    # Valid save succeeds and bumps revision to 1
    ok = _rpc(
        server,
        "tools/call",
        name="ui_team_save",
        arguments={"mode": "swarm", "panel": ["tee-model"], "expected_revision": 0},
    )["result"]
    assert ok["isError"] is False
    assert ok["structuredContent"]["revision"] == 1
    saved_bytes = ui_state.ui_state_path().read_text(encoding="utf-8")

    # Stale expected_revision fails closed with conflict=True without overwriting disk state
    stale = _rpc(
        server,
        "tools/call",
        name="ui_team_save",
        arguments={"mode": "swarm", "panel": ["tee-model"], "expected_revision": 0},
    )["result"]
    assert stale["isError"] is True
    assert stale["structuredContent"]["conflict"] is True
    assert ui_state.ui_state_path().read_text(encoding="utf-8") == saved_bytes
