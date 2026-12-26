"""Tests for v2.6 Phase 3: NVIDIA NIM prototyping tier, UC18 two-tier eval_bench, history, Harbor/OTel, and CLI."""
from __future__ import annotations

import contextlib
import io
import json
import os
import stat
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from agy_bridge.cli import main as cli_main
from agy_bridge.core import ledger, providers, router
from agy_bridge.peers import local, nearai
from agy_bridge.workflows import eval_bench


class TestNimProviderAndConnectGuard(unittest.TestCase):
    def test_nim_provider_descriptor_unknown_pricing_and_non_tee(self) -> None:
        desc = providers.get_provider("nim")
        self.assertIsNotNone(desc)
        assert desc is not None
        self.assertEqual(desc.provider_id, "nim")
        self.assertEqual(desc.peer, "nim")
        self.assertEqual(desc.kind, "cloud")
        self.assertEqual(desc.default_url, "https://integrate.api.nvidia.com/v1")
        self.assertEqual(desc.trusted_origin, ("https", "integrate.api.nvidia.com", 443))
        self.assertEqual(desc.api_key_env, "NVIDIA_API_KEY")
        self.assertEqual(desc.default_context, 131072)
        self.assertEqual(desc.discovery_mode, "openai")
        self.assertFalse(desc.force_strip_effort)
        self.assertFalse(desc.tee_capable)
        self.assertEqual(desc.pricing_source, "unknown")
        self.assertTrue(desc.connect_preset)

        self.assertIn("nim", router.CLOUD_PRESETS)
        self.assertEqual(
            router.TRUSTED_PRESET_ORIGINS["nim"],
            (("https", "integrate.api.nvidia.com", 443), "NVIDIA_API_KEY", "https://integrate.api.nvidia.com/v1"),
        )
        self.assertIn("nim", ledger.KNOWN_PEERS)
        self.assertEqual(ledger.infer_peer(caller="connect:nim"), "nim")
        self.assertEqual(ledger.infer_peer(caller="nim"), "nim")
        self.assertEqual(ledger.infer_peer(caller="nvidia-proto"), "nim")
        self.assertEqual(ledger.infer_peer(caller="minimal-run"), "nearai")
        self.assertEqual(local.NIM_MAX_RPM, 40)
        self.assertIn("nim", local.CONNECT_PRESET_NAMES)

    def test_connect_nim_dry_run_and_prefix_warning_no_secret_echo(self) -> None:
        bad_key = "wrongprefix-" + "secret-9999"
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        with (
            mock.patch.dict(os.environ, {"NVIDIA_API_KEY": bad_key}, clear=False),
            contextlib.redirect_stdout(out_buf),
            contextlib.redirect_stderr(err_buf),
        ):
            rc = cli_main.main(
                ["connect", "nim", "--model", "meta/llama-3.1-70b-instruct", "--dry-run", "--json"]
            )
        self.assertEqual(rc, 0)
        payload = json.loads(out_buf.getvalue())
        self.assertEqual(payload["peer"], "nim")
        self.assertEqual(payload["upstream_url"], "https://integrate.api.nvidia.com/v1")
        stderr_text = err_buf.getvalue()
        self.assertIn("40 RPM", stderr_text)
        self.assertIn("unknown trial pricing", stderr_text)
        self.assertIn("--dlp redact", stderr_text)
        self.assertIn("--strict-dlp", stderr_text)
        self.assertIn("nvapi-", stderr_text)
        self.assertNotIn(bad_key, out_buf.getvalue())
        self.assertNotIn(bad_key, stderr_text)

        good_key = "nvapi-" + "demo-1234"
        out_buf2 = io.StringIO()
        err_buf2 = io.StringIO()
        with (
            mock.patch.dict(os.environ, {"NVIDIA_API_KEY": good_key}, clear=False),
            contextlib.redirect_stdout(out_buf2),
            contextlib.redirect_stderr(err_buf2),
        ):
            rc2 = cli_main.main(
                ["connect", "nim", "--model", "meta/llama-3.1-70b-instruct", "--dry-run", "--json"]
            )
        self.assertEqual(rc2, 0)
        stderr_text2 = err_buf2.getvalue()
        self.assertIn("40 RPM", stderr_text2)
        self.assertNotIn("does not start with the expected", stderr_text2)
        self.assertNotIn(good_key, out_buf2.getvalue())
        self.assertNotIn(good_key, stderr_text2)


