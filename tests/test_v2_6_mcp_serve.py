"""Offline unit tests for Phase V2.6 `agy-bridge mcp-serve` stdio MCP server."""
from __future__ import annotations

import io
import json
from unittest import mock

import pytest

from agy_bridge.cli import main as cli_main
from agy_bridge.workflows import mcp_server


def _run_stdio(lines: list[str], **server_kwargs) -> list[dict]:
    stdin = io.StringIO("\n".join(lines) + "\n")
    stdout = io.StringIO()
    stderr = io.StringIO()
    srv = mcp_server.McpServer(stdin=stdin, stdout=stdout, stderr=stderr, **server_kwargs)
    rc = srv.serve()
    assert rc == 0
    out_lines = [ln for ln in stdout.getvalue().splitlines() if ln.strip()]
    return [json.loads(ln) for ln in out_lines]


def test_mcp_initialize_ping_and_tools_list():
    responses = _run_stdio(
        [
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": "2024-11-05", "capabilities": {}},
                }
            ),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}),
            json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/list"}),
        ]
    )
    assert len(responses) == 3  # notification produces no response

    init_res = responses[0]["result"]
    assert init_res["protocolVersion"] == "2024-11-05"
    assert init_res["serverInfo"]["name"] == "agy-bridge"
    assert "tools" in init_res["capabilities"]

    assert responses[1]["id"] == 2
    assert responses[1]["result"] == {}

    tools = responses[2]["result"]["tools"]
    names = {t["name"] for t in tools}
    assert names == {"tee_attestation_preflight", "privacy_filter", "council_review"}
    for tool in tools:
        assert tool["inputSchema"]["type"] == "object"


def test_mcp_jsonrpc_error_handling():
    responses = _run_stdio(
        [
            "{not valid json",
            json.dumps({"jsonrpc": "1.0", "id": 10, "method": "ping"}),
            json.dumps({"jsonrpc": "2.0", "id": 11, "method": "unknown/method"}),
            json.dumps({"jsonrpc": "2.0", "id": 12, "method": "tools/call", "params": {"name": "nope"}}),
            json.dumps({"jsonrpc": "2.0", "method": "unknown/notification"}),
        ]
    )
    assert [r["error"]["code"] for r in responses] == [-32700, -32600, -32601, -32602]


def test_privacy_filter_warn_redact_block_and_tee():
    fake_key = "sk-proj-" + ("a" * 24) + "123456"
    clean = "def add(a, b):\n    return a + b\n"

    # Clean text
    res_clean = _run_stdio(
        [
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "privacy_filter", "arguments": {"text": clean}},
                }
            )
        ]
    )[0]["result"]
    assert res_clean["isError"] is False
    data_clean = json.loads(res_clean["content"][0]["text"])
    assert data_clean["safe"] is True
    assert data_clean["blocked"] is False
    assert data_clean["local_findings_count"] == 0

    # Redact mode masks secret without leaking raw value
    res_redact = _run_stdio(
        [
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "privacy_filter",
                        "arguments": {"text": f"OPENAI_API_KEY={fake_key}", "mode": "redact"},
                    },
                }
            )
        ]
    )[0]["result"]
    data_redact = json.loads(res_redact["content"][0]["text"])
    assert data_redact["safe"] is False
    assert data_redact["blocked"] is False
    assert "[REDACTED:openai_key]" in data_redact["redacted_text"]
    assert fake_key not in res_redact["content"][0]["text"]

    # Block mode sets blocked=True
    res_block = _run_stdio(
        [
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "privacy_filter",
                        "arguments": {"text": f"OPENAI_API_KEY={fake_key}", "mode": "block"},
                    },
                }
            )
        ]
    )[0]["result"]
    data_block = json.loads(res_block["content"][0]["text"])
    assert data_block["safe"] is False
    assert data_block["blocked"] is True

    # Layer B TEE classifier
    with mock.patch.object(
        mcp_server,
        "check_privacy_filter_tee",
        return_value={"checked": True, "flagged": True, "categories": ["pii"], "error": ""},
    ) as m_tee:
        res_tee = _run_stdio(
            [
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 4,
                        "method": "tools/call",
                        "params": {
                            "name": "privacy_filter",
                            "arguments": {"text": "SSN 123-45-6789", "use_tee_classifier": True},
                        },
                    }
                )
            ]
        )[0]["result"]
    m_tee.assert_called_once()
    data_tee = json.loads(res_tee["content"][0]["text"])
    assert data_tee["safe"] is False
    assert data_tee["tee_classifier"]["categories"] == ["pii"]


