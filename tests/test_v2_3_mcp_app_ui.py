"""Offline contracts for the assistant side pane."""
import json
import os
import shlex
import sys
from argparse import Namespace
from html.parser import HTMLParser
from importlib.resources import files
from unittest.mock import Mock

import pytest

from agy_bridge.cli import main as cli
from agy_bridge.core import readiness, ui_state
from agy_bridge.peers import ui_plugin
from agy_bridge.workflows import mcp_app as app, mcp_server

SECRET = "sk" + "-" + "sample" * 6
BASE = {"tee_attestation_preflight", "privacy_filter", "council_review"}
SWARM = {"quota_status", "semantic_search"}
PANE = {"ui_team_state", "ui_team_validate", "ui_team_save", "ui_usage_summary",
        "ui_quota_refresh", "ui_readiness", "ui_attestation_check"}
OPEN = "open_agy_bridge_assistant"
URI = "ui://agy-bridge/assistant.html"
MIME = "text/html;profile=mcp-app"


def test_atomic_replace_and_conflict(tmp_path):
    path = tmp_path / "state"
    save = ui_state.save_ui_mode_default
    initial = ui_state.load_ui_state(path)
    values = initial["defaults"]["swarm"]
    first = save("swarm", values, path=path, expected_revision=0)
    with path.open() as old:
        second = save("swarm", dict(values, panel=["local:a"]), path=path, expected_revision=1)
        assert json.load(old) == first
    assert second["revision"] == 2
    assert second["defaults"]["council"] == initial["defaults"]["council"]
    with pytest.raises(ui_state.UiStateConflictError):
        save("swarm", values, path=path, expected_revision=1)
    assert ui_state.load_ui_state(path) == second


@pytest.mark.parametrize("mode,changes", [
    ("other", {}), ("swarm", {"extra": True}), ("swarm", {"dlp_mode": "unknown"}),
    ("swarm", {"panel": ["../x"]}), ("swarm", {"panel": [SECRET]}),
    ("swarm", {"preset": SECRET}), ("swarm", {"tee_only": 1}),
    *(("swarm", {"budget_target_usd": n}) for n in
      (float("nan"), float("inf"), -1, True, False)),
])
def test_reject_preferences(tmp_path, mode, changes):
    path = tmp_path / "state"
    values = ui_state.load_ui_state(path)["defaults"]["swarm"]
    with pytest.raises(ValueError):
        ui_state.save_ui_mode_default(mode, {**values, **changes}, path=path)
    assert not path.exists()


def test_corrupt_schema_preserved(tmp_path):
    path = tmp_path / "state"
    raw = json.dumps(dict(ui_state.DEFAULT_UI_STATE, unexpected=SECRET))
    path.write_text(raw)
    state = ui_state.load_ui_state(path)
    assert state["corrupt"] and state["error"] and SECRET not in json.dumps(state)
    with pytest.raises(ValueError, match="invalid UI state"):
        ui_state.save_ui_mode_default("swarm", state["defaults"]["swarm"], path=path)
    assert path.read_text() == raw


def test_doctor_parity_and_lightweight_checks(tmp_path, monkeypatch, capsys):
    for module in (cli, readiness):
        monkeypatch.setattr(module, "LAUNCHER_DIR", tmp_path)
    monkeypatch.setattr(cli, "load_config", lambda: {})
    monkeypatch.setattr(readiness, "PRO_PLUGIN_GLOBAL_DIR", tmp_path)
    monkeypatch.setattr(readiness.shutil, "which", lambda name: None)
    quota = Mock(return_value={"offline": True})
    leases = Mock(return_value={"status": "ok"})
    monkeypatch.setattr(readiness, "collect_quota_snapshot", quota)
    monkeypatch.setattr(readiness.colab_hf, "get_colab_lease_status", leases)
    monkeypatch.setattr("subprocess.Popen", lambda *a, **kw: pytest.fail("unexpected subprocess"))
    report = readiness.collect_swarm_readiness(offline=True)
    assert capsys.readouterr().out == ""
    assert cli._run_doctor_swarm(Namespace(json_out=True, offline=True)) == int(not report["ready"])
    assert json.loads(capsys.readouterr().out) == report
    quota.reset_mock()
    leases.reset_mock()
    light = readiness.collect_swarm_readiness(include_quota=False, include_colab_leases=False)
    assert capsys.readouterr().out == ""
    assert light["checks"] == {k: v for k, v in report["checks"].items()
                               if k not in ("quota", "colab_leases")}
    quota.assert_not_called()
    leases.assert_not_called()


