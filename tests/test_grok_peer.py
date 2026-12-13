import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import grok_peer
import nearai_agy


class TestGrokPeerPlugin(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.plugin_dir = self.tmp_dir / "grok"

    def tearDown(self):
        self._tmp.cleanup()

    def test_install_generates_valid_plugin_and_canonical_tool_frontmatter(self):
        dry = grok_peer.install_grok_plugin(target_dir=self.plugin_dir, dry_run=True)
        self.assertEqual(len(dry["written"]), 4)
        self.assertFalse(self.plugin_dir.exists())

        res = grok_peer.install_grok_plugin(target_dir=self.plugin_dir, version="1.3.0")
        self.assertEqual(len(res["written"]), 4)
        self.assertEqual(res["skipped"], [])

        manifest = json.loads((self.plugin_dir / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["name"], "grok")
        self.assertEqual(manifest["version"], "1.3.0")

        # Verify canonical tool frontmatter on grok-live (no read_file / write_file / edit_file collisions)
        agent_md = (self.plugin_dir / "agents" / "grok-live.md").read_text(encoding="utf-8")
        parts = agent_md.split("---", 2)
        self.assertGreaterEqual(len(parts), 3)
        frontmatter = parts[1]
        for canonical in grok_peer.CANONICAL_PLUGIN_TOOLS:
            self.assertIn(f"  - {canonical}\n", frontmatter)
        for forbidden_alias in ("read_file", "write_file", "edit_file"):
            self.assertNotIn(f"  - {forbidden_alias}\n", frontmatter)

        # Verify skill frontmatter and multi-peer privacy rules
        skill_md = (self.plugin_dir / "skills" / "grok-second-opinion" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("name: grok-second-opinion", skill_md)
        self.assertIn("nearai-private", skill_md)
        self.assertIn("https://api.x.ai/v1", skill_md)

        rules_md = (self.plugin_dir / "rules" / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("nearai-private", rules_md)
        self.assertIn("colab-hf", rules_md)
        self.assertIn("NOT a hardware-attested TEE", rules_md)
        self.assertIn("flash_lite", rules_md)

        # Re-installing without --force skips existing files; with --force overwrites.
        res_skip = grok_peer.install_grok_plugin(target_dir=self.plugin_dir, force=False)
        self.assertEqual(res_skip["written"], [])
        self.assertEqual(len(res_skip["skipped"]), 4)

        res_force = grok_peer.install_grok_plugin(target_dir=self.plugin_dir, force=True, version="1.2.2")
        self.assertEqual(len(res_force["written"]), 4)
        self.assertEqual(res_force["skipped"], [])
        self.assertEqual(
            json.loads((self.plugin_dir / "plugin.json").read_text(encoding="utf-8"))["version"],
            "1.2.2",
        )

    def test_uninstall_plugin_dry_run_and_remove(self):
        self.assertEqual(
            grok_peer.uninstall_grok_plugin(target_dir=self.plugin_dir)["action"],
            "not_found",
        )
        grok_peer.install_grok_plugin(target_dir=self.plugin_dir)
        self.assertTrue(self.plugin_dir.is_dir())

        dry = grok_peer.uninstall_grok_plugin(target_dir=self.plugin_dir, dry_run=True)
        self.assertEqual(dry["action"], "dry-run:removed")
        self.assertTrue(self.plugin_dir.is_dir())

        rem = grok_peer.uninstall_grok_plugin(target_dir=self.plugin_dir, dry_run=False)
        self.assertEqual(rem["action"], "removed")
        self.assertFalse(self.plugin_dir.exists())


class TestGrokDualAuthDetection(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home_dir = Path(self._tmp.name) / "home"
        self.home_dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self._tmp.cleanup()

    def test_unconfigured_auth_detection(self):
        with mock.patch("grok_peer.shutil.which", return_value=None):
            auth = grok_peer.detect_grok_auth(env={}, home_dir=self.home_dir)
        self.assertEqual(auth["preferred_mode"], "unconfigured")
        self.assertFalse(auth["oauth_cli"]["configured"])
        self.assertFalse(auth["api_key"]["present"])
        self.assertEqual(auth["oauth_cli"]["session_paths"], [])

    def test_api_key_only_detection_never_leaks_key(self):
        dummy_val = "xai-dummy-value"
        with mock.patch("grok_peer.shutil.which", return_value=None):
            auth = grok_peer.detect_grok_auth(
                env={"XAI_API_KEY": dummy_val},
                home_dir=self.home_dir,
            )
        self.assertEqual(auth["preferred_mode"], "api_key")
        self.assertTrue(auth["api_key"]["present"])
        self.assertEqual(auth["api_key"]["base_url"], "https://api.x.ai/v1")
        self.assertIn("--api-key-env XAI_API_KEY", auth["api_key"]["local_model_command"])
        # Ensure raw key is never serialized into the status structure
        self.assertNotIn(dummy_val, json.dumps(auth))

    def test_oauth_cli_only_and_dual_detection(self):
        cfg_dir = self.home_dir / ".config" / "grok"
        cfg_dir.mkdir(parents=True, exist_ok=True)

        auth_oauth = grok_peer.detect_grok_auth(
            env={},
            home_dir=self.home_dir,
            cli_binary="/usr/local/bin/grok-cli",
            probe_version=False,
        )
        self.assertEqual(auth_oauth["preferred_mode"], "oauth_cli")
        self.assertTrue(auth_oauth["oauth_cli"]["configured"])
        self.assertIn(str(cfg_dir.resolve()), auth_oauth["oauth_cli"]["session_paths"])

        auth_dual = grok_peer.detect_grok_auth(
            env={"XAI_API_KEY": "xai-dummy-value"},
            home_dir=self.home_dir,
            cli_binary="/usr/local/bin/grok-cli",
            probe_version=False,
        )
        self.assertEqual(auth_dual["preferred_mode"], "dual")
        self.assertTrue(auth_dual["oauth_cli"]["configured"])
        self.assertTrue(auth_dual["api_key"]["present"])


class TestGrokCliAndDoctorIntegration(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.plugin_dir = self.tmp_dir / "grok-plugin"

    def tearDown(self):
        self._tmp.cleanup()

    def test_cli_status_setup_doctor_uninstall_flow(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = nearai_agy.main(["grok", "setup", "--path", str(self.plugin_dir), "--dry-run"])
        self.assertEqual(rc, 0)
        self.assertIn("would write 4 file(s)", buf.getvalue())
        self.assertFalse(self.plugin_dir.exists())

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = nearai_agy.main(["grok", "setup", "--path", str(self.plugin_dir)])
        self.assertEqual(rc, 0)
        self.assertTrue((self.plugin_dir / "plugin.json").is_file())

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = nearai_agy.main(["grok", "status", "--path", str(self.plugin_dir), "--json"])
        self.assertEqual(rc, 0)
        payload = json.loads(buf.getvalue())
        self.assertTrue(payload["grok_plugin"]["installed"])
        self.assertEqual(payload["grok_plugin"]["agents"], ["grok-live"])
        self.assertEqual(payload["grok_plugin"]["skills"], ["grok-second-opinion"])
        self.assertTrue(payload["grok_plugin"]["rules"])

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = nearai_agy.main(["grok", "doctor", "--path", str(self.plugin_dir)])
        self.assertEqual(rc, 0)
        self.assertIn("grok auth", buf.getvalue())
        self.assertIn("grok plugin", buf.getvalue())

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = nearai_agy.main(["grok", "uninstall", "--path", str(self.plugin_dir)])
        self.assertEqual(rc, 0)
        self.assertFalse(self.plugin_dir.exists())

    def test_print_grok_doctor_section_outputs_expected_fields(self):
        grok_peer.install_grok_plugin(target_dir=self.plugin_dir)
        buf = io.StringIO()
        with redirect_stdout(buf), mock.patch("grok_peer.shutil.which", return_value=None):
            grok_peer.print_grok_doctor_section(
                plugin_dir=self.plugin_dir,
                env={"XAI_API_KEY": "xai-dummy-value"},
                home_dir=self.tmp_dir,
            )
        out = buf.getvalue()
        self.assertIn("grok auth", out)
        self.assertIn("XAI_API_KEY", out)
        self.assertIn("grok plugin", out)
        self.assertIn("1 agent(s), 1 skill(s)", out)
        self.assertNotIn("xai-dummy-value", out)

    def test_uninstall_grok_plugin_refuses_non_plugin_dir_and_symlinks(self):
        non_plugin = self.tmp_dir / "user-docs"
        non_plugin.mkdir()
        (non_plugin / "important.txt").write_text("keep", encoding="utf-8")
        with self.assertRaises(ValueError):
            grok_peer.uninstall_grok_plugin(target_dir=non_plugin)
        self.assertTrue((non_plugin / "important.txt").is_file())

        sym_dir = self.tmp_dir / "sym-plugin"
        sym_dir.symlink_to(non_plugin)
        with self.assertRaises(ValueError):
            grok_peer.uninstall_grok_plugin(target_dir=sym_dir)

    def test_grok_live_agent_is_read_only_and_auth_separates_installed_vs_logged_in(self):
        agent_md = grok_peer.render_grok_live_agent()
        self.assertNotIn("commandExecutionPolicy: auto", agent_md)
        self.assertNotIn("write_to_file", agent_md)
        self.assertNotIn("replace_file_content", agent_md)
        self.assertIn("Untrusted Data", agent_md)

        empty_home = self.tmp_dir / "no-session-home"
        empty_home.mkdir()
        auth_unauth = grok_peer.detect_grok_auth(
            env={},
            home_dir=empty_home,
            cli_binary="/usr/local/bin/grok",
            probe_version=False,
        )
        self.assertEqual(auth_unauth["preferred_mode"], "oauth_cli_unauthenticated")
        self.assertTrue(auth_unauth["oauth_cli"]["installed"])
        self.assertFalse(auth_unauth["oauth_cli"]["authenticated"])


if __name__ == "__main__":
    unittest.main()