def test_tee_attestation_preflight_pass_fail_and_invalid_gateway():
    fake_ok = {
        "status": "verified",
        "validation": {"valid": True, "checks": {"request_nonce": True, "report_data": True, "tls_fingerprint": True}},
        "verification_summary": {"overall": "verified", "ohttp_signature": "pass", "gateway_quote": "pass"},
        "errors": [],
    }
    with mock.patch.object(mcp_server, "collect_evidence", return_value=fake_ok):
        res = _run_stdio(
            [
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {
                            "name": "tee_attestation_preflight",
                            "arguments": {"model": "Qwen/Qwen3.8-27B"},
                        },
                    }
                )
            ]
        )[0]["result"]
    payload = json.loads(res["content"][0]["text"])
    assert payload["ok"] is True
    assert payload["overall_trust"] == "verified"

    # Crypto verification failure sets ok=False
    fake_bad_crypto = {
        "status": "unverified",
        "validation": {"valid": True, "checks": {"request_nonce": True}},
        "gateway_quote_verification": {"verified": False},
        "verification_summary": {"overall": "unverified"},
        "errors": [],
    }
    with mock.patch.object(mcp_server, "collect_evidence", return_value=fake_bad_crypto):
        res_bad = _run_stdio(
            [
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "tee_attestation_preflight",
                            "arguments": {"verify_crypto": True},
                        },
                    }
                )
            ]
        )[0]["result"]
    assert json.loads(res_bad["content"][0]["text"])["ok"] is False

    # Invalid gateway URL rejected with -32602
    err_resp = _run_stdio(
        [
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "tee_attestation_preflight",
                        "arguments": {"gateway": "http://evil.example.com"},
                    },
                }
            )
        ]
    )[0]
    assert err_resp["error"]["code"] == -32602


def test_council_review_markdown_json_and_validation():
    fake_report = {
        "panel": ["Qwen/Qwen3.8-27B", "deepseek-ai/DeepSeek-V4.1-Flash-1017"],
        "succeeded": 2,
        "failed": 0,
        "privacy": {"dlp_mode": "warn", "local_findings": 0, "tee_checked": False},
        "consensus_issues": [],
        "unique_catches": [],
        "members": [],
    }
    with mock.patch.object(mcp_server, "run_council", return_value=fake_report) as m_council:
        res_md = _run_stdio(
            [
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {
                            "name": "council_review",
                            "arguments": {
                                "text": "def f(x): return x + 1",
                                "panel": ["Qwen/Qwen3.8-27B", "deepseek-ai/DeepSeek-V4.1-Flash-1017"],
                                "format": "markdown",
                            },
                        },
                    }
                )
            ]
        )[0]["result"]
        res_json = _run_stdio(
            [
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "council_review",
                            "arguments": {
                                "text": "def f(x): return x + 1",
                                "panel": ["Qwen/Qwen3.8-27B", "deepseek-ai/DeepSeek-V4.1-Flash-1017"],
                                "format": "json",
                            },
                        },
                    }
                )
            ]
        )[0]["result"]

    assert m_council.call_count == 2
    assert "Council" in res_md["content"][0]["text"]
    assert json.loads(res_json["content"][0]["text"])["succeeded"] == 2

    # Missing text/staged/diff_range returns -32602
    missing_err = _run_stdio(
        [
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "council_review", "arguments": {}},
                }
            )
        ]
    )[0]
    assert missing_err["error"]["code"] == -32602

    # tee_only rejects non-TEE model
    tee_err = _run_stdio(
        [
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "council_review",
                        "arguments": {
                            "text": "hello",
                            "panel": ["openai/gpt-6.2-sol", "anthropic/claude-sonnet-5-5"],
                            "tee_only": True,
                        },
                    },
                }
            )
        ]
    )[0]
    assert tee_err["error"]["code"] == -32602


def test_cli_mcp_serve_print_config_and_invalid_gateway(capsys):
    rc = cli_main.main(["mcp-serve", "--print-config"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["mcpServers"]["agy-bridge"]["command"] == "agy-bridge"
    assert out["mcpServers"]["agy-bridge"]["args"] == ["mcp-serve"]

    rc_bad = cli_main.main(["mcp-serve", "--gateway", "http://evil.example.com"])
    assert rc_bad == 2


def test_mcp_audit_hardening_gateway_framing_and_booleans():
    # 1. Untrusted client-supplied gateway is rejected when attaching credentials
    bad_gw = _run_stdio(
        [
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 10,
                    "method": "tools/call",
                    "params": {
                        "name": "privacy_filter",
                        "arguments": {
                            "text": "hello",
                            "use_tee_classifier": True,
                            "gateway": "https://evil.example.com/v1",
                        },
                    },
                }
            )
        ]
    )[0]
    assert bad_gw["error"]["code"] == -32602
    assert "not allowed" in bad_gw["error"]["message"]

    # 2. String "false" for boolean flag is rejected instead of coercing to True
    bad_bool = _run_stdio(
        [
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 11,
                    "method": "tools/call",
                    "params": {
                        "name": "privacy_filter",
                        "arguments": {"text": "hello", "use_tee_classifier": "false"},
                    },
                }
            )
        ]
    )[0]
    assert bad_bool["error"]["code"] == -32602
    assert "boolean" in bad_bool["error"]["message"]

    # 3. Oversized line is drained to the next newline (exactly one error, followed by valid ping)
    oversized = "x" * (mcp_server.MAX_MCP_LINE_BYTES + 200)
    ping = json.dumps({"jsonrpc": "2.0", "id": 12, "method": "ping"})
    resps = _run_stdio([oversized, ping])
    assert len(resps) == 2
    assert resps[0]["error"]["code"] == -32600
    assert resps[1]["id"] == 12
    assert resps[1]["result"] == {}
