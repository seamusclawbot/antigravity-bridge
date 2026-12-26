"""Tests for v2.6 Phase 2: Hosted Colab lifecycle, Kaggle sibling, and UC22 graduation."""
from __future__ import annotations

import hashlib
import io
import json
import os
import stat
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import pytest

from agy_bridge.peers import colab_hosted


def test_hosted_colab_url_allowlist_and_accelerator_discovery() -> None:
    assert (
        colab_hosted._validate_hosted_colab_url("https://colab.googleapis.com/v1/runtimes")
        == "https://colab.googleapis.com/v1/runtimes"
    )
    assert (
        colab_hosted._validate_hosted_colab_url("https://colab.research.google.com/tun/m")
        == "https://colab.research.google.com/tun/m"
    )

    bad_urls = [
        "http://colab.googleapis.com/v1/runtimes",
        "https://evil.example.com/v1/runtimes",
        "https://127.0.0.1/v1/runtimes",
        "https://169.254.169.254/latest/meta-data",
        "https://user:pass@colab.googleapis.com/v1/runtimes",
        "https://colab.googleapis.com/v1/runtimes#frag",
        "https://colab.googleapis.com/v1/run;rm",
    ]
    for bad in bad_urls:
        with pytest.raises(ValueError):
            colab_hosted._validate_hosted_colab_url(bad)

    fake_token = "ya29." + "a1B2c3D4e5F6g7H8i9J0k1L2"

    def _transport(op: str, **kwargs):
        assert op == "discover_accelerators"
        return {
            "access_token": fake_token,
            "accelerators": [
                {"tier": "T4", "memory_gb": 16, "compute_units_per_hour": 1.96, "available": True, "bearer_token": fake_token},
                {"tier": "L4", "memory_gb": 24, "compute_units_per_hour": 4.82, "available": True},
                {"tier": "A100", "memory_gb": 40, "compute_units_per_hour": 11.77, "available": False},
            ],
        }

    with tempfile.TemporaryDirectory() as td:
        cache_path = Path(td) / "accel_cache.json"
        res = colab_hosted.discover_colab_accelerators(transport=_transport, offline=False, cache_path=cache_path)
        assert res["source"] == "live_transport"
        assert res["trust_tier"] == "external"
        assert res["tee"] is False
        tiers = {a["tier"] for a in res["accelerators"]}
        assert {"T4", "L4", "A100"} == tiers
        assert fake_token not in json.dumps(res)
        assert cache_path.is_file()
        assert stat.S_IMODE(cache_path.stat().st_mode) == 0o600
        assert fake_token not in cache_path.read_text(encoding="utf-8")


def test_owned_session_recovery_never_retries_blindly() -> None:
    with tempfile.TemporaryDirectory() as td:
        lock_path = Path(td) / "colab_sessions.lock"
        state_path = Path(td) / "colab_sessions.json"
        with mock.patch.object(colab_hosted, "_colab_sessions_paths", return_value=(lock_path, state_path)):
            rec = colab_hosted.record_owned_session(
                session_id="sess-1",
                runtime_id="rt-bridge-1",
                accelerator="T4",
                created_by_bridge=True,
                execution_id="exec-42",
                note="run unit tests",
                now=1000.0,
            )
            assert rec["session_id"] == "sess-1"
            assert stat.S_IMODE(state_path.stat().st_mode) == 0o600

            calls: list[tuple[str, dict]] = []

            def _transport(op: str, **kwargs):
                calls.append((op, kwargs))
                return {"status": "completed", "message": "finished cleanly"}

            recovered = colab_hosted.recover_colab_execution("sess-1", "exec-42", transport=_transport)
            assert recovered["status"] == "completed"
            assert recovered["retried"] is False
            assert recovered["session_id"] == "sess-1"
            assert recovered["execution_id"] == "exec-42"
            assert calls == [("query_execution", {"session_id": "sess-1", "execution_id": "exec-42"})]

            # Wrong execution_id does not query or retry.
            calls.clear()
            missing = colab_hosted.recover_colab_execution("sess-1", "exec-999", transport=_transport)
            assert missing["status"] == "unknown"
            assert missing["retried"] is False
            assert calls == []


