"""Offline mock-transport tests for v2.7 Phase 2 (`agy-bridge batch` + `eval decisions`)."""
from __future__ import annotations

import io
import json
import os
import stat
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from agy_bridge.cli import main as cli_main
from agy_bridge.core.providers import batch_capable_providers, get_provider
from agy_bridge.workflows import batch as batch_wf
from agy_bridge.workflows import decisions_eval as dec_wf


def _synthetic_api_key() -> str:
    # Constructed dynamically to avoid tripping static secret-hygiene regexes.
    return "sk-" + "proj-" + ("A1b2C3d4" * 3)


def _synthetic_gemini_key() -> str:
    return "test_" + "gemini_" + "token_" + "value_012345"


class _RecordingTransport:
    def __init__(self, responses: list[tuple[int, dict | bytes]]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, str, dict[str, str], bytes | None, float]] = []

    def __call__(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes | None,
        timeout: float,
    ) -> tuple[int, bytes]:
        self.calls.append((method, url, dict(headers), body, timeout))
        if not self.responses:
            raise AssertionError(f"Unexpected HTTP call: {method} {url}")
        status, payload = self.responses.pop(0)
        if isinstance(payload, bytes):
            return status, payload
        return status, json.dumps(payload).encode("utf-8")


def _write_jsonl(path: Path, rows: list[dict]) -> Path:
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return path


