"""Phase 0 tests for cli/main.py '--' passthrough flag boundary grammar (T0.3)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from unittest import mock

from agy_bridge.cli import main as cli_main


def _run_capturing_cmd(tmp_path: Path, agy_args: list[str]):
    profile_path = tmp_path / "frontier.json"
    profile_path.write_text(
        json.dumps({"include": ["acme/model-a"], "tiers": {"pro": "acme/model-a"}}),
        encoding="utf-8",
    )
    catalog = {
        "models": [
            {
                "id": "acme/model-a",
                "context": 128000,
                "max_output": 8192,
                "has_tools": True,
                "is_chat": True,
                "is_ready": True,
                "provider_type": "vllm",
                "prompt_price": 0.000001,
                "completion_price": 0.000002,
            }
        ]
    }
    captured: dict = {}

    class FakeProxy:
        def __init__(self, *args, **kwargs):
            captured["proxy_kwargs"] = kwargs
            self.gateway_url = "http://127.0.0.1:12345/v1"
            self.session_token = "tok"

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_build_target_command(**kwargs):
        captured["build_kwargs"] = kwargs
        return ["agy", *kwargs["passthrough_args"]]

    args = argparse.Namespace(
        profile=str(profile_path),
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
        agy_args=agy_args,
    )

    with (
        mock.patch.object(cli_main, "load_config", return_value={}),
        mock.patch.object(cli_main, "resolve_api_key", return_value="sk-test"),
        mock.patch.object(cli_main, "resolve_target_executable", return_value=("/usr/bin/agy", True)),
        mock.patch.object(cli_main, "load_catalog", return_value=catalog),
        mock.patch.object(cli_main, "resolve_profile_models", return_value=({"models": ["acme/model-a"], "tiers": {}}, "acme/model-a", False, {})),
        mock.patch.object(cli_main, "validate_custom_models_configured", return_value=[]),
        mock.patch.object(cli_main, "build_target_command", side_effect=fake_build_target_command),
        mock.patch.object(cli_main, "GatewayProxy", FakeProxy),
        mock.patch.object(cli_main.subprocess, "call", return_value=0),
    ):
        rc = cli_main.cmd_run(args)
    return rc, captured


def test_run_extracts_bridge_flags_before_double_dash(tmp_path):
    """Bridge flags before '--' are consumed; everything after '--' reaches agy untouched."""
    rc, captured = _run_capturing_cmd(
        tmp_path,
        ["--isolated", "--dlp", "block", "--", "--target", "foo", "--max-spend-usd", "99"],
    )
    assert rc == 0
    assert captured["build_kwargs"]["isolated"] is True
    assert captured["build_kwargs"]["target"] == "cli"
    assert captured["proxy_kwargs"]["dlp_mode"] == "block"
    assert captured["proxy_kwargs"]["spend_fuse"] is None
    assert captured["build_kwargs"]["passthrough_args"] == [
        "--target",
        "foo",
        "--max-spend-usd",
        "99",
    ]


def test_run_without_double_dash_preserves_legacy_extraction(tmp_path):
    """Without '--', Bridge flags are still extracted and agy flags remain."""
    rc, captured = _run_capturing_cmd(tmp_path, ["--isolated", "--print", "hi"])
    assert rc == 0
    assert captured["build_kwargs"]["isolated"] is True
    assert captured["build_kwargs"]["passthrough_args"] == ["--print", "hi"]