def test_owned_session_close_vs_runtime_delete_ownership_guard() -> None:
    with tempfile.TemporaryDirectory() as td:
        lock_path = Path(td) / "colab_sessions.lock"
        state_path = Path(td) / "colab_sessions.json"
        with mock.patch.object(colab_hosted, "_colab_sessions_paths", return_value=(lock_path, state_path)):
            colab_hosted.record_owned_session(
                session_id="sess-owned",
                runtime_id="rt-owned",
                accelerator="T4",
                created_by_bridge=True,
                now=1000.0,
            )
            colab_hosted.record_owned_session(
                session_id="sess-shared",
                runtime_id="rt-shared",
                accelerator="L4",
                created_by_bridge=False,
                now=1000.0,
            )

            ops: list[str] = []

            def _transport(op: str, **kwargs):
                ops.append(op)
                return {"ok": True}

            closed = colab_hosted.close_owned_session("sess-owned", transport=_transport, now=1010.0)
            assert closed["status"] == "closed"
            assert closed["runtime_deleted"] is False
            assert "remains active" in closed["note"]
            assert ops == ["close_session"]

            # Refuse mismatched confirmation.
            with pytest.raises(ValueError, match="confirm_runtime_id"):
                colab_hosted.delete_owned_runtime("rt-owned", confirm_runtime_id="wrong", transport=_transport)

            # Refuse shared/reused runtime even when confirmed.
            with pytest.raises(ValueError, match="shared/reused"):
                colab_hosted.delete_owned_runtime("rt-shared", confirm_runtime_id="rt-shared", transport=_transport)

            # Refuse unknown runtime.
            with pytest.raises(ValueError, match="unknown"):
                colab_hosted.delete_owned_runtime("rt-unknown", confirm_runtime_id="rt-unknown", transport=_transport)

            # Allow deletion ONLY for Bridge-owned + exact confirm_runtime_id.
            deleted = colab_hosted.delete_owned_runtime("rt-owned", confirm_runtime_id="rt-owned", transport=_transport, now=1020.0)
            assert deleted["status"] == "deleted"
            assert deleted["runtime_deleted"] is True
            assert ops == ["close_session", "delete_runtime"]

            # Refuse symlinked state file fail-closed.
            sym = Path(td) / "sym_sessions.json"
            sym.symlink_to(state_path)
            with mock.patch.object(colab_hosted, "_colab_sessions_paths", return_value=(lock_path, sym)):
                res = colab_hosted.list_owned_sessions(read_only=True)
                assert res["status"] == "corrupt"


def test_verify_pulled_artifact_sha256_and_symlink_rejection() -> None:
    with tempfile.TemporaryDirectory() as td:
        art = Path(td) / "model.gguf"
        payload = b"AGY-MODEL-BYTES-" * 200
        art.write_bytes(payload)
        expected = hashlib.sha256(payload).hexdigest()

        ok = colab_hosted.verify_pulled_artifact(art, expected_sha256=expected)
        assert ok["valid"] is True
        assert ok["sha256"] == expected
        assert ok["size_bytes"] == len(payload)

        bad_hash = "0" * 64
        mismatch = colab_hosted.verify_pulled_artifact(art, expected_sha256=bad_hash)
        assert mismatch["valid"] is False

        with pytest.raises(ValueError, match="max_bytes"):
            colab_hosted.verify_pulled_artifact(art, expected_sha256=expected, max_bytes=16)

        sym = Path(td) / "link.gguf"
        sym.symlink_to(art)
        with pytest.raises(ValueError, match="symlink"):
            colab_hosted.verify_pulled_artifact(sym, expected_sha256=expected)


