"""Regression tests for GPT-6.3 Astra code review fixes (H1-H2, M1-M6, L2)."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from agy_bridge.core import catalog as cat_mod
from agy_bridge.core import config as cfg_mod
from agy_bridge.core import ledger as ledger_mod
from agy_bridge.core import settings_sync as sync_mod
from agy_bridge.workflows import council as council_mod


def test_h1_sync_custom_models_rolls_back_on_second_commit_failure(tmp_path: Path) -> None:
    settings_path = tmp_path / "settings.json"
    state_path = tmp_path / "jetski_state.pbtxt"
    original = {"model": "existing-model", "customModels": {"old/m": {"modelName": "old/m", "maxTokens": 8192, "maxOutputTokens": 4096}}}
    settings_path.write_text(json.dumps(original), encoding="utf-8")

    real_replace = sync_mod.os.replace
    calls = {"count": 0}

    def failing_second_replace(src, dst):
        calls["count"] += 1
        if calls["count"] == 2:
            raise OSError("simulated disk full on second commit")
        return real_replace(src, dst)

    catalog = {"models": [{"id": "new/model", "context": 32768, "max_output": 4096}]}
    with mock.patch.object(sync_mod.os, "replace", side_effect=failing_second_replace):
        with pytest.raises(RuntimeError, match="rolled back"):
            sync_mod.sync_custom_models(catalog, ["new/model"], settings_path=settings_path, state_path=state_path)

    restored = json.loads(settings_path.read_text(encoding="utf-8"))
    assert restored == original
    assert not state_path.exists()


def test_l2_sync_custom_models_unique_count_with_duplicates(tmp_path: Path) -> None:
    settings_path = tmp_path / "settings.json"
    state_path = tmp_path / "jetski_state.pbtxt"
    catalog = {"models": [{"id": "m/a", "context": 16384, "max_output": 4096}]}
    count = sync_mod.sync_custom_models(
        catalog,
        ["m/a", "m/a", "", "m/b"],
        settings_path=settings_path,
        state_path=state_path,
    )
    assert count == 2
    assert set(json.loads(settings_path.read_text(encoding="utf-8"))["customModels"].keys()) == {"m/a", "m/b"}


def test_h2_update_probe_cache_merges_without_discarding_newer_entries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    probe_path = tmp_path / "probe.json"
    monkeypatch.setattr(cfg_mod, "PROBE_CACHE_PATH", probe_path)
    now = time.time()

    cat_mod.save_probe_cache({
        "existing/model": {"ok": True, "code": 200, "at": now + 100, "verdict": True, "tool_call_ok": True},
        "stale/model": {"ok": False, "code": 500, "at": now - 100, "verdict": False},
    })

    merged = cat_mod.update_probe_cache(
        {
            "existing/model": {"ok": False, "code": 500, "at": now, "verdict": False},
            "stale/model": {"ok": True, "code": 200, "at": now, "verdict": True},
            "brand/new": {"ok": True, "code": 200, "at": now, "verdict": True},
        },
        gateway="https://cloud-api.near.ai/v1/",
    )

    assert merged["existing/model"]["ok"] is True
    assert merged["stale/model"]["ok"] is True
    assert merged["brand/new"]["gateway"] == "https://cloud-api.near.ai/v1"


def test_m1_m4_catalog_cache_schema_and_gateway_identity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cache_path = tmp_path / "models.json"
    monkeypatch.setattr(cfg_mod, "CACHE_PATH", cache_path)
    now = time.time()

    # M4: Invalid schema (models not a list) must be ignored cleanly
    cache_path.write_text(json.dumps({"fetched_at": now, "models": "not-a-list"}), encoding="utf-8")
    with pytest.raises(SystemExit, match="no cached catalog"):
        cat_mod.load_catalog({"gateway_url": "https://cloud-api.near.ai/v1"}, offline=True)

    # M1: Mismatched gateway identity must be ignored cleanly
    cache_path.write_text(
        json.dumps({
            "schema_version": 2,
            "gateway": "https://other.example.com/v1",
            "fetched_at": now,
            "models": [{"id": "Qwen/Qwen3.8-27B"}],
            "privacy_complete": True,
        }),
        encoding="utf-8",
    )
    with pytest.raises(SystemExit, match="no cached catalog"):
        cat_mod.load_catalog({"gateway_url": "https://cloud-api.near.ai/v1"}, offline=True)

    # Matching gateway identity succeeds
    cache_path.write_text(
        json.dumps({
            "schema_version": 2,
            "gateway": "https://cloud-api.near.ai/v1/",
            "fetched_at": now,
            "models": [{"id": "Qwen/Qwen3.8-27B"}],
            "privacy_complete": True,
        }),
        encoding="utf-8",
    )
    res = cat_mod.load_catalog({"gateway_url": "https://cloud-api.near.ai/v1"}, offline=True)
    assert res["models"][0]["id"] == "Qwen/Qwen3.8-27B"


def test_m3_run_probes_retry_transient_plus_validate_tools_reprobes() -> None:
    now = time.time()
    cache = {
        "m/no-tools-tested": {"ok": True, "code": 200, "at": now, "verdict": True},
        "m/tools-tested": {"ok": True, "code": 200, "at": now, "verdict": True, "tool_call_ok": True},
    }
    probed: list[str] = []

    def fake_probe_one(gateway, key, mid, strip_effort=False, validate_tools=False):
        probed.append(mid)
        return {"ok": True, "code": 200, "error": "", "verdict": True, "tool_call_ok": True}

    with mock.patch.object(cat_mod, "probe_one", side_effect=fake_probe_one):
        res = cat_mod.run_probes(
            "https://cloud-api.near.ai/v1",
            "sk-test",
            ["m/no-tools-tested", "m/tools-tested"],
            cache,
            retry_transient=True,
            validate_tools=True,
        )

    assert probed == ["m/no-tools-tested"]
    assert res["m/no-tools-tested"]["tool_call_ok"] is True


def test_m2_run_council_enforces_workflow_deadline() -> None:
    def slow_or_fast_invoker(model, prompt, **kwargs):
        if "slow" in model:
            time.sleep(2.0)
        return {
            "model": model,
            "peer": "nearai",
            "ok": True,
            "summary": "Fast review complete.",
            "findings": [{"severity": "low", "title": "Style note", "detail": "ok"}],
            "raw_text": "ok",
            "prompt_tokens": 10,
            "completion_tokens": 5,
            "latency_ms": 10,
            "error": "",
        }

    t0 = time.monotonic()
    report = council_mod.run_council(
        review_text="def f(): return 1",
        panel=["Qwen/Qwen3.8-27B", "local:slow-model"],
        timeout=0.3,
        invoker=slow_or_fast_invoker,
    )
    elapsed = time.monotonic() - t0

    assert elapsed < 1.2
    assert report["succeeded"] == 1
    assert report["failed"] == 1
    slow_member = [m for m in report["members"] if m["model"] == "local:slow-model"][0]
    assert slow_member["ok"] is False
    assert "deadline exceeded" in slow_member["error"]


def test_m5_ledger_health_tracks_corrupt_and_dropped_records(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ledger_path = tmp_path / "usage_ledger.jsonl"
    monkeypatch.setattr(ledger_mod, "LEDGER_PATH", ledger_path)
    ledger_path.write_text(
        '{"timestamp": 1000, "model": "Qwen/Qwen3.8-27B", "prompt_tokens": 10, "completion_tokens": 5}\n'
        'NOT_JSON\n'
        '["array_not_dict"]\n',
        encoding="utf-8",
    )

    with mock.patch.object(ledger_mod, "_append_private_line", side_effect=OSError("disk full")):
        res = ledger_mod.record_ledger_entry("Qwen/Qwen3.8-27B", 10, 5)
    assert res == {}

    health = ledger_mod.get_ledger_health()
    assert health["valid_entries"] == 1
    assert health["corrupt_lines"] == 2
    assert health["dropped_records"] >= 1


def test_m6_nearai_agy_compat_shim_does_not_export_stdlib_modules() -> None:
    import nearai_agy

    assert not hasattr(nearai_agy, "json")
    assert hasattr(nearai_agy, "load_catalog")
    assert hasattr(nearai_agy, "colab_hf")


def test_codex_astra_agent_template_enforces_wait_for_completion(tmp_path: Path) -> None:
    from agy_bridge.peers import codex as codex_mod

    agent_md = codex_mod.render_codex_astra_agent()
    assert "NotificationTimeoutSeconds: 300" in agent_md
    assert "RUNNING" in agent_md
    assert "never fabricate findings" in agent_md.lower()

    skill_md = codex_mod.render_codex_bridge_skill()
    assert "NotificationTimeoutSeconds: 300" in skill_md
    assert "--sandbox read-only" in skill_md

    plugin_dir = tmp_path / "codex-plugin"
    res = codex_mod.install_codex_plugin(target_dir=plugin_dir, force=True)
    assert isinstance(res, dict)
    assert (plugin_dir / "agents" / "codex-astra.md").is_file()
    assert "NotificationTimeoutSeconds: 300" in (plugin_dir / "agents" / "codex-astra.md").read_text(encoding="utf-8")
