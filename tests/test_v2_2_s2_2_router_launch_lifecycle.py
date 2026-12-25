"""Phase S2.2 unit & lifecycle tests: router build/run dispatch, settings sync, and --max-spend-usd."""
from __future__ import annotations

import json
import os
import sys
from decimal import Decimal
from pathlib import Path
from unittest import mock

import pytest

from agy_bridge.cli import main as cli_main
from agy_bridge.core import config as core_config
from agy_bridge.core import launchers as core_launchers
from agy_bridge.core import proxy as core_proxy
from agy_bridge.core import settings_sync as core_settings_sync
from agy_bridge.core.router import SpendFuse
from agy_bridge.peers import nearai as nearai_peer


def _local_router_profile(
    *,
    ctx: int = 65536,
    max_out: int = 8192,
    max_spend_usd=None,
    include_optional_openai: bool = False,
) -> dict:
    upstreams = {
        "ollama": {
            "preset": "ollama",
            "url": "http://127.0.0.1:11434/v1",
        }
    }
    if include_optional_openai:
        upstreams["openai_opt"] = {
            "preset": "openai",
            "optional": True,
        }
    prof: dict = {
        "schema_version": 1,
        "kind": "router",
        "description": "Local-only router for S2.2 tests",
        "attestation_required": False,
        "upstreams": upstreams,
        "routes": [
            {
                "virtual_model_id": "local/qwen-64k",
                "upstream": "ollama",
                "physical_model_id": "qwen2.5-7b",
                "policy": "local_restricted",
                "tools": True,
                "streaming": True,
                "context_length": ctx,
                "max_output_tokens": max_out,
                "free": True,
            }
        ],
        "tiers": {
            "pro": "local/qwen-64k",
            "flash": "local/qwen-64k",
        },
        "launch": {
            "model": "local/qwen-64k",
        },
    }
    if max_spend_usd is not None:
        prof["max_spend_usd"] = max_spend_usd
    return prof


def _tee_router_profile(*, e2ee: bool = False, attestation_required: bool = False) -> dict:
    return {
        "schema_version": 1,
        "kind": "router",
        "description": "TEE router profile for S2.2 tests",
        "attestation_required": attestation_required,
        "upstreams": {
            "nearai": {"preset": "nearai"},
        },
        "routes": [
            {
                "virtual_model_id": "tee/qwen-27b",
                "upstream": "nearai",
                "physical_model_id": "Qwen/Qwen3.8-27B",
                "policy": "tee_required",
                "e2ee": e2ee,
                "tools": True,
                "streaming": True,
                "context_length": 131072,
                "max_output_tokens": 8192,
                "prompt_price": 0.00000015,
                "completion_price": 0.00000045,
            }
        ],
        "tiers": {"pro": "tee/qwen-27b"},
        "launch": {"model": "tee/qwen-27b"},
    }