def test_colab_serve_emits_proxy_policy_notice_without_breaking_contract() -> None:
    import argparse
    from agy_bridge.peers import colab as colab_hf

    src_cf, _tok = colab_hf.generate_hf_serve_script(
        "Qwen/Qwen2.5-1.5B-Instruct",
        backend="llama-server",
        tunnel="cloudflared",
    )
    assert colab_hf.COLAB_REMOTE_PROXY_POLICY_NOTICE in src_cf
    compile(src_cf, "<serve_cf>", "exec")

    src_none, _tok2 = colab_hf.generate_hf_serve_script(
        "Qwen/Qwen2.5-1.5B-Instruct",
        backend="llama-server",
        tunnel="none",
    )
    assert colab_hf.COLAB_REMOTE_PROXY_POLICY_NOTICE not in src_none
    compile(src_none, "<serve_none>", "exec")

    with tempfile.TemporaryDirectory() as td:
        out_path = Path(td) / "serve.py"
        args = argparse.Namespace(
            model_id="Qwen/Qwen2.5-1.5B-Instruct",
            backend="llama-server",
            quant="Q4_K_M",
            context=4096,
            port=18080,
            tunnel="cloudflared",
            max_minutes=30,
            token=None,
            target="cli",
            gguf_file=None,
            output=str(out_path),
            json_out=True,
        )
        stdout_buf, stderr_buf = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
            rc = colab_hf.cmd_colab_serve(args)
        assert rc == 0
        payload = json.loads(stdout_buf.getvalue())
        assert payload["proxy_policy_warning"] == colab_hf.COLAB_REMOTE_PROXY_POLICY_NOTICE
        assert "bearer_token" not in payload
        assert colab_hf.COLAB_REMOTE_PROXY_POLICY_NOTICE in stderr_buf.getvalue()
        assert stat.S_IMODE(out_path.stat().st_mode) == 0o600


def test_kaggle_auth_detection_never_leaks_keys() -> None:
    from agy_bridge.peers import kaggle as kaggle_peer

    fake_key = "kgl_" + "SecretValue1234567890abcdef"
    with tempfile.TemporaryDirectory() as td:
        cfg_file = Path(td) / "kaggle.json"
        cfg_file.write_text(json.dumps({"username": "demo", "key": fake_key}), encoding="utf-8")
        os.chmod(cfg_file, 0o600)

        with mock.patch.dict(os.environ, {"KAGGLE_USERNAME": "demo", "KAGGLE_KEY": fake_key}, clear=False):
            info = kaggle_peer.detect_kaggle_auth(kaggle_json_path=cfg_file)
        assert info["configured"] is True
        assert info["env_configured"] is True
        assert info["kaggle_json_exists"] is True
        assert info["kaggle_json_mode_secure"] is True
        assert info["trust_tier"] == "external"
        assert info["tee"] is False
        assert info["pricing_source"] == "unknown"
        assert fake_key not in json.dumps(info)

        # Insecure permissions emit a warning without leaking secrets.
        os.chmod(cfg_file, 0o644)
        info_warn = kaggle_peer.detect_kaggle_auth(kaggle_json_path=cfg_file)
        assert info_warn["kaggle_json_mode_secure"] is False
        assert info_warn["warnings"]
        assert fake_key not in json.dumps(info_warn)

        for profile in kaggle_peer.KAGGLE_HARDWARE_PROFILES.values():
            assert profile["tee"] is False
            assert profile["pricing_source"] == "unknown"


