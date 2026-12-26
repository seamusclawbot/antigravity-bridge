"""Offline tests for v2.6 Phase 4: runtime-evidence council, Command Center (global), and read-only file viewers."""
from __future__ import annotations

import base64
import hashlib
import json
from html.parser import HTMLParser
from importlib.resources import files
from pathlib import Path
from unittest import mock

import pytest

from agy_bridge.cli import main as cli_main
from agy_bridge.workflows import council, mcp_app as app, mcp_server

pytestmark = pytest.mark.usefixtures("offline_ui_auth")

FAKE_SECRET = "sk-proj-" + ("a" * 24) + "123456"
TEE_PANEL = ["Qwen/Qwen3.8-27B", "deepseek-ai/DeepSeek-V4.1-Flash-1017"]


def _rpc(server: mcp_server.McpServer, method: str, **params):
    return server.handle_request({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})


def _compute_sha256_csp_source(text: str) -> str:
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return f"'sha256-{base64.b64encode(digest).decode('ascii')}'"


def _fake_invoker_factory(captured_prompts: list[str] | None = None, captured_texts: list[str] | None = None):
    def _fake(model, review_text, **kwargs):
        if captured_prompts is not None:
            captured_prompts.append(kwargs.get("system_prompt", ""))
        if captured_texts is not None:
            captured_texts.append(review_text)
        return {
            "model": model,
            "peer": "nearai",
            "ok": True,
            "summary": "Review complete",
            "findings": [
                {
                    "title": "Check timeout handling",
                    "severity": "medium",
                    "location": "worker.py:42",
                    "description": "Timeout path needs regression test.",
                    "recommendation": "Add unit test covering timeout.",
                }
            ],
            "raw_text": "",
            "prompt_tokens": 12,
            "completion_tokens": 18,
            "latency_ms": 7,
            "error": "",
        }

    return _fake


# ---------------------------------------------------------------------------
# T4.1 — Runtime-Evidence Attachment
# ---------------------------------------------------------------------------


def test_council_runtime_evidence_redacts_secrets_and_tags_mode(tmp_path, capsys):
    ev_pytest = tmp_path / "pytest-output.log"
    ev_pytest.write_text(
        f"FAILED tests/test_auth.py::test_login\nOPENAI_API_KEY={FAKE_SECRET}\n",
        encoding="utf-8",
    )
    ev_json = tmp_path / "trace.json"
    ev_json.write_text(json.dumps({"status": 500, "token": FAKE_SECRET}), encoding="utf-8")

    # Explicit kind prefix + inferred kind
    section, manifest = council.collect_runtime_evidence([f"pytest:{ev_pytest}", str(ev_json)])
    assert "## Runtime Evidence (Sanitized)" in section
    assert FAKE_SECRET not in section
    assert FAKE_SECRET not in json.dumps(manifest)
    assert len(manifest) == 2
    assert manifest[0]["kind"] == "pytest"
    assert manifest[0]["label"] == "pytest-output.log"
    assert manifest[0]["dlp_redactions"] >= 1
    assert manifest[0]["truncated"] is False
    assert str(tmp_path) not in manifest[0]["label"]
    assert manifest[1]["kind"] == "json"
    assert manifest[1]["label"] == "trace.json"

    # Symlink rejection
    link = tmp_path / "sym-pytest.log"
    link.symlink_to(ev_pytest)
    with pytest.raises(ValueError, match="symlinked"):
        council.collect_runtime_evidence([str(link)])

    # Unknown kind prefix rejected
    with pytest.raises(ValueError, match="Unknown evidence kind"):
        council.collect_runtime_evidence([f"boguskind:{ev_pytest}"])

    # Per-file byte cap truncation
    big = tmp_path / "big-android-logcat.txt"
    big.write_bytes(b"A" * (council.MAX_EVIDENCE_FILE_BYTES + 2048))
    _, big_manifest = council.collect_runtime_evidence([str(big)])
    assert big_manifest[0]["kind"] == "android"
    assert big_manifest[0]["bytes"] == council.MAX_EVIDENCE_FILE_BYTES
    assert big_manifest[0]["truncated"] is True

    # run_council tags evidence_mode and adds cross-check prompt instruction
    captured_prompts: list[str] = []
    report = council.run_council(
        review_text="## Review Request\nCheck auth timeout\n\n" + section,
        panel=TEE_PANEL,
        runtime_evidence=manifest,
        invoker=_fake_invoker_factory(captured_prompts=captured_prompts),
    )
    assert report["evidence_mode"] == "runtime_evidence_attached"
    assert len(report["runtime_evidence"]) == 2
    assert all("Cross-check" in p for p in captured_prompts)
    md = council.format_council_markdown(report)
    assert "Runtime evidence attached (2 artifact(s))" in md
    assert FAKE_SECRET not in md

    # CLI repeatable --evidence flag on council and diff-review
    with mock.patch.object(council, "run_council", return_value=report) as m_run:
        rc = cli_main.main([
            "council",
            "Investigate failure",
            "--models",
            ",".join(TEE_PANEL),
            "--evidence",
            f"pytest:{ev_pytest}",
            "--evidence",
            str(ev_json),
        ])
    assert rc == 0
    assert len(m_run.call_args.kwargs["runtime_evidence"]) == 2
    assert "Runtime evidence attached (2 artifact(s))" in capsys.readouterr().out

    with (
        mock.patch.object(council, "_run_git_diff", return_value="diff --git a/x b/x\n+pass\n"),
        mock.patch.object(council, "run_council", return_value=report) as m_diff_run,
    ):
        rc_diff = cli_main.main([
            "diff-review",
            "--staged",
            "--models",
            ",".join(TEE_PANEL),
            "--evidence",
            f"chrome-devtools:{ev_json}",
        ])
    assert rc_diff == 0
    assert m_diff_run.call_args.kwargs["runtime_evidence"][0]["kind"] == "chrome-devtools"
    capsys.readouterr()


