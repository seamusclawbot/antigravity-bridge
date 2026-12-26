"""Offline unit tests for v2.7 Phase 1: compat snapshots (export/check/diff) and integrity."""
from __future__ import annotations

import json
import os
import stat
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import pytest

from agy_bridge.cli import main as cli_main
from agy_bridge.core import compat


def test_compat_bundled_snapshot_loads_and_verifies_integrity():
    snap = compat.load_compat_snapshot()
    assert snap["schema_version"] == compat.COMPAT_SCHEMA_VERSION
    assert snap["models"]
    assert compat.verify_compat_snapshot_integrity(snap) is True
    raw_text = json.dumps(snap)
    compat._assert_sanitized_snapshot(raw_text)


def test_compat_export_sanitizes_probe_and_silicon_strips_paths_and_errors(tmp_path):
    probe_cache = {
        "Qwen/Qwen3.8-27B": {
            "ok": True,
            "code": 200,
            "at": 1798156800,
            "verdict": True,
            "tool_call_ok": True,
            "streaming_ok": True,
            "error": "ignored raw error detail",
            "gateway": "https://internal.example.invalid/v1",
        },
        "anthropic/claude-sonnet-5-5": {
            "ok": True,
            "code": 200,
            "at": 1798156800,
            "strip_effort": True,
            "tool_call_ok": False,
        },
    }
    accel_info = {
        "platform": "darwin",
        "machine": "arm64",
        "cpu_count": 12,
        "binaries": {"ollama": "/opt/homebrew/bin/ollama", "litert-lm": None},
        "accelerators": [
            {"id": "apple-ane", "name": "Apple ANE / Metal", "detected": True, "runtime_hint": "MLX"},
            {"id": "nvidia-rtx-16", "name": "NVIDIA", "detected": False, "runtime_hint": "CUDA"},
        ],
        "recommended_targets": ["apple-silicon", "apple-ane"],
    }

    snap = compat.build_compat_snapshot(
        probe_cache,
        agy_version="1.6.4",
        include_silicon=True,
        accel_info=accel_info,
        captured_at_utc="2026-12-25T00:00:00Z",
    )
    assert compat.verify_compat_snapshot_integrity(snap) is True
    assert snap["hardware"]["hardware_class"] == "apple-arm64"
    assert "binaries" not in snap["hardware"]
    dumped = json.dumps(snap)
    assert "/opt/homebrew/bin/ollama" not in dumped
    assert "internal.example.invalid" not in dumped
    assert "ignored raw error detail" not in dumped

    out = compat.save_compat_snapshot(snap, tmp_path / "compat.json")
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    loaded = compat.load_compat_snapshot(out)
    assert loaded == snap


def test_compat_export_fails_closed_on_secret_or_email_or_home_path():
    # Build synthetic values dynamically so repository secret/path hygiene scans stay clean.
    fake_secret = "sk-" + "proj-" + "0123456789abcdefghij"
    fake_home = "/Us" + "ers/alice/secret.txt"
    fake_email = "alice" + "@" + "example.com"

    with pytest.raises(ValueError, match="secret"):
        compat._assert_sanitized_snapshot(json.dumps({"note": fake_secret}))
    with pytest.raises(ValueError, match="home path"):
        compat._assert_sanitized_snapshot(json.dumps({"note": fake_home}))
    with pytest.raises(ValueError, match="email"):
        compat._assert_sanitized_snapshot(json.dumps({"note": fake_email}))

    with pytest.raises(ValueError, match="secret"):
        compat.build_compat_snapshot(
            {fake_secret: {"ok": True, "code": 200}},
            agy_version="1.6.4",
            captured_at_utc="2026-12-25T00:00:00Z",
        )