def test_kaggle_kernel_bundle_blocks_secrets_and_writes_atomically() -> None:
    from agy_bridge.peers import kaggle as kaggle_peer

    fake_secret = "sk-" + "a1B2c3D4e5F6g7H8i9J0k1L2"
    with tempfile.TemporaryDirectory() as td:
        out_dir = Path(td) / "bundle"
        secret_ds = Path(td) / "bad.jsonl"
        secret_ds.write_text(json.dumps({"prompt": f"leak {fake_secret}"}) + "\n", encoding="utf-8")

        with pytest.raises(ValueError, match="secret"):
            kaggle_peer.generate_kaggle_kernel_bundle(
                "Qwen/Qwen2.5-1.5B-Instruct",
                out_dir=out_dir,
                dataset_path=secret_ds,
            )
        assert not out_dir.exists()

        with pytest.raises(ValueError, match="secret"):
            kaggle_peer.generate_kaggle_kernel_bundle(
                "Qwen/Qwen2.5-1.5B-Instruct",
                prompt=f"key is {fake_secret}",
            )

        clean_ds = Path(td) / "clean.jsonl"
        clean_ds.write_text(json.dumps({"prompt": "Explain KV caching briefly."}) + "\n", encoding="utf-8")
        res = kaggle_peer.generate_kaggle_kernel_bundle(
            "Qwen/Qwen2.5-1.5B-Instruct",
            task="eval",
            accelerator="gpu",
            out_dir=out_dir,
            dataset_path=clean_ds,
        )
        assert res["pricing_source"] == "unknown"
        assert res["tee"] is False
        meta_path = out_dir / "kernel-metadata.json"
        script_path = out_dir / "run.py"
        assert meta_path.is_file() and script_path.is_file()
        assert stat.S_IMODE(meta_path.stat().st_mode) == 0o600
        assert stat.S_IMODE(script_path.stat().st_mode) == 0o600
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        assert meta["is_private"] is True
        assert meta["enable_gpu"] is True
        assert meta["enable_tpu"] is False
        compile(script_path.read_text(encoding="utf-8"), str(script_path), "exec")


def test_graduate_harness_pass_hold_reject_and_equivalence_flag() -> None:
    from agy_bridge.workflows import graduate

    suite = [
        {"id": "c1", "prompt": "Return JSON.", "json_keys": ["status"], "max_latency_s": 5.0},
        {"id": "c2", "prompt": "Say hello.", "expected_contains": ["hello"]},
        {"id": "c3", "prompt": "Answer NO.", "expected_regex": r"\bNO\b"},
        {"id": "c4", "prompt": "Say OK.", "expected_contains": ["OK"]},
    ]

    def _all_pass(*, case, **kwargs):
        mapping = {"c1": '{"status":"ok"}', "c2": "hello world", "c3": "NO", "c4": "OK"}
        return {"text": mapping[case["id"]], "latency_s": 0.25, "ttft_ms": 120.0, "completion_tokens": 10}

    with tempfile.TemporaryDirectory() as td:
        out_path = Path(td) / "grad_report.json"
        grad = graduate.run_graduation_harness(
            model_id="local-qwen",
            endpoint_url="http://127.0.0.1:8080/v1",
            suite=suite,
            prompt_profile="full",
            min_pass_rate=0.85,
            max_p95_s=1.0,
            preset="litert",
            invoker=_all_pass,
            out_path=str(out_path),
        )
        assert grad["verdict"] == "GRADUATE"
        assert grad["pass_rate"] == 1.0
        assert grad["non_equivalent_prompt_trim"] is False
        assert grad["register_command"] == "agy-bridge connect litert --url http://127.0.0.1:8080/v1 --model local-qwen"
        assert out_path.is_file()
        assert stat.S_IMODE(out_path.stat().st_mode) == 0o600

        # Mismatched prompt_profile forces HOLD even with 100% pass rate.
        mismatched = graduate.run_graduation_harness(
            model_id="local-qwen",
            endpoint_url="http://127.0.0.1:8080/v1",
            suite=suite,
            baseline_report={"prompt_profile": "lightweight", "pass_rate": 0.9, "p95_latency_s": 0.5},
            prompt_profile="full",
            invoker=_all_pass,
        )
        assert mismatched["non_equivalent_prompt_trim"] is True
        assert mismatched["verdict"] == "HOLD"

    # 3/4 = 0.75 is within [min_pass_rate - 0.15, min_pass_rate) -> HOLD.
    def _three_of_four(*, case, **kwargs):
        mapping = {"c1": '{"status":"ok"}', "c2": "hello", "c3": "NO", "c4": "wrong"}
        return {"text": mapping[case["id"]], "latency_s": 0.3, "ttft_ms": 150.0, "completion_tokens": 8}

    hold = graduate.run_graduation_harness(
        model_id="local-qwen",
        endpoint_url="http://127.0.0.1:8080/v1",
        suite=suite,
        min_pass_rate=0.85,
        invoker=_three_of_four,
    )
    assert hold["verdict"] == "HOLD"
    assert hold["pass_rate"] == 0.75

    # 1/4 = 0.25 -> REJECT.
    def _one_of_four(*, case, **kwargs):
        mapping = {"c1": "not json", "c2": "nope", "c3": "YES", "c4": "OK"}
        return {"text": mapping[case["id"]], "latency_s": 0.3, "ttft_ms": 150.0, "completion_tokens": 4}

    rej = graduate.run_graduation_harness(
        model_id="local-qwen",
        endpoint_url="http://127.0.0.1:8080/v1",
        suite=suite,
        min_pass_rate=0.85,
        invoker=_one_of_four,
    )
    assert rej["verdict"] == "REJECT"
    assert rej["pass_rate"] == 0.25


