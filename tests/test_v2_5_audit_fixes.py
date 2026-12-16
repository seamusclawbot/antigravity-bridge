"""Regression tests for Phase V2.5 dual-peer audit remediations."""
from __future__ import annotations

import argparse
import io
import json
import os
import tempfile
import time
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

from agy_bridge.core import ledger as _ledger
from agy_bridge.core import privacy as _privacy
from agy_bridge.core import proxy as _proxy
from agy_bridge.peers import local as _local
from agy_bridge.workflows import council as _council


class TestV25AuditFixes(unittest.TestCase):
    def test_privacy_redacts_finding_preview_and_merges_overlaps(self):
        secret = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2"
        text = f"token={secret}"
        hits = _privacy.scan_text_for_secrets(text)
        self.assertTrue(hits)
        for h in hits:
            self.assertNotIn(secret, h["match"])
            self.assertIn("[REDACTED]", h["match"])

        cleaned, _ = _privacy.redact_text_secrets(text)
        self.assertNotIn(secret, cleaned)
        self.assertEqual(_privacy.provider_trust_class("not-a-dict"), "unknown")
        self.assertEqual(_privacy.normalize_dlp_mode("   "), _privacy.DEFAULT_DLP_MODE)
        with self.assertRaises(ValueError):
            _privacy.normalize_dlp_mode("bogus", strict=True)

    def test_proxy_double_encode_traversal_and_half_open_single_flight(self):
        self.assertTrue(_proxy._has_unsafe_path_segments("/v1/%252e%252e%252fadmin"))
        self.assertFalse(_proxy._has_unsafe_path_segments("/v1/chat/completions"))

        cb = _proxy.CircuitBreaker(failure_threshold=1, cooldown_seconds=0.05)
        cb.record_failure("m1")
        self.assertFalse(cb.allow_probe("m1"))
        time.sleep(0.06)
        self.assertTrue(cb.allow_probe("m1"))
        # Second concurrent caller must wait while first probe is in flight
        self.assertFalse(cb.allow_probe("m1"))
        cb.record_success("m1")
        self.assertTrue(cb.allow_probe("m1"))

        self.assertEqual(_proxy.GatewayProxyHandler._safe_int("bad"), 0)
        self.assertEqual(_proxy.GatewayProxyHandler._safe_int(42), 42)

    def test_council_git_diff_option_injection_and_word_boundary_severity(self):
        with self.assertRaises(ValueError):
            _council._run_git_diff(range_spec="--output=/tmp/pwn")
        parsed = _council.parse_member_response("- Highlights missing validation check in parser")
        self.assertEqual(len(parsed["findings"]), 1)
        self.assertEqual(parsed["findings"][0]["severity"], "medium")

    def test_ledger_tolerates_corrupt_lines(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "usage_ledger.jsonl"
            good = json.dumps({"timestamp": 1000.0, "model": "m1", "prompt_tokens": 10, "completion_tokens": 5})
            p.write_text(good + "\n{corrupt_json\n" + good + "\n", encoding="utf-8")
            with mock.patch.object(_ledger, "LEDGER_PATH", p):
                entries = _ledger.load_ledger_entries()
        self.assertEqual(len(entries), 2)

    def test_local_ollama_host_validation_and_api_key_env_guard(self):
        with mock.patch.dict(os.environ, {"OLLAMA_HOST": "http://"}):
            self.assertEqual(_local._ollama_default_url(), "http://127.0.0.1:11434/v1")
        with mock.patch.dict(os.environ, {"OLLAMA_HOST": "127.0.0.1:99999"}):
            self.assertEqual(_local._ollama_default_url(), "http://127.0.0.1:11434/v1")

        args = argparse.Namespace(
            url="http://127.0.0.1:8080/v1",
            api_key="",
            api_key_env="PATH",
            model="test-model",
            context=4096,
            dry_run=True,
        )
        err_buf = io.StringIO()
        with redirect_stderr(err_buf):
            rc = _local.cmd_local_model_run(args)
        self.assertEqual(rc, 1)
        self.assertIn("--api-key-env", err_buf.getvalue())