class TestEvalBenchTier1AndTier2(unittest.TestCase):
    def test_tier1_qualification_excludes_non_tool_and_flags_nim_prototyping(self) -> None:
        cands = [
            {
                "model_id": "deepseek-ai/DeepSeek-V4.1-Flash-1017",
                "provider": "nearai",
                "tee_eligible": True,
                "tool_calling_ok": True,
                "structured_json_ok": True,
                "streaming_ok": True,
                "context_window": 1000000,
                "ttft_ms": 210.0,
            },
            {
                "model_id": "chat-only-model",
                "provider": "nearai",
                "tee_eligible": True,
                "tool_calling_ok": False,
                "structured_json_ok": True,
                "streaming_ok": True,
                "context_window": 32768,
            },
            {
                "model_id": "meta/llama-3.1-70b-instruct",
                "provider": "nim",
                "tool_calling_ok": True,
                "structured_json_ok": True,
                "streaming_ok": True,
                "context_window": 131072,
            },
        ]
        res = eval_bench.qualify_candidates(cands, task_class="agentic", offline=True)
        self.assertEqual(len(res), 3)

        by_id = {r["model_id"]: r for r in res}
        ds = by_id["deepseek-ai/DeepSeek-V4.1-Flash-1017"]
        self.assertTrue(ds["eligible"])
        self.assertEqual(ds["trust"]["execution_location"], "provider_tee")
        self.assertFalse(ds["prototyping_only"])
        self.assertEqual(ds["pricing_status"], "catalog")

        chat = by_id["chat-only-model"]
        self.assertFalse(chat["eligible"])
        self.assertIn("tool_calling_unsupported", chat["exclusion_reasons"])

        nim = by_id["meta/llama-3.1-70b-instruct"]
        self.assertTrue(nim["eligible"])
        self.assertTrue(nim["prototyping_only"])
        self.assertEqual(nim["max_rpm"], 40)
        self.assertEqual(nim["pricing_status"], "unknown_rate_limited_trial")
        self.assertEqual(nim["trust"]["execution_location"], "external")

    def test_cost_per_successful_task_never_coerces_unknown_to_zero(self) -> None:
        # Catalog priced
        cat = eval_bench.compute_cost_per_successful_task(
            passed_tasks=2,
            total_tasks=4,
            hops=[
                {"provider": "nearai", "pricing_status": "catalog", "cost_usd": 0.02},
                {"provider": "nearai", "pricing_status": "catalog", "cost_usd": 0.04},
            ],
        )
        self.assertFalse(cat["pricing_incomplete"])
        self.assertEqual(cat["pricing_status"], "catalog")
        self.assertAlmostEqual(cat["total_measured_cost_usd"], 0.06)
        self.assertAlmostEqual(cat["cost_per_successful_task_usd"], 0.03)

        # Zero passed tasks => None (no division by zero)
        zero_pass = eval_bench.compute_cost_per_successful_task(
            passed_tasks=0,
            total_tasks=2,
            hops=[{"provider": "nearai", "pricing_status": "catalog", "cost_usd": 0.05}],
        )
        self.assertIsNone(zero_pass["cost_per_successful_task_usd"])

        # Local free hardware => explicit $0.00 free_local
        loc = eval_bench.compute_cost_per_successful_task(
            passed_tasks=2,
            total_tasks=2,
            hops=[{"provider": "ollama", "peer": "local"}],
        )
        self.assertFalse(loc["pricing_incomplete"])
        self.assertEqual(loc["pricing_status"], "free_local")
        self.assertEqual(loc["cost_per_successful_task_usd"], 0.0)

        # Unknown / trial / NIM => None, pricing_incomplete=True
        nim_cost = eval_bench.compute_cost_per_successful_task(
            passed_tasks=3,
            total_tasks=3,
            hops=[{"provider": "nim", "peer": "nim", "cost_usd": 0.0}],
        )
        self.assertTrue(nim_cost["pricing_incomplete"])
        self.assertEqual(nim_cost["pricing_status"], "unknown_rate_limited_trial")
        self.assertIsNone(nim_cost["cost_per_successful_task_usd"])

        # Mixed catalog + unknown => incomplete
        mixed = eval_bench.compute_cost_per_successful_task(
            passed_tasks=2,
            total_tasks=2,
            hops=[
                {"provider": "nearai", "pricing_status": "catalog", "cost_usd": 0.01},
                {"provider": "openai", "pricing_status": "unknown"},
            ],
        )
        self.assertTrue(mixed["pricing_incomplete"])
        self.assertIsNone(mixed["cost_per_successful_task_usd"])

    def test_multi_model_team_eval_and_non_equivalence_flag(self) -> None:
        tasks = [{"id": "t1", "prompt": "Fix bug A"}, {"id": "t2", "prompt": "Fix bug B"}]
        team = {
            "team_id": "hybrid-trio",
            "prompt_profile": "full",
            "roles": {
                "planner": {"provider": "nearai", "model_id": "deepseek-ai/DeepSeek-V4.1-Flash-1017", "tee_eligible": True},
                "coder": {"provider": "ollama", "model_id": "qwen2.5-coder:7b"},
                "reviewer": {"provider": "nearai", "model_id": "Qwen/Qwen3.8-27B", "tee_eligible": True},
            },
        }
        solo = {
            "model_id": "gemma-4-e2b",
            "provider": "litert",
            "prompt_profile": "lightweight",
        }

        def _fake_exec(*, candidate, task, sandbox_mode):
            if candidate.get("team_id") == "hybrid-trio":
                return {
                    "passed": task["id"] == "t1",
                    "ttft_ms": 180.0,
                    "duration_ms": 900.0,
                    "hops": [
                        {"role": "planner", "model_id": "deepseek-ai/DeepSeek-V4.1-Flash-1017", "provider": "nearai", "pricing_status": "catalog", "input_tokens": 200, "output_tokens": 100, "cost_usd": 0.004},
                        {"role": "coder", "model_id": "qwen2.5-coder:7b", "provider": "ollama", "peer": "local", "input_tokens": 500, "output_tokens": 300},
                        {"role": "reviewer", "model_id": "Qwen/Qwen3.8-27B", "provider": "nearai", "pricing_status": "catalog", "input_tokens": 300, "output_tokens": 100, "cost_usd": 0.006},
                    ],
                }
            return {
                "passed": True,
                "ttft_ms": 95.0,
                "duration_ms": 400.0,
                "input_tokens": 150,
                "output_tokens": 80,
            }

        # Reject missing / invalid sandbox_mode
        with self.assertRaises(ValueError):
            eval_bench.run_empirical_eval(candidates=[solo], tasks=tasks, sandbox_mode="none", executor=_fake_exec)
        with self.assertRaises(ValueError):
            eval_bench.run_empirical_eval(candidates=[solo], tasks=tasks, sandbox_mode=None, executor=_fake_exec)

        # Reject concurrent loop against NIM
        with self.assertRaises(ValueError):
            eval_bench.run_empirical_eval(
                candidates=[{"model_id": "meta/llama-3.1-70b-instruct", "provider": "nim"}],
                tasks=tasks,
                sandbox_mode="disposable_tempdir",
                max_workers=2,
                executor=_fake_exec,
            )

        report = eval_bench.run_empirical_eval(
            candidates=[team, solo],
            tasks=tasks,
            sandbox_mode="disposable_tempdir",
            executor=_fake_exec,
        )
        self.assertTrue(report["non_equivalent_comparison"])
        self.assertTrue(any("prompt_profile_mismatch" in r for r in report["non_equivalence_reasons"]))
        self.assertEqual(report["results"][0]["candidate_id"], "gemma-4-e2b")
        team_row = next(r for r in report["results"] if r["team_id"] == "hybrid-trio")
        self.assertEqual(team_row["pricing_status"], "mixed_catalog_and_free_local")
        self.assertAlmostEqual(team_row["cost_per_successful_task_usd"], 0.02)
        self.assertEqual(set(team_row["role_breakdown"].keys()), {"planner", "coder", "reviewer"})
        self.assertEqual(team_row["role_breakdown"]["coder"]["cost_usd"], 0.0)
        self.assertAlmostEqual(team_row["role_breakdown"]["planner"]["cost_usd"], 0.008)
        self.assertAlmostEqual(team_row["role_breakdown"]["reviewer"]["cost_usd"], 0.012)

    def test_harbor_export_blocks_secrets_and_adds_gcs_notice(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            clean_out = Path(tmpdir) / "harbor_clean.json"
            clean_tasks = [{"id": "t1", "prompt": "Implement binary search in Python."}]
            summary = eval_bench.export_harbor_bundle(clean_tasks, clean_out)
            self.assertEqual(summary["task_count"], 1)
            self.assertIn("Google Cloud Storage", summary["gcs_disclosure_notice"])
            data = json.loads(clean_out.read_text(encoding="utf-8"))
            self.assertEqual(data["harbor_spec_version"], eval_bench.HARBOR_SPEC_VERSION)
            self.assertIn("Google Cloud Storage", data["gcs_disclosure_notice"])
            mode = stat.S_IMODE(os.stat(clean_out).st_mode)
            self.assertEqual(mode, 0o600)

            bad_out = Path(tmpdir) / "harbor_bad.json"
            fake_secret = "sk-" + ("AbCd1234" * 4)
            bad_tasks = [{"id": "t_secret", "prompt": f"Use token {fake_secret} to call API"}]
            with self.assertRaises(ValueError) as ctx:
                eval_bench.export_harbor_bundle(bad_tasks, bad_out)
            self.assertIn("openai_key", str(ctx.exception))
            self.assertNotIn(fake_secret, str(ctx.exception))
            self.assertFalse(bad_out.exists())

    def test_otel_trace_ingestion_produces_canonical_ranking(self) -> None:
        trace = {
            "resourceSpans": [
                {
                    "scopeSpans": [
                        {
                            "spans": [
                                {
                                    "startTimeUnixNano": "1000000000",
                                    "endTimeUnixNano": "1500000000",
                                    "attributes": [
                                        {"key": "gen_ai.request.model", "value": {"stringValue": "model-fast"}},
                                        {"key": "agy.provider", "value": {"stringValue": "nearai"}},
                                        {"key": "agy.tee_eligible", "value": {"boolValue": True}},
                                        {"key": "gen_ai.usage.input_tokens", "value": {"intValue": "100"}},
                                        {"key": "gen_ai.usage.output_tokens", "value": {"intValue": "50"}},
                                        {"key": "agy.task.passed", "value": {"boolValue": True}},
                                        {"key": "agy.ttft_ms", "value": {"doubleValue": 120.0}},
                                        {"key": "agy.pricing_status", "value": {"stringValue": "catalog"}},
                                        {"key": "agy.cost_usd", "value": {"doubleValue": 0.01}},
                                    ],
                                },
                                {
                                    "startTimeUnixNano": "2000000000",
                                    "endTimeUnixNano": "2800000000",
                                    "attributes": [
                                        {"key": "gen_ai.request.model", "value": {"stringValue": "model-pricey"}},
                                        {"key": "agy.provider", "value": {"stringValue": "nearai"}},
                                        {"key": "gen_ai.usage.input_tokens", "value": {"intValue": "200"}},
                                        {"key": "gen_ai.usage.output_tokens", "value": {"intValue": "100"}},
                                        {"key": "agy.task.passed", "value": {"boolValue": True}},
                                        {"key": "agy.ttft_ms", "value": {"doubleValue": 250.0}},
                                        {"key": "agy.pricing_status", "value": {"stringValue": "catalog"}},
                                        {"key": "agy.cost_usd", "value": {"doubleValue": 0.05}},
                                    ],
                                },
                                {
                                    "startTimeUnixNano": "3000000000",
                                    "endTimeUnixNano": "3400000000",
                                    "attributes": [
                                        {"key": "gen_ai.request.model", "value": {"stringValue": "meta/llama-3.1-70b-instruct"}},
                                        {"key": "agy.provider", "value": {"stringValue": "nim"}},
                                        {"key": "gen_ai.usage.input_tokens", "value": {"intValue": "100"}},
                                        {"key": "gen_ai.usage.output_tokens", "value": {"intValue": "50"}},
                                        {"key": "agy.task.passed", "value": {"boolValue": True}},
                                        {"key": "agy.ttft_ms", "value": {"doubleValue": 80.0}},
                                    ],
                                },
                            ]
                        }
                    ]
                }
            ]
        }
        ranked = eval_bench.ingest_otel_eval_trace(trace)
        self.assertEqual([r["model_id"] for r in ranked], ["model-fast", "model-pricey", "meta/llama-3.1-70b-instruct"])
        self.assertEqual(ranked[0]["duration_ms_avg"], 500.0)
        self.assertTrue(ranked[2]["prototyping_only"])
        self.assertIsNone(ranked[2]["cost_per_successful_task_usd"])
        self.assertEqual(ranked[2]["pricing_status"], "unknown_rate_limited_trial")


class TestEvalHistoryRecommendAndCLI(unittest.TestCase):
    def test_eval_history_append_rank_purge_and_excludes_nim_from_prod_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            hist = Path(tmpdir) / "eval_history.jsonl"
            # Raw prompt field must be stripped before persistence.
            saved = eval_bench.append_eval_history(
                {
                    "candidate_id": "prod-tee-model",
                    "model_id": "deepseek-ai/DeepSeek-V4.1-Flash-1017",
                    "provider": "nearai",
                    "peer": "nearai",
                    "task_class": "agentic",
                    "passed_tasks": 9,
                    "total_tasks": 10,
                    "pass_rate": 0.9,
                    "cost_per_successful_task_usd": 0.012,
                    "pricing_status": "catalog",
                    "pricing_incomplete": False,
                    "ttft_ms_p50": 180.0,
                    "trust": {"execution_location": "provider_tee", "eligibility": "eligible"},
                    "prompt": "RAW_PROMPT_SHOULD_NOT_BE_STORED",
                },
                history_path=hist,
            )
            self.assertNotIn("prompt", saved)
            raw_text = hist.read_text(encoding="utf-8")
            self.assertNotIn("RAW_PROMPT_SHOULD_NOT_BE_STORED", raw_text)
            self.assertEqual(stat.S_IMODE(os.stat(hist).st_mode), 0o600)

            eval_bench.append_eval_history(
                {
                    "candidate_id": "nim-proto",
                    "model_id": "meta/llama-3.1-70b-instruct",
                    "provider": "nim",
                    "peer": "nim",
                    "task_class": "agentic",
                    "passed_tasks": 10,
                    "total_tasks": 10,
                    "pass_rate": 1.0,
                    "cost_per_successful_task_usd": 0.0,
                    "ttft_ms_p50": 90.0,
                    "trust": {"execution_location": "external", "eligibility": "ineligible"},
                },
                history_path=hist,
            )

            eval_bench.append_eval_history(
                {
                    "candidate_id": "ext-model",
                    "model_id": "openai/gpt-5.4-nano",
                    "provider": "nearai",
                    "peer": "nearai",
                    "task_class": "agentic",
                    "passed_tasks": 9,
                    "total_tasks": 10,
                    "pass_rate": 0.9,
                    "cost_per_successful_task_usd": None,
                    "pricing_status": "unknown",
                    "pricing_incomplete": True,
                    "ttft_ms_p50": 100.0,
                    "trust": {"execution_location": "external", "eligibility": "ineligible"},
                },
                history_path=hist,
            )

            # Default excludes NIM prototyping and places priced before None
            default_rank = eval_bench.rank_from_eval_history(
                task_class="agentic", exclude_prototyping=True, history_path=hist
            )
            self.assertEqual([r["candidate_id"] for r in default_rank], ["prod-tee-model", "ext-model"])

            # TEE-only filter
            tee_rank = eval_bench.rank_from_eval_history(
                task_class="agentic", tee_only=True, history_path=hist
            )
            self.assertEqual([r["candidate_id"] for r in tee_rank], ["prod-tee-model"])

            # Including prototyping shows NIM forced to unknown_rate_limited_trial and None cost
            all_rank = eval_bench.rank_from_eval_history(
                task_class="agentic", exclude_prototyping=False, history_path=hist
            )
            self.assertEqual(all_rank[0]["candidate_id"], "nim-proto")
            self.assertIsNone(all_rank[0]["cost_per_successful_task_usd"])
            self.assertEqual(all_rank[0]["pricing_status"], "unknown_rate_limited_trial")

            # Symlink rejection
            sym = Path(tmpdir) / "sym_history.jsonl"
            sym.symlink_to(hist)
            with self.assertRaises(ValueError):
                eval_bench.load_eval_history(history_path=sym)
            with self.assertRaises(ValueError):
                eval_bench.append_eval_history({"candidate_id": "x"}, history_path=sym)
            with self.assertRaises(ValueError):
                eval_bench.purge_eval_history(history_path=sym)

            purged = eval_bench.purge_eval_history(history_path=hist)
            self.assertTrue(purged["removed"])
            self.assertFalse(hist.exists())
            self.assertEqual(eval_bench.load_eval_history(history_path=hist), [])

    def test_pro_recommend_uses_eval_history_evidence_safely(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            hist = Path(tmpdir) / "eval_history.jsonl"
            eval_bench.append_eval_history(
                {
                    "candidate_id": "nim-proto",
                    "model_id": "meta/llama-3.1-70b-instruct",
                    "provider": "nim",
                    "peer": "nim",
                    "task_class": "agentic",
                    "passed_tasks": 10,
                    "total_tasks": 10,
                    "pass_rate": 1.0,
                    "ttft_ms_p50": 50.0,
                    "trust": {"execution_location": "external", "eligibility": "ineligible"},
                },
                history_path=hist,
            )
            eval_bench.append_eval_history(
                {
                    "candidate_id": "deepseek-ai/DeepSeek-V4.1-Flash-1017",
                    "model_id": "deepseek-ai/DeepSeek-V4.1-Flash-1017",
                    "provider": "nearai",
                    "peer": "nearai",
                    "task_class": "agentic",
                    "passed_tasks": 9,
                    "total_tasks": 10,
                    "pass_rate": 0.9,
                    "cost_per_successful_task_usd": 0.008,
                    "pricing_status": "catalog",
                    "pricing_incomplete": False,
                    "ttft_ms_p50": 175.0,
                    "trust": {"execution_location": "provider_tee", "eligibility": "eligible"},
                },
                history_path=hist,
            )

            out_buf = io.StringIO()
            with (
                mock.patch.object(eval_bench, "EVAL_HISTORY_PATH", hist),
                contextlib.redirect_stdout(out_buf),
            ):
                rc = nearai.cmd_pro_recommend(
                    types.SimpleNamespace(query="code review this pull request", as_json=True)
                )
            self.assertEqual(rc, 0)
            payload = json.loads(out_buf.getvalue())
            ev = payload.get("eval_history_evidence")
            self.assertIsNotNone(ev)
            self.assertEqual(ev["model_id"], "deepseek-ai/DeepSeek-V4.1-Flash-1017")
            self.assertNotEqual(ev["provider"], "nim")
            self.assertAlmostEqual(ev["cost_per_successful_task_usd"], 0.008)

            # Absent history keeps baseline shape without eval_history_evidence
            missing_hist = Path(tmpdir) / "does_not_exist.jsonl"
            out_buf2 = io.StringIO()
            with (
                mock.patch.object(eval_bench, "EVAL_HISTORY_PATH", missing_hist),
                contextlib.redirect_stdout(out_buf2),
            ):
                rc2 = nearai.cmd_pro_recommend(
                    types.SimpleNamespace(query="code review this pull request", as_json=True)
                )
            self.assertEqual(rc2, 0)
            payload2 = json.loads(out_buf2.getvalue())
            self.assertNotIn("eval_history_evidence", payload2)

    def test_cli_eval_subcommands_offline_and_sandbox_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            tasks_file = root / "tasks.json"
            cands_file = root / "cands.json"
            hist_file = root / "eval_history.jsonl"
            harbor_out = root / "harbor.json"
            harbor_bad = root / "harbor_bad.json"
            otel_file = root / "otel.json"

            tasks_file.write_text(
                json.dumps([{"id": "t1", "prompt": "Write a pure function to sum integers."}]),
                encoding="utf-8",
            )
            cands_file.write_text(
                json.dumps([
                    {
                        "model_id": "meta/llama-3.1-70b-instruct",
                        "provider": "nim",
                        "task_results": [
                            {"task_id": "t1", "passed": True, "ttft_ms": 110.0, "input_tokens": 50, "output_tokens": 30}
                        ],
                    }
                ]),
                encoding="utf-8",
            )

            # 1. qualify --offline --json
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli_main.main(["eval", "qualify", "--offline", "--json"])
            self.assertEqual(rc, 0)
            qual_data = json.loads(buf.getvalue())
            self.assertTrue(qual_data["offline"])
            self.assertGreaterEqual(len(qual_data["candidates"]), 1)

            # 2. run missing/invalid sandbox_mode => exit 2
            err_buf = io.StringIO()
            with contextlib.redirect_stderr(err_buf):
                rc_bad_sb = cli_main.main([
                    "eval", "run",
                    "--candidates", str(cands_file),
                    "--tasks", str(tasks_file),
                    "--sandbox-mode", "none",
                ])
            self.assertEqual(rc_bad_sb, 2)

            # 3. run NIM with max-workers=2 => exit 2
            err_buf2 = io.StringIO()
            with contextlib.redirect_stderr(err_buf2):
                rc_nim_conc = cli_main.main([
                    "eval", "run",
                    "--candidates", str(cands_file),
                    "--tasks", str(tasks_file),
                    "--sandbox-mode", "disposable_tempdir",
                    "--max-workers", "2",
                ])
            self.assertEqual(rc_nim_conc, 2)

            # 4. export-harbor clean vs secret-blocked
            buf_h = io.StringIO()
            with contextlib.redirect_stdout(buf_h):
                rc_h = cli_main.main([
                    "eval", "export-harbor",
                    "--tasks", str(tasks_file),
                    "--out", str(harbor_out),
                    "--json",
                ])
            self.assertEqual(rc_h, 0)
            self.assertIn("Google Cloud Storage", json.loads(buf_h.getvalue())["gcs_disclosure_notice"])

            bad_tasks = root / "bad_tasks.json"
            fake_tok = "ghp_" + ("A1b2C3d4" * 4)
            bad_tasks.write_text(json.dumps([{"id": "t_bad", "prompt": f"token={fake_tok}"}]), encoding="utf-8")
            err_h = io.StringIO()
            with contextlib.redirect_stderr(err_h):
                rc_hb = cli_main.main([
                    "eval", "export-harbor",
                    "--tasks", str(bad_tasks),
                    "--out", str(harbor_bad),
                ])
            self.assertEqual(rc_hb, 2)
            self.assertFalse(harbor_bad.exists())

            # 5. ingest-otel --record-history + rank + history show/purge
            otel_file.write_text(
                json.dumps({
                    "spans": [
                        {
                            "duration_ms": 420.0,
                            "attributes": {
                                "gen_ai.request.model": "qwen2.5-coder:7b",
                                "agy.provider": "ollama",
                                "gen_ai.usage.input_tokens": 120,
                                "gen_ai.usage.output_tokens": 60,
                                "agy.task.passed": True,
                                "agy.ttft_ms": 95.0,
                            },
                        }
                    ]
                }),
                encoding="utf-8",
            )
            buf_o = io.StringIO()
            with contextlib.redirect_stdout(buf_o):
                rc_o = cli_main.main([
                    "eval", "ingest-otel",
                    "--input", str(otel_file),
                    "--record-history",
                    "--history", str(hist_file),
                    "--json",
                ])
            self.assertEqual(rc_o, 0)
            self.assertEqual(json.loads(buf_o.getvalue())["count"], 1)

            buf_r = io.StringIO()
            with contextlib.redirect_stdout(buf_r):
                rc_r = cli_main.main(["eval", "rank", "--history", str(hist_file), "--json"])
            self.assertEqual(rc_r, 0)
            self.assertEqual(json.loads(buf_r.getvalue())["results"][0]["model_id"], "qwen2.5-coder:7b")

            buf_show = io.StringIO()
            with contextlib.redirect_stdout(buf_show):
                rc_s = cli_main.main(["eval", "history", "--action", "show", "--history", str(hist_file), "--json"])
            self.assertEqual(rc_s, 0)
            self.assertEqual(json.loads(buf_show.getvalue())["count"], 1)

            buf_purge = io.StringIO()
            with contextlib.redirect_stdout(buf_purge):
                rc_p = cli_main.main(["eval", "history", "--action", "purge", "--history", str(hist_file), "--json"])
            self.assertEqual(rc_p, 0)
            self.assertTrue(json.loads(buf_purge.getvalue())["removed"])


if __name__ == "__main__":
    unittest.main()
