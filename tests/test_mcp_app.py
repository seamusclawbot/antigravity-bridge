import json
from unittest.mock import Mock

import pytest

from agy_bridge.core import ui_state
from agy_bridge.peers import ui_plugin
from agy_bridge.workflows import mcp_app as app
from agy_bridge.workflows.mcp_server import McpServer


def request(server, method, **params):
    return server.handle_request(dict(jsonrpc="2.0", id=1, method=method, params=params))


def test_resources_and_gates(tmp_path):
    path = tmp_path / "pane.html"
    path.write_text("<main>test</main>")
    for ui, swarm, size in [(False, False, 3), (False, True, 5), (True, False, 13), (True, True, 15)]:
        server = McpServer(enable_ui=ui, enable_swarm_tools=swarm, ui_html_path=str(path))
        tools = request(server, "tools/list")["result"]["tools"]
        assert len(tools) == size
        assert sum(t.get("_meta") == app.UI_APP_TOOL_META for t in tools) == 7 * ui
        assert ("resources" in request(server, "initialize")["result"]["capabilities"]) == ui
        read = request(server, "resources/read", uri=app.UI_RESOURCE_URI)
        if ui:
            assert read["result"]["contents"][0]["text"] == path.read_text()
            assert request(server, "resources/read")["error"]["code"] == -32602
        else:
            assert read["error"]["code"] == -32601
    path.write_text("")
    assert request(server, "resources/read", uri=app.UI_RESOURCE_URI)["error"]["code"] == -32603


def test_local_open_and_save(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ui_state, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(app, "_load_offline_catalog", lambda: {"models": []})
    monkeypatch.setattr(app, "load_ledger_entries", lambda since: [])
    monkeypatch.setattr(app, "get_ledger_health", lambda: {})
    monkeypatch.setattr("agy_bridge.core.readiness.LAUNCHER_DIR", tmp_path)
    probe = Mock(side_effect=AssertionError)
    monkeypatch.setattr(app, "collect_quota_snapshot", probe)
    monkeypatch.setattr(app, "collect_evidence", probe)
    monkeypatch.setattr("subprocess.Popen", probe)
    server = McpServer(enable_ui=True)

    def call(name, **args):
        return request(server, "tools/call", name=name, arguments=args)["result"]

    opened = call(app.OPEN)["structuredContent"]
    assert opened["readiness"]["attestation_status"] == "unchecked"
    assert opened["usage"]["remaining_usd"] is None
    assert not call("ui_team_save", mode="council", expected_revision=0)["isError"]
    assert call("ui_team_save", mode="council", expected_revision=0)["structuredContent"]["conflict"]
    assert call("ui_team_save", mode="swarm", panel=["local:x"], tee_only=True, expected_revision=1)["isError"]
    assert ui_state.load_ui_state()["revision"] == 1
    assert capsys.readouterr().out == ""
    probe.assert_not_called()


@pytest.mark.parametrize("budget", [True, -1, float("nan"), float("inf")])
def test_invalid_and_corrupt_state(tmp_path, budget):
    path = tmp_path / "state"
    values = ui_state.DEFAULT_UI_STATE["defaults"]["swarm"]
    with pytest.raises(ValueError):
        ui_state.save_ui_mode_default("swarm", dict(values, budget_target_usd=budget), path=path)
    path.write_text("{")
    assert ui_state.load_ui_state(path)["corrupt"]
    with pytest.raises(ValueError):
        ui_state.save_ui_mode_default("swarm", values, path=path)
    assert path.read_text() == "{"


def test_manual_probes(monkeypatch):
    quota = Mock(return_value={"grok": {"status": "unsupported", "summary": "private"}})
    monkeypatch.setattr(app, "collect_quota_snapshot", quota)
    result = app.UI_HANDLERS["ui_quota_refresh"]({"timeout": 200})
    assert result["structuredContent"]["grok"] == {"status": "unsupported", "percentages": None}
    quota.assert_called_once_with(timeout=15, include_local=False)
    evidence = Mock()
    monkeypatch.setattr(app, "collect_evidence", evidence)
    monkeypatch.setattr("agy_bridge.workflows.mcp_server.load_config", lambda: {})
    assert app.UI_HANDLERS["ui_attestation_check"]({"gateway": "https://example.org"})["isError"]
    evidence.assert_not_called()


def test_plugin(tmp_path):
    root = tmp_path / "plugin"
    ui_plugin.install_ui_plugin(root, dry_run=True)
    assert not root.exists()
    ui_plugin.install_ui_plugin(root)
    assert ui_plugin.get_ui_plugin_status(root)["installed"]
    assert (root / ui_plugin.SERVER).stat().st_mode & 0o777 == 0o755
    config = json.loads((root / "mcp_config.json").read_text())
    assert config["mcpServers"]["assistant"]["args"] == ["${PLUGIN_ROOT}/bin/agy-bridge-ui-server"]
    ui_plugin.uninstall_ui_plugin(root)
    assert not root.exists()


pytestmark = pytest.mark.usefixtures("offline_ui_auth")
