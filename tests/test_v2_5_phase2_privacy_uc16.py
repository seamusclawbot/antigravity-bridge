"""v2.5 Phase 2 tests: offline data-flow inspector, UC16 delegation receipts, and CLI."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import stat
import tempfile
import unittest
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from agy_bridge.cli import main as cli_main
from agy_bridge.core.ack import (
    ACK_SCHEMA_VERSION,
    DELEGATION_RECEIPT_SCHEMA_VERSION,
    MAX_DELEGATION_RECEIPT_BYTES,
    ArtifactSink,
    build_delegation_receipt,
    build_tiny_ack,
    serialize_tiny_ack,
)
from agy_bridge.core.dataflow import (
    AUTO_MODE_ADVISORY,
    HOOKS_FAIL_OPEN_ADVISORY,
    explain_profile_dataflow,
    simulate_payload_dataflow,
    validate_privacy_policy,
)
from agy_bridge.core.trust import classify_route_trust
from agy_bridge.peers import nearai

_FAKE_OPENAI_KEY = "sk-" + "proj-" + ("a" * 24)
_FAKE_AWS_KEY = "AKIA" + "1234567890ABCDEF"
_FAKE_LOCAL_PATH = "/Users/" + "alice/private/repo/secret.py"


class _FakeSSEResp:
    def __init__(self, lines: list[bytes]):
        self._chunks = list(lines)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read1(self, size: int = -1) -> bytes:
        if not self._chunks:
            return b""
        return self._chunks.pop(0)

    def read(self, size: int = -1) -> bytes:
        return self.read1(size)


def _sample_hybrid_profile() -> dict:
    return {
        "schema_version": 1,
        "kind": "router",
        "attestation_required": False,
        "upstreams": {
            "nearai_main": {"preset": "nearai"},
            "openai_ext": {"preset": "openai", "optional": True},
            "ollama_local": {
                "preset": "ollama",
                "url": "http://127.0.0.1:11434/v1",
                "optional": True,
            },
        },
        "routes": [
            {
                "virtual_model_id": "tee-review",
                "physical_model_id": "Qwen/Qwen3.8-27B",
                "upstream": "nearai_main",
                "policy": "tee_required",
                "context_length": 262144,
                "max_output_tokens": 32768,
            },
            {
                "virtual_model_id": "ext-helper",
                "physical_model_id": "gpt-4.1-mini",
                "upstream": "openai_ext",
                "policy": "general",
                "context_length": 262144,
                "max_output_tokens": 32768,
            },
            {
                "virtual_model_id": "local-coder",
                "physical_model_id": "qwen2.5-coder:7b",
                "upstream": "ollama_local",
                "policy": "local_restricted",
                "context_length": 32768,
                "max_output_tokens": 8192,
                "free": True,
            },
        ],
    }


def _sample_tee_only_profile() -> dict:
    return {
        "schema_version": 1,
        "kind": "router",
        "attestation_required": False,
        "upstreams": {
            "nearai_main": {"preset": "nearai"},
        },
        "routes": [
            {
                "virtual_model_id": "tee-review",
                "physical_model_id": "Qwen/Qwen3.8-27B",
                "upstream": "nearai_main",
                "policy": "tee_required",
                "context_length": 262144,
                "max_output_tokens": 32768,
            },
        ],
    }


class TestDataflowInspector(unittest.TestCase):
    def test_explain_profile_dataflow_catches_primary_and_secondary_hops(self) -> None:
        report = explain_profile_dataflow(
            _sample_hybrid_profile(),
            profile_name="hybrid-test",
            dlp_mode="warn",
            privacy_filter=True,
            include_search_hop=True,
            offline=True,
        )
        stages = [h["stage"] for h in report["hops"]]
        self.assertIn("primary_route:tee-review", stages)
        self.assertIn("primary_route:ext-helper", stages)
        self.assertIn("primary_route:local-coder", stages)
        self.assertIn("privacy_filter_tee", stages)
        self.assertIn("semantic_search_embed", stages)

        pf_hop = next(h for h in report["hops"] if h["stage"] == "privacy_filter_tee")
        self.assertEqual(pf_hop["hop_kind"], "secondary")
        self.assertEqual(pf_hop["trust"]["eligibility"], "eligible")

        s = report["summary"]
        self.assertEqual(s["primary_hops"], 3)
        self.assertEqual(s["secondary_hops"], 2)
        self.assertEqual(s["local_hops"], 1)
        self.assertEqual(s["external_hops"], 1)
        self.assertEqual(s["unprotected_external_hops"], 1)
        self.assertEqual(s["tee_eligible_hops"], 3)

        self.assertIn(AUTO_MODE_ADVISORY, report["secondary_advisories"])
        self.assertIn(HOOKS_FAIL_OPEN_ADVISORY, report["secondary_advisories"])

        tee_report = explain_profile_dataflow(
            _sample_tee_only_profile(),
            profile_name="tee-only",
            dlp_mode="warn",
            privacy_filter=True,
            include_search_hop=False,
            offline=True,
        )
        tee_stages = [h["stage"] for h in tee_report["hops"]]
        self.assertNotIn("privacy_filter_tee", tee_stages)
        self.assertNotIn("semantic_search_embed", tee_stages)
        self.assertEqual(tee_report["summary"]["external_hops"], 0)

    def test_simulate_payload_dataflow_masks_secrets_and_blocks_strict_dlp(self) -> None:
        payload = f"Please inspect token={_FAKE_OPENAI_KEY} and key={_FAKE_AWS_KEY}"
        res_block = simulate_payload_dataflow(
            payload,
            profile_data=_sample_hybrid_profile(),
            profile_name="hybrid-test",
            route_id="ext-helper",
            dlp_mode="warn",
            strict_dlp=True,
        )
        self.assertFalse(res_block["allowed"])
        self.assertEqual(res_block["action"], "block")
        self.assertGreaterEqual(res_block["findings_count"], 2)
        self.assertIn("openai_key", res_block["finding_kinds"])
        self.assertIn("aws_access_key", res_block["finding_kinds"])
        self.assertEqual(res_block["target_hop"]["stage"], "primary_route:ext-helper")
        self.assertIsInstance(res_block["redacted_preview_len"], int)
        self.assertEqual(
            set(res_block.keys()),
            {
                "allowed",
                "action",
                "findings_count",
                "finding_kinds",
                "target_hop",
                "redacted_preview_len",
            },
        )
        serialized = json.dumps(res_block)
        self.assertNotIn(_FAKE_OPENAI_KEY, serialized)
        self.assertNotIn(_FAKE_AWS_KEY, serialized)

        res_redact = simulate_payload_dataflow(
            payload,
            profile_data=_sample_hybrid_profile(),
            profile_name="hybrid-test",
            dlp_mode="redact",
        )
        self.assertTrue(res_redact["allowed"])
        self.assertEqual(res_redact["action"], "redact")

        res_clean = simulate_payload_dataflow(
            "just a harmless question",
            profile_data=_sample_hybrid_profile(),
            profile_name="hybrid-test",
            strict_dlp=True,
        )
        self.assertTrue(res_clean["allowed"])
        self.assertEqual(res_clean["action"], "pass")
        self.assertEqual(res_clean["findings_count"], 0)

    def test_validate_privacy_policy_enforces_zero_external_and_dlp(self) -> None:
        hybrid_warn = explain_profile_dataflow(
            _sample_hybrid_profile(),
            profile_name="hybrid-test",
            dlp_mode="warn",
            offline=True,
        )
        v_zero = validate_privacy_policy(hybrid_warn, require_zero_external=True)
        self.assertFalse(v_zero["valid"])
        self.assertTrue(any("external hop" in msg for msg in v_zero["violations"]))

        v_dlp = validate_privacy_policy(hybrid_warn, require_dlp_on_external=True)
        self.assertFalse(v_dlp["valid"])
        self.assertTrue(any("unprotected external" in msg for msg in v_dlp["violations"]))

        hybrid_block = explain_profile_dataflow(
            _sample_hybrid_profile(),
            profile_name="hybrid-test",
            dlp_mode="block",
            offline=True,
        )
        v_ok_dlp = validate_privacy_policy(hybrid_block, require_dlp_on_external=True)
        self.assertTrue(v_ok_dlp["valid"])
        self.assertEqual(v_ok_dlp["violations"], [])

        tee_report = explain_profile_dataflow(
            _sample_tee_only_profile(),
            profile_name="tee-only",
            dlp_mode="warn",
            offline=True,
        )
        v_ok_zero = validate_privacy_policy(tee_report, require_zero_external=True)
        self.assertTrue(v_ok_zero["valid"])


class TestDelegationReceiptUC16(unittest.TestCase):
    def _tee_trust(self):
        return classify_route_trust(
            trust_tier="tee",
            transport_class="remote_https",
            e2ee=True,
            attestation_state="unchecked",
            data_policy="confidential",
            routing="selected",
        )

    def test_delegation_receipt_excludes_paths_worktrees_and_secrets(self) -> None:
        digest = hashlib.sha256(b"artifact-bytes").hexdigest()
        receipt = build_delegation_receipt(
            status="ok",
            task_class="code_audit",
            trust=self._tee_trust(),
            artifact_sha256=digest,
            bytes_written=14,
            summary=f"Checked {_FAKE_LOCAL_PATH} cleanly",
            findings_count=0,
            policy_verdict="passed",
        )
        self.assertEqual(
            set(receipt.keys()),
            {
                "schema_version",
                "kind",
                "status",
                "task_class",
                "trust",
                "artifact_sha256",
                "bytes",
                "findings_count",
                "policy_verdict",
                "summary",
            },
        )
        self.assertEqual(receipt["schema_version"], DELEGATION_RECEIPT_SCHEMA_VERSION)
        self.assertEqual(receipt["kind"], "delegation_receipt")
        self.assertEqual(receipt["artifact_sha256"], digest)
        self.assertEqual(receipt["summary"], "Summary redacted.")
        for forbidden in ("artifact", "path", "worktree", "branch", "account"):
            self.assertNotIn(forbidden, receipt)

        secret_receipt = build_delegation_receipt(
            status="error",
            task_class="audit",
            trust=self._tee_trust(),
            artifact_sha256=None,
            bytes_written=0,
            summary=f"leaked {_FAKE_OPENAI_KEY}",
            findings_count=1,
            policy_verdict="blocked",
        )
        self.assertEqual(secret_receipt["summary"], "Summary redacted.")
        self.assertNotIn(_FAKE_OPENAI_KEY, serialize_tiny_ack(secret_receipt))

        with self.assertRaises(ValueError):
            build_delegation_receipt(
                status="ok",
                task_class="audit",
                trust=self._tee_trust(),
                artifact_sha256="not-a-valid-sha256",
                bytes_written=0,
                summary="ok",
            )

        with self.assertRaises(ValueError):
            build_delegation_receipt(
                status="pending",
                task_class="audit",
                trust=self._tee_trust(),
                artifact_sha256=None,
                bytes_written=0,
                summary="ok",
            )

    def test_delegation_receipt_under_1024_bytes_and_preserves_tiny_ack(self) -> None:
        digest = hashlib.sha256(b"payload").hexdigest()
        receipt = build_delegation_receipt(
            status="ok",
            task_class="review",
            trust=self._tee_trust(),
            artifact_sha256=digest,
            bytes_written=7,
            summary="word " * 400,
            findings_count=0,
            policy_verdict="passed",
        )
        encoded = (serialize_tiny_ack(receipt) + "\n").encode("utf-8")
        self.assertLessEqual(len(encoded), MAX_DELEGATION_RECEIPT_BYTES)

        # Ensure v2.2 build_tiny_ack contract is untouched.
        ack = build_tiny_ack(
            status="ok",
            command="pro exec",
            artifact="/tmp/example.md",
            bytes_written=42,
            summary="Tiny ack preserved",
            metrics={"model": "Qwen/Qwen3.8-27B"},
            worktree="feature-branch",
        )
        self.assertEqual(ack["schema_version"], ACK_SCHEMA_VERSION)
        self.assertEqual(ack["artifact"], "/tmp/example.md")
        self.assertEqual(ack["worktree"], "feature-branch")

    def test_artifact_sink_computes_sha256_incrementally(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "out.md"
            with ArtifactSink(dest, mode=0o600) as sink:
                sink.write_chunk("hello ")
                sink.write_chunk("world\n")
                path, nbytes = sink.commit()
                digest = sink.sha256_hex
            self.assertEqual(path.read_bytes(), b"hello world\n")
            self.assertEqual(nbytes, 12)
            self.assertEqual(digest, hashlib.sha256(b"hello world\n").hexdigest())


class TestProExecFreshContextAndReceipt(unittest.TestCase):
    def _make_args(self, **overrides) -> argparse.Namespace:
        defaults = dict(
            list_models=False,
            model="Qwen/Qwen3.8-27B",
            profile=None,
            tier=None,
            budget=None,
            tee=False,
            min_context=None,
            prompt="SECRET_RAW_PROMPT_TOKEN analyze this",
            input_file=None,
            context_file=None,
            system=None,
            json_out=False,
            out=None,
            ack_json=False,
            delegation_receipt=False,
            fresh_context=False,
            strict_dlp=False,
            artifact_root=None,
            stream=True,
            e2ee=False,
            e2ee_version=4,
            show_reasoning=False,
            reasoning_effort=None,
            max_tokens=None,
            max_retries=0,
            timeout=30,
        )
        defaults.update(overrides)
        return argparse.Namespace(**defaults)

    def test_pro_exec_fresh_context_and_delegation_receipt_no_path_leak(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out_path = Path(td) / "nested" / "receipt_out.md"
            ctx_path = Path(td) / "ctx.txt"
            ctx_path.write_text("clean sanitized snippet", encoding="utf-8")

            captured_payloads: list[dict] = []

            def _fake_open(req, timeout=30):
                captured_payloads.append(json.loads(req.data.decode("utf-8")))
                return _FakeSSEResp([
                    b'data: {"choices":[{"delta":{"content":"Audit OK."}}]}\n',
                    b'data: {"choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":11,"completion_tokens":5}}\n',
                    b"data: [DONE]\n",
                ])

            args = self._make_args(
                out=str(out_path),
                context_file=str(ctx_path),
                fresh_context=True,
                delegation_receipt=True,
            )
            stdout_buf = io.StringIO()
            with (
                mock.patch.object(nearai, "load_config", return_value={"gateway_url": "https://example.invalid/v1"}),
                mock.patch.object(nearai, "resolve_api_key", return_value="sk-test-real-key-12345"),
                mock.patch.object(nearai, "load_catalog", return_value={"data": []}),
                mock.patch.object(nearai, "record_ledger_entry"),
                mock.patch.object(nearai._NO_REDIRECT_OPENER, "open", side_effect=_fake_open),
                redirect_stdout(stdout_buf),
            ):
                rc = nearai.cmd_pro_exec(args)

            self.assertEqual(rc, 0)
            self.assertEqual(len(captured_payloads), 1)
            msgs = captured_payloads[0]["messages"]
            self.assertEqual([m["role"] for m in msgs], ["system", "user"])
            self.assertIn("clean sanitized snippet", msgs[1]["content"])

            raw_out = out_path.read_bytes()
            expected_sha = hashlib.sha256(raw_out).hexdigest()
            mode = stat.S_IMODE(os.stat(out_path).st_mode)
            self.assertEqual(mode, 0o600)

            stdout_text = stdout_buf.getvalue()
            self.assertLessEqual(len(stdout_text.encode("utf-8")), MAX_DELEGATION_RECEIPT_BYTES)
            lines = [ln for ln in stdout_text.splitlines() if ln.strip()]
            self.assertEqual(len(lines), 1)
            receipt = json.loads(lines[0])
            self.assertEqual(receipt["kind"], "delegation_receipt")
            self.assertEqual(receipt["status"], "ok")
            self.assertEqual(receipt["artifact_sha256"], expected_sha)
            self.assertEqual(receipt["bytes"], len(raw_out))
            self.assertEqual(receipt["policy_verdict"], "passed")
            self.assertNotIn(str(out_path), stdout_text)
            self.assertNotIn(str(ctx_path), stdout_text)
            self.assertNotIn("SECRET_RAW_PROMPT_TOKEN", stdout_text)
            self.assertNotIn("artifact", receipt)
            self.assertNotIn("worktree", receipt)

            # --delegation-receipt without --out exits 2
            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                rc_no_out = nearai.cmd_pro_exec(self._make_args(delegation_receipt=True, out=None))
            self.assertEqual(rc_no_out, 2)

            # --context-file + --strict-dlp with secret fails closed (exit 2) before network call
            dirty_ctx = Path(td) / "dirty.txt"
            dirty_ctx.write_text(f"token={_FAKE_OPENAI_KEY}\n", encoding="utf-8")
            blocked_out = Path(td) / "blocked.md"
            blocked_stdout = io.StringIO()
            net_mock = mock.Mock(side_effect=AssertionError("network must not be called"))
            with (
                mock.patch.object(nearai, "load_config", return_value={"gateway_url": "https://example.invalid/v1"}),
                mock.patch.object(nearai, "load_catalog", return_value={"data": []}),
                mock.patch.object(nearai._NO_REDIRECT_OPENER, "open", net_mock),
                redirect_stdout(blocked_stdout),
            ):
                rc_blocked = nearai.cmd_pro_exec(
                    self._make_args(
                        out=str(blocked_out),
                        context_file=str(dirty_ctx),
                        strict_dlp=True,
                        fresh_context=True,
                        delegation_receipt=True,
                    )
                )
            self.assertEqual(rc_blocked, 2)
            net_mock.assert_not_called()
            self.assertFalse(blocked_out.exists())
            blocked_receipt = json.loads(blocked_stdout.getvalue().strip())
            self.assertEqual(blocked_receipt["status"], "error")
            self.assertEqual(blocked_receipt["policy_verdict"], "blocked")
            self.assertGreaterEqual(blocked_receipt["findings_count"], 1)
            self.assertNotIn(_FAKE_OPENAI_KEY, blocked_stdout.getvalue())


class TestPrivacyCliCommands(unittest.TestCase):
    def _run_cli(self, argv: list[str]) -> tuple[int, str, str]:
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        with (
            mock.patch.object(urllib.request, "urlopen", side_effect=AssertionError("network forbidden")),
            mock.patch.object(urllib.request.OpenerDirector, "open", side_effect=AssertionError("network forbidden")),
            redirect_stdout(out_buf),
            redirect_stderr(err_buf),
        ):
            rc = cli_main.main(argv)
        return rc, out_buf.getvalue(), err_buf.getvalue()

    def test_privacy_cli_explain_simulate_validate_offline(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            prof_path = Path(td) / "hybrid.json"
            prof_path.write_text(json.dumps(_sample_hybrid_profile()), encoding="utf-8")

            rc, out, _ = self._run_cli([
                "privacy", "explain", "--file", str(prof_path),
                "--privacy-filter", "--include-search", "--offline", "--json",
            ])
            self.assertEqual(rc, 0)
            rep = json.loads(out)
            self.assertEqual(rep["summary"]["secondary_hops"], 2)
            self.assertTrue(len(rep["secondary_advisories"]) >= 2)

            secret_file = Path(td) / "secret.txt"
            secret_file.write_text(f"API_KEY={_FAKE_OPENAI_KEY}\n", encoding="utf-8")
            rc_sim, out_sim, err_sim = self._run_cli([
                "privacy", "simulate", "--file", str(prof_path),
                "--input-file", str(secret_file), "--strict-dlp", "--offline", "--json",
            ])
            self.assertEqual(rc_sim, 2)
            sim = json.loads(out_sim)
            self.assertFalse(sim["allowed"])
            self.assertEqual(sim["action"], "block")
            self.assertNotIn(_FAKE_OPENAI_KEY, out_sim)
            self.assertNotIn(_FAKE_OPENAI_KEY, err_sim)

            rc_val_fail, out_val_fail, _ = self._run_cli([
                "privacy", "validate", "--file", str(prof_path),
                "--dlp", "warn", "--require-dlp-on-external", "--offline", "--json",
            ])
            self.assertEqual(rc_val_fail, 2)
            self.assertFalse(json.loads(out_val_fail)["valid"])

            rc_val_ok, out_val_ok, _ = self._run_cli([
                "privacy", "validate", "--file", str(prof_path),
                "--dlp", "block", "--require-dlp-on-external", "--offline", "--json",
            ])
            self.assertEqual(rc_val_ok, 0)
            self.assertTrue(json.loads(out_val_ok)["valid"])


if __name__ == "__main__":
    unittest.main()
