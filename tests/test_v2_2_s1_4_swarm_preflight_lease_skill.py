"""Phase S1.4 acceptance tests: doctor --swarm, advisory colab lease, and opt-in agy-swarm skill."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agy_bridge.cli import main as cli_main
from agy_bridge.core import config as cfg_mod
from agy_bridge.peers import colab as colab_mod
from agy_bridge.peers import nearai as nearai_mod


class TestPhaseS14SwarmPreflightLeaseSkill(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.cache_dir = self.tmp_path / "cache"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.orig_cache_dir = cfg_mod.CACHE_DIR
        cfg_mod.CACHE_DIR = self.cache_dir

    def tearDown(self) -> None:
        cfg_mod.CACHE_DIR = self.orig_cache_dir
        self._tmp.cleanup()

    def test_s01_default_pro_setup_unchanged_vs_with_swarm(self) -> None:
        """S01: default pro setup leaves rules/AGENTS.md unchanged and omits agy-swarm."""
        plugin_dir = self.tmp_path / "nearai-plugin"
        launcher_dir = self.tmp_path / "bin"
        settings_path = self.tmp_path / "settings.json"
        state_path = self.tmp_path / "jetski_state.pbtxt"

        with (
            mock.patch.object(nearai_mod, "LAUNCHER_DIR", launcher_dir),
            mock.patch.object(nearai_mod, "AGY_SETTINGS_PATH", settings_path),
            mock.patch.object(nearai_mod, "load_config", return_value={}),
            mock.patch.object(nearai_mod, "load_catalog", return_value={"models": []}),
            mock.patch.object(nearai_mod, "sync_custom_models", return_value=0),
            mock.patch("agy_bridge.core.settings_sync.AGY_SETTINGS_PATH", settings_path),
            mock.patch("agy_bridge.core.settings_sync.AGY_STATE_PATH", state_path),
        ):
            rc_default = cli_main.main(["pro", "setup", "--path", str(plugin_dir)])
            self.assertEqual(rc_default, 0)
            swarm_skill_path = plugin_dir / "skills" / "agy-swarm" / "SKILL.md"
            rules_path = plugin_dir / "rules" / "AGENTS.md"
            self.assertFalse(swarm_skill_path.exists())
            baseline_rules = rules_path.read_text(encoding="utf-8")
            self.assertEqual(baseline_rules, nearai_mod.render_agents_rules())

            rc_swarm = cli_main.main(
                ["pro", "setup", "--path", str(plugin_dir), "--with-swarm", "--force"]
            )
            self.assertEqual(rc_swarm, 0)
            self.assertTrue(swarm_skill_path.is_file())
            # rules/AGENTS.md remains byte-for-byte identical
            self.assertEqual(rules_path.read_text(encoding="utf-8"), baseline_rules)
            content = swarm_skill_path.read_text(encoding="utf-8")
            self.assertTrue(content.startswith("---\n"))
            self.assertIn("name: agy-swarm", content)
            self.assertIn("description:", content)
            self.assertIn("colab lease", content)
            self.assertIn("doctor --swarm", content)

    def test_s07_multiprocess_lease_race_and_owner_token(self) -> None:
        """S07: concurrent acquire/renew/release across 2 processes with zero lost updates."""
        worker_code = (
            "import json, sys\n"
            "from pathlib import Path\n"
            "from agy_bridge.core import config as cfg_mod\n"
            "from agy_bridge.peers import colab as colab_mod\n"
            "cfg_mod.CACHE_DIR = Path(sys.argv[1])\n"
            "runtime = sys.argv[2]\n"
            "count = int(sys.argv[3])\n"
            "for i in range(count):\n"
            "    acq = colab_mod.acquire_colab_lease(runtime, ttl=120, note=f'w-{i}')\n"
            "    assert acq['status'] == 'ok', acq\n"
            "    bad = colab_mod.renew_colab_lease(runtime, acq['lease_id'], 'wrong-token', ttl=120)\n"
            "    assert bad['status'] == 'unauthorized', bad\n"
            "    ren = colab_mod.renew_colab_lease(runtime, acq['lease_id'], acq['owner_token'], ttl=180)\n"
            "    assert ren['status'] == 'ok', ren\n"
            "    bad_rel = colab_mod.release_colab_lease(runtime, acq['lease_id'], 'wrong-token')\n"
            "    assert bad_rel['status'] == 'unauthorized', bad_rel\n"
            "    rel = colab_mod.release_colab_lease(runtime, acq['lease_id'], acq['owner_token'])\n"
            "    assert rel['status'] == 'ok', rel\n"
        )
        env = dict(os.environ)
        repo_src = str(Path(__file__).resolve().parents[1] / "src")
        env["PYTHONPATH"] = repo_src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")

        p1 = subprocess.Popen(
            [sys.executable, "-c", worker_code, str(self.cache_dir), "gpu-t4-shared", "15"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        p2 = subprocess.Popen(
            [sys.executable, "-c", worker_code, str(self.cache_dir), "gpu-t4-shared", "15"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        out1, err1 = p1.communicate(timeout=30)
        out2, err2 = p2.communicate(timeout=30)
        self.assertEqual(p1.returncode, 0, f"p1 failed: {out1}\n{err1}")
        self.assertEqual(p2.returncode, 0, f"p2 failed: {out2}\n{err2}")

        st = colab_mod.get_colab_lease_status(runtime_id="gpu-t4-shared")
        self.assertEqual(st["status"], "ok")
        self.assertEqual(st["active_lease_count"], 0)
        self.assertTrue(st["no_active_local_leases"])
        self.assertTrue((self.cache_dir / "colab_leases.lock").exists())
        self.assertTrue((self.cache_dir / "colab_leases.json").exists())

    def test_s07_release_never_invokes_remote_colab_delete(self) -> None:
        """Releasing the last local lease is advisory and never runs subprocess/colab."""
        with mock.patch("subprocess.run") as m_run, mock.patch("subprocess.Popen") as m_popen:
            acq = colab_mod.acquire_colab_lease("rt-1", ttl=60)
            self.assertEqual(acq["status"], "ok")
            self.assertFalse(acq["no_active_local_leases"])
            # status must never expose owner_token
            st = colab_mod.get_colab_lease_status()
            self.assertEqual(st["active_lease_count"], 1)
            self.assertNotIn("owner_token", st["active_leases"][0])
            rel = colab_mod.release_colab_lease("rt-1", acq["lease_id"], acq["owner_token"])
            self.assertEqual(rel["status"], "ok")
            self.assertTrue(rel["no_active_local_leases"])
            self.assertTrue(rel["advisory"])
            m_run.assert_not_called()
            m_popen.assert_not_called()

    def test_s08_corrupt_and_expired_lease_state(self) -> None:
        """S08: corrupt JSON fails unsafe; expired lease appears in expired_unverified."""
        state_path = self.cache_dir / "colab_leases.json"
        state_path.write_text("{not valid json", encoding="utf-8")

        st_corrupt = colab_mod.get_colab_lease_status()
        self.assertEqual(st_corrupt["status"], "corrupt")
        self.assertFalse(st_corrupt["no_active_local_leases"])
        self.assertIsNone(st_corrupt["active_lease_count"])

        acq_corrupt = colab_mod.acquire_colab_lease("rt-corrupt")
        self.assertEqual(acq_corrupt["status"], "corrupt")
        self.assertFalse(acq_corrupt["no_active_local_leases"])

        # Reset and test expired lease without explicit release
        state_path.unlink()
        acq = colab_mod.acquire_colab_lease("rt-exp", ttl=10, now=1000.0)
        self.assertEqual(acq["status"], "ok")

        # Read-only status detects expiration without leaking owner_token or mutating file
        before_bytes = state_path.read_text(encoding="utf-8")
        st_ro = colab_mod.get_colab_lease_status(now=1050.0, read_only=True)
        self.assertEqual(st_ro["status"], "ok")
        self.assertEqual(st_ro["active_lease_count"], 0)
        self.assertTrue(st_ro["no_active_local_leases"])
        self.assertEqual(len(st_ro["expired_unverified"]), 1)
        self.assertEqual(st_ro["expired_unverified"][0]["runtime_id"], "rt-exp")
        self.assertNotIn("owner_token", st_ro["expired_unverified"][0])
        self.assertEqual(state_path.read_text(encoding="utf-8"), before_bytes)

        # Mutating status lazily prunes into expired_unverified on disk
        with mock.patch("subprocess.run") as m_run:
            st_rw = colab_mod.get_colab_lease_status(now=1050.0, read_only=False)
            self.assertEqual(st_rw["status"], "ok")
            self.assertEqual(st_rw["expired_leases_pruned"], 1)
            self.assertEqual(len(st_rw["expired_unverified"]), 1)
            m_run.assert_not_called()

    def test_doctor_swarm_offline_json_and_blocking_cases(self) -> None:
        """doctor --swarm --offline --json is read-only and returns accurate exit codes."""
        import io
        from contextlib import redirect_stdout

        buf = io.StringIO()
        with (
            mock.patch.object(cli_main, "LAUNCHER_DIR", self.tmp_path / "empty-bin"),
            mock.patch.object(cli_main, "load_config", return_value={}),
            redirect_stdout(buf),
        ):
            rc = cli_main.main(["doctor", "--swarm", "--offline", "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["schema_version"], 1)
        self.assertTrue(data["ready"])
        self.assertTrue(data["offline"])
        self.assertEqual(data["blocking_issues"], [])
        for key in ("custom_models_sync", "quota", "peers", "colab_leases", "profile_check"):
            self.assertIn(key, data["checks"])
        self.assertEqual(data["checks"]["colab_leases"]["status"], "ok")
        # Strictly read-only: did not create colab_leases.lock or colab_leases.json
        self.assertFalse((self.cache_dir / "colab_leases.lock").exists())
        self.assertFalse((self.cache_dir / "colab_leases.json").exists())

        # Corrupt lease state makes doctor --swarm return exit 1
        (self.cache_dir / "colab_leases.json").write_text("corrupt", encoding="utf-8")
        buf2 = io.StringIO()
        with (
            mock.patch.object(cli_main, "LAUNCHER_DIR", self.tmp_path / "empty-bin"),
            mock.patch.object(cli_main, "load_config", return_value={}),
            redirect_stdout(buf2),
        ):
            rc_bad = cli_main.main(["doctor", "--swarm", "--offline", "--json"])
        self.assertEqual(rc_bad, 1)
        data_bad = json.loads(buf2.getvalue())
        self.assertFalse(data_bad["ready"])
        self.assertEqual(data_bad["checks"]["colab_leases"]["status"], "corrupt")
        self.assertFalse(data_bad["checks"]["colab_leases"]["no_active_local_leases"])

        # Missing profile makes doctor --swarm return exit 1
        (self.cache_dir / "colab_leases.json").unlink()
        buf3 = io.StringIO()
        with (
            mock.patch.object(cli_main, "LAUNCHER_DIR", self.tmp_path / "empty-bin"),
            mock.patch.object(cli_main, "load_config", return_value={}),
            redirect_stdout(buf3),
        ):
            rc_prof = cli_main.main(
                ["doctor", "--swarm", "--offline", "--profile", "does-not-exist", "--json"]
            )
        self.assertEqual(rc_prof, 1)
        data_prof = json.loads(buf3.getvalue())
        self.assertFalse(data_prof["ready"])
        self.assertEqual(data_prof["checks"]["profile_check"]["status"], "missing")

    def test_colab_lease_cli_roundtrip_json(self) -> None:
        """CLI colab lease acquire -> status -> renew -> release works end-to-end."""
        import io
        from contextlib import redirect_stdout

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main.main(["colab", "lease", "acquire", "--runtime", "t4-cli", "--ttl", "120", "--json"])
        self.assertEqual(rc, 0)
        acq = json.loads(buf.getvalue())
        self.assertEqual(acq["status"], "ok")

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main.main(["colab", "lease", "status", "--runtime", "t4-cli", "--json"])
        self.assertEqual(rc, 0)
        st = json.loads(buf.getvalue())
        self.assertEqual(st["active_lease_count"], 1)
        self.assertNotIn("owner_token", st["active_leases"][0])

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main.main([
                "colab", "lease", "renew",
                "--runtime", "t4-cli",
                "--lease-id", acq["lease_id"],
                "--owner-token", acq["owner_token"],
                "--ttl", "240",
                "--json",
            ])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(buf.getvalue())["status"], "ok")

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main.main([
                "colab", "lease", "release",
                "--runtime", "t4-cli",
                "--lease-id", acq["lease_id"],
                "--owner-token", acq["owner_token"],
                "--json",
            ])
        self.assertEqual(rc, 0)
        rel = json.loads(buf.getvalue())
        self.assertTrue(rel["no_active_local_leases"])


if __name__ == "__main__":
    unittest.main()
