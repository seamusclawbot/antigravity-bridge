"""Phase S1.2 acceptance tests: ArtifactSink & opt-in tiny-ack JSON contract."""
from __future__ import annotations

import argparse
import concurrent.futures
import io
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agy_bridge.core.ack import (
    ACK_SCHEMA_VERSION,
    MAX_ACK_BYTES,
    MAX_ACK_SUMMARY_CHARS,
    ArtifactSink,
    build_tiny_ack,
    serialize_tiny_ack,
)
from agy_bridge.peers import nearai
from agy_bridge.workflows import council


def _parse_single_ack(stdout_text: str) -> dict:
    raw = stdout_text.encode("utf-8")
    assert len(raw) <= MAX_ACK_BYTES, f"ack exceeded {MAX_ACK_BYTES} bytes: {len(raw)}"
    lines = [ln for ln in stdout_text.splitlines() if ln.strip()]
    assert len(lines) == 1, f"expected exactly 1 JSON line, got {len(lines)}: {stdout_text!r}"
    obj = json.loads(lines[0])
    assert isinstance(obj, dict)
    assert obj["schema_version"] == ACK_SCHEMA_VERSION
    return obj


class _FakeSSEResp:
    """Minimal urllib response emitting bounded SSE chunks via read1/read."""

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


class _FakeE2EETransport:
    def __init__(self, status: int, chunks: list[bytes]):
        self._status = status
        self._chunks = chunks

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def send(self, method, url, *, headers, body, timeout):
        return self._status, "text/event-stream", iter(self._chunks)


