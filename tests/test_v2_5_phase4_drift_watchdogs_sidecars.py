"""Tests for v2.5 Phase 4: model drift detection, watchdogs, sidecars, and advisory hooks."""
from __future__ import annotations

import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from agy_bridge.cli import main as cli_main
from agy_bridge.core.drift import (
    build_catalog_snapshot,
    check_model_identity_drift,
    diff_catalog_snapshots,
    load_catalog_snapshot,
    save_catalog_snapshot,
)
from agy_bridge.core.proxy import GatewayProxy
from agy_bridge.peers import colab as colab_hf
from agy_bridge.peers.sidecars import (
    DESKTOP_APP_SCOPE_NOTE,
    FAIL_OPEN_HOOK_WARNING,
    SIDECAR_TEMPLATES,
    install_sidecar,
    list_sidecars,
    render_advisory_hooks_json,
    render_dlp_hook_script,
    render_sidecar_json,
    uninstall_sidecar,
)
from agy_bridge.workflows import watchdog


def _sample_catalog_baseline() -> dict:
    return {
        "models": [
            {
                "id": "Qwen/Qwen3.8-27B",
                "provider_trust": "tee",
                "attestable": True,
                "context": 131072,
                "max_output": 8192,
                "prompt_price": 0.000001,
                "completion_price": 0.000002,
                "has_tools": True,
                "is_chat": True,
            },
            {
                "id": "retired/old-model",
                "provider_trust": "external",
                "attestable": False,
                "context": 64000,
                "max_output": 4096,
                "prompt_price": 0.000001,
                "completion_price": 0.000002,
                "has_tools": True,
                "is_chat": True,
            },
            {
                "id": "vendor/costly",
                "provider_trust": "external",
                "attestable": False,
                "context": 128000,
                "max_output": 8192,
                "prompt_price": 0.000001,
                "completion_price": 0.000002,
                "has_tools": True,
                "is_chat": True,
            },
        ]
    }


def _sample_catalog_current() -> dict:
    return {
        "models": [
            {
                "id": "Qwen/Qwen3.8-27B",
                "provider_trust": "external",
                "attestable": False,
                "context": 65536,
                "max_output": 8192,
                "prompt_price": 0.000001,
                "completion_price": 0.000002,
                "has_tools": True,
                "is_chat": True,
            },
            {
                "id": "vendor/costly",
                "provider_trust": "external",
                "attestable": False,
                "context": 128000,
                "max_output": 8192,
                "prompt_price": 0.0000015,
                "completion_price": None,
                "has_tools": True,
                "is_chat": True,
            },
            {
                "id": "vendor/new-model",
                "provider_trust": "external",
                "attestable": False,
                "context": 128000,
                "max_output": 8192,
                "prompt_price": 0.000001,
                "completion_price": 0.000002,
                "has_tools": True,
                "is_chat": True,
            },
        ]
    }


def test_diff_catalog_snapshots_detects_retirement_tee_downgrade_and_price_jump() -> None:
    baseline = build_catalog_snapshot(_sample_catalog_baseline(), source="baseline")
    current = build_catalog_snapshot(_sample_catalog_current(), source="current")

    with tempfile.TemporaryDirectory() as td:
        snap_path = Path(td) / "catalog_baseline.json"
        save_catalog_snapshot(baseline, snap_path)
        assert stat.S_IMODE(snap_path.stat().st_mode) == 0o600
        loaded = load_catalog_snapshot(snap_path)
        assert "qwen/qwen3.8-27b" in loaded["models"]

    diff = diff_catalog_snapshots(
        baseline,
        current,
        profile_models={
            "private": ["Qwen/Qwen3.8-27B"],
            "legacy": ["retired/old-model"],
        },
        price_jump_pct=20.0,
    )
    assert diff["severity"] == "critical"
    assert diff["removed_models"] == ["retired/old-model"]
    assert diff["added_models"] == ["vendor/new-model"]
    assert len(diff["tee_downgrades"]) == 1
    assert diff["tee_downgrades"][0]["model"] == "qwen/qwen3.8-27b"
    assert len(diff["context_regressions"]) == 1
    assert diff["context_regressions"][0]["baseline_context"] == 131072
    assert diff["context_regressions"][0]["current_context"] == 65536
    reasons = {item["reason"] for item in diff["pricing_changes"]}
    assert "price_jump" in reasons
    assert "known_to_unknown" in reasons
    assert "private" in diff["affected_profiles"]
    assert "legacy" in diff["affected_profiles"]
    assert any("drift snapshot" in rec for rec in diff["recommendations"])

    # Info-only when only a model is added.
    added_only = diff_catalog_snapshots(
        baseline,
        build_catalog_snapshot(
            {
                "models": _sample_catalog_baseline()["models"]
                + [
                    {
                        "id": "vendor/extra",
                        "provider_trust": "external",
                        "attestable": False,
                        "context": 32000,
                    }
                ]
            }
        ),
    )
    assert added_only["severity"] == "info"
    assert added_only["added_models"] == ["vendor/extra"]