def test_council_without_evidence_labels_static_review_only():
    captured_prompts: list[str] = []
    report = council.run_council(
        review_text="## Review Request\nStatic design review",
        panel=TEE_PANEL,
        invoker=_fake_invoker_factory(captured_prompts=captured_prompts),
    )
    assert report["evidence_mode"] == "static_review_only"
    assert report["runtime_evidence"] == []
    assert all("Runtime evidence is attached" not in p for p in captured_prompts)
    md = council.format_council_markdown(report)
    assert "Static/document review only — no runtime evidence attached" in md


def test_mcp_council_review_inline_evidence_and_untrusted_guard():
    server = mcp_server.McpServer(enable_ui=True, untrusted_workspace=True)

    # Arbitrary host file keys are rejected
    bad_key = _rpc(
        server,
        "tools/call",
        name="council_review",
        arguments={"text": "hello", "evidence_paths": ["/etc/passwd"]},
    )
    assert bad_key["error"]["code"] == -32602

    # Untrusted workspace still blocks staged/diff_range
    blocked = _rpc(
        server,
        "tools/call",
        name="council_review",
        arguments={"staged": True, "evidence_text": "1 failed"},
    )["result"]
    assert blocked["isError"] is True
    assert "Untrusted workspace" in blocked["content"][0]["text"]

    # Inline evidence_text succeeds even in untrusted workspace, redacting secrets
    captured: dict = {}

    def _mock_run_council(**kwargs):
        captured.update(kwargs)
        return {
            "template": kwargs.get("template", "review"),
            "evidence_mode": "runtime_evidence_attached",
            "runtime_evidence": kwargs.get("runtime_evidence") or [],
            "panel": kwargs["panel"],
            "succeeded": 2,
            "failed": 0,
            "privacy": {"has_non_tee": False, "dlp_mode": "warn", "dlp_hits": 0, "privacy_filter_checked": False},
            "consensus_issues": [],
            "unique_catches": [],
            "members": [],
        }

    with mock.patch.object(mcp_server, "run_council", side_effect=_mock_run_council):
        res = _rpc(
            server,
            "tools/call",
            name="council_review",
            arguments={
                "text": "Investigate login failure",
                "panel": TEE_PANEL,
                "evidence_text": f"pytest FAILED\napi_key={FAKE_SECRET}",
                "evidence_kind": "pytest",
            },
        )["result"]

    assert res["isError"] is False
    assert FAKE_SECRET not in captured["review_text"]
    assert FAKE_SECRET not in json.dumps(res)
    sc = res["structuredContent"]
    assert sc["evidence_mode"] == "runtime_evidence_attached"
    assert len(sc["runtime_evidence"]) == 1
    assert sc["runtime_evidence"][0]["kind"] == "pytest"
    assert sc["runtime_evidence"][0]["dlp_redactions"] >= 1


# ---------------------------------------------------------------------------
# T4.2 — Full-Page Command Center (global) & Custom file Viewer
# ---------------------------------------------------------------------------