def _make_pro_exec_args(**overrides) -> argparse.Namespace:
    defaults = dict(
        list_models=False,
        model="Qwen/Qwen3.8-27B",
        profile=None,
        tier=None,
        budget=None,
        tee=False,
        min_context=None,
        prompt="SECRET_PROMPT_MARKER summarize this",
        input_file=None,
        system=None,
        json_out=False,
        out=None,
        ack_json=False,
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


class TestArtifactSinkS03(unittest.TestCase):
    def test_s03_concurrent_writers_produce_valid_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "shared.md"
            payloads = [f"writer-{i}-" + ("x" * 1024) + "\n" for i in range(6)]

            def _write(idx: int) -> tuple[Path, int]:
                with ArtifactSink(dest, mode=0o600) as sink:
                    text = payloads[idx]
                    for start in range(0, len(text), 128):
                        sink.write_chunk(text[start : start + 128])
                    return sink.commit()

            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
                results = list(pool.map(_write, range(6)))

            self.assertEqual(len(results), 6)
            content = dest.read_text(encoding="utf-8")
            self.assertIn(content, payloads)
            mode = stat.S_IMODE(dest.stat().st_mode)
            self.assertEqual(mode, 0o600)
            leftovers = [p.name for p in Path(td).iterdir() if p.name.endswith(".tmp")]
            self.assertEqual(leftovers, [])

    def test_s03_rejects_symlink_destination_and_ancestor(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            real_target = root / "real.txt"
            real_target.write_text("KEEP_ME", encoding="utf-8")
            link_dest = root / "link.txt"
            link_dest.symlink_to(real_target)

            with self.assertRaises(ValueError):
                with ArtifactSink(link_dest):
                    pass
            self.assertEqual(real_target.read_text(encoding="utf-8"), "KEEP_ME")

            real_dir = root / "real_dir"
            real_dir.mkdir()
            link_dir = root / "link_dir"
            link_dir.symlink_to(real_dir)
            with self.assertRaises(ValueError):
                with ArtifactSink(link_dir / "out.txt"):
                    pass
            self.assertFalse((real_dir / "out.txt").exists())

            outside = root / "outside.txt"
            allowed = root / "allowed"
            allowed.mkdir()
            with self.assertRaises(ValueError):
                with ArtifactSink(outside, allowed_root=allowed):
                    pass

    def test_s03_abort_and_error_leave_no_partial_or_tmp(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "aborted.md"
            with self.assertRaises(RuntimeError):
                with ArtifactSink(dest) as sink:
                    sink.write_chunk("partial data")
                    raise RuntimeError("boom")
            self.assertFalse(dest.exists())
            self.assertEqual(list(Path(td).iterdir()), [])

            # Explicit abort also cleans up temp file
            sink2 = ArtifactSink(dest)
            sink2.open()
            sink2.write_chunk("more partial")
            sink2.abort()
            self.assertFalse(dest.exists())
            self.assertEqual(list(Path(td).iterdir()), [])


class TestTinyAckContract(unittest.TestCase):
    def test_build_tiny_ack_redacts_truncates_and_filters_scalars(self) -> None:
        secret = "sk-ant-" + "api03-" + "SECRETTOKEN1234567890"
        aws_key = "AKIA" + "IOSFODNN7EXAMPLE"
        ack = build_tiny_ack(
            status="ok",
            command="diff-review",
            artifact="/tmp/review.md",
            bytes_written=4120,
            summary=f"Failed with Bearer my-jwt-token-xyz {secret} {aws_key} " + ("A" * 400),
            metrics={
                "models_succeeded": 3,
                "cost_usd": 0.0124,
                "nan_val": float("nan"),
                "ok": True,
                "nested": {"drop": True},
                "list_val": [1, 2, 3],
                "note": f"key={secret}",
            },
            worktree="main",
        )
        encoded = serialize_tiny_ack(ack).encode("utf-8")
        self.assertLessEqual(len(encoded), MAX_ACK_BYTES)
        self.assertLessEqual(len(ack["summary"]), MAX_ACK_SUMMARY_CHARS)
        self.assertNotIn(secret, ack["summary"])
        self.assertNotIn(aws_key, ack["summary"])
        self.assertNotIn("my-jwt-token-xyz", ack["summary"])
        self.assertNotIn("nested", ack["metrics"])
        self.assertNotIn("list_val", ack["metrics"])
        self.assertIsNone(ack["metrics"]["nan_val"])
        self.assertNotIn(secret, ack["metrics"]["note"])
        self.assertEqual(ack["metrics"]["models_succeeded"], 3)
        self.assertEqual(ack["metrics"]["ok"], True)

    def test_build_tiny_ack_enforces_2048_byte_cap(self) -> None:
        huge_metrics = {f"k{i}": "v" * 70 for i in range(60)}
        ack = build_tiny_ack(
            status="ok",
            command="pro exec",
            artifact="/tmp/" + ("a" * 300) + ".md",
            bytes_written=999,
            summary="S" * 500,
            metrics=huge_metrics,
        )
        self.assertLessEqual(len((serialize_tiny_ack(ack) + "\n").encode("utf-8")), MAX_ACK_BYTES)


class TestProExecAckS04(unittest.TestCase):
    def test_ack_json_without_out_exits_2_before_http(self) -> None:
        args = _make_pro_exec_args(out=None, ack_json=True)
        stderr_buf = io.StringIO()
        with (
            mock.patch.object(nearai, "load_config", return_value={}),
            mock.patch.object(nearai, "resolve_api_key", side_effect=AssertionError("must not resolve key")),
            mock.patch.object(nearai._NO_REDIRECT_OPENER, "open", side_effect=AssertionError("must not open HTTP")),
            mock.patch("sys.stderr", stderr_buf),
        ):
            rc = nearai.cmd_pro_exec(args)
        self.assertEqual(rc, 2)
        self.assertIn("--out", stderr_buf.getvalue())

    def test_s04_sse_streaming_out_and_ack_json(self) -> None:
        sse_lines = [
            b'data: {"choices":[{"delta":{"content":"CHUNK_ONE "}}]}\n',
            b'data: {"choices":[{"delta":{"content":"CHUNK_TWO"}}],"usage":{"prompt_tokens":12,"completion_tokens":8}}\n',
            b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n',
            b"data: [DONE]\n",
        ]
        with tempfile.TemporaryDirectory() as td:
            out_file = Path(td) / "sse.md"
            args = _make_pro_exec_args(out=str(out_file), ack_json=True, stream=True, e2ee=False)
            stdout_buf = io.StringIO()
            with (
                mock.patch.object(nearai, "load_config", return_value={}),
                mock.patch.object(nearai, "resolve_api_key", return_value="sk-test-fake"),
                mock.patch.object(nearai, "record_ledger_entry"),
                mock.patch.object(nearai._NO_REDIRECT_OPENER, "open", return_value=_FakeSSEResp(sse_lines)),
                mock.patch("sys.stdout", stdout_buf),
            ):
                rc = nearai.cmd_pro_exec(args)

            self.assertEqual(rc, 0)
            self.assertEqual(out_file.read_text(encoding="utf-8"), "CHUNK_ONE CHUNK_TWO\n")
            ack = _parse_single_ack(stdout_buf.getvalue())
            self.assertEqual(ack["status"], "ok")
            self.assertEqual(ack["command"], "pro exec")
            self.assertEqual(ack["artifact"], str(out_file))
            self.assertEqual(ack["bytes"], len("CHUNK_ONE CHUNK_TWO\n".encode("utf-8")))
            self.assertNotIn("CHUNK_ONE", stdout_buf.getvalue())
            self.assertNotIn("SECRET_PROMPT_MARKER", stdout_buf.getvalue())
            self.assertEqual(ack["metrics"]["prompt_tokens"], 12)
            self.assertEqual(ack["metrics"]["completion_tokens"], 8)
            self.assertFalse(ack["metrics"]["e2ee"])

    def test_s04_e2ee_streaming_out_and_ack_json(self) -> None:
        chunks = [
            b'data: {"choices":[{"delta":{"content":"E2EE_ALPHA "}}]}\n',
            b'data: {"choices":[{"delta":{"content":"E2EE_BETA"}}],"usage":{"prompt_tokens":20,"completion_tokens":10}}\n',
            b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n',
            b"data: [DONE]\n",
        ]
        with tempfile.TemporaryDirectory() as td:
            out_file = Path(td) / "e2ee.md"
            args = _make_pro_exec_args(out=str(out_file), ack_json=True, stream=True, e2ee=True)
            stdout_buf = io.StringIO()
            with (
                mock.patch.object(nearai, "load_config", return_value={}),
                mock.patch.object(nearai, "resolve_api_key", return_value="sk-test-fake"),
                mock.patch.object(nearai, "record_ledger_entry"),
                mock.patch.object(nearai, "_create_e2ee_transport", return_value=_FakeE2EETransport(200, chunks)),
                mock.patch("sys.stdout", stdout_buf),
            ):
                rc = nearai.cmd_pro_exec(args)

            self.assertEqual(rc, 0)
            self.assertEqual(out_file.read_text(encoding="utf-8"), "E2EE_ALPHA E2EE_BETA\n")
            ack = _parse_single_ack(stdout_buf.getvalue())
            self.assertEqual(ack["status"], "ok")
            self.assertEqual(ack["command"], "pro exec")
            self.assertEqual(ack["artifact"], str(out_file))
            self.assertTrue(ack["metrics"]["e2ee"])
            self.assertNotIn("E2EE_ALPHA", stdout_buf.getvalue())
            self.assertNotIn("SECRET_PROMPT_MARKER", stdout_buf.getvalue())

    def test_pro_exec_stream_error_aborts_artifact_and_emits_error_ack(self) -> None:
        fake_secret = "sk-" + "testsecret" + "value123456"
        bad_lines = [
            b'data: {"choices":[{"delta":{"content":"PARTIAL_BODY"}}]}\n',
            f'data: {{"error":{{"message":"failed with {fake_secret}"}}}}\n'.encode("utf-8"),
        ]
        with tempfile.TemporaryDirectory() as td:
            out_file = Path(td) / "fail.md"
            args = _make_pro_exec_args(out=str(out_file), ack_json=True, stream=True, e2ee=False)
            stdout_buf = io.StringIO()
            with (
                mock.patch.object(nearai, "load_config", return_value={}),
                mock.patch.object(nearai, "resolve_api_key", return_value="sk-test-fake"),
                mock.patch.object(nearai, "record_ledger_entry"),
                mock.patch.object(nearai._NO_REDIRECT_OPENER, "open", return_value=_FakeSSEResp(bad_lines)),
                mock.patch("sys.stdout", stdout_buf),
            ):
                rc = nearai.cmd_pro_exec(args)

            self.assertEqual(rc, 1)
            self.assertFalse(out_file.exists())
            self.assertEqual(list(Path(td).iterdir()), [])
            ack = _parse_single_ack(stdout_buf.getvalue())
            self.assertEqual(ack["status"], "error")
            self.assertIsNone(ack["artifact"])
            self.assertNotIn(fake_secret, ack["summary"])

    def test_pro_exec_out_symlink_rejected_with_error_ack_before_http(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "real.md"
            target.write_text("KEEP", encoding="utf-8")
            link = Path(td) / "sym.md"
            link.symlink_to(target)
            args = _make_pro_exec_args(out=str(link), ack_json=True)
            stdout_buf = io.StringIO()
            with (
                mock.patch.object(nearai, "load_config", return_value={}),
                mock.patch.object(nearai, "resolve_api_key", side_effect=AssertionError("must not resolve key")),
                mock.patch("sys.stdout", stdout_buf),
            ):
                rc = nearai.cmd_pro_exec(args)
            self.assertEqual(rc, 2)
            self.assertEqual(target.read_text(encoding="utf-8"), "KEEP")
            ack = _parse_single_ack(stdout_buf.getvalue())
            self.assertEqual(ack["status"], "error")
            self.assertIsNone(ack["artifact"])


class TestCouncilAckContract(unittest.TestCase):
    def test_council_ack_json_without_out_exits_2_before_network(self) -> None:
        args = argparse.Namespace(
            output=None,
            ack_json=True,
            artifact_root=None,
        )
        with mock.patch.object(council, "run_council", side_effect=AssertionError("must not run council")):
            rc = council.cmd_council(args, default_diff=True)
        self.assertEqual(rc, 2)

    def test_council_and_diff_review_out_and_redacted_error_ack(self) -> None:
        fake_report = {
            "panel": ["m1", "m2"],
            "succeeded": 2,
            "failed": 0,
            "privacy": {"dlp_mode": "warn"},
            "consensus_issues": [{"title": "Issue A", "severity": "high"}],
            "unique_catches": [{"title": "Issue B", "severity": "medium"}],
            "members": [
                {"model": "m1", "ok": True, "cost_usd": 0.005},
                {"model": "m2", "ok": True, "cost_usd": 0.007},
            ],
        }
        with tempfile.TemporaryDirectory() as td:
            out_file = Path(td) / "review.md"
            args = argparse.Namespace(
                gateway=None,
                preset="tee-security",
                models="m1,m2",
                tee_only=False,
                prompt="check code",
                files=None,
                diff=False,
                staged=False,
                range_spec=None,
                diff_file=None,
                local_url=None,
                allow_lan=False,
                timeout=30.0,
                dlp=None,
                strict_dlp=False,
                privacy_filter=False,
                json_out=False,
                output=str(out_file),
                ack_json=True,
                artifact_root=str(td),
            )
            stdout_buf = io.StringIO()
            with (
                mock.patch.object(council, "load_config", return_value={}),
                mock.patch.object(council, "load_catalog", return_value={"models": []}),
                mock.patch.object(council, "resolve_council_panel", return_value=["m1", "m2"]),
                mock.patch.object(council, "collect_review_input", return_value=("diff text", {"source": "prompt"})),
                mock.patch.object(council, "resolve_api_key", return_value="sk-fake"),
                mock.patch.object(council, "run_council", return_value=dict(fake_report)),
                mock.patch("sys.stdout", stdout_buf),
            ):
                rc = council.cmd_diff_review(args)
            self.assertEqual(rc, 0)
            self.assertIn("Antigravity Bridge Council Review", out_file.read_text(encoding="utf-8"))
            ack = _parse_single_ack(stdout_buf.getvalue())
            self.assertEqual(ack["status"], "ok")
            self.assertEqual(ack["command"], "diff-review")
            self.assertEqual(ack["metrics"]["models_succeeded"], 2)
            self.assertEqual(ack["metrics"]["consensus_issues"], 1)
            self.assertEqual(ack["metrics"]["unique_catches"], 1)
            self.assertAlmostEqual(ack["metrics"]["cost_usd"], 0.012, places=6)

            # All-failed report with secret in member error -> redacted error ack
            fail_report = {
                "panel": ["m1"],
                "succeeded": 0,
                "failed": 1,
                "consensus_issues": [],
                "unique_catches": [],
                "members": [{"model": "m1", "ok": False, "error": "auth failed sk-secret999999999999"}],
            }
            stdout_buf2 = io.StringIO()
            with (
                mock.patch.object(council, "load_config", return_value={}),
                mock.patch.object(council, "load_catalog", return_value={"models": []}),
                mock.patch.object(council, "resolve_council_panel", return_value=["m1"]),
                mock.patch.object(council, "collect_review_input", return_value=("diff text", {"source": "prompt"})),
                mock.patch.object(council, "resolve_api_key", return_value="sk-fake"),
                mock.patch.object(council, "run_council", return_value=fail_report),
                mock.patch("sys.stdout", stdout_buf2),
            ):
                rc2 = council.cmd_council(args, default_diff=False)
            self.assertEqual(rc2, 1)
            ack2 = _parse_single_ack(stdout_buf2.getvalue())
            self.assertEqual(ack2["status"], "error")
            self.assertIsNone(ack2["artifact"])
            self.assertNotIn("sk-secret999999999999", ack2["summary"])


if __name__ == "__main__":
    unittest.main()