def test_check_model_identity_drift_detects_silent_alias() -> None:
    drifted = check_model_identity_drift("grok-4", "grok-4.3")
    assert drifted == {"drifted": True, "requested": "grok-4", "observed": "grok-4.3"}

    same_case = check_model_identity_drift("Qwen/Qwen3.8-27B", "qwen/qwen3.8-27b")
    assert same_case["drifted"] is False

    missing = check_model_identity_drift("grok-4", None)
    assert missing == {"drifted": False, "requested": "grok-4", "observed": None}

    empty = check_model_identity_drift("grok-4", "")
    assert empty == {"drifted": False, "requested": "grok-4", "observed": None}

    # Verify GatewayProxy logs drift fields ONLY when upstream returns a different model ID.
    observed_box = {"model": "grok-4.3"}

    class _StubUpstream(BaseHTTPRequestHandler):
        def log_message(self, *args):
            return

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length:
                self.rfile.read(length)
            body = json.dumps(
                {
                    "id": "chatcmpl-1",
                    "model": observed_box["model"],
                    "choices": [{"message": {"role": "assistant", "content": "ok"}}],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 2},
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    upstream = ThreadingHTTPServer(("127.0.0.1", 0), _StubUpstream)
    ut = threading.Thread(target=upstream.serve_forever, daemon=True)
    ut.start()
    try:
        upstream_url = f"http://127.0.0.1:{upstream.server_address[1]}/v1"
        with tempfile.TemporaryDirectory() as td:
            log_path = Path(td) / "proxy_debug.log"
            with GatewayProxy(
                upstream_url,
                "",
                debug_log_path=log_path,
                allow_lan=False,
            ) as proxy:
                def _post():
                    req = urllib.request.Request(
                        proxy.gateway_url + "/chat/completions",
                        data=json.dumps(
                            {"model": "grok-4", "messages": [{"role": "user", "content": "hi"}]}
                        ).encode("utf-8"),
                        headers={
                            "Content-Type": "application/json",
                            "Authorization": f"Bearer {proxy.session_token}",
                        },
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=5) as resp:
                        assert resp.status == 200
                        resp.read()

                observed_box["model"] = "grok-4.3"
                _post()
                observed_box["model"] = "grok-4"
                _post()

            events = [
                json.loads(line)
                for line in log_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            assert len(events) == 2
            assert events[0].get("model_identity_drifted") is True
            assert events[0].get("observed_model") == "grok-4.3"
            assert "model_identity_drifted" not in events[1]
            assert "observed_model" not in events[1]
    finally:
        upstream.shutdown()
        upstream.server_close()


def test_health_digest_deterministic_offline_flags_expired_leases_and_drift() -> None:
    fake_token = "sk-" + "a1B2c3D4e5F6g7H8i9J0k1L2"
    with tempfile.TemporaryDirectory() as td:
        base_path = Path(td) / "baseline.json"
        out_path = Path(td) / "digest.md"
        save_catalog_snapshot(build_catalog_snapshot(_sample_catalog_baseline()), base_path)

        fake_readiness = {
            "schema_version": 1,
            "ready": False,
            "offline": True,
            "blocking_issues": ["custom_models_sync: 1 model(s) missing token limits"],
            "checks": {
                "custom_models_sync": {
                    "status": "missing_limits",
                    "checked_count": 1,
                    "missing_models": [f"demo {fake_token}"],
                }
            },
        }
        fake_leases = {
            "status": "ok",
            "active_lease_count": 0,
            "active_leases": [],
            "expired_unverified": [{"runtime_id": "colab-t4", "expired_detected_at": time.time() - 60}],
        }
        with (
            mock.patch.object(watchdog, "collect_swarm_readiness", return_value=fake_readiness),
            mock.patch.object(colab_hf, "get_colab_lease_status", return_value=fake_leases),
            mock.patch.object(watchdog, "load_ledger_entries", return_value=[]),
            mock.patch.object(
                watchdog,
                "get_ledger_health",
                return_value={"exists": True, "valid_entries": 0, "corrupt_lines": 1, "dropped_records": 0},
            ),
        ):
            report = watchdog.run_health_digest(
                offline=True,
                since="24h",
                baseline_path=base_path,
                include_quota=False,
                out_path=str(out_path),
                catalog=_sample_catalog_current(),
                profile_models={"private": ["Qwen/Qwen3.8-27B"]},
            )

        assert report["llm_calls"] == 0
        assert report["status"] == "critical"
        assert report["drift"]["severity"] == "critical"
        joined = "\n".join(report["findings"])
        assert "expired/unverified Colab lease" in joined
        assert "TEE downgrade" in joined
        assert "corrupt line" in joined
        assert stat.S_IMODE(out_path.stat().st_mode) == 0o600
        artifact_text = out_path.read_text(encoding="utf-8")
        assert fake_token not in artifact_text


def test_lease_watchdog_read_only_never_mutates_state() -> None:
    now = 1_800_000_000.0
    with tempfile.TemporaryDirectory() as td:
        state_path = Path(td) / "colab_leases.json"
        lock_path = Path(td) / "colab_leases.lock"
        state_payload = {
            "schema_version": colab_hf.COLAB_LEASE_SCHEMA_VERSION,
            "active_leases": [
                {
                    "runtime_id": "colab-t4",
                    "lease_id": "lease-001",
                    "owner_pid": 999999,
                    "owner_token": "tok-should-not-leak",
                    "acquired_at": now - 600,
                    "expires_at": now + 300,  # 5 minutes remaining
                    "note": "worker-a",
                }
            ],
            "expired_unverified": [
                {
                    "runtime_id": "colab-l4",
                    "expired_detected_at": now - 120,
                    "note": "worker-b",
                }
            ],
        }
        raw_before = json.dumps(state_payload, indent=2) + "\n"
        state_path.write_text(raw_before, encoding="utf-8")
        mtime_before = state_path.stat().st_mtime_ns

        with mock.patch.object(colab_hf, "_colab_lease_paths", return_value=(lock_path, state_path)):
            res = watchdog.run_lease_watchdog(warn_minutes_remaining=15, now=now)

        assert res["read_only"] is True
        assert res["auto_delete_remote_vms"] is False
        assert res["llm_calls"] == 0
        assert res["status"] == "attention"
        assert len(res["expiring_soon"]) == 1
        assert res["expiring_soon"][0]["runtime_id"] == "colab-t4"
        assert "owner_token" not in res["expiring_soon"][0]
        assert len(res["expired_unverified"]) == 1
        assert any("never auto-deletes" in r for r in res["reminders"])
        assert state_path.read_text(encoding="utf-8") == raw_before
        assert state_path.stat().st_mtime_ns == mtime_before
        assert not lock_path.exists()


def test_council_audit_draft_only_writes_0600_artifact() -> None:
    fake_report = {
        "panel": ["Qwen/Qwen3.8-27B", "deepseek-ai/DeepSeek-V4.1-Flash-1017"],
        "succeeded": 2,
        "failed": 0,
        "privacy": {"has_non_tee": False, "dlp_mode": "redact", "dlp_hits": 0},
        "consensus_issues": [
            {
                "title": "Sample issue",
                "severity": "medium",
                "location": "file.py:1",
                "agreed_by": ["Qwen/Qwen3.8-27B", "deepseek-ai/DeepSeek-V4.1-Flash-1017"],
                "agreement_count": 2,
                "description": "desc",
                "recommendation": "fix",
            }
        ],
        "unique_catches": [],
        "members": [
            {
                "model": "Qwen/Qwen3.8-27B",
                "peer": "nearai",
                "ok": True,
                "findings": [{"title": "Sample issue"}],
                "latency_ms": 100,
            },
            {
                "model": "deepseek-ai/DeepSeek-V4.1-Flash-1017",
                "peer": "nearai",
                "ok": True,
                "findings": [{"title": "Sample issue"}],
                "latency_ms": 120,
            },
        ],
    }
    with tempfile.TemporaryDirectory() as td:
        out_ack = Path(td) / "audit_ack.md"
        out_rcpt = Path(td) / "audit_receipt.md"
        with (
            mock.patch.object(watchdog, "collect_review_input", return_value=("diff --git a/x b/x", {"sources": ["git_diff_staged"]})),
            mock.patch.object(watchdog, "run_council", return_value=dict(fake_report)),
        ):
            ack = watchdog.run_council_audit(
                staged=True,
                preset="tee-security",
                tee_only=True,
                out_path=str(out_ack),
                delegation_receipt=False,
                nearai_key="",
            )
            receipt = watchdog.run_council_audit(
                staged=True,
                preset="tee-security",
                tee_only=True,
                out_path=str(out_rcpt),
                delegation_receipt=True,
                nearai_key="",
            )

        assert stat.S_IMODE(out_ack.stat().st_mode) == 0o600
        assert stat.S_IMODE(out_rcpt.stat().st_mode) == 0o600
        assert ack["status"] == "ok"
        assert ack["command"] == "watchdog council-audit"
        assert ack["artifact"] == str(out_ack)
        assert receipt["kind"] == "delegation_receipt"
        assert receipt["status"] == "ok"
        assert len(receipt["artifact_sha256"]) == 64
        assert "artifact" not in receipt
        assert td not in json.dumps(receipt)
        assert receipt["trust"]["execution_location"] == "provider_tee"
        assert receipt["trust"]["attestation"] == "unchecked"


def test_render_sidecar_json_all_templates_valid_schema() -> None:
    for tpl in SIDECAR_TEMPLATES:
        spec = render_sidecar_json(
            tpl,
            profile="swarm-tee",
            cron="0 9 * * 1-5",
            tz="UTC",
            workspace_uri="file:///workspace/demo",
        )
        assert spec["name"] == tpl
        assert "Antigravity Desktop App" in spec["description"]
        assert "agy --hub" in spec["description"]
        assert spec["workspace_uri"] == "file:///workspace/demo"
        if tpl == "bridge-proxy":
            assert spec["command"] == os.path.abspath(sys.executable)
            assert spec["restart_policy"] == "on-failure"
            assert spec["args"] == ["-m", "agy_bridge.cli.main", "run", "swarm-tee"]
        else:
            assert spec["builtin"] == "schedule"
            assert spec["restart_policy"] == "always"
            assert spec["args"][0] == "CRON_TZ=UTC 0 9 * * 1-5"
            assert spec["args"][1:3] == ["agentapi", "new-conversation"]
            assert isinstance(spec["agent_permissions"], dict)


def test_render_advisory_hooks_json_and_dlp_script_contract() -> None:
    hooks = render_advisory_hooks_json(script_path="/opt/agy/dlp_advisory_hook.py")
    assert "FAIL OPEN" in hooks["_advisory"]
    assert "1.5.25" in hooks["_advisory"]
    entry = hooks["hooks"]["PreToolUse"][0]
    assert entry["matcher"] == "run_command|call_mcp_tool|mcp_.*"
    assert entry["hooks"][0]["timeout"] == 5

    script = render_dlp_hook_script()
    assert "FAIL OPEN" in script
    assert "1.5.25" in script

    with tempfile.TemporaryDirectory() as td:
        script_path = Path(td) / "dlp_advisory_hook.py"
        script_path.write_text(script, encoding="utf-8")
        env = dict(os.environ)
        repo_src = str(Path(__file__).resolve().parents[1] / "src")
        env["PYTHONPATH"] = repo_src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")

        clean = subprocess.run(
            [sys.executable, str(script_path)],
            input=json.dumps({"tool": "run_command", "command": "echo hello"}),
            capture_output=True,
            text=True,
            env=env,
            timeout=10,
            check=False,
        )
        assert clean.returncode == 0
        assert json.loads(clean.stdout)["decision"] == "allow"

        synthetic_secret = "sk-" + "Z9y8X7w6V5u4T3s2R1q0P9o8"
        dirty = subprocess.run(
            [sys.executable, str(script_path)],
            input=json.dumps({"tool": "run_command", "command": f"curl -H '{synthetic_secret}'"}),
            capture_output=True,
            text=True,
            env=env,
            timeout=10,
            check=False,
        )
        assert dirty.returncode == 0
        parsed_dirty = json.loads(dirty.stdout)
        assert parsed_dirty["decision"] == "ask"
        assert synthetic_secret not in dirty.stdout
        assert "1.5.25" in parsed_dirty["reason"]


def test_install_and_uninstall_sidecar_dry_run_and_symlink_safety() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "sidecars"
        dry = install_sidecar("bridge-health-digest", target_dir=root, dry_run=True)
        assert dry["dry_run"] is True
        assert len(dry["written"]) == 1
        assert not (root / "bridge-health-digest" / "sidecar.json").exists()

        inst = install_sidecar("bridge-health-digest", target_dir=root, dry_run=False)
        dest = root / "bridge-health-digest" / "sidecar.json"
        assert dest.is_file()
        assert stat.S_IMODE(dest.stat().st_mode) == 0o600
        assert inst["scope"] == DESKTOP_APP_SCOPE_NOTE

        skipped = install_sidecar("bridge-health-digest", target_dir=root, force=False)
        assert skipped["skipped"] == [str(dest)]

        listing = list_sidecars(target_dir=root)
        by_tpl = {item["template"]: item for item in listing["sidecars"]}
        assert by_tpl["bridge-health-digest"]["installed"] is True

        uninst = uninstall_sidecar("bridge-health-digest", target_dir=root)
        assert uninst["removed"] is True
        assert not dest.exists()

        # Symlink safety checks
        sym_root = Path(td) / "sym_sidecars"
        real_dir = Path(td) / "real_dir"
        real_dir.mkdir()
        sym_root.symlink_to(real_dir)
        for fn in (
            lambda: install_sidecar("bridge-proxy", target_dir=sym_root),
            lambda: uninstall_sidecar("bridge-proxy", target_dir=sym_root),
            lambda: list_sidecars(target_dir=sym_root),
        ):
            try:
                fn()
            except ValueError as exc:
                assert "symlink" in str(exc).lower()
            else:
                raise AssertionError("Expected ValueError for symlink sidecars directory")


def test_cli_drift_watchdog_and_sidecar_subcommands() -> None:
    with tempfile.TemporaryDirectory() as td:
        base_path = Path(td) / "baseline.json"
        save_catalog_snapshot(build_catalog_snapshot(_sample_catalog_baseline()), base_path)

        # drift check exits 2 on critical severity
        buf = io.StringIO()
        with (
            mock.patch("agy_bridge.core.catalog.load_catalog", return_value=_sample_catalog_current()),
            mock.patch("agy_bridge.core.drift.collect_profile_models", return_value={"private": ["Qwen/Qwen3.8-27B"]}),
            redirect_stdout(buf),
        ):
            rc = cli_main.main(["drift", "check", "--offline", "--baseline", str(base_path), "--json"])
        assert rc == 2
        assert json.loads(buf.getvalue())["severity"] == "critical"

        # watchdog leases JSON
        buf = io.StringIO()
        with (
            mock.patch.object(
                colab_hf,
                "get_colab_lease_status",
                return_value={"status": "ok", "active_leases": [], "expired_unverified": [], "state_path": str(Path(td) / "l.json")},
            ),
            redirect_stdout(buf),
        ):
            rc = cli_main.main(["watchdog", "leases", "--json"])
        assert rc == 0
        assert json.loads(buf.getvalue())["auto_delete_remote_vms"] is False

        # sidecar list & hooks-template
        sc_dir = Path(td) / "sc"
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main.main(["sidecar", "list", "--dir", str(sc_dir), "--json"])
        assert rc == 0
        assert json.loads(buf.getvalue())["templates"] == list(SIDECAR_TEMPLATES)

        hooks_dir = Path(td) / "hooks"
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main.main(["sidecar", "hooks-template", "--dir", str(hooks_dir), "--json"])
        assert rc == 0
        assert json.loads(buf.getvalue())["advisory"] == FAIL_OPEN_HOOK_WARNING
        assert (hooks_dir / "hooks.json").is_file()
        assert (hooks_dir / "dlp_advisory_hook.py").is_file()
        assert stat.S_IMODE((hooks_dir / "dlp_advisory_hook.py").stat().st_mode) == 0o755
