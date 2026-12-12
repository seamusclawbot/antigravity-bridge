import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import colab_hf
import nearai_agy


class TestColabMcpConfig(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.mcp_path = self.tmp_dir / "mcp_config.json"

    def tearDown(self):
        self._tmp.cleanup()

    def test_register_creates_new_mcp_config_when_missing(self):
        res = colab_hf.register_colab_mcp(
            mcp_config_path=self.mcp_path,
            uvx_command="/opt/bin/uvx",
        )
        self.assertEqual(res["action"], "added")
        self.assertIsNone(res["backup"])
        self.assertTrue(self.mcp_path.is_file())
        data = json.loads(self.mcp_path.read_text(encoding="utf-8"))
        self.assertEqual(
            data["mcpServers"]["colab-mcp"],
            {"command": "/opt/bin/uvx", "args": [colab_hf.COLAB_MCP_GIT_URL]},
        )

    def test_register_merges_existing_servers_and_creates_bak(self):
        initial = {
            "mcpServers": {
                "existing-server": {"command": "node", "args": ["server.js"]},
            }
        }
        self.mcp_path.write_text(json.dumps(initial, indent=2) + "\n", encoding="utf-8")

        res = colab_hf.register_colab_mcp(
            mcp_config_path=self.mcp_path,
            uvx_command="uvx",
        )
        self.assertEqual(res["action"], "added")
        bak_path = self.mcp_path.with_name("mcp_config.json.bak")
        self.assertEqual(res["backup"], str(bak_path))
        self.assertTrue(bak_path.is_file())
        self.assertEqual(json.loads(bak_path.read_text(encoding="utf-8")), initial)

        updated = json.loads(self.mcp_path.read_text(encoding="utf-8"))
        self.assertIn("existing-server", updated["mcpServers"])
        self.assertIn("colab-mcp", updated["mcpServers"])

        # Re-registering without force is a no-op.
        res2 = colab_hf.register_colab_mcp(
            mcp_config_path=self.mcp_path,
            uvx_command="/custom/uvx",
            force=False,
        )
        self.assertEqual(res2["action"], "unchanged")
        self.assertEqual(res2["entry"]["command"], "uvx")

        # Re-registering with force updates the entry.
        res3 = colab_hf.register_colab_mcp(
            mcp_config_path=self.mcp_path,
            uvx_command="/custom/uvx",
            force=True,
        )
        self.assertEqual(res3["action"], "updated")
        after_force = json.loads(self.mcp_path.read_text(encoding="utf-8"))
        self.assertEqual(after_force["mcpServers"]["colab-mcp"]["command"], "/custom/uvx")

    def test_register_dry_run_does_not_write(self):
        res = colab_hf.register_colab_mcp(
            mcp_config_path=self.mcp_path,
            uvx_command="uvx",
            dry_run=True,
        )
        self.assertEqual(res["action"], "dry-run:added")
        self.assertFalse(self.mcp_path.exists())

    def test_register_rejects_malformed_json_without_clobbering(self):
        self.mcp_path.write_text("{not valid json", encoding="utf-8")
        with self.assertRaises(ValueError):
            colab_hf.register_colab_mcp(mcp_config_path=self.mcp_path, uvx_command="uvx")
        self.assertEqual(self.mcp_path.read_text(encoding="utf-8"), "{not valid json")

    def test_unregister_removes_only_colab_mcp_and_writes_bak(self):
        initial = {
            "mcpServers": {
                "keep-me": {"command": "python3", "args": []},
                "colab-mcp": {"command": "uvx", "args": [colab_hf.COLAB_MCP_GIT_URL]},
            }
        }
        self.mcp_path.write_text(json.dumps(initial, indent=2) + "\n", encoding="utf-8")

        dry = colab_hf.unregister_colab_mcp(mcp_config_path=self.mcp_path, dry_run=True)
        self.assertEqual(dry["action"], "dry-run:removed")
        self.assertIn("colab-mcp", json.loads(self.mcp_path.read_text(encoding="utf-8"))["mcpServers"])

        res = colab_hf.unregister_colab_mcp(mcp_config_path=self.mcp_path, dry_run=False)
        self.assertEqual(res["action"], "removed")
        self.assertTrue(self.mcp_path.with_name("mcp_config.json.bak").is_file())
        after = json.loads(self.mcp_path.read_text(encoding="utf-8"))
        self.assertIn("keep-me", after["mcpServers"])
        self.assertNotIn("colab-mcp", after["mcpServers"])

        res_absent = colab_hf.unregister_colab_mcp(mcp_config_path=self.mcp_path)
        self.assertEqual(res_absent["action"], "absent")


class TestColabPeerPlugin(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.plugin_dir = Path(self._tmp.name) / "colab-hf"

    def tearDown(self):
        self._tmp.cleanup()

    def test_install_generates_valid_plugin_and_canonical_tool_frontmatter(self):
        dry = colab_hf.install_colab_plugin(target_dir=self.plugin_dir, dry_run=True)
        self.assertEqual(len(dry["written"]), 6)
        self.assertFalse(self.plugin_dir.exists())

        res = colab_hf.install_colab_plugin(target_dir=self.plugin_dir, version="1.2.1")
        self.assertEqual(len(res["written"]), 6)
        self.assertEqual(res["skipped"], [])

        manifest = json.loads((self.plugin_dir / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["name"], "colab-hf")
        self.assertEqual(manifest["version"], "1.2.1")

        # Verify canonical tool frontmatter on all agents (no read_file / write_file / edit_file collisions)
        for agent_name in ("colab-gpu.md", "colab-hf.md"):
            agent_md = (self.plugin_dir / "agents" / agent_name).read_text(encoding="utf-8")
            parts = agent_md.split("---", 2)
            self.assertGreaterEqual(len(parts), 3)
            frontmatter = parts[1]
            for canonical in colab_hf.CANONICAL_PLUGIN_TOOLS:
                self.assertIn(f"  - {canonical}\n", frontmatter)
            for forbidden_alias in ("read_file", "write_file", "edit_file"):
                self.assertNotIn(f"  - {forbidden_alias}", frontmatter)

        # Verify strict TEE vs. Colab privacy boundary and compute-unit hygiene in rules
        rules_md = (self.plugin_dir / "rules" / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("NOT hardware-attested TEEs", rules_md)
        self.assertIn("nearai-private", rules_md)
        self.assertIn("list_runtimes", rules_md)
        self.assertIn("delete_session", rules_md)

        # Verify skill frontmatter for both skills
        skill_md = (self.plugin_dir / "skills" / "colab-runtime" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("name: colab-runtime", skill_md)
        self.assertIn("torch.cuda.is_available()", skill_md)

        hf_skill_md = (self.plugin_dir / "skills" / "hf-model-lab" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("name: hf-model-lab", hf_skill_md)
        self.assertIn("colab fit", hf_skill_md)
        self.assertIn("colab script-hf", hf_skill_md)

        # Idempotent without force, overwrites with force
        res_skip = colab_hf.install_colab_plugin(target_dir=self.plugin_dir, force=False)
        self.assertEqual(len(res_skip["skipped"]), 6)
        self.assertEqual(res_skip["written"], [])

        res_force = colab_hf.install_colab_plugin(target_dir=self.plugin_dir, force=True)
        self.assertEqual(len(res_force["written"]), 6)

        # Uninstall cleanly removes plugin directory
        un = colab_hf.uninstall_colab_plugin(target_dir=self.plugin_dir)
        self.assertEqual(un["action"], "removed")
        self.assertFalse(self.plugin_dir.exists())


class TestColabCliAndDoctorIntegration(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.mcp_path = self.tmp_dir / "mcp_config.json"
        self.plugin_dir = self.tmp_dir / "plugins" / "colab-hf"

    def tearDown(self):
        self._tmp.cleanup()

    def test_cli_colab_setup_status_uninstall_end_to_end(self):
        env_patch = {"AGY_MCP_CONFIG_PATH": str(self.mcp_path)}
        with mock.patch.dict(os.environ, env_patch, clear=False), \
             mock.patch("shutil.which", side_effect=lambda name: "/opt/bin/uvx" if name in ("uv", "uvx") else None):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = nearai_agy.main([
                    "colab", "setup",
                    "--path", str(self.plugin_dir),
                    "--uvx-path", "/opt/bin/uvx",
                ])
            self.assertEqual(rc, 0)
            self.assertTrue(self.mcp_path.is_file())
            self.assertTrue((self.plugin_dir / "plugin.json").is_file())

            buf_status = io.StringIO()
            with redirect_stdout(buf_status):
                rc_st = nearai_agy.main([
                    "colab", "status",
                    "--path", str(self.plugin_dir),
                    "--json",
                ])
            self.assertEqual(rc_st, 0)
            st = json.loads(buf_status.getvalue())
            self.assertTrue(st["colab_mcp"]["registered"])
            self.assertTrue(st["colab_hf_plugin"]["installed"])
            self.assertEqual(st["colab_hf_plugin"]["agents"], ["colab-gpu", "colab-hf"])
            self.assertEqual(st["colab_hf_plugin"]["skills"], ["colab-runtime", "hf-model-lab"])

            buf_un = io.StringIO()
            with redirect_stdout(buf_un):
                rc_un = nearai_agy.main([
                    "colab", "uninstall",
                    "--path", str(self.plugin_dir),
                ])
            self.assertEqual(rc_un, 0)
            self.assertFalse(self.plugin_dir.exists())
            self.assertFalse(colab_hf.inspect_colab_mcp(self.mcp_path)["registered"])

    def test_doctor_colab_section_is_non_fatal_when_tools_missing(self):
        with mock.patch("shutil.which", return_value=None):
            buf = io.StringIO()
            with redirect_stdout(buf):
                colab_hf.print_colab_doctor_section(
                    mcp_config_path=self.mcp_path,
                    plugin_dir=self.plugin_dir,
                )
            out = buf.getvalue()
            self.assertIn("colab uv/uvx", out)
            self.assertIn("colab-mcp", out)
            self.assertIn("colab-cli", out)
            self.assertIn("colab plugin", out)


QWEN_1_5B_CONFIG = {
    "architectures": ["Qwen2ForCausalLM"],
    "model_type": "qwen2",
    "vocab_size": 151936,
    "hidden_size": 1536,
    "intermediate_size": 8960,
    "num_hidden_layers": 28,
    "num_attention_heads": 12,
    "num_key_value_heads": 2,
    "tie_word_embeddings": True,
    "max_position_embeddings": 32768,
}

LLAMA_70B_CONFIG = {
    "architectures": ["LlamaForCausalLM"],
    "model_type": "llama",
    "vocab_size": 128256,
    "hidden_size": 8192,
    "intermediate_size": 28672,
    "num_hidden_layers": 80,
    "num_attention_heads": 64,
    "num_key_value_heads": 8,
    "tie_word_embeddings": False,
    "max_position_embeddings": 131072,
}


class TestHardwareRegistryAndFitAdvisor(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_hardware_registry_profiles_and_apple_ram_override(self):
        profiles = colab_hf.get_hardware_profiles(apple_ram_gb=64.0)
        expected_ids = {
            "colab-t4",
            "colab-l4",
            "colab-a100-40",
            "colab-a100-80",
            "colab-h100",
            "apple-silicon",
            "m90n-edge",
        }
        self.assertEqual(set(profiles.keys()), expected_ids)
        self.assertEqual(profiles["apple-silicon"]["total_memory_gb"], 64.0)
        self.assertAlmostEqual(profiles["apple-silicon"]["usable_memory_gb"], 44.8, places=2)
        self.assertEqual(profiles["m90n-edge"]["usable_memory_gb"], 2.5)
        self.assertFalse(profiles["colab-t4"]["supports_fp8"])
        self.assertTrue(profiles["colab-l4"]["supports_fp8"])
        with self.assertRaises(ValueError):
            colab_hf.get_hardware_profiles(apple_ram_gb=0)

    def test_qwen_1_5b_param_kv_and_verdicts(self):
        report = colab_hf.estimate_model_fit(
            "Qwen/Qwen2.5-1.5B-Instruct",
            QWEN_1_5B_CONFIG,
            context_length=4096,
        )
        arch = report["architecture"]
        self.assertEqual(arch["estimated_from"], "config_formula")
        self.assertTrue(arch["uses_gqa"])
        self.assertAlmostEqual(arch["params_billions"], 1.544, places=2)
        self.assertAlmostEqual(report["kv_cache_gb"], 0.109, places=2)

        by_target = {t["target"]: t for t in report["targets"]}
        self.assertEqual(by_target["colab-t4"]["verdict"], "GO")
        self.assertEqual(by_target["colab-t4"]["recommended_quant"], "FP16")
        self.assertEqual(by_target["m90n-edge"]["verdict"], "GO")
        # FP16 (~3.33 GiB) exceeds 2.5 GiB edge budget, so best fitting quant is Q8_0 (~1.88 GiB)
        self.assertEqual(by_target["m90n-edge"]["recommended_quant"], "Q8_0")

        # Doubling context doubles KV cache
        report_8k = colab_hf.estimate_model_fit(
            "Qwen/Qwen2.5-1.5B-Instruct",
            QWEN_1_5B_CONFIG,
            context_length=8192,
        )
        self.assertAlmostEqual(report_8k["kv_cache_gb"], report["kv_cache_gb"] * 2, places=2)

    def test_large_70b_model_verdicts_and_fp8_gating(self):
        report = colab_hf.estimate_model_fit(
            "meta-llama/Llama-3.1-70B-Instruct",
            LLAMA_70B_CONFIG,
            context_length=4096,
        )
        self.assertGreater(report["architecture"]["params_billions"], 68.0)
        by_target = {t["target"]: t for t in report["targets"]}
        self.assertEqual(by_target["colab-t4"]["verdict"], "NO-GO")
        self.assertEqual(by_target["m90n-edge"]["verdict"], "NO-GO")
        self.assertIn(by_target["colab-a100-80"]["verdict"], ("GO", "TIGHT"))
        # H100 supports FP8 natively while A100-80 does not
        self.assertEqual(by_target["colab-h100"]["recommended_quant"], "FP8")
        self.assertNotEqual(by_target["colab-a100-80"]["recommended_quant"], "FP8")

    def test_multimodal_text_config_and_heuristic_fallback(self):
        mm_cfg = {"model_type": "gemma3", "text_config": QWEN_1_5B_CONFIG}
        arch = colab_hf.inspect_hf_architecture("google/gemma-3-1.5b-it", mm_cfg)
        self.assertEqual(arch["estimated_from"], "config_formula")
        self.assertAlmostEqual(arch["params_billions"], 1.544, places=2)

        sparse_arch = colab_hf.inspect_hf_architecture("org/CustomModel-3B", {"model_type": "custom"})
        self.assertEqual(sparse_arch["estimated_from"], "model_id_heuristic")
        self.assertEqual(sparse_arch["params"], 3_000_000_000)

        with self.assertRaises(ValueError):
            colab_hf.validate_hf_model_id("https://evil.example/model")
        with self.assertRaises(ValueError):
            colab_hf.validate_hf_model_id("org/../escape")

    def test_cli_colab_fit_offline_config_file_and_explain(self):
        cfg_file = self.tmp_dir / "qwen_config.json"
        cfg_file.write_text(json.dumps(QWEN_1_5B_CONFIG), encoding="utf-8")

        buf_txt = io.StringIO()
        with redirect_stdout(buf_txt):
            rc = nearai_agy.main([
                "colab", "fit", "Qwen/Qwen2.5-1.5B-Instruct",
                "--config-file", str(cfg_file),
                "--target", "colab-t4,m90n-edge",
                "--explain",
            ])
        self.assertEqual(rc, 0)
        out = buf_txt.getvalue()
        self.assertIn("Plain-English Sizing Explanation", out)
        self.assertIn("colab-t4", out)
        self.assertIn("m90n-edge", out)
        self.assertNotIn("colab-h100", out)

        buf_json = io.StringIO()
        with redirect_stdout(buf_json):
            rc_j = nearai_agy.main([
                "colab", "fit", "Qwen/Qwen2.5-1.5B-Instruct",
                "--config-file", str(cfg_file),
                "--target", "m90n-edge",
                "--json",
            ])
        self.assertEqual(rc_j, 0)
        payload = json.loads(buf_json.getvalue())
        self.assertEqual(len(payload["targets"]), 1)
        self.assertEqual(payload["targets"][0]["target"], "m90n-edge")

    def test_script_hf_generation_and_cli_output(self):
        script = colab_hf.generate_hf_colab_script(
            "Qwen/Qwen2.5-1.5B-Instruct",
            prompt="Say hello",
            quant="4bit",
            max_new_tokens=64,
            temperature=0.0,
            compare_tool_call=True,
        )
        # Generated script must compile cleanly as valid Python
        compile(script, "<generated_hf_script>", "exec")
        self.assertIn("BitsAndBytesConfig", script)
        self.assertIn("bitsandbytes", script)
        self.assertIn("COLAB_HF_METRICS_JSON", script)
        self.assertIn("tool_probe_valid_json", script)

        out_path = self.tmp_dir / "run_hf.py"
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = nearai_agy.main([
                "colab", "script-hf", "Qwen/Qwen2.5-1.5B-Instruct",
                "--quant", "auto",
                "--output", str(out_path),
            ])
        self.assertEqual(rc, 0)
        self.assertTrue(out_path.is_file())
        written_src = out_path.read_text(encoding="utf-8")
        compile(written_src, str(out_path), "exec")
        self.assertNotIn("bitsandbytes", written_src)

        with self.assertRaises(ValueError):
            colab_hf.generate_hf_colab_script("Qwen/Qwen2.5-1.5B-Instruct", quant="invalid")


if __name__ == "__main__":
    unittest.main()