def test_command_center_and_file_viewer_gated_by_enable_ui(monkeypatch):
    # Disabled when enable_ui=False
    plain = mcp_server.McpServer(enable_ui=False)
    plain_names = {t["name"] for t in _rpc(plain, "tools/list")["result"]["tools"]}
    assert app.OPEN_COMMAND_CENTER not in plain_names
    assert app.OPEN_FILE_VIEWER not in plain_names
    for name in (app.OPEN_COMMAND_CENTER, app.OPEN_FILE_VIEWER):
        resp = _rpc(plain, "tools/call", name=name, arguments={})
        assert resp["error"]["code"] == -32602
        assert f"Unknown tool: {name}" in resp["error"]["message"]
    assert _rpc(plain, "resources/read", uri=app.COMMAND_CENTER_URI)["error"]["code"] == -32601
    assert _rpc(plain, "resources/read", uri=app.FILE_VIEWER_URI)["error"]["code"] == -32601

    # Enabled when enable_ui=True with exact global/file entrypoints
    monkeypatch.setattr(
        app,
        "load_eval_history",
        lambda: [{"model": "Qwen/Qwen3.8-27B", "provider": "nearai", "task_class": "coding", "pass_rate": 0.9}],
    )
    monkeypatch.setattr(
        app,
        "rank_from_eval_history",
        lambda: [{
            "model": "Qwen/Qwen3.8-27B",
            "provider": "nearai",
            "task_class": "coding",
            "pass_rate": 0.9,
            "cost_per_successful_task_usd": 0.02,
        }],
    )
    m_leases = mock.Mock(return_value={"status": "ok", "active_leases": [{"runtime_id": "rt-1"}]})
    m_sessions = mock.Mock(return_value={"sessions": [{"session_id": "s-1"}, {"session_id": "s-2"}]})
    monkeypatch.setattr(app, "get_colab_lease_status", m_leases)
    monkeypatch.setattr(app, "list_owned_sessions", m_sessions)

    ui_srv = mcp_server.McpServer(enable_ui=True)
    tools = {t["name"]: t for t in _rpc(ui_srv, "tools/list")["result"]["tools"]}
    cc_meta = tools[app.OPEN_COMMAND_CENTER]["_meta"]
    assert cc_meta["ui"]["resourceUri"] == app.COMMAND_CENTER_URI
    assert cc_meta["com.google.antigravity/ui"]["entrypoints"] == [
        {"type": "global", "title": "Bridge Command Center"}
    ]
    fv_meta = tools[app.OPEN_FILE_VIEWER]["_meta"]
    assert fv_meta["ui"]["resourceUri"] == app.FILE_VIEWER_URI
    assert fv_meta["com.google.antigravity/ui"]["entrypoints"] == [
        {
            "type": "file",
            "title": "Bridge Artifact Viewer",
            "extensions": [".agy-profile.json", ".attest.json", ".council.json"],
        }
    ]

    res = _rpc(ui_srv, "tools/call", name=app.OPEN_COMMAND_CENTER, arguments={"section": "evals"})["result"]
    assert res["isError"] is False
    fallback = res["content"][0]["text"]
    assert len(fallback) <= 320
    assert "Command Center opened on evals." in fallback
    sc = res["structuredContent"]
    assert sc["eval_summary"]["total_runs"] == 1
    assert sc["colab_leases"]["active_lease_count"] == 1
    assert sc["colab_leases"]["owned_session_count"] == 2
    assert sc["surface_capabilities"]["can_attach_context"] is False
    assert sc["surface_capabilities"]["can_send_message"] is False
    m_leases.assert_called_once_with(read_only=True)
    m_sessions.assert_called_once_with(read_only=True)


