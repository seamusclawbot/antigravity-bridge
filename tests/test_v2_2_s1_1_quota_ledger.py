"""Offline acceptance tests for Phase S1.1: fs_safe, quota telemetry, and locked ledger."""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

_ROOT = Path(__file__).resolve().parents[1]
_SRC = _ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from agy_bridge.cli import main as cli_main
from agy_bridge.core import fs_safe as fs_safe_mod
from agy_bridge.core import ledger as ledger_mod
from agy_bridge.core import quota as quota_mod


class TestSafeAtomicWriteText(unittest.TestCase):
    def test_writes_atomically_with_mode_0600_and_no_leftover_tmp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dest = root / "nested" / "snapshot.json"
            written = fs_safe_mod.safe_atomic_write_text(
                dest, '{"ok": true}\n', mode=0o600, allowed_root=root
            )
            self.assertEqual(written, dest)
            self.assertEqual(dest.read_text(encoding="utf-8"), '{"ok": true}\n')
            self.assertEqual(stat.S_IMODE(dest.stat().st_mode), 0o600)
            leftovers = list(dest.parent.glob("*.tmp"))
            self.assertEqual(leftovers, [])

    def test_rejects_symlink_target_without_modifying_real_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real = root / "real.txt"
            real.write_text("original", encoding="utf-8")
            link = root / "link.txt"
            link.symlink_to(real)

            with self.assertRaises(ValueError):
                fs_safe_mod.safe_atomic_write_text(link, "tampered", allowed_root=root)
            self.assertEqual(real.read_text(encoding="utf-8"), "original")

            with self.assertRaises(ValueError):
                fs_safe_mod.safe_atomic_write_text(link, "tampered")
            self.assertEqual(real.read_text(encoding="utf-8"), "original")

    def test_rejects_symlink_parent_with_and_without_allowed_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real_dir = root / "real_dir"
            real_dir.mkdir()
            link_dir = root / "link_dir"
            link_dir.symlink_to(real_dir)
            dest = link_dir / "out.txt"

            with self.assertRaises(ValueError):
                fs_safe_mod.safe_atomic_write_text(dest, "data", allowed_root=root)
            with self.assertRaises(ValueError):
                fs_safe_mod.safe_atomic_write_text(dest, "data")
            self.assertFalse((real_dir / "out.txt").exists())

    def test_rejects_root_escape_directory_and_overwrite_false(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            allowed = base / "allowed"
            allowed.mkdir()
            escaped = allowed / ".." / "outside.txt"
            with self.assertRaises(ValueError):
                fs_safe_mod.safe_atomic_write_text(escaped, "nope", allowed_root=allowed)
            self.assertFalse((base / "outside.txt").exists())

            subdir = allowed / "dir"
            subdir.mkdir()
            with self.assertRaises(ValueError):
                fs_safe_mod.safe_atomic_write_text(subdir, "nope", allowed_root=allowed)

            target = allowed / "existing.txt"
            target.write_text("first", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                fs_safe_mod.safe_atomic_write_text(
                    target, "second", allowed_root=allowed, overwrite=False
                )
            self.assertEqual(target.read_text(encoding="utf-8"), "first")
            self.assertEqual(list(allowed.glob("*.tmp")), [])


class TestQuotaTelemetry(unittest.TestCase):
    def test_s06_hung_subprocess_killed_within_deadline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pid_file = Path(tmp) / "child.pid"
            # Write a tiny helper script that records its PID and sleeps 30s.
            script = Path(tmp) / "hang.py"
            script.write_text(
                f"import os, time\n"
                f"open({str(pid_file)!r}, 'w').write(str(os.getpid()))\n"
                f"time.sleep(30)\n",
                encoding="utf-8",
            )
            fake_bin = Path(tmp) / "fake_colab"
            fake_bin.write_text(
                f"#!/bin/sh\nexec {sys.executable} {script}\n",
                encoding="utf-8",
            )
            fake_bin.chmod(0o755)

            def _fake_which(name: str):
                if name == "colab":
                    return str(fake_bin)
                return None

            start = time.monotonic()
            with mock.patch.object(quota_mod.shutil, "which", side_effect=_fake_which), \
                 mock.patch.object(quota_mod, "collect_ledger_summary", return_value={"since": "24h", "calls": 0, "total_cost_usd": 0.0, "total_local_savings_usd": 0.0, "by_peer": {}, "corrupt_lines": 0}):
                snap = quota_mod.collect_quota_snapshot(timeout=1.5)
            elapsed = time.monotonic() - start

            self.assertLess(elapsed, 3.0, f"Hung probe took too long: {elapsed:.2f}s")
            self.assertEqual(snap["colab"]["status"], "timeout")
            self.assertIsNone(snap["colab"]["balance_cu"])
            self.assertIsNone(snap["colab"]["usage_rate_cu_hr"])
            self.assertIsNone(snap["colab"]["active_assignments"])
            self.assertEqual(snap["antigravity"]["status"], "unavailable")
            self.assertEqual(snap["grok"]["status"], "unavailable")

            # Confirm child actually started, was killed, and is no longer alive.
            self.assertTrue(pid_file.exists(), "hung child script did not write pid_file")
            child_pid = int(pid_file.read_text(encoding="utf-8").strip())
            with self.assertRaises(OSError):
                os.kill(child_pid, 0)

    def test_s06_verbose_subprocess_output_bounded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "verbose.py"
            script.write_text(
                "import sys\n"
                "chunk = b'X' * 65536\n"
                "for _ in range(32):\n"
                "    sys.stdout.buffer.write(chunk)\n"
                "sys.stdout.buffer.flush()\n",
                encoding="utf-8",
            )
            deadline = time.monotonic() + 5.0
            res = quota_mod._run_bounded_probe(
                [sys.executable, str(script)],
                deadline=deadline,
                max_bytes=quota_mod.DEFAULT_PROBE_MAX_BYTES,
            )
            self.assertTrue(res["truncated"])
            self.assertLessEqual(
                len(res["stdout"]) + len(res["stderr"]),
                quota_mod.DEFAULT_PROBE_MAX_BYTES,
            )

    def test_missing_binaries_return_unavailable_with_none(self) -> None:
        deadline = time.monotonic() + 5.0
        with mock.patch.object(quota_mod.shutil, "which", return_value=None):
            agy = quota_mod.probe_agy_usage(deadline)
            colab = quota_mod.probe_colab_usage(deadline)
            grok = quota_mod.probe_grok_usage(deadline)

        self.assertEqual(agy["status"], "unavailable")
        self.assertEqual(agy["groups"], [])
        self.assertEqual(colab["status"], "unavailable")
        self.assertIsNone(colab["balance_cu"])
        self.assertIsNone(colab["usage_rate_cu_hr"])
        self.assertIsNone(colab["active_assignments"])
        self.assertEqual(grok["status"], "unavailable")
        self.assertIsNone(grok["summary"])

    def test_unauthenticated_unsupported_valid_and_redaction_probes(self) -> None:
        deadline = time.monotonic() + 5.0

        # Unauthenticated colab usage
        with mock.patch.object(quota_mod.shutil, "which", return_value="/usr/bin/colab"), \
             mock.patch.object(
                 quota_mod,
                 "_run_bounded_probe",
                 return_value={
                     "returncode": 1,
                     "stdout": b"",
                     "stderr": b"Error: not authenticated. Please run login first (sk-test-real-key-12345).",
                     "timed_out": False,
                     "truncated": False,
                     "error": None,
                 },
             ):
            colab = quota_mod.probe_colab_usage(deadline)
        self.assertEqual(colab["status"], "unauthenticated")
        self.assertIsNone(colab["balance_cu"])
        self.assertIsNone(colab["usage_rate_cu_hr"])
        self.assertIsNone(colab["active_assignments"])
        self.assertNotIn("sk-test-real-key-12345", colab["error"] or "")

        # Unsupported grok usage (matches real Plus-plan output)
        with mock.patch.object(quota_mod.shutil, "which", return_value="/usr/bin/grok"), \
             mock.patch.object(
                 quota_mod,
                 "_run_bounded_probe",
                 return_value={
                     "returncode": 0,
                     "stdout": b"Error: `grok usage` can't show your plan's usage here yet. Run /usage inside grok instead.\n",
                     "stderr": b"",
                     "timed_out": False,
                     "truncated": False,
                     "error": None,
                 },
             ):
            grok = quota_mod.probe_grok_usage(deadline)
        self.assertEqual(grok["status"], "unsupported")
        self.assertIsNone(grok["summary"])

        # Valid agy usage --json (including bucket with omitted reset_time)
        agy_payload = {
            "command": {
                "data": {
                    "groups": [
                        {
                            "name": "Gemini Models",
                            "buckets": [
                                {
                                    "id": "gemini-weekly",
                                    "window": "weekly",
                                    "remaining_fraction": 0.301,
                                    "reset_time": "2026-12-21T19:00:53Z",
                                }
                            ],
                        },
                        {
                            "name": "Claude and GPT models",
                            "buckets": [
                                {
                                    "id": "3p-weekly",
                                    "window": "weekly",
                                    "remaining_fraction": 1,
                                }
                            ],
                        },
                    ]
                }
            }
        }
        with mock.patch.object(quota_mod.shutil, "which", return_value="/usr/bin/agy"), \
             mock.patch.object(
                 quota_mod,
                 "_run_bounded_probe",
                 return_value={
                     "returncode": 0,
                     "stdout": json.dumps(agy_payload).encode("utf-8"),
                     "stderr": b"",
                     "timed_out": False,
                     "truncated": False,
                     "error": None,
                 },
             ):
            agy = quota_mod.probe_agy_usage(deadline)
        self.assertEqual(agy["status"], "ok")
        self.assertEqual(len(agy["groups"]), 2)
        self.assertAlmostEqual(agy["groups"][0]["buckets"][0]["remaining_fraction"], 0.301)
        self.assertIsNone(agy["groups"][1]["buckets"][0]["reset_time"])

        # Valid colab usage
        with mock.patch.object(quota_mod.shutil, "which", return_value="/usr/bin/colab"), \
             mock.patch.object(
                 quota_mod,
                 "_run_bounded_probe",
                 return_value={
                     "returncode": 0,
                     "stdout": b"Current balance: 12.50 compute units\nUsage rate: 1.92/hr\nActive assignments: 1\n",
                     "stderr": b"",
                     "timed_out": False,
                     "truncated": False,
                     "error": None,
                 },
             ):
            colab_ok = quota_mod.probe_colab_usage(deadline)
        self.assertEqual(colab_ok["status"], "ok")
        self.assertAlmostEqual(colab_ok["balance_cu"], 12.50)
        self.assertAlmostEqual(colab_ok["usage_rate_cu_hr"], 1.92)
        self.assertEqual(colab_ok["active_assignments"], 1)

    def test_diff_quota_snapshots_detects_resets_and_keeps_units_separate(self) -> None:
        before = {
            "captured_at_epoch": 1000.0,
            "antigravity": {
                "status": "ok",
                "groups": [
                    {
                        "name": "Gemini Models",
                        "buckets": [
                            {"id": "gemini-weekly", "window": "weekly", "remaining_fraction": 0.50, "reset_time": "2026-12-21T00:00:00Z"},
                            {"id": "gemini-5h", "window": "5h", "remaining_fraction": 0.20, "reset_time": "2026-12-19T20:00:00Z"},
                            {"id": "gemini-jump", "window": "5h", "remaining_fraction": 0.30, "reset_time": "2026-12-19T22:00:00Z"},
                        ],
                    }
                ],
            },
            "colab": {"status": "ok", "balance_cu": 10.0, "usage_rate_cu_hr": 0.0, "active_assignments": 0},
            "ledger_30d": {
                "calls": 2,
                "total_cost_usd": 0.01,
                "total_local_savings_usd": 0.002,
                "by_peer": {"nearai": {"count": 2, "cost_usd": 0.01, "estimated_savings_usd": 0.0}},
            },
        }
        after = {
            "captured_at_epoch": 1360.0,
            "antigravity": {
                "status": "ok",
                "groups": [
                    {
                        "name": "Gemini Models",
                        "buckets": [
                            {"id": "gemini-weekly", "window": "weekly", "remaining_fraction": 0.42, "reset_time": "2026-12-21T00:00:00Z"},
                            {"id": "gemini-5h", "window": "5h", "remaining_fraction": 0.95, "reset_time": "2026-12-20T01:00:00Z"},
                            {"id": "gemini-jump", "window": "5h", "remaining_fraction": 0.40, "reset_time": "2026-12-19T22:00:00Z"},
                        ],
                    }
                ],
            },
            "colab": {"status": "unavailable", "balance_cu": None, "usage_rate_cu_hr": None, "active_assignments": None},
            "ledger_30d": {
                "calls": 5,
                "total_cost_usd": 0.03,
                "total_local_savings_usd": 0.005,
                "by_peer": {
                    "nearai": {"count": 4, "cost_usd": 0.03, "estimated_savings_usd": 0.0},
                    "local": {"count": 1, "cost_usd": 0.0, "estimated_savings_usd": 0.003},
                },
            },
        }
        diff = quota_mod.diff_quota_snapshots(before, after)
        self.assertEqual(diff["elapsed_seconds"], 360.0)
        by_id = {b["id"]: b for b in diff["antigravity"]["buckets"]}
        self.assertFalse(by_id["gemini-weekly"]["reset_detected"])
        self.assertAlmostEqual(by_id["gemini-weekly"]["delta_fraction"], -0.08)
        self.assertTrue(by_id["gemini-5h"]["reset_detected"])
        self.assertIsNone(by_id["gemini-5h"]["delta_fraction"])
        self.assertTrue(by_id["gemini-jump"]["reset_detected"])
        self.assertIsNone(by_id["gemini-jump"]["delta_fraction"])

        self.assertFalse(diff["colab"]["comparable"])
        self.assertIsNone(diff["colab"]["delta_cu"])

        self.assertEqual(diff["ledger_30d"]["delta_calls"], 3)
        self.assertAlmostEqual(diff["ledger_30d"]["delta_cost_usd"], 0.02)
        self.assertAlmostEqual(diff["ledger_30d"]["delta_local_savings_usd"], 0.003)
        self.assertEqual(diff["ledger_30d"]["by_peer"]["local"]["delta_calls"], 1)

    def test_cli_offline_save_and_diff_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            snap_path = Path(tmp) / "base.json"
            ledger_file = Path(tmp) / "usage_ledger.jsonl"
            with mock.patch.object(ledger_mod, "LEDGER_PATH", ledger_file), \
                 mock.patch.object(quota_mod, "_run_bounded_probe", side_effect=AssertionError("no subprocess offline")):
                with mock.patch("builtins.print") as mp:
                    rc = cli_main.main(["quota", "--offline", "--save-snapshot", str(snap_path), "--json"])
                self.assertEqual(rc, 0)
                self.assertEqual(stat.S_IMODE(snap_path.stat().st_mode), 0o600)
                first = json.loads(mp.call_args[0][0])
                self.assertEqual(first["schema_version"], 1)
                self.assertEqual(first["antigravity"]["status"], "skipped_offline")

                with mock.patch("builtins.print") as mp2:
                    rc2 = cli_main.main(["quota", "--offline", "--diff-snapshot", str(snap_path), "--json"])
                self.assertEqual(rc2, 0)
                second = json.loads(mp2.call_args[0][0])
                self.assertIn("snapshot", second)
                self.assertIn("diff", second)

                rc_bad = cli_main.main(["quota", "--offline", "--timeout", "0"])
                self.assertEqual(rc_bad, 2)


class TestLockedLedgerAndAttribution(unittest.TestCase):
    def test_concurrent_multiprocess_ledger_appends(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ledger_file = Path(tmp) / "usage_ledger.jsonl"
            worker_code = (
                "import sys\n"
                f"sys.path.insert(0, {str(_SRC)!r})\n"
                "from pathlib import Path\n"
                "from unittest import mock\n"
                "from agy_bridge.core import ledger\n"
                "wid = sys.argv[1]\n"
                f"target = Path({str(ledger_file)!r})\n"
                "with mock.patch.object(ledger, 'LEDGER_PATH', target), "
                "mock.patch.object(ledger, 'load_catalog', return_value={'models': []}):\n"
                "    for i in range(50):\n"
                "        ledger.record_ledger_entry(\n"
                "            'Qwen/Qwen3.8-27B', 100 + i, 50, caller='test',\n"
                "            peer='nearai', cost_usd=0.001,\n"
                "            session_id=f'sess-{wid}', worktree=f'wt-{wid}',\n"
                "            branch='main', attribution_source='explicit',\n"
                "            virtual_model='tee/qwen-27b',\n"
                "        )\n"
            )
            p1 = subprocess.Popen([sys.executable, "-c", worker_code, "A"])
            p2 = subprocess.Popen([sys.executable, "-c", worker_code, "B"])
            self.assertEqual(p1.wait(timeout=15), 0)
            self.assertEqual(p2.wait(timeout=15), 0)

            lines = [ln for ln in ledger_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
            self.assertEqual(len(lines), 100)
            for ln in lines:
                obj = json.loads(ln)
                self.assertIn(obj["session_id"], ("sess-A", "sess-B"))
                self.assertEqual(obj["virtual_model"], "tee/qwen-27b")
            with mock.patch.object(ledger_mod, "LEDGER_PATH", ledger_file):
                health = ledger_mod.get_ledger_health()
            self.assertEqual(health["corrupt_lines"], 0)
            self.assertEqual(health["valid_entries"], 100)

    def test_worktree_auto_cache_and_cli_filters(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ledger_file = Path(tmp) / "usage_ledger.jsonl"
            ledger_mod._WORKTREE_CACHE.clear()
            fake_calls = []

            def _fake_run(cmd, **kwargs):
                fake_calls.append(cmd)
                out = "/fake/repo/my-wt\n" if "--show-toplevel" in cmd else "feat/s1\n"
                return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")

            with mock.patch.object(ledger_mod, "LEDGER_PATH", ledger_file), \
                 mock.patch.object(ledger_mod, "load_catalog", return_value={"models": []}), \
                 mock.patch.object(ledger_mod.subprocess, "run", side_effect=_fake_run):
                e1 = ledger_mod.record_ledger_entry(
                    "Qwen/Qwen3.8-27B", 10, 5, worktree="auto", session_id="s1", cost_usd=0.01
                )
                e2 = ledger_mod.record_ledger_entry(
                    "Qwen/Qwen3.8-27B", 20, 10, worktree="auto", session_id="s2", cost_usd=0.02
                )
                # Cached: only initial toplevel+branch pair executed once.
                self.assertEqual(len(fake_calls), 2)
                self.assertEqual(e1["worktree"], "my-wt")
                self.assertEqual(e1["branch"], "feat/s1")
                self.assertEqual(e1["attribution_source"], "process_local")
                self.assertEqual(e2["worktree"], "my-wt")

                with mock.patch("builtins.print") as mp:
                    rc = cli_main.main(["ledger", "--session", "s1", "--json"])
                self.assertEqual(rc, 0)
                payload = json.loads(mp.call_args[0][0])
                self.assertEqual(payload["total_calls"], 1)
                self.assertEqual(payload["session"], "s1")
                self.assertIn("my-wt", payload["by_worktree"])

                with mock.patch("builtins.print") as mp2:
                    rc2 = cli_main.main(["ledger", "--by-worktree"])
                self.assertEqual(rc2, 0)
                printed = "\n".join(str(c.args[0]) for c in mp2.call_args_list if c.args)
                self.assertIn("my-wt", printed)
                self.assertIn("Worktree", printed)


if __name__ == "__main__":
    unittest.main()