def test_compat_check_flags_stale_version_mismatch_and_expired_snapshot():
    snap = compat.build_compat_snapshot(
        {"Qwen/Qwen3.8-27B": {"ok": True, "code": 200, "tool_call_ok": True}},
        agy_version="1.6.4",
        captured_at_utc="2026-11-01T00:00:00Z",
    )

    mismatch = compat.check_compat_snapshot(
        snap,
        current_agy_version="1.7.0",
        now_utc=datetime(2026, 11, 5, tzinfo=timezone.utc),
    )
    assert mismatch["freshness"] == "stale_version_mismatch"
    assert mismatch["warning"] == "stale / unverified on current version"

    unknown = compat.check_compat_snapshot(
        snap,
        current_agy_version="unknown",
        now_utc=datetime(2026, 11, 5, tzinfo=timezone.utc),
    )
    assert unknown["freshness"] == "stale_version_mismatch"

    expired = compat.check_compat_snapshot(
        snap,
        current_agy_version="1.6.4",
        max_age_days=30,
        now_utc=datetime(2026, 12, 25, tzinfo=timezone.utc),
    )
    assert expired["freshness"] == "stale_expired"
    assert "30 days" in (expired["warning"] or "")

    current = compat.check_compat_snapshot(
        snap,
        current_agy_version="1.6.4",
        max_age_days=30,
        now_utc=datetime(2026, 11, 10, tzinfo=timezone.utc),
    )
    assert current["freshness"] == "current"
    assert current["warning"] is None


def test_compat_check_detects_tampered_hash_and_local_regression_strict_exit_2(tmp_path):
    snap = compat.build_compat_snapshot(
        {"Qwen/Qwen3.8-27B": {"ok": True, "code": 200, "tool_call_ok": True}},
        agy_version="1.6.4",
        captured_at_utc="2026-12-25T00:00:00Z",
    )
    snap_path = compat.save_compat_snapshot(snap, tmp_path / "good.json")

    tampered = json.loads(snap_path.read_text(encoding="utf-8"))
    tampered["models"][0]["verdict"] = "incompatible"
    tampered_path = tmp_path / "tampered.json"
    tampered_path.write_text(json.dumps(tampered), encoding="utf-8")

    rep_tampered = compat.check_compat_snapshot(tampered, current_agy_version="1.6.4")
    assert rep_tampered["integrity_ok"] is False

    rc_tampered = cli_main.main(
        ["compat", "check", "--snapshot", str(tampered_path), "--agy-version", "1.6.4", "--no-local-probe", "--strict"]
    )
    assert rc_tampered == 2

    local_cache = {"Qwen/Qwen3.8-27B": {"ok": False, "verdict": True, "code": 400}}
    rep_reg = compat.check_compat_snapshot(
        snap,
        current_agy_version="1.6.4",
        local_probe_cache=local_cache,
        now_utc=datetime(2026, 12, 25, tzinfo=timezone.utc),
    )
    assert rep_reg["integrity_ok"] is True
    assert rep_reg["local_regressions"] == ["Qwen/Qwen3.8-27B"]
    assert rep_reg["models"][0]["verification_source"] == "local_regression"

    with mock.patch.object(compat, "load_probe_cache", return_value=local_cache):
        rc_reg = cli_main.main(
            ["compat", "check", "--snapshot", str(snap_path), "--agy-version", "1.6.4", "--strict"]
        )
    assert rc_reg == 2


def test_compat_check_filters_by_provider_model_hardware_and_tools_only():
    snap = compat.build_compat_snapshot(
        {
            "Qwen/Qwen3.8-27B": {"ok": True, "code": 200, "tool_call_ok": True},
            "openai/gpt-5.4-nano": {"ok": True, "code": 200, "tool_call_ok": False},
        },
        agy_version="1.6.4",
        hardware_targets={
            "Qwen/Qwen3.8-27B": ["apple-silicon", "nvidia-rtx-16"],
            "openai/gpt-5.4-nano": ["cloud"],
        },
        captured_at_utc="2026-12-25T00:00:00Z",
    )

    by_provider = compat.check_compat_snapshot(snap, current_agy_version="1.6.4", provider_filter="qwen")
    assert [m["model_id"] for m in by_provider["models"]] == ["Qwen/Qwen3.8-27B"]

    by_model = compat.check_compat_snapshot(snap, current_agy_version="1.6.4", model_filter="nano")
    assert [m["model_id"] for m in by_model["models"]] == ["openai/gpt-5.4-nano"]

    by_hw = compat.check_compat_snapshot(snap, current_agy_version="1.6.4", hardware_filter="nvidia-rtx-16")
    assert [m["model_id"] for m in by_hw["models"]] == ["Qwen/Qwen3.8-27B"]

    tools_only = compat.check_compat_snapshot(snap, current_agy_version="1.6.4", tools_only=True)
    assert [m["model_id"] for m in tools_only["models"]] == ["Qwen/Qwen3.8-27B"]