def rpc(server, method, **params):
    return server.handle_request(dict(jsonrpc="2.0", id=1, method=method, params=params))


@pytest.mark.parametrize("ui", [False, True])
@pytest.mark.parametrize("swarm", [False, True])
def test_protocol_surface(ui, swarm):
    server = mcp_server.McpServer(enable_ui=ui, enable_swarm_tools=swarm)
    caps = rpc(server, "initialize")["result"]["capabilities"]
    assert ("resources" in caps) is ui
    tools = rpc(server, "tools/list")["result"]["tools"]
    indexed = {t["name"]: t for t in tools}
    expected = BASE | (SWARM if swarm else set()) | (PANE | {OPEN} if ui else set())
    assert len(tools) == len(expected)
    assert set(indexed) == set(server.tool_handlers) == expected
    listing = rpc(server, "resources/list")
    read = rpc(server, "resources/read", uri=URI)
    if not ui:
        assert listing["error"]["code"] == read["error"]["code"] == -32601
        return
    resource, = listing["result"]["resources"]
    assert (resource["uri"], resource["mimeType"]) == (URI, MIME)
    content, = read["result"]["contents"]
    assert (content["uri"], content["mimeType"]) == (URI, MIME)
    assert 0 < len(content["text"].encode()) < 10 * 1024**2
    assert rpc(server, "resources/read", uri=URI + ".bad")["error"]["code"] == -32602
    meta = indexed[OPEN]["_meta"]
    assert meta["ui"]["resourceUri"] == URI
    entry, = meta["com.google.antigravity/ui"]["entrypoints"]
    assert entry["type"] == "aux_pane" and entry["hideFloatingComposer"] is True
    for name in PANE:
        assert indexed[name]["_meta"]["ui"]["visibility"] == ["app"]