def test_graduate_suite_secret_hygiene_and_sdk_probe() -> None:
    from agy_bridge.workflows import graduate

    fake_secret = "sk-" + "a1B2c3D4e5F6g7H8i9J0k1L2"
    with tempfile.TemporaryDirectory() as td:
        starter_path = Path(td) / "starter.jsonl"
        starter_path.write_text(graduate.render_starter_acceptance_suite(), encoding="utf-8")
        cases = graduate.load_acceptance_suite(starter_path)
        assert len(cases) == 3

        secret_path = Path(td) / "secret.jsonl"
        secret_path.write_text(
            json.dumps({"id": "s1", "prompt": f"Inspect {fake_secret}"}) + "\n",
            encoding="utf-8",
        )
        # Blocked by default on loopback.
        with pytest.raises(ValueError, match="secret"):
            graduate.load_acceptance_suite(secret_path, endpoint_is_loopback=True, allow_local_secrets=False)
        # ALWAYS blocked on non-loopback endpoints even with allow_local_secrets=True.
        with pytest.raises(ValueError, match="secret"):
            graduate.load_acceptance_suite(secret_path, endpoint_is_loopback=False, allow_local_secrets=True)
        # Allowed ONLY when BOTH allow_local_secrets=True AND endpoint_is_loopback=True.
        allowed = graduate.load_acceptance_suite(secret_path, endpoint_is_loopback=True, allow_local_secrets=True)
        assert len(allowed) == 1

        # Reject symlinked suite file.
        sym = Path(td) / "sym.jsonl"
        sym.symlink_to(starter_path)
        with pytest.raises(ValueError, match="symlink"):
            graduate.load_acceptance_suite(sym)

    with mock.patch("importlib.util.find_spec", return_value=None):
        probe = graduate.probe_antigravity_sdk_adapter()
    assert probe["installed"] is False
    assert probe["supports_lightweight_profile"] is False
    assert "LiteRTAgentConfig" in probe["equivalence_note"]
    assert "LocalOpenAIAgentConfig" in probe["equivalence_note"]


