"""Offline tests for v2.5 Phase 5: MCP annotations, trust guard, inline cards, debug-hypotheses, and Bridge Council marketplace."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import stat
from html.parser import HTMLParser
from importlib.resources import files
from pathlib import Path
from unittest import mock

import pytest

from agy_bridge.cli import main as cli_main
from agy_bridge.peers import marketplace
from agy_bridge.workflows import council, mcp_app as app, mcp_server

pytestmark = pytest.mark.usefixtures("offline_ui_auth")

FAKE_SECRET = "sk-proj-" + ("a" * 24) + "123456"


def _rpc(server: mcp_server.McpServer, method: str, **params):
    return server.handle_request({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})


# ---------------------------------------------------------------------------
# T5.1 — Audited MCP annotations, Workspace Trust guard & debug-hypotheses
# ---------------------------------------------------------------------------


def test_all_mcp_tools_have_audited_annotations():
    local_ro = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}
    net_ro = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True}
    local_rw = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}

    expected = {
        "open_agy_bridge_assistant": local_ro,
        "open_agy_bridge_command_center": local_ro,
        "open_agy_bridge_file_viewer": local_ro,
        "ui_team_state": local_ro,
        "ui_team_validate": local_ro,
        "ui_usage_summary": local_ro,
        "ui_readiness": local_ro,
        "tee_attestation_preflight": net_ro,
        "privacy_filter": net_ro,
        "council_review": net_ro,
        "quota_status": net_ro,
        "semantic_search": net_ro,
        "ui_quota_refresh": net_ro,
        "ui_attestation_check": net_ro,
        "ui_team_save": local_rw,
    }

    for ui in (False, True):
        for swarm in (False, True):
            server = mcp_server.McpServer(enable_ui=ui, enable_swarm_tools=swarm)
            tools = _rpc(server, "tools/list")["result"]["tools"]
            assert tools
            for tool in tools:
                name = tool["name"]
                assert name in expected, f"Missing expected annotations entry for {name}"
                assert tool.get("annotations") == expected[name], f"Unexpected annotations on {name}"


def test_mcp_untrusted_workspace_blocks_git_diff_execution(tmp_path, monkeypatch):
    outside = tmp_path / "outside"
    outside.mkdir()

    for mode in ("flag", "env"):
        if mode == "flag":
            monkeypatch.delenv("AGY_WORKSPACE_TRUSTED", raising=False)
            server = mcp_server.McpServer(untrusted_workspace=True)
        else:
            monkeypatch.setenv("AGY_WORKSPACE_TRUSTED", "false")
            server = mcp_server.McpServer()

        with (
            mock.patch.object(mcp_server, "collect_review_input", side_effect=AssertionError("must not call collect_review_input")),
            mock.patch.object(mcp_server, "run_council", side_effect=AssertionError("must not call run_council")),
        ):
            r_staged = _rpc(
                server,
                "tools/call",
                name="council_review",
                arguments={"staged": True},
            )["result"]
            assert r_staged["isError"] is True
            assert "Untrusted workspace" in r_staged["content"][0]["text"]

            r_range = _rpc(
                server,
                "tools/call",
                name="council_review",
                arguments={"diff_range": "HEAD~1..HEAD"},
            )["result"]
            assert r_range["isError"] is True
            assert "Untrusted workspace" in r_range["content"][0]["text"]

            r_cwd = _rpc(
                server,
                "tools/call",
                name="council_review",
                arguments={"text": "safe snippet", "cwd": str(outside)},
            )["result"]
            assert r_cwd["isError"] is True
            assert "cwd" in r_cwd["content"][0]["text"]

        # Explicit sanitized text review still succeeds in untrusted mode.
        fake_report = {
            "template": "review",
            "panel": ["Qwen/Qwen3.8-27B", "deepseek-ai/DeepSeek-V4.1-Flash-1017"],
            "succeeded": 2,
            "failed": 0,
            "privacy": {"has_non_tee": False, "dlp_mode": "warn", "dlp_hits": 0, "privacy_filter_checked": False},
            "consensus_issues": [],
            "unique_catches": [],
            "members": [],
        }
        with mock.patch.object(mcp_server, "run_council", return_value=fake_report) as m_run:
            r_text = _rpc(
                server,
                "tools/call",
                name="council_review",
                arguments={
                    "text": "def f(x): return x + 1",
                    "panel": ["Qwen/Qwen3.8-27B", "deepseek-ai/DeepSeek-V4.1-Flash-1017"],
                },
            )["result"]
        assert r_text["isError"] is False
        m_run.assert_called_once()


def test_council_debug_hypotheses_template(capsys):
    assert council.COUNCIL_TEMPLATES == ("review", "debug-hypotheses")

    captured_prompts: list[str] = []

    def fake_invoker(model, review_text, **kwargs):
        captured_prompts.append(kwargs.get("system_prompt", ""))
        return {
            "model": model,
            "peer": "nearai",
            "ok": True,
            "summary": "Ranked hypotheses",
            "findings": [
                {
                    "title": "H1: Retry storm on HTTP 429",
                    "severity": "high",
                    "location": "proxy.py:120",
                    "description": "Missing jitter causes synchronized retries; test with fixed seed.",
                    "recommendation": "Repro with 3 concurrent 429 responses and add jitter.",
                }
            ],
            "raw_text": "",
            "prompt_tokens": 10,
            "completion_tokens": 20,
            "latency_ms": 5,
            "error": "",
        }

    report = council.run_council(
        review_text="Intermittent 429 retry loop",
        panel=["Qwen/Qwen3.8-27B", "deepseek-ai/DeepSeek-V4.1-Flash-1017"],
        template="debug-hypotheses",
        invoker=fake_invoker,
    )
    assert report["template"] == "debug-hypotheses"
    assert len(captured_prompts) == 2
    assert all(p == council._COUNCIL_DEBUG_SYSTEM_PROMPT for p in captured_prompts)
    assert all("falsifying experiment" in p.lower() for p in captured_prompts)
    md = council.format_council_markdown(report)
    assert "`debug-hypotheses`" in md

    with pytest.raises(ValueError, match="Unknown council template"):
        council.run_council(
            review_text="x",
            panel=["Qwen/Qwen3.8-27B", "deepseek-ai/DeepSeek-V4.1-Flash-1017"],
            template="not-a-template",
            invoker=fake_invoker,
        )

    # MCP council_review passes template and rejects invalid values
    server = mcp_server.McpServer()
    with mock.patch.object(mcp_server, "run_council", return_value=report) as m_run:
        res = _rpc(
            server,
            "tools/call",
            name="council_review",
            arguments={
                "text": "Intermittent 429 retry loop",
                "panel": ["Qwen/Qwen3.8-27B", "deepseek-ai/DeepSeek-V4.1-Flash-1017"],
                "template": "debug-hypotheses",
            },
        )["result"]
    assert res["isError"] is False
    assert m_run.call_args.kwargs["template"] == "debug-hypotheses"
    assert res["structuredContent"]["template"] == "debug-hypotheses"

    bad = _rpc(
        server,
        "tools/call",
        name="council_review",
        arguments={"text": "x", "template": "bogus"},
    )
    assert bad["error"]["code"] == -32602

    # CLI --template flag on council and diff-review
    with mock.patch.object(council, "run_council", return_value=report) as m_cli_run:
        rc = cli_main.main([
            "council",
            "debug this",
            "--panel" if False else "--models",
            "Qwen/Qwen3.8-27B,deepseek-ai/DeepSeek-V4.1-Flash-1017",
            "--template",
            "debug-hypotheses",
        ])
    assert rc == 0
    assert m_cli_run.call_args.kwargs["template"] == "debug-hypotheses"
    assert "debug-hypotheses" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# T5.2 — Inline interactive MCP App cards
# ---------------------------------------------------------------------------


def test_inline_cards_exposed_only_when_ui_enabled():
    # First construct with enable_ui=True to ensure no global dict mutation leaks later.
    ui_srv = mcp_server.McpServer(enable_ui=True)
    ui_tools = {t["name"]: t for t in _rpc(ui_srv, "tools/list")["result"]["tools"]}
    for tname, expected_uri in (
        ("council_review", app.COUNCIL_CARD_URI),
        ("privacy_filter", app.PRIVACY_CARD_URI),
    ):
        meta = ui_tools[tname]["_meta"]
        assert meta["ui"]["resourceUri"] == expected_uri
        assert "com.google.antigravity/ui" not in meta
        assert "aux_pane" not in json.dumps(meta)
        assert "global" not in json.dumps(meta)

    listed = _rpc(ui_srv, "resources/list")["result"]["resources"]
    assert [r["uri"] for r in listed] == [
        app.UI_RESOURCE_URI,
        app.COUNCIL_CARD_URI,
        app.PRIVACY_CARD_URI,
        app.COMMAND_CENTER_URI,
        app.FILE_VIEWER_URI,
    ]
    for uri in (
        app.UI_RESOURCE_URI,
        app.COUNCIL_CARD_URI,
        app.PRIVACY_CARD_URI,
        app.COMMAND_CENTER_URI,
        app.FILE_VIEWER_URI,
    ):
        read = _rpc(ui_srv, "resources/read", uri=uri)["result"]["contents"][0]
        assert read["uri"] == uri
        assert read["mimeType"] == app.UI_RESOURCE_MIME
        assert read["text"].strip()

    assert _rpc(ui_srv, "resources/read", uri="ui://agy-bridge/nope.html")["error"]["code"] == -32602

    # Now construct with enable_ui=False — inline _meta must be absent and resources/* must return -32601.
    plain_srv = mcp_server.McpServer(enable_ui=False)
    plain_tools = {t["name"]: t for t in _rpc(plain_srv, "tools/list")["result"]["tools"]}
    assert "_meta" not in plain_tools["council_review"]
    assert "_meta" not in plain_tools["privacy_filter"]
    assert _rpc(plain_srv, "resources/list")["error"]["code"] == -32601
    assert _rpc(plain_srv, "resources/read", uri=app.COUNCIL_CARD_URI)["error"]["code"] == -32601
    assert _rpc(plain_srv, "resources/read", uri=app.PRIVACY_CARD_URI)["error"]["code"] == -32601
    assert _rpc(plain_srv, "resources/read", uri=app.COMMAND_CENTER_URI)["error"]["code"] == -32601
    assert _rpc(plain_srv, "resources/read", uri=app.FILE_VIEWER_URI)["error"]["code"] == -32601


def test_privacy_card_structured_content_never_leaks_raw_secrets():
    server = mcp_server.McpServer(enable_ui=True)
    secret_input = f"OPENAI_API_KEY={FAKE_SECRET}\nprint('hello')\n"

    for mode in ("warn", "redact", "block"):
        res = _rpc(
            server,
            "tools/call",
            name="privacy_filter",
            arguments={"text": secret_input, "mode": mode},
        )["result"]
        assert res["isError"] is False
        sc = res["structuredContent"]
        assert sc["mode"] == mode
        assert sc["safe"] is False
        assert sc["local_findings_count"] >= 1
        assert isinstance(sc["finding_kinds"], dict) and sc["finding_kinds"]
        assert sc["blocked"] is (mode == "block")
        assert FAKE_SECRET not in json.dumps(sc)
        assert FAKE_SECRET not in json.dumps(res)
        if mode == "redact":
            assert "[REDACTED:" in sc["redacted_text"]
            assert sc["redacted_preview_length"] == len(sc["redacted_text"])
        else:
            assert "redacted_text" not in sc


def _compute_sha256_csp_source(text: str) -> str:
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return f"'sha256-{base64.b64encode(digest).decode('ascii')}'"


def test_council_card_html_csp_and_explicit_attach():
    class CardInspector(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.policy = ""
            self.scripts: list[str] = []
            self.styles: list[str] = []
            self._cur_tag: str | None = None
            self._buf: list[str] = []

        def handle_starttag(self, tag, attrs):
            fields = dict(attrs)
            if tag == "meta" and fields.get("http-equiv", "").lower() == "content-security-policy":
                self.policy = fields.get("content", "")
            if tag == "script":
                assert "src" not in fields, "external script src disallowed"
                self._cur_tag = "script"
                self._buf = []
            elif tag == "style":
                self._cur_tag = "style"
                self._buf = []
            elif tag == "link":
                assert "stylesheet" not in fields.get("rel", "").lower().split()

        def handle_data(self, data):
            if self._cur_tag:
                self._buf.append(data)

        def handle_endtag(self, tag):
            if tag == self._cur_tag:
                content = "".join(self._buf)
                if tag == "script":
                    self.scripts.append(content)
                elif tag == "style":
                    self.styles.append(content)
                self._cur_tag = None
                self._buf = []

    for filename, expected_label in (
        ("council-card.html", "Attach selected findings"),
        ("privacy-card.html", "Attach sanitized summary"),
    ):
        html = files("agy_bridge.resources").joinpath(filename).read_text(encoding="utf-8")
        inspector = CardInspector()
        inspector.feed(html)
        inspector.close()

        directives = {
            part.strip().split()[0]: part.strip().split()[1:]
            for part in inspector.policy.split(";")
            if part.strip()
        }
        assert directives.get("default-src") == ["'none'"]
        assert "'unsafe-inline'" not in inspector.policy
        assert len(inspector.scripts) == 1
        assert len(inspector.styles) == 1
        assert directives.get("script-src") == [_compute_sha256_csp_source(inspector.scripts[0])]
        assert directives.get("style-src") == [_compute_sha256_csp_source(inspector.styles[0])]

        assert "innerHTML" not in html
        assert "eval(" not in html
        assert "ui/message" not in html
        assert "sendMessage" not in html
        assert expected_label in html
        # Explicit Attach calls ui/update-model-context strictly inside button click handler.
        assert "ui/update-model-context" in html
        assert 'addEventListener("click"' in html


# ---------------------------------------------------------------------------
# T5.3 — Bridge Council Marketplace plugin packaging & strict validation
# ---------------------------------------------------------------------------


def test_marketplace_build_council_and_strict_validation(tmp_path):
    out = tmp_path / "bridge-council"

    # Dry-run writes nothing.
    preview = marketplace.build_bridge_council_plugin(out, dry_run=True)
    assert preview["dry_run"] is True
    assert not out.exists()
    assert len(preview["written"]) == 6

    # Build writes all expected files with proper modes.
    built = marketplace.build_bridge_council_plugin(out)
    assert len(built["written"]) == 6
    assert built["skipped"] == []

    manifest = json.loads((out / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["$schema"] == marketplace.PLUGIN_SCHEMA
    assert manifest["name"] == "bridge-council"
    assert manifest["displayName"] == "Bridge Council"
    assert manifest["logo"] == "assets/logo.svg"
    assert 1 <= len(manifest["suggestedPrompts"]) <= 3

    mcp_cfg = json.loads((out / "mcp_config.json").read_text(encoding="utf-8"))
    assert mcp_cfg["mcpServers"]["council"] == {
        "command": "bash",
        "args": ["${PLUGIN_ROOT}/bin/bridge-council-server"],
    }
    server_script = out / "bin" / "bridge-council-server"
    assert os.access(server_script, os.X_OK)
    assert stat.S_IMODE(server_script.stat().st_mode) == 0o755

    # Idempotent re-run skips existing files; --force overwrites.
    repeat = marketplace.build_bridge_council_plugin(out)
    assert repeat["written"] == []
    assert len(repeat["skipped"]) == 6

    forced = marketplace.build_bridge_council_plugin(out, force=True)
    assert len(forced["written"]) == 6

    # Symlink directory is rejected.
    sym_dir = tmp_path / "sym-council"
    sym_dir.symlink_to(out, target_is_directory=True)
    with pytest.raises(ValueError, match="Unsafe plugin directory"):
        marketplace.build_bridge_council_plugin(sym_dir)

    # Stdlib validation passes (and also passes agy plugin validate --strict when installed).
    run_agy = shutil.which("agy") is not None
    val = marketplace.validate_plugin_dir(out, run_agy_cli=run_agy)
    assert val["valid"] is True, f"Validation failed: {val}"
    assert val["errors"] == []
    assert val["warnings"] == []
    if run_agy:
        assert val["agy_cli"]["ran"] is True
        assert val["agy_cli"]["returncode"] == 0

    # Secret injection causes stdlib validator to fail closed.
    (out / "README.md").write_text(f"leaked {FAKE_SECRET}\n", encoding="utf-8")
    bad_val = marketplace.validate_plugin_dir(out, run_agy_cli=False)
    assert bad_val["valid"] is False
    assert bad_val["checks"]["no_secrets"] is False
