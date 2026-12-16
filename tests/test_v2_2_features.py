"""Offline unit tests for Phase V2.2 features: council, diff-review, and unified cross-peer ledger."""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

_ROOT = Path(__file__).resolve().parents[1]
_SRC = _ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from agy_bridge.cli import main as cli_main
from agy_bridge.core import ledger as ledger_mod
from agy_bridge.peers import nearai as nearai_mod
from agy_bridge.workflows import council as council_mod


class TestPhaseV22Council(unittest.TestCase):
    def test_tee_security_preset_and_tee_only_enforcement(self):
        panel = council_mod.resolve_council_panel(preset="tee-security")
        self.assertEqual(len(panel), 3)
        for mid in panel:
            self.assertTrue(council_mod.is_model_tee(mid), f"{mid} must be TEE")

        with self.assertRaises(ValueError):
            council_mod.resolve_council_panel(
                preset="tee-security",
                models_csv="Qwen/Qwen3.8-27B,grok-4.7",
            )

        with self.assertRaises(ValueError):
            council_mod.resolve_council_panel(
                preset="frontier",
                models_csv="openai/gpt-6.3-astra,Qwen/Qwen3.8-27B",
                tee_only=True,
            )

    def test_parallel_fanout_and_consensus_synthesis(self):
        seen_threads: set[int] = set()
        lock = threading.Lock()

        def fake_invoker(model, review_text, **kwargs):
            with lock:
                seen_threads.add(threading.get_ident())
            time.sleep(0.02)
            if model == "openai/gpt-6.3-astra":
                findings = [
                    {
                        "title": "Missing path traversal guard in upload handler",
                        "severity": "high",
                        "location": "proxy.py:42",
                        "description": "User-supplied path segments are joined without normalization.",
                        "recommendation": "Use posixpath.normpath and reject '..'.",
                    },
                    {
                        "title": "Unbounded regex backtracking",
                        "severity": "medium",
                        "location": "privacy.py:88",
                        "description": "Nested quantifier could stall on long lines.",
                        "recommendation": "Limit input line length.",
                    },
                ]
            elif model == "anthropic/claude-sonnet-5-5":
                findings = [
                    {
                        "title": "Path traversal guard missing in upload handler",
                        "severity": "critical",
                        "location": "proxy.py:42",
                        "description": "Path segments allow '..' traversal before normalization.",
                        "recommendation": "Normalize with posixpath.normpath and reject parent refs.",
                    },
                ]
            else:
                findings = [
                    {
                        "title": "Stale cache TTL default",
                        "severity": "low",
                        "location": "catalog.py:12",
                        "description": "Default TTL could be shorter.",
                        "recommendation": "Document TTL.",
                    },
                ]
            return {
                "model": model,
                "peer": "grok" if model.startswith("grok-") else "nearai",
                "ok": True,
                "summary": f"Reviewed by {model}",
                "findings": findings,
                "raw_text": json.dumps({"findings": findings}),
                "prompt_tokens": 100,
                "completion_tokens": 50,
                "latency_ms": 20,
                "error": "",
            }

        report = council_mod.run_council(
            review_text="def upload(): pass",
            panel=["openai/gpt-6.3-astra", "anthropic/claude-sonnet-5-5", "grok-4.7"],
            invoker=fake_invoker,
        )
        self.assertEqual(report["succeeded"], 3)
        self.assertEqual(report["failed"], 0)
        self.assertGreaterEqual(len(seen_threads), 2)
        self.assertEqual(len(report["consensus_issues"]), 1)
        self.assertEqual(report["consensus_issues"][0]["severity"], "critical")
        self.assertEqual(report["consensus_issues"][0]["agreement_count"], 2)
        self.assertEqual(len(report["unique_catches"]), 2)

        md = council_mod.format_council_markdown(report)
        self.assertIn("## Consensus Issues (1)", md)
        self.assertIn("## Unique Catches (2)", md)
        self.assertIn("Missing path traversal guard", md)

    def test_partial_failure_resilience(self):
        def fake_invoker(model, review_text, **kwargs):
            if model == "grok-4.7":
                return {
                    "model": model,
                    "peer": "grok",
                    "ok": False,
                    "summary": "",
                    "findings": [],
                    "raw_text": "",
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "latency_ms": 5,
                    "error": "HTTP 503 upstream timeout",
                }
            return {
                "model": model,
                "peer": "nearai",
                "ok": True,
                "summary": "ok",
                "findings": [
                    {
                        "title": "Integer overflow check",
                        "severity": "medium",
                        "location": "settings.py:10",
                        "description": "Validate positive integer.",
                        "recommendation": "Clamp to >= 1.",
                    }
                ],
                "raw_text": "",
                "prompt_tokens": 50,
                "completion_tokens": 20,
                "latency_ms": 10,
                "error": "",
            }

        report = council_mod.run_council(
            review_text="x = 1",
            panel=["openai/gpt-6.3-astra", "anthropic/claude-sonnet-5-5", "grok-4.7"],
            invoker=fake_invoker,
        )
        self.assertEqual(report["succeeded"], 2)
        self.assertEqual(report["failed"], 1)
        self.assertEqual(len(report["consensus_issues"]), 1)
        md = council_mod.format_council_markdown(report)
        self.assertIn("ERROR: HTTP 503 upstream timeout", md)

    def test_dlp_and_privacy_filter_on_non_tee_vs_tee(self):
        secret_prompt = "Check this key: sk-ant-api03-abcdefghijklmnopqrstuvwxyz123456"
        dispatched: list[str] = []

        def capture_invoker(model, review_text, **kwargs):
            dispatched.append(review_text)
            return {
                "model": model,
                "peer": "nearai",
                "ok": True,
                "summary": "ok",
                "findings": [],
                "raw_text": "",
                "prompt_tokens": 10,
                "completion_tokens": 5,
                "latency_ms": 1,
                "error": "",
            }

        # 1. strict-dlp blocks non-TEE panel
        with self.assertRaises(PermissionError):
            council_mod.run_council(
                review_text=secret_prompt,
                panel=["openai/gpt-6.3-astra", "grok-4.7"],
                strict_dlp=True,
                invoker=capture_invoker,
            )
        self.assertEqual(dispatched, [])

        # 2. dlp=redact masks secret before non-TEE dispatch
        council_mod.run_council(
            review_text=secret_prompt,
            panel=["openai/gpt-6.3-astra", "grok-4.7"],
            dlp_mode="redact",
            invoker=capture_invoker,
        )
        self.assertTrue(all("[REDACTED:anthropic_key]" in txt for txt in dispatched))
        self.assertTrue(all("sk-ant-api03" not in txt for txt in dispatched))

        # 3. privacy-filter fails closed when TEE classifier flags content
        with mock.patch.object(
            council_mod,
            "check_privacy_filter_tee",
            return_value={"checked": True, "flagged": True, "categories": ["credentials"], "error": ""},
        ):
            with self.assertRaises(PermissionError):
                council_mod.run_council(
                    review_text="normal looking text",
                    panel=["openai/gpt-6.3-astra", "grok-4.7"],
                    privacy_filter=True,
                    invoker=capture_invoker,
                )

        # 4. tee-security panel allows auditing raw secrets without blocking
        dispatched.clear()
        council_mod.run_council(
            review_text=secret_prompt,
            panel=list(council_mod.COUNCIL_PRESETS["tee-security"]),
            strict_dlp=True,
            invoker=capture_invoker,
        )
        self.assertEqual(len(dispatched), 3)
        self.assertTrue(all("sk-ant-api03" in txt for txt in dispatched))

    def test_diff_review_cli_and_council_skill(self):
        with tempfile.TemporaryDirectory() as tmp:
            diff_p = Path(tmp) / "sample.diff"
            diff_p.write_text("diff --git a/a.py b/a.py\n+print('hi')\n", encoding="utf-8")

            fake_report = {
                "panel": ["Qwen/Qwen3.8-27B", "Qwen/Qwen3.8-27B-abliterated"],
                "succeeded": 2,
                "failed": 0,
                "privacy": {"has_non_tee": False},
                "consensus_issues": [],
                "unique_catches": [],
                "members": [],
            }
            with mock.patch.object(council_mod, "run_council", return_value=fake_report), \
                 mock.patch("builtins.print") as mock_print:
                rc = cli_main.main([
                    "diff-review",
                    "--preset", "tee-security",
                    "--models", "Qwen/Qwen3.8-27B,Qwen/Qwen3.8-27B-abliterated",
                    "--diff-file", str(diff_p),
                    "--json",
                ])
                self.assertEqual(rc, 0)
                out = json.loads(mock_print.call_args[0][0])
                self.assertEqual(out["succeeded"], 2)
                self.assertEqual(out["input"]["sources"], ["diff_file"])

        skill_md = nearai_mod.render_council_skill()
        self.assertIn("name: agy-council", skill_md)
        self.assertIn("agy-bridge diff-review", skill_md)