def test_command_center_and_file_viewer_csp_sha256_and_no_innerhtml():
    class Inspector(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.policy = ""
            self.scripts: list[str] = []
            self.styles: list[str] = []
            self._cur: str | None = None
            self._buf: list[str] = []

        def handle_starttag(self, tag, attrs):
            fields = dict(attrs)
            for key in fields:
                assert not key.lower().startswith("on"), f"inline handler disallowed: {key}"
            if tag == "meta" and fields.get("http-equiv", "").lower() == "content-security-policy":
                self.policy = fields.get("content", "")
            if tag == "script":
                assert "src" not in fields, "external script src disallowed"
                self._cur = "script"
                self._buf = []
            elif tag == "style":
                self._cur = "style"
                self._buf = []
            elif tag == "link":
                assert "stylesheet" not in fields.get("rel", "").lower().split()

        def handle_data(self, data):
            if self._cur:
                self._buf.append(data)

        def handle_endtag(self, tag):
            if tag == self._cur:
                content = "".join(self._buf)
                if tag == "script":
                    self.scripts.append(content)
                elif tag == "style":
                    self.styles.append(content)
                self._cur = None
                self._buf = []

    for filename in ("command-center.html", "file-viewer.html"):
        html = files("agy_bridge.resources").joinpath(filename).read_text(encoding="utf-8")
        ins = Inspector()
        ins.feed(html)
        ins.close()

        directives = {
            part.strip().split()[0]: part.strip().split()[1:]
            for part in ins.policy.split(";")
            if part.strip()
        }
        assert directives.get("default-src") == ["'none'"]
        assert "'unsafe-inline'" not in ins.policy
        assert len(ins.scripts) == 1
        assert len(ins.styles) == 1
        assert directives.get("script-src") == [_compute_sha256_csp_source(ins.scripts[0])]
        assert directives.get("style-src") == [_compute_sha256_csp_source(ins.styles[0])]

        for forbidden in (
            "innerHTML",
            "eval(",
            "updateModelContext",
            "ui/update-model-context",
            "sendMessage",
            "ui/message",
        ):
            assert forbidden not in html, f"{filename} contains forbidden token {forbidden!r}"


def test_file_viewer_validates_extension_symlink_untrusted_and_redacts_secrets(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    server = mcp_server.McpServer(enable_ui=True, untrusted_workspace=False)

    # .agy-profile.json summary (slot count + 32 cap)
    prof = tmp_path / "team.agy-profile.json"
    prof.write_text(json.dumps({"models": [f"m-{i}" for i in range(33)], "note": FAKE_SECRET}), encoding="utf-8")
    r_prof = _rpc(server, "tools/call", name=app.OPEN_FILE_VIEWER, arguments={"path": str(prof)})["result"]
    assert r_prof["isError"] is False
    assert r_prof["structuredContent"]["summary"] == {"slot_count": 33, "slot_limit": 32, "slot_limit_ok": False}
    assert r_prof["structuredContent"]["redacted"] is True
    assert FAKE_SECRET not in json.dumps(r_prof)

    # .attest.json summary (overall banner)
    att = tmp_path / "gw.attest.json"
    att.write_text(
        json.dumps({"verification_summary": {"overall": "unverified"}, "api_key": FAKE_SECRET}),
        encoding="utf-8",
    )
    r_att = _rpc(server, "tools/call", name=app.OPEN_FILE_VIEWER, arguments={"path": str(att)})["result"]
    assert r_att["isError"] is False
    assert r_att["structuredContent"]["summary"] == {"overall": "unverified"}
    assert FAKE_SECRET not in json.dumps(r_att)

    # .council.json summary (evidence_mode + counts)
    cfile = tmp_path / "review.council.json"
    cfile.write_text(
        json.dumps({
            "evidence_mode": "runtime_evidence_attached",
            "runtime_evidence": [{"kind": "pytest", "label": "out.log"}],
            "consensus_issues": [{"title": f"leak {FAKE_SECRET}"}],
            "unique_catches": [{"title": "a"}, {"title": "b"}],
        }),
        encoding="utf-8",
    )
    r_c = _rpc(server, "tools/call", name=app.OPEN_FILE_VIEWER, arguments={"path": str(cfile)})["result"]
    assert r_c["isError"] is False
    assert r_c["structuredContent"]["summary"] == {
        "evidence_mode": "runtime_evidence_attached",
        "consensus": 1,
        "unique": 2,
    }
    assert FAKE_SECRET not in json.dumps(r_c)

    # Reject disallowed extension
    bad_ext = tmp_path / "notes.json"
    bad_ext.write_text("{}", encoding="utf-8")
    r_bad = _rpc(server, "tools/call", name=app.OPEN_FILE_VIEWER, arguments={"path": str(bad_ext)})["result"]
    assert r_bad["isError"] is True
    assert "Unsupported file extension" in r_bad["content"][0]["text"]

    # Reject symlink
    sym = tmp_path / "link.attest.json"
    sym.symlink_to(att)
    r_sym = _rpc(server, "tools/call", name=app.OPEN_FILE_VIEWER, arguments={"path": str(sym)})["result"]
    assert r_sym["isError"] is True
    assert "symlink" in r_sym["content"][0]["text"].lower()

    # Reject oversized file (> 2 MiB)
    huge = tmp_path / "huge.council.json"
    huge.write_bytes(b" " * (app.MAX_VIEWER_FILE_BYTES + 16))
    r_huge = _rpc(server, "tools/call", name=app.OPEN_FILE_VIEWER, arguments={"path": str(huge)})["result"]
    assert r_huge["isError"] is True
    assert "2 MiB" in r_huge["content"][0]["text"]

    # Untrusted workspace rejects file outside cwd
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.chdir(ws)
    untrusted_srv = mcp_server.McpServer(enable_ui=True, untrusted_workspace=True)
    r_out = _rpc(untrusted_srv, "tools/call", name=app.OPEN_FILE_VIEWER, arguments={"path": str(att)})["result"]
    assert r_out["isError"] is True
    assert "outside workspace" in r_out["content"][0]["text"].lower()