class TestV27Phase2BatchAndDecisions(unittest.TestCase):
    def test_provider_descriptor_batch_capability(self) -> None:
        gemini = get_provider("gemini")
        self.assertIsNotNone(gemini)
        assert gemini is not None
        self.assertEqual(gemini.batch_protocol, "gemini")
        self.assertEqual(gemini.batch_api_base, "https://generativelanguage.googleapis.com/v1beta")
        capable = batch_capable_providers()
        self.assertIn("gemini", capable)
        self.assertNotIn("ollama", capable)

    def test_batch_submit_blocks_secrets_in_block_mode_and_makes_zero_calls(self) -> None:
        secret = _synthetic_api_key()
        transport = _RecordingTransport([])
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            inp = _write_jsonl(td / "jobs.jsonl", [{"key": "k1", "prompt": f"Analyze {secret}"}])
            with self.assertRaises(ValueError) as ctx:
                batch_wf.submit_batch(
                    inp,
                    dlp_mode="block",
                    manifest_dir=td / "manifests",
                    api_key=_synthetic_gemini_key(),
                    transport=transport,
                )
            msg = str(ctx.exception)
            self.assertIn("Layer-A DLP blocked", msg)
            self.assertNotIn(secret, msg)
            self.assertEqual(transport.calls, [])

    def test_batch_submit_redacts_secrets_in_redact_mode(self) -> None:
        secret = _synthetic_api_key()
        gkey = _synthetic_gemini_key()
        transport = _RecordingTransport([
            (200, {"name": "batches/job123", "metadata": {"state": "BATCH_STATE_PENDING"}}),
        ])
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            mdir = td / "manifests"
            inp = _write_jsonl(td / "jobs.jsonl", [{"key": "k1", "prompt": f"Token is {secret}"}])
            res = batch_wf.submit_batch(
                inp,
                dlp_mode="redact",
                manifest_dir=mdir,
                api_key=gkey,
                transport=transport,
            )
            self.assertEqual(len(transport.calls), 1)
            method, url, headers, body, _timeout = transport.calls[0]
            self.assertEqual(method, "POST")
            self.assertTrue(url.endswith("/models/gemini-2.5-flash:batchGenerateContent"))
            self.assertNotIn("key=", url)
            self.assertEqual(headers.get("x-goog-api-key"), gkey)
            assert body is not None
            body_text = body.decode("utf-8")
            self.assertNotIn(secret, body_text)
            self.assertIn("[REDACTED:openai_key]", body_text)
            self.assertEqual(res["dlp_findings_redacted"], 1)
            self.assertEqual(res["pricing_status"], "unknown")
            self.assertFalse(res["spend_fuse_enforced"])
            manifest_file = mdir / f"{res['job_id']}.json"
            self.assertEqual(stat.S_IMODE(os.lstat(manifest_file).st_mode), 0o600)
            self.assertNotIn(gkey, manifest_file.read_text(encoding="utf-8"))

    def test_batch_submit_rejects_off_warn_dlp_and_tee_only_and_binary_blobs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            valid = _write_jsonl(td / "valid.jsonl", [{"key": "a", "prompt": "hello"}])
            for bad_dlp in ("off", "warn"):
                with self.assertRaises(ValueError):
                    batch_wf.submit_batch(valid, dlp_mode=bad_dlp, dry_run=True, manifest_dir=td / "m")

            with self.assertRaises(ValueError) as ctx_tee:
                batch_wf.submit_batch(valid, tee_only=True, dry_run=True, manifest_dir=td / "m")
            self.assertIn("non-TEE", str(ctx_tee.exception))

            bin_file = td / "bin.jsonl"
            bin_file.write_bytes(b'{"prompt":"hi"}\x00\n')
            with self.assertRaises(ValueError):
                batch_wf.submit_batch(bin_file, dry_run=True, manifest_dir=td / "m")

            media_file = _write_jsonl(
                td / "media.jsonl",
                [{"contents": [{"parts": [{"inlineData": {"mimeType": "image/png", "data": "abcd"}}]}]}],
            )
            with self.assertRaises(ValueError):
                batch_wf.submit_batch(media_file, dry_run=True, manifest_dir=td / "m")

            uri_file = _write_jsonl(
                td / "uri.jsonl",
                [{"prompt": "data:image/png;base64,iVBORw0KGgo="}],
            )
            with self.assertRaises(ValueError):
                batch_wf.submit_batch(uri_file, dry_run=True, manifest_dir=td / "m")

            sym_file = td / "link.jsonl"
            os.symlink(valid, sym_file)
            with self.assertRaises(ValueError):
                batch_wf.submit_batch(sym_file, dry_run=True, manifest_dir=td / "m")

    def test_batch_submit_idempotency_prevents_blind_resubmission(self) -> None:
        gkey = _synthetic_gemini_key()
        transport = _RecordingTransport([
            (200, {"name": "batches/first", "metadata": {"state": "BATCH_STATE_PENDING"}}),
            (200, {"name": "batches/second", "metadata": {"state": "BATCH_STATE_PENDING"}}),
        ])
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            mdir = td / "manifests"
            inp = _write_jsonl(td / "jobs.jsonl", [{"key": "k1", "prompt": "Summarize changelog"}])

            dry = batch_wf.submit_batch(inp, dry_run=True, manifest_dir=mdir, transport=transport)
            self.assertTrue(dry["dry_run"])
            self.assertEqual(transport.calls, [])
            self.assertFalse(mdir.exists())

            first = batch_wf.submit_batch(inp, manifest_dir=mdir, api_key=gkey, transport=transport)
            self.assertFalse(first["reused_existing"])
            self.assertEqual(len(transport.calls), 1)

            second = batch_wf.submit_batch(inp, manifest_dir=mdir, api_key=gkey, transport=transport)
            self.assertTrue(second["reused_existing"])
            self.assertEqual(second["remote_job_name"], "batches/first")
            self.assertEqual(len(transport.calls), 1)

            third = batch_wf.submit_batch(
                inp,
                manifest_dir=mdir,
                api_key=gkey,
                force_resubmit=True,
                transport=transport,
            )
            self.assertFalse(third["reused_existing"])
            self.assertEqual(third["remote_job_name"], "batches/second")
            self.assertEqual(len(transport.calls), 2)

    def test_batch_status_fetch_and_0600_artifact_sink_permissions(self) -> None:
        gkey = _synthetic_gemini_key()
        transport = _RecordingTransport([
            (200, {"name": "batches/b42", "metadata": {"state": "BATCH_STATE_PENDING"}}),
            (200, {"name": "batches/b42", "metadata": {"state": "BATCH_STATE_RUNNING", "batchStats": {"requestCount": 2}}}),
            (
                200,
                {
                    "name": "batches/b42",
                    "metadata": {"state": "BATCH_STATE_SUCCEEDED"},
                    "response": {
                        "inlinedResponses": {
                            "inlinedResponses": [
                                {
                                    "metadata": {"key": "k1"},
                                    "response": {"candidates": [{"content": {"parts": [{"text": "ok one"}]}}]},
                                },
                                {
                                    "metadata": {"key": "k2"},
                                    "error": {"message": f"bad request {gkey}"},
                                },
                            ]
                        }
                    },
                },
            ),
        ])
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            mdir = td / "manifests"
            inp = _write_jsonl(td / "jobs.jsonl", [{"key": "k1", "prompt": "p1"}, {"key": "k2", "prompt": "p2"}])
            sub = batch_wf.submit_batch(inp, manifest_dir=mdir, api_key=gkey, transport=transport)
            job_id = sub["job_id"]

            st = batch_wf.get_batch_status(job_id, manifest_dir=mdir, api_key=gkey, transport=transport)
            self.assertEqual(st["state"], "running")
            self.assertEqual(st["pricing_status"], "unknown")
            self.assertFalse(st["spend_fuse_enforced"])

            out_file = td / "results.jsonl"
            fetched = batch_wf.fetch_batch_results(
                job_id,
                out_file,
                manifest_dir=mdir,
                api_key=gkey,
                transport=transport,
            )
            self.assertEqual(fetched["result_count"], 2)
            self.assertEqual(fetched["ok_count"], 1)
            self.assertEqual(fetched["error_count"], 1)
            self.assertEqual(stat.S_IMODE(os.lstat(out_file).st_mode), 0o600)
            lines = [json.loads(line) for line in out_file.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(lines[0]["text"], "ok one")
            self.assertEqual(lines[1]["status"], "error")

            manifest_data = json.loads((mdir / f"{job_id}.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest_data["output_sha256"], fetched["output_sha256"])
            self.assertEqual(stat.S_IMODE(os.lstat(mdir / f"{job_id}.json").st_mode), 0o600)
            self.assertNotIn(gkey, json.dumps(manifest_data))

    def test_batch_cancel_guards_succeeded_job_and_cancels_pending_job(self) -> None:
        gkey = _synthetic_gemini_key()
        transport = _RecordingTransport([
            (200, {"name": "batches/done1", "metadata": {"state": "BATCH_STATE_SUCCEEDED"}}),
            (200, {"name": "batches/done1", "metadata": {"state": "BATCH_STATE_SUCCEEDED"}}),
            (200, {}),
            (200, {"name": "batches/run1", "metadata": {"state": "BATCH_STATE_RUNNING"}}),
            (200, {}),
        ])
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            mdir = td / "manifests"
            # Succeeded job guarded without force
            with self.assertRaises(ValueError) as ctx:
                batch_wf.cancel_batch("batches/done1", manifest_dir=mdir, api_key=gkey, transport=transport)
            self.assertIn("inlinedResponses", str(ctx.exception))
            self.assertEqual(len(transport.calls), 1)
            self.assertEqual(transport.calls[0][0], "GET")

            # Force override calls :cancel
            forced = batch_wf.cancel_batch(
                "batches/done1",
                manifest_dir=mdir,
                force=True,
                api_key=gkey,
                transport=transport,
            )
            self.assertEqual(forced["state"], "cancelled")
            self.assertEqual(transport.calls[2][0], "POST")
            self.assertTrue(transport.calls[2][1].endswith("/batches/done1:cancel"))

            # Running job cancels cleanly
            cancelled = batch_wf.cancel_batch("batches/run1", manifest_dir=mdir, api_key=gkey, transport=transport)
            self.assertEqual(cancelled["state"], "cancelled")
            self.assertEqual(cancelled["cancellation_semantics"], "best_effort_async")
            self.assertEqual(cancelled["pricing_status"], "unknown")

    def test_decisions_eval_blocks_prohibited_tasks_and_secrets(self) -> None:
        secret = _synthetic_api_key()
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            ds = _write_jsonl(
                td / "cases.jsonl",
                [
                    {
                        "id": "c1",
                        "input": "sanitized triage item",
                        "questions": {"is_urgent": {"type": "noul", "instructions": "Urgent?"}},
                        "expected": {"is_urgent": True},
                        "model_pred": {"is_urgent": {"value": True}},
                    }
                ],
            )
            for bad_task in ("privacy_filter", "authorization", "authz", "access_control", "dlp"):
                with self.assertRaises(ValueError) as ctx:
                    dec_wf.evaluate_decisions_dataset(ds, task=bad_task)
                self.assertIn("prohibited", str(ctx.exception).lower())

            ds_secret = _write_jsonl(
                td / "secret.jsonl",
                [
                    {
                        "id": "s1",
                        "input": f"leaked {secret} in urgent outage",
                        "questions": {"is_urgent": {"type": "noul", "instructions": "Urgent?"}},
                        "expected": {"is_urgent": True},
                        "model_pred": {"is_urgent": {"value": True}},
                    }
                ],
            )
            with self.assertRaises(ValueError) as ctx_dlp:
                dec_wf.evaluate_decisions_dataset(ds_secret, task="sanitized_triage", dlp_mode="block")
            self.assertNotIn(secret, str(ctx_dlp.exception))
            self.assertIn("Layer-A DLP blocked", str(ctx_dlp.exception))

            redacted = dec_wf.evaluate_decisions_dataset(ds_secret, task="sanitized_triage", dlp_mode="redact")
            self.assertEqual(redacted["dlp_findings_redacted"], 1)

    def test_decisions_eval_offline_and_mock_live_scoring_and_watch_metadata(self) -> None:
        gkey = _synthetic_gemini_key()
        cases = [
            {
                "id": "c1",
                "input": "Duplicate crash with same root cause regression in parser",
                "questions": {
                    "is_dup": {"type": "noul", "instructions": "Is this a duplicate finding?"},
                    "bucket": {
                        "type": "choice",
                        "instructions": "Select bucket",
                        "criteria": {"parser": "parser crash bugs", "docs": "documentation typos"},
                    },
                    "severity": {
                        "type": "score",
                        "instructions": "Rate severity",
                        "legend": ["low", "medium", "critical"],
                    },
                },
                "expected": {"is_dup": True, "bucket": "parser", "severity": 2},
                "model_pred": {
                    "is_dup": {"probability": 0.92},
                    "bucket": {"probabilities": {"parser": 0.88, "docs": 0.12}},
                    "severity": {"score": 2},
                },
            }
        ]
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            ds = _write_jsonl(td / "dec.jsonl", cases)

            off = dec_wf.evaluate_decisions_dataset(ds, task="council_clustering", model="decision-1")
            self.assertEqual(off["mode"], "offline")
            self.assertEqual(off["model"], "gemini-decision-1")
            self.assertEqual(off["model_accuracy"], 1.0)
            self.assertEqual(off["evaluated_questions"], 3)
            self.assertEqual(off["pricing_status"], "unknown")
            self.assertEqual(off["watch_status"], "watch_non_tee_eval_only")
            self.assertEqual(off["trust"]["execution_location"], "external")
            self.assertIn("layer_b_privacy_filter", off["prohibited_uses"])

            transport = _RecordingTransport([
                (
                    200,
                    {
                        "decisions": {
                            "is_dup": {"value": True},
                            "bucket": {"choice": "parser"},
                            "severity": {"score": 2},
                        }
                    },
                )
            ])
            live = dec_wf.evaluate_decisions_dataset(
                ds,
                task="council_clustering",
                model="decision-2",
                live=True,
                api_key=gkey,
                transport=transport,
            )
            self.assertEqual(live["mode"], "live")
            self.assertEqual(live["model"], "gemini-decision-2")
            self.assertEqual(live["model_accuracy"], 1.0)
            self.assertEqual(len(transport.calls), 1)
            method, url, headers, _body, _timeout = transport.calls[0]
            self.assertEqual(method, "POST")
            self.assertEqual(url, dec_wf.DECISIONS_API_ENDPOINT)
            self.assertEqual(headers.get("x-goog-api-key"), gkey)

    def test_batch_and_decisions_cli_e2e(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            batch_in = _write_jsonl(td / "b.jsonl", [{"key": "x1", "prompt": "Hello world"}])
            out_buf = io.StringIO()
            with redirect_stdout(out_buf):
                rc = cli_main.main([
                    "batch", "submit",
                    "--input", str(batch_in),
                    "--manifest-dir", str(td / "manifests"),
                    "--dry-run",
                    "--json",
                ])
            self.assertEqual(rc, 0)
            payload = json.loads(out_buf.getvalue())
            self.assertTrue(payload["dry_run"])
            self.assertEqual(payload["pricing_status"], "unknown")

            dec_in = _write_jsonl(
                td / "d.jsonl",
                [
                    {
                        "id": "d1",
                        "input": "urgent outage blocking deploy",
                        "questions": {"urgent": {"type": "noul", "instructions": "Urgent?"}},
                        "expected": {"urgent": True},
                        "model_pred": {"urgent": {"value": True}},
                    }
                ],
            )
            dec_out = td / "dec_report.json"
            out_buf2 = io.StringIO()
            with redirect_stdout(out_buf2):
                rc2 = cli_main.main([
                    "eval", "decisions",
                    "--input", str(dec_in),
                    "--task", "sanitized_triage",
                    "--out", str(dec_out),
                    "--json",
                ])
            self.assertEqual(rc2, 0)
            rep = json.loads(out_buf2.getvalue())
            self.assertEqual(rep["watch_status"], "watch_non_tee_eval_only")
            self.assertEqual(stat.S_IMODE(os.lstat(dec_out).st_mode), 0o600)

            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                rc3 = cli_main.main([
                    "eval", "decisions",
                    "--input", str(dec_in),
                    "--task", "privacy_filter",
                ])
            self.assertEqual(rc3, 2)
            self.assertIn("prohibited", err_buf.getvalue().lower())


if __name__ == "__main__":
    unittest.main()