def _write_json(path: Path, data: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path


def _fake_catalog() -> dict:
    return {
        "models": [
            {
                "id": "Qwen/Qwen3.8-27B",
                "context": 131072,
                "max_output": 8192,
                "has_tools": True,
                "is_chat": True,
                "is_ready": True,
                "provider_type": "vllm",
                "attestable": True,
                "attestation_supported": True,
                "verifiable": True,
            },
            {
                "id": "openai/gpt-6.3-astra",
                "context": 131072,
                "max_output": 8192,
                "has_tools": True,
                "is_chat": True,
                "is_ready": True,
                "provider_type": "openai",
                "attestable": False,
            },
        ]
    }


def test_config_agy_subcommands_and_is_router_profile():
    assert "usage" in core_config.AGY_SUBCOMMANDS
    assert "conversations" in core_config.AGY_SUBCOMMANDS
    assert core_config.is_router_profile({"kind": "router"}) is True
    assert core_config.is_router_profile({"select": {"tools_only": True}}) is False
    assert core_config.is_router_profile({}) is False
    assert core_config.is_router_profile(None) is False  # type: ignore[arg-type]


def test_proxy_constructor_stores_router_kwargs():
    fuse = SpendFuse(Decimal("2.50"))
    with core_proxy.GatewayProxy(
        "http://127.0.0.1:11434/v1",
        "",
        route_table={"dummy": True},
        spend_fuse=fuse,
        upstream_timeout=42.0,
        session_id="sess-test-123",
    ) as p:
        assert p.route_table == {"dummy": True}
        assert p.spend_fuse is fuse
        assert p.upstream_timeout == 42.0
        assert p.session_id == "sess-test-123"
        assert p.server.route_table == {"dummy": True}
        assert p.server.spend_fuse is fuse
        assert p.server.upstream_timeout == 42.0
        assert p.server.session_id == "sess-test-123"


def test_r13_router_syncs_exact_limits_and_preserves_existing(tmp_path, monkeypatch):
    profile_dir = tmp_path / "profiles"
    settings_path = tmp_path / "settings.json"
    state_path = tmp_path / "jetski_state.pbtxt"
    _write_json(profile_dir / "local-r13.json", _local_router_profile(ctx=65536, max_out=8192))
    _write_json(
        settings_path,
        {
            "customModels": {
                "existing/keep-me": {
                    "modelName": "existing/keep-me",
                    "label": "existing/keep-me",
                    "maxTokens": 32768,
                    "maxOutputTokens": 4096,
                }
            }
        },
    )
    state_path.write_text(
        'custom_models_config: {\n'
        '  custom_models: {\n'
        '    key: "existing/keep-me"\n'
        '    value: {\n'
        '      model_name: "existing/keep-me"\n'
        '      max_tokens: 32768\n'
        '      max_output_tokens: 4096\n'
        '    }\n'
        '  }\n'
        '}\n',
        encoding="utf-8",
    )

    monkeypatch.setattr(cli_main, "PROFILE_DIR", profile_dir)
    monkeypatch.setattr(core_launchers, "PROFILE_DIR", profile_dir)
    monkeypatch.setattr(core_settings_sync, "AGY_SETTINGS_PATH", settings_path)
    monkeypatch.setattr(core_settings_sync, "AGY_STATE_PATH", state_path)
    monkeypatch.setattr(core_launchers, "AGY_SETTINGS_PATH", settings_path)
    monkeypatch.setattr(cli_main, "resolve_target_executable", lambda target: ("/bin/echo", False))
    monkeypatch.setattr(cli_main.subprocess, "call", lambda cmd, env=None: 0)

    rc = cli_main.main(["run", "--offline", "local-r13"])
    assert rc == 0

    settings = json.loads(settings_path.read_text(encoding="utf-8"))
    cm = settings["customModels"]
    assert cm["existing/keep-me"]["maxTokens"] == 32768
    assert cm["existing/keep-me"]["maxOutputTokens"] == 4096
    assert cm["local/qwen-64k"]["maxTokens"] == 65536
    assert cm["local/qwen-64k"]["maxOutputTokens"] == 8192

    pb = state_path.read_text(encoding="utf-8")
    assert 'key: "existing/keep-me"' in pb
    assert 'key: "local/qwen-64k"' in pb
    assert "max_tokens: 65536" in pb
    assert "max_output_tokens: 8192" in pb


@pytest.mark.parametrize(
    "argv",
    [
        ["run", "--offline", "--max-spend-usd", "5", "local-r14"],
        ["run", "--offline", "local-r14", "--max-spend-usd", "5"],
        ["run", "--offline", "local-r14", "--max-spend-usd=5"],
    ],
)
def test_r14_max_spend_usd_all_three_placements(tmp_path, monkeypatch, argv):
    profile_dir = tmp_path / "profiles"
    _write_json(profile_dir / "local-r14.json", _local_router_profile())
    settings_path = tmp_path / "settings.json"
    state_path = tmp_path / "jetski_state.pbtxt"

    captured_proxy_kwargs = {}
    captured_cmd = {}

    class _FakeProxy:
        def __init__(self, *args, **kwargs):
            captured_proxy_kwargs.update(kwargs)
            self.gateway_url = "http://127.0.0.1:40000/v1"
            self.session_token = "tok-test"

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(cli_main, "PROFILE_DIR", profile_dir)
    monkeypatch.setattr(core_settings_sync, "AGY_SETTINGS_PATH", settings_path)
    monkeypatch.setattr(core_settings_sync, "AGY_STATE_PATH", state_path)
    monkeypatch.setattr(cli_main, "GatewayProxy", _FakeProxy)
    monkeypatch.setattr(cli_main, "resolve_target_executable", lambda target: ("/bin/echo", False))
    monkeypatch.setattr(cli_main.subprocess, "call", lambda cmd, env=None: captured_cmd.setdefault("cmd", cmd) and 0)

    rc = cli_main.main(argv)
    assert rc == 0
    assert isinstance(captured_proxy_kwargs.get("spend_fuse"), SpendFuse)
    assert captured_proxy_kwargs["spend_fuse"].max_spend_usd == Decimal("5")
    assert "--max-spend-usd" not in captured_cmd["cmd"]


def test_r14_max_spend_usd_after_double_dash_and_invalid_and_direct(tmp_path, monkeypatch, capsys):
    profile_dir = tmp_path / "profiles"
    _write_json(profile_dir / "local-r14b.json", _local_router_profile())
    settings_path = tmp_path / "settings.json"
    state_path = tmp_path / "jetski_state.pbtxt"

    captured = {}

    class _FakeProxy:
        def __init__(self, *args, **kwargs):
            captured["spend_fuse"] = kwargs.get("spend_fuse")
            self.gateway_url = "http://127.0.0.1:40001/v1"
            self.session_token = "tok-test"

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(cli_main, "PROFILE_DIR", profile_dir)
    monkeypatch.setattr(core_settings_sync, "AGY_SETTINGS_PATH", settings_path)
    monkeypatch.setattr(core_settings_sync, "AGY_STATE_PATH", state_path)
    monkeypatch.setattr(cli_main, "GatewayProxy", _FakeProxy)
    monkeypatch.setattr(cli_main, "resolve_target_executable", lambda target: ("/bin/echo", False))
    monkeypatch.setattr(cli_main.subprocess, "call", lambda cmd, env=None: captured.setdefault("cmd", cmd) and 0)

    # After '--', --max-spend-usd belongs strictly to agy
    rc = cli_main.main(["run", "--offline", "local-r14b", "--", "--max-spend-usd", "99"])
    assert rc == 0
    assert captured["spend_fuse"] is None
    assert "--max-spend-usd" in captured["cmd"]
    assert "99" in captured["cmd"]

    # Invalid values -> exit code 2
    for bad in ("0", "-1", "NaN", "notanumber"):
        rc_bad = cli_main.main(["run", "--offline", "local-r14b", "--max-spend-usd", bad])
        assert rc_bad == 2, f"expected exit 2 for {bad!r}, got {rc_bad}"

    # --direct + --max-spend-usd -> exit code 2
    rc_direct = cli_main.main(["run", "--offline", "--direct", "--max-spend-usd", "5", "local-r14b"])
    assert rc_direct == 2
    assert "--direct" in capsys.readouterr().err


def test_r15_local_only_router_launches_without_near_key_and_scrubs_env(tmp_path, monkeypatch):
    profile_dir = tmp_path / "profiles"
    _write_json(profile_dir / "local-only.json", _local_router_profile(include_optional_openai=True))
    settings_path = tmp_path / "settings.json"
    state_path = tmp_path / "jetski_state.pbtxt"

    monkeypatch.delenv("NEAR_AI_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("NEAR_AI_KEY", "")  # empty
    monkeypatch.setattr(cli_main, "PROFILE_DIR", profile_dir)
    monkeypatch.setattr(core_config, "CONFIG_PATH", tmp_path / "nonexistent" / "config.json")
    monkeypatch.setattr(core_settings_sync, "AGY_SETTINGS_PATH", settings_path)
    monkeypatch.setattr(core_settings_sync, "AGY_STATE_PATH", state_path)
    monkeypatch.setattr(cli_main, "resolve_target_executable", lambda target: ("/bin/echo", False))
    monkeypatch.setattr(
        cli_main,
        "load_catalog",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("load_catalog must not be called for local-only router")),
    )

    child_env = {}
    monkeypatch.setattr(cli_main.subprocess, "call", lambda cmd, env=None: child_env.update(env or {}) or 0)

    # Set sentinel values to verify scrubbing even when optional upstream is skipped
    monkeypatch.setenv("NEAR_AI_KEY", "sk-should-be-scrubbed")
    monkeypatch.setenv("OPENAI_API_KEY", "")

    rc = cli_main.main(["run", "--offline", "local-only"])
    assert rc == 0
    assert "NEAR_AI_KEY" not in child_env
    assert "OPENAI_API_KEY" not in child_env
    assert child_env["AGY_LLM_GATEWAY_WIRE_PROTOCOL"] == "openai"
    assert child_env["AGY_LLM_GATEWAY_MODELS"] == "local/qwen-64k"
    assert child_env["AGY_LLM_GATEWAY_URL"].startswith("http://127.0.0.1:")
    assert child_env["AGY_LLM_GATEWAY_API_KEY"]


def test_r17_legacy_profile_launch_preserves_env_and_behavior(tmp_path, monkeypatch):
    profile_dir = tmp_path / "profiles"
    _write_json(
        profile_dir / "legacy-test.json",
        {
            "description": "Legacy test profile",
            "select": {"tools_only": True},
            "take": {"first": 2},
            "launch": {"model": "openai/gpt-6.3-astra"},
        },
    )
    settings_path = tmp_path / "settings.json"
    state_path = tmp_path / "jetski_state.pbtxt"

    monkeypatch.setenv("NEAR_AI_KEY", "sk-legacy-sentinel")
    monkeypatch.setattr(cli_main, "PROFILE_DIR", profile_dir)
    monkeypatch.setattr(cli_main, "load_config", lambda: {"gateway_url": "https://cloud-api.near.ai/v1", "api_key": "", "model_cap": 32})
    monkeypatch.setattr(cli_main, "load_catalog", lambda *a, **kw: _fake_catalog())
    monkeypatch.setattr(core_settings_sync, "AGY_SETTINGS_PATH", settings_path)
    monkeypatch.setattr(core_settings_sync, "AGY_STATE_PATH", state_path)
    monkeypatch.setattr(cli_main, "resolve_target_executable", lambda target: ("/bin/echo", False))

    captured = {}

    class _FakeProxy:
        def __init__(self, upstream_url, upstream_key, **kwargs):
            captured["upstream_url"] = upstream_url
            captured["upstream_key"] = upstream_key
            captured["route_table"] = kwargs.get("route_table")
            self.gateway_url = "http://127.0.0.1:40002/v1"
            self.session_token = "tok-legacy"

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(cli_main, "GatewayProxy", _FakeProxy)
    monkeypatch.setattr(cli_main.subprocess, "call", lambda cmd, env=None: captured.setdefault("env", env) and 0)

    rc = cli_main.main(["run", "--offline", "legacy-test"])
    assert rc == 0
    assert captured["route_table"] is None
    assert captured["upstream_key"] == "sk-legacy-sentinel"
    assert "NEAR_AI_KEY" not in captured["env"]
    assert "Qwen/Qwen3.8-27B" in captured["env"]["AGY_LLM_GATEWAY_MODELS"]


def test_mixed_build_all_profiles_and_list_profiles(tmp_path, monkeypatch, capsys):
    profile_dir = tmp_path / "profiles"
    out_dir = tmp_path / "bin"
    settings_path = tmp_path / "settings.json"
    state_path = tmp_path / "jetski_state.pbtxt"

    _write_json(
        profile_dir / "legacy-a.json",
        {
            "description": "Legacy A",
            "select": {"tools_only": True},
            "take": {"first": 2},
            "launch": {"model": "Qwen/Qwen3.8-27B"},
        },
    )
    _write_json(profile_dir / "router-b.json", _local_router_profile())

    monkeypatch.setattr(cli_main, "PROFILE_DIR", profile_dir)
    monkeypatch.setattr(core_launchers, "PROFILE_DIR", profile_dir)
    monkeypatch.setattr(core_settings_sync, "AGY_SETTINGS_PATH", settings_path)
    monkeypatch.setattr(core_settings_sync, "AGY_STATE_PATH", state_path)
    monkeypatch.setattr(core_launchers, "AGY_SETTINGS_PATH", settings_path)
    monkeypatch.setattr(cli_main, "load_catalog", lambda *a, **kw: _fake_catalog())

    rc_build = cli_main.main(["build", "--all-profiles", "--offline", "--output-dir", str(out_dir)])
    assert rc_build == 0
    assert (out_dir / "nearai-legacy-a").is_file()
    assert (out_dir / "nearai-router-b").is_file()
    assert os.access(out_dir / "nearai-router-b", os.X_OK)

    rc_list = cli_main.main(["list-profiles"])
    assert rc_list == 0
    out = capsys.readouterr().out
    assert "[router]" in out
    assert "router-b" in out
    assert "legacy-a" in out


def test_pro_exec_rejects_router_profile(tmp_path, monkeypatch):
    profile_dir = tmp_path / "profiles"
    _write_json(profile_dir / "router-x.json", _local_router_profile())
    monkeypatch.setattr(core_launchers, "PROFILE_DIR", profile_dir)

    args = type("Args", (), {"model": None, "profile": "router-x", "tier": None})()
    with pytest.raises(SystemExit) as excinfo:
        nearai_peer._resolve_pro_exec_model(args, {})
    assert excinfo.value.code == 1


def test_router_attestation_and_e2ee_fail_closed(tmp_path, monkeypatch, capsys):
    profile_dir = tmp_path / "profiles"
    _write_json(profile_dir / "att-router.json", _tee_router_profile(attestation_required=True))
    _write_json(profile_dir / "e2ee-router.json", _tee_router_profile(e2ee=True))
    monkeypatch.setenv("NEAR_AI_KEY", "sk-test-tee")
    monkeypatch.setattr(cli_main, "PROFILE_DIR", profile_dir)
    monkeypatch.setattr(cli_main, "load_config", lambda: {"gateway_url": "https://cloud-api.near.ai/v1", "api_key": "", "model_cap": 32})
    monkeypatch.setattr(cli_main, "load_catalog", lambda *a, **kw: _fake_catalog())

    # --allow-unverified is forbidden on attestation_required router profile
    rc_unv = cli_main.main(["run", "--offline", "--allow-unverified", "att-router"])
    assert rc_unv == 1
    assert "--allow-unverified is forbidden" in capsys.readouterr().err

    # Failed attestation check blocks launch
    monkeypatch.setattr(cli_main, "_evaluate_attestation_route", lambda gateway, model: {"failed": ["tdx_quote"]})
    rc_fail = cli_main.main(["run", "--offline", "att-router"])
    assert rc_fail == 1
    assert "failed attestation preflight" in capsys.readouterr().err

    # Missing E2EE SDK blocks launch clearly
    import agy_bridge.attestation.verifiers.e2ee as e2ee_mod
    monkeypatch.setattr(e2ee_mod, "is_e2ee_available", lambda: False)
    rc_e2ee = cli_main.main(["run", "--offline", "e2ee-router"])
    assert rc_e2ee == 1
    assert "nearai-inference-sdk" in capsys.readouterr().err


def test_connect_and_local_model_run_max_spend_usd_dry_run(capsys):
    rc = cli_main.main([
        "connect", "ollama", "--model", "qwen2.5:7b", "--max-spend-usd", "3.5", "--dry-run", "--json"
    ])
    assert rc == 2
    assert "not supported for connect/local-model without a pricing table" in capsys.readouterr().err

    rc_bad = cli_main.main([
        "local-model", "run", "--url", "http://127.0.0.1:8080/v1", "--model", "m", "--max-spend-usd", "0", "--dry-run"
    ])
    assert rc_bad == 2
