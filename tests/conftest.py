"""Keep synthetic proxy usage in the current test's temporary directory."""
import sys

import pytest


@pytest.fixture(autouse=True)
def isolated_ledger(tmp_path, monkeypatch):
    from agy_bridge.core import config, ledger

    path = tmp_path / "usage_ledger.jsonl"
    for module in (config, ledger, sys.modules.get("nearai_agy"),
                   sys.modules.get("agy_bridge.core.proxy")):
        if module is not None and hasattr(module, "LEDGER_PATH"):
            monkeypatch.setattr(module, "LEDGER_PATH", path)


@pytest.fixture
def offline_ui_auth(monkeypatch):
    from agy_bridge.workflows import mcp_app

    monkeypatch.setattr(mcp_app, "_resolve_optional_api_key", lambda: "")
    for peer in ("codex", "grok", "claude"):
        monkeypatch.setattr(mcp_app, f"detect_{peer}_auth", lambda **kwargs: {})