class TestPhaseV22UnifiedLedger(unittest.TestCase):
    def test_v1_backwards_compat_local_savings_since_and_by_peer(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger_file = Path(tmp) / "usage_ledger.jsonl"
            now = time.time()
            # Seed one old v1 entry (45 days ago, no peer/savings fields) and one recent v1 entry
            old_v1 = {
                "timestamp": now - (45 * 86400),
                "model": "moonshotai/kimi-k3",
                "prompt_tokens": 1000,
                "completion_tokens": 500,
                "cost_usd": 0.01,
                "caller": "pro exec",
            }
            recent_v1 = {
                "timestamp": now - 3600,
                "model": "Qwen/Qwen3.8-27B",
                "prompt_tokens": 2000,
                "completion_tokens": 1000,
                "cost_usd": 0.02,
                "caller": "pro exec",
            }
            ledger_file.write_text(
                json.dumps(old_v1) + "\n" + json.dumps(recent_v1) + "\n",
                encoding="utf-8",
            )

            with mock.patch.object(ledger_mod, "LEDGER_PATH", ledger_file), \
                 mock.patch.object(ledger_mod, "load_catalog", return_value={"models": []}):
                # Record a local (lobster) entry and a grok entry
                local_entry = ledger_mod.record_ledger_entry(
                    "Qwen3.5-2B-Q4_K_M", 10_000, 5_000, caller="lobster-edge", peer="local"
                )
                self.assertEqual(local_entry["peer"], "local")
                self.assertEqual(local_entry["cost_usd"], 0.0)
                self.assertGreater(local_entry["estimated_savings_usd"], 0.0)

                grok_entry = ledger_mod.record_ledger_entry(
                    "grok-4.7", 500, 200, caller="council", peer="grok", cost_usd=0.005
                )
                self.assertEqual(grok_entry["peer"], "grok")

                # Filter --since 30d excludes the 45-day-old v1 entry
                recent = ledger_mod.load_ledger_entries(since="30d", now=now)
                self.assertEqual(len(recent), 3)
                summary = ledger_mod.summarize_ledger(recent)
                self.assertAlmostEqual(summary["total_cost_usd"], 0.025)
                self.assertGreater(summary["total_estimated_savings_usd"], 0.0)
                self.assertEqual(set(summary["by_peer"].keys()), {"nearai", "local", "grok"})

                # CLI `agy-bridge ledger --by-peer --since 30d --json`
                with mock.patch("builtins.print") as mock_print:
                    rc = cli_main.main(["ledger", "--by-peer", "--since", "30d", "--json"])
                    self.assertEqual(rc, 0)
                    payload = json.loads(mock_print.call_args[0][0])
                    self.assertEqual(payload["total_calls"], 3)
                    self.assertIn("local", payload["by_peer"])


if __name__ == "__main__":
    unittest.main()