@pytest.fixture
def call(monkeypatch, tmp_path):
    monkeypatch.setattr(ui_state, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(app, "_load_offline_catalog", lambda: {
        "models": [{"id": "private", "provider": SECRET}, {"id": SECRET}]})
    monkeypatch.setattr(app, "is_model_tee", lambda mid, catalog: mid == "private")
    server = mcp_server.McpServer(enable_ui=True, enable_swarm_tools=False)

    def invoke(name, *, failed=False, **args):
        response = rpc(server, "tools/call", name=name, arguments=args)
        assert SECRET not in json.dumps(response)
        result = response["result"]
        assert result["isError"] is failed
        return result["structuredContent"]

    return invoke


@pytest.mark.parametrize("mode,panel,tee,valid", [
    *(("council", list("abcde"[:n]), False, 2 <= n <= 4) for n in range(1, 6)),
    ("swarm", [], False, False), ("swarm", ["a", "A"], False, False),
    ("swarm", ["local:a"], False, True), ("swarm", ["private"], True, True),
    ("swarm", ["private", "a"], True, False), ("council", ["a", "b"], True, False),
])
def test_team_policy(call, mode, panel, tee, valid):
    data = call("ui_team_validate", mode=mode, panel=panel, tee_only=tee, budget_target_usd=3)
    assert data["valid"] is valid
    assert bool(data["errors"]) is not valid
    assert "advisory" in data["enforcement_note"].lower()
    if valid:
        assert data["attachment"]["budget_target_usd"] == 3
    else:
        assert data["attachment"] is None


def test_save_validates_before_writing(call):
    args = dict(mode="swarm", expected_revision=0)
    assert call("ui_team_save", failed=True, panel=[], **args)["errors"]
    assert not ui_state.ui_state_path().exists()
    assert call("ui_team_save", panel=["private"], **args)["revision"] == 1
    assert call("ui_team_save", failed=True, panel=["other"], **args)["conflict"]
    state = call("ui_team_state")
    assert state["revision"] == 1 and state["defaults"]["swarm"]["panel"] == ["private"]
    model = next(m for m in state["models"] if m["id"] == "private")
    assert model["provider"] is None and model["tee_eligible"] is True


def test_readiness_eligibility_is_not_attestation(call, monkeypatch):
    collect = Mock(return_value={"checks": {
        "peers": {"nearai": {"plugin_dir": SECRET}},
        "custom_models_sync": {"missing_models": [SECRET]}}})
    monkeypatch.setattr(app, "collect_swarm_readiness", collect)
    data = call("ui_readiness", panel=["private", "local:a"])
    collect.assert_called_once_with(offline=True, include_quota=False, include_colab_leases=False)
    assert data["selected_count"] == 2 and data["tee_eligible_count"] == 1
    assert data["attestation_status"] == "unchecked"


@pytest.mark.parametrize("window,group,target", [("24h", "peer", None), ("7d", "model", 5)])
def test_usage(call, monkeypatch, window, group, target):
    load = Mock(return_value=[
        dict(model=model, peer="codex", cost_usd=cost, prompt_tokens=3, completion_tokens=2,
             estimated_savings_usd=0.25, prompt=SECRET)
        for model, cost in [("a", 1), ("b", 2)]])
    monkeypatch.setattr(app, "load_ledger_entries", load)
    monkeypatch.setattr(app, "get_ledger_health", lambda: dict(path=SECRET, valid_entries=2))
    data = call("ui_usage_summary", window=window, group_by=group, budget_target_usd=target)
    load.assert_called_once_with(since=window)
    assert (data["calls"], data["tokens"], data["spend_usd"]) == (2, 10, 3)
    assert data["estimated_savings_usd"] == 0.5
    assert data["peer_labels"]["local"] == "Local / Self-hosted ($0)"
    assert "Provider quota" in data["usage_scope_note"]
    assert data["remaining_usd"] == (None if target is None else 2)
    costs = {k: v["cost_usd"] for k, v in data["groups"].items()}
    assert costs == ({"codex": 3} if group == "peer" else {"a": 1, "b": 2})


def test_quota_without_swarm(call, monkeypatch):
    collect = Mock(return_value={
        "antigravity": {"groups": [{"name": SECRET, "buckets": [{"remaining_fraction": None}]}]},
        "colab": {"status": "unavailable", "balance_cu": None},
        "grok": {"status": "unsupported", "summary": SECRET},
        "local_endpoints": [{"name": SECRET, "models_count": None}]})
    monkeypatch.setattr(app, "collect_quota_snapshot", collect)
    data = call("ui_quota_refresh", check_local=True, timeout=4)
    collect.assert_called_once_with(include_local=True, timeout=4)
    assert data["antigravity"]["groups"][0]["buckets"][0]["remaining_fraction"] is None
    assert data["colab"] == {"status": "unavailable", "balance_cu": None}
    assert data["grok"] == {"status": "unsupported", "percentages": None}
    assert data["local_endpoints"][0]["models_count"] is None


def test_attestation_trust_boundary(call, monkeypatch):
    gateway = "https://trusted.example/v1"
    monkeypatch.setattr(mcp_server, "load_config", lambda: {"gateway_url": gateway})
    collect = Mock(return_value={"validation": {"valid": True}, "raw": SECRET,
                                 "verification_summary": {"overall": "verified", "detail": SECRET}})
    monkeypatch.setattr(app, "collect_evidence", collect)
    call("ui_attestation_check", gateway="https://trusted.example.evil.invalid/v1", failed=True)
    collect.assert_not_called()
    data = call("ui_attestation_check", gateway=gateway, model="private")
    assert data["ok"] is True
    assert data["verification_summary"]["overall"] == "unverified"
    assert collect.call_args.kwargs["gateway"] == gateway


def test_plugin_files_and_removal_preview(tmp_path):
    root = tmp_path / "plugin"
    preview = ui_plugin.install_ui_plugin(root, dry_run=True)
    assert not root.exists()
    assert ui_plugin.install_ui_plugin(root)["written"] == preview["written"]
    manifest = json.loads((root / "plugin.json").read_text())
    assert manifest["name"] == "agy-bridge-ui" and manifest["version"]
    config = json.loads((root / "mcp_config.json").read_text())
    assert config["mcpServers"]["assistant"] == {
        "command": "bash", "args": ["${PLUGIN_ROOT}/bin/agy-bridge-ui-server"]}
    wrapper = root / "bin/agy-bridge-ui-server"
    assert os.access(wrapper, os.X_OK)
    python = shlex.quote(os.path.abspath(sys.executable))
    assert wrapper.read_text().splitlines() == [
        "#!/usr/bin/env bash", f'exec {python} -m agy_bridge.cli.main mcp-serve --enable-ui "$@"']
    ui_plugin.uninstall_ui_plugin(root, dry_run=True)
    assert ui_plugin.get_ui_plugin_status(root)["installed"]
    ui_plugin.uninstall_ui_plugin(root)
    assert not ui_plugin.get_ui_plugin_status(root)["installed"]


def test_self_contained_packaged_html():
    resource = files("agy_bridge.resources").joinpath("assistant.html")
    assert resource.is_file()
    html = resource.read_bytes()
    assert 0 < len(html) < 10 * 1024**2

    class Inspector(HTMLParser):
        policy = ""

        def handle_starttag(self, tag, attrs):
            fields = dict(attrs)
            if tag == "script":
                assert "src" not in fields
            if tag == "link":
                assert "stylesheet" not in fields.get("rel", "").lower().split()
            if tag == "meta" and fields.get("http-equiv", "").lower() == "content-security-policy":
                self.policy = fields["content"]

    parser = Inspector()
    parser.feed(html.decode())
    parser.close()
    assert "default-src 'none'" in [s.strip() for s in parser.policy.split(";")]


pytestmark = pytest.mark.usefixtures("offline_ui_auth")


def test_ledger_isolated(tmp_path, monkeypatch):
    from agy_bridge.core import ledger

    assert ledger.LEDGER_PATH == tmp_path / "usage_ledger.jsonl"
    monkeypatch.setattr(ledger, "load_config", lambda: {})
    monkeypatch.setattr(ledger, "load_catalog", lambda *a, **kw: {"models": []})
    ledger.record_ledger_entry("phys-test", 1, 2)
    assert json.loads(ledger.LEDGER_PATH.read_text())["model"] == "phys-test"


def test_team_sources(call, monkeypatch):
    monkeypatch.setenv("NEARAI_API_KEY", SECRET)
    monkeypatch.setattr(app, "_resolve_optional_api_key", lambda: os.environ["NEARAI_API_KEY"])
    path = "/home/" + "example/session"
    monkeypatch.setattr(app, "detect_codex_auth", Mock(return_value={
        "oauth_cli": {"authenticated": True, "session_paths": [path]},
        "api_key": {"present": True, "value": SECRET}}))
    monkeypatch.setattr(app, "detect_grok_auth", Mock(return_value={"api_key": {"present": True}}))
    monkeypatch.setattr(app, "detect_claude_auth", Mock(side_effect=SystemExit(1)))
    monkeypatch.setattr(app, "_load_offline_catalog", lambda: {"models": [
        {"id": "private"}, {"id": "cloud", "provider": path}, {"id": "local:default"}]})
    data = call("ui_team_state")
    assert path not in json.dumps(data)
    assert not app.scan_text_for_secrets(json.dumps([data["sources"], data["models"]]))
    assert "advisory" in data["mode_descriptions"]["swarm"]
    assert "2–4" in data["mode_descriptions"]["council"]
    sources = {s["id"]: s for s in data["sources"]}
    assert sources["codex"]["auth_label"] == "OAuth login"
    assert sources["grok"]["auth_label"] == "Key set"
    assert sources["claude"]["auth_ready"] is False
    models = {m["id"]: m for m in data["models"]}
    assert models["private"]["host_label"] == "NEAR AI · TEE-hosted"
    assert models["private"]["auth_ready"] and models["private"]["auth_label"] == "Key set"
    assert models["cloud"]["host_label"] == "NEAR AI · Cloud proxy"
    assert models["local:default"]["council_eligible"]
    assert not models["local:self-hosted"]["council_eligible"]
    codex = models["codex:gpt-6.3-astra"]
    assert codex["host_label"] == "Codex · Subscription" and not codex["council_eligible"]
    assert call("ui_team_state", search="Codex · Sub")["models"] == [codex]


def test_peer_policy(call):
    panel = ["private", "codex:gpt-6.3-astra"]
    council = call("ui_team_validate", mode="council", panel=panel)
    assert not council["valid"] and any("Swarm/skill-only" in e for e in council["errors"])
    swarm = call("ui_team_validate", mode="swarm", panel=panel)
    assert swarm["valid"] and any("Codex" in w and "Not configured" in w for w in swarm["warnings"])
    assert swarm["trust_summary"]["tee_hosted_count"] == 1


def test_peer_ids():
    for mid in [*app.ROUTES, "local:default", "local:qwen2.5-coder"]:
        assert ui_state.valid_id(mid)
    for mid in ("local:", "codex:a..b", "local:a//b", "grok:a b", "claude:a\n", "local:" + SECRET):
        assert not ui_state.valid_id(mid)