def test_cli_colab_hosted_kaggle_graduate_offline() -> None:
    from agy_bridge.cli import main as cli_main

    # 1. colab hosted --action discover --offline --json
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = cli_main.main(["colab", "hosted", "--action", "discover", "--offline", "--json"])
    assert rc == 0
    disc = json.loads(buf.getvalue())
    assert disc["trust_tier"] == "external"
    assert disc["tee"] is False
    assert len(disc["accelerators"]) >= 4

    # 2. kaggle status --json & kaggle fit --config-file --json
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = cli_main.main(["kaggle", "status", "--json"])
    assert rc == 0
    kstat = json.loads(buf.getvalue())
    assert kstat["pricing_source"] == "unknown"
    assert kstat["tee"] is False

    with tempfile.TemporaryDirectory() as td:
        cfg_file = Path(td) / "config.json"
        cfg_file.write_text(
            json.dumps({
                "model_type": "qwen2",
                "vocab_size": 151936,
                "hidden_size": 1536,
                "num_hidden_layers": 28,
                "num_attention_heads": 12,
                "num_key_value_heads": 2,
                "intermediate_size": 8960,
                "tie_word_embeddings": True,
            }),
            encoding="utf-8",
        )
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main.main(["kaggle", "fit", "Qwen/Qwen2.5-1.5B-Instruct", "--config-file", str(cfg_file), "--json"])
        assert rc == 0
        kfit = json.loads(buf.getvalue())
        assert kfit["pricing_source"] == "unknown"
        assert any(t["target"] == "kaggle-t4x2" for t in kfit["targets"])

        # 3. kaggle bundle --out-dir --json
        bundle_dir = Path(td) / "kbundle"
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main.main([
                "kaggle", "bundle", "Qwen/Qwen2.5-1.5B-Instruct",
                "--task", "shrink", "--accelerator", "gpu",
                "--out-dir", str(bundle_dir), "--json",
            ])
        assert rc == 0
        kb = json.loads(buf.getvalue())
        assert kb["task"] == "shrink"
        assert (bundle_dir / "kernel-metadata.json").is_file()
        assert (bundle_dir / "run.py").is_file()

        # 4. graduate init-suite --out --json
        suite_file = Path(td) / "suite.jsonl"
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main.main(["graduate", "init-suite", "--out", str(suite_file), "--json"])
        assert rc == 0
        assert suite_file.is_file()
        assert stat.S_IMODE(suite_file.stat().st_mode) == 0o600


def test_watchdog_leases_surfaces_stale_owned_sessions_read_only() -> None:
    from agy_bridge.peers import colab as colab_hf
    from agy_bridge.workflows import watchdog

    now = 1_800_000_000.0
    with tempfile.TemporaryDirectory() as td:
        lease_lock = Path(td) / "colab_leases.lock"
        lease_state = Path(td) / "colab_leases.json"
        sess_lock = Path(td) / "colab_sessions.lock"
        sess_state = Path(td) / "colab_sessions.json"

        with mock.patch.object(colab_hosted, "_colab_sessions_paths", return_value=(sess_lock, sess_state)):
            colab_hosted.record_owned_session(
                session_id="sess-stale",
                runtime_id="rt-stale-1",
                accelerator="T4",
                created_by_bridge=True,
                now=now - 7200.0,
            )

        raw_before = sess_state.read_text(encoding="utf-8")
        mtime_before = sess_state.stat().st_mtime_ns

        with (
            mock.patch.object(colab_hf, "_colab_lease_paths", return_value=(lease_lock, lease_state)),
            mock.patch.object(colab_hosted, "_colab_sessions_paths", return_value=(sess_lock, sess_state)),
        ):
            res = watchdog.run_lease_watchdog(warn_minutes_remaining=15, now=now)

        assert res["read_only"] is True
        assert res["auto_delete_remote_vms"] is False
        assert res["status"] == "attention"
        assert res["owned_sessions"]["open_count"] == 1
        assert res["owned_sessions"]["stale_count"] == 1
        assert any("sess-stale" in r for r in res["reminders"])
        assert sess_state.read_text(encoding="utf-8") == raw_before
        assert sess_state.stat().st_mtime_ns == mtime_before