def test_compat_diff_detects_added_removed_regressions_and_improvements(tmp_path):
    old_snap = compat.build_compat_snapshot(
        {
            "model/stays-ok": {"ok": True, "code": 200, "tool_call_ok": True},
            "model/regresses": {"ok": True, "code": 200, "tool_call_ok": True, "streaming_ok": True},
            "model/improves": {"ok": False, "verdict": True, "code": 400, "tool_call_ok": False},
            "model/removed": {"ok": True, "code": 200},
        },
        agy_version="1.6.3",
        captured_at_utc="2026-12-01T00:00:00Z",
    )
    new_snap = compat.build_compat_snapshot(
        {
            "model/stays-ok": {"ok": True, "code": 200, "tool_call_ok": True},
            "model/regresses": {"ok": False, "verdict": True, "code": 400, "tool_call_ok": False, "streaming_ok": False},
            "model/improves": {"ok": True, "code": 200, "tool_call_ok": True},
            "model/added": {"ok": True, "code": 200},
        },
        agy_version="1.6.4",
        captured_at_utc="2026-12-25T00:00:00Z",
    )

    diff = compat.diff_compat_snapshots(old_snap, new_snap)
    assert diff["added"] == ["model/added"]
    assert diff["removed"] == ["model/removed"]
    assert diff["unchanged_count"] == 1
    assert diff["has_regressions"] is True
    assert [r["model_id"] for r in diff["regressions"]] == ["model/regresses"]
    assert [i["model_id"] for i in diff["improvements"]] == ["model/improves"]

    old_p = compat.save_compat_snapshot(old_snap, tmp_path / "old.json")
    new_p = compat.save_compat_snapshot(new_snap, tmp_path / "new.json")
    rc = cli_main.main(["compat", "diff", str(old_p), str(new_p), "--fail-on-regression", "--json"])
    assert rc == 2


def test_compat_load_rejects_symlinks_and_oversized_files(tmp_path):
    target = tmp_path / "real.json"
    target.write_text("{}", encoding="utf-8")
    link = tmp_path / "link.json"
    os.symlink(target, link)
    with pytest.raises(ValueError, match="symlink"):
        compat.load_compat_snapshot(link)

    big = tmp_path / "big.json"
    big.write_bytes(b" " * (compat.MAX_COMPAT_SNAPSHOT_BYTES + 1))
    with pytest.raises(ValueError, match="exceeds"):
        compat.load_compat_snapshot(big)


def test_cli_compat_export_check_diff_end_to_end(tmp_path, capsys):
    probe_file = tmp_path / "probe.json"
    probe_file.write_text(
        json.dumps(
            {
                "Qwen/Qwen3.8-27B": {"ok": True, "code": 200, "at": 1798156800, "tool_call_ok": True},
            }
        ),
        encoding="utf-8",
    )
    snap_out = tmp_path / "exported.json"
    rc_exp = cli_main.main(
        [
            "compat",
            "export",
            "--probe-cache",
            str(probe_file),
            "--agy-version",
            "1.6.4",
            "--include-silicon",
            "--out",
            str(snap_out),
            "--json",
        ]
    )
    assert rc_exp == 0
    exp_out = json.loads(capsys.readouterr().out)
    assert exp_out["model_count"] == 1
    assert exp_out["agy_version"] == "1.6.4"

    rc_chk = cli_main.main(
        [
            "compat",
            "check",
            "--snapshot",
            str(snap_out),
            "--agy-version",
            "1.6.4",
            "--no-local-probe",
            "--json",
        ]
    )
    assert rc_chk == 0
    chk_out = json.loads(capsys.readouterr().out)
    assert chk_out["integrity_ok"] is True
    assert chk_out["matched_count"] == 1

    rc_diff = cli_main.main(["compat", "diff", str(snap_out), str(snap_out), "--fail-on-regression", "--json"])
    assert rc_diff == 0
    diff_out = json.loads(capsys.readouterr().out)
    assert diff_out["has_regressions"] is False
    assert diff_out["unchanged_count"] == 1
