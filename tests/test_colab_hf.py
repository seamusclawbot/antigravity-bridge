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
        self.assertEqual(len(dry["written"]), 8)
        self.assertFalse(self.plugin_dir.exists())

        res = colab_hf.install_colab_plugin(target_dir=self.plugin_dir, version="1.3.0")
        self.assertEqual(len(res["written"]), 8)
        self.assertEqual(res["skipped"], [])

        manifest = json.loads((self.plugin_dir / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["name"], "colab-hf")
        self.assertEqual(manifest["version"], "1.3.0")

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

        shrink_skill_md = (self.plugin_dir / "skills" / "hf-shrink" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("name: hf-shrink", shrink_skill_md)
        self.assertIn("colab shrink-hf", shrink_skill_md)
        self.assertIn("imatrix", shrink_skill_md)

        ft_skill_md = (self.plugin_dir / "skills" / "hf-finetune" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("name: hf-finetune", ft_skill_md)
        self.assertIn("colab finetune-hf", ft_skill_md)
        self.assertIn("--validate-dataset", ft_skill_md)

        # Idempotent without force, overwrites with force
        res_skip = colab_hf.install_colab_plugin(target_dir=self.plugin_dir, force=False)
        self.assertEqual(len(res_skip["skipped"]), 8)
        self.assertEqual(res_skip["written"], [])

        res_force = colab_hf.install_colab_plugin(target_dir=self.plugin_dir, force=True)
        self.assertEqual(len(res_force["written"]), 8)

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
            self.assertEqual(
                st["colab_hf_plugin"]["skills"],
                ["colab-runtime", "hf-finetune", "hf-model-lab", "hf-shrink"],
            )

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
            "apple-ane",
            "nvidia-rtx-16",
            "intel-npu",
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


class TestShrinkingAndFinetuneWorkshop(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_validate_sft_dataset_chatml_and_alpaca(self):
        ds_chat = self.tmp_dir / "chatml.jsonl"
        rows = [
            {
                "messages": [
                    {"role": "system", "content": "You are an offline outage assistant."},
                    {"role": "user", "content": f"Battery is at {20 + i}% during outage."},
                    {"role": "assistant", "content": "Shed non-essential circuits and monitor solar PV."},
                ]
            }
            for i in range(25)
        ]
        ds_chat.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
        rep = colab_hf.validate_sft_dataset(ds_chat)
        self.assertTrue(rep["valid"])
        self.assertEqual(rep["total_records"], 25)
        self.assertEqual(rep["formats"]["chatml"], 25)
        self.assertEqual(rep["secret_hits"], 0)
        self.assertEqual(rep["warnings"], [])

        ds_alpaca = self.tmp_dir / "alpaca.jsonl"
        ds_alpaca.write_text(
            json.dumps({"instruction": "Summarize outage runway", "input": "10 kWh, 2 kW", "output": "5.0 hours"}) + "\n",
            encoding="utf-8",
        )
        rep_a = colab_hf.validate_sft_dataset(ds_alpaca)
        self.assertTrue(rep_a["valid"])
        self.assertEqual(rep_a["formats"]["alpaca"], 1)
        self.assertEqual(len(rep_a["warnings"]), 1)  # < 20 records warning

    def test_validate_sft_dataset_rejects_secrets_and_bad_schema(self):
        ds_bad = self.tmp_dir / "leaky.jsonl"
        fake_key = "sk-" + "live1234567890abcdef123456"
        ds_bad.write_text(
            json.dumps(
                {
                    "messages": [
                        {"role": "user", "content": f"My key is {fake_key}"},
                        {"role": "assistant", "content": "Never send keys to Colab."},
                    ]
                }
            )
            + "\n"
            + json.dumps({"foo": "bar"})
            + "\n"
            + "{bad json\n",
            encoding="utf-8",
        )
        rep = colab_hf.validate_sft_dataset(ds_bad)
        self.assertFalse(rep["valid"])
        self.assertEqual(rep["secret_hits"], 1)
        self.assertTrue(any("potential secret detected" in e for e in rep["errors"]))
        self.assertTrue(any("unsupported schema" in e for e in rep["errors"]))
        self.assertTrue(any("invalid JSON" in e for e in rep["errors"]))

    def test_shrink_hf_script_generation_and_cli(self):
        script = colab_hf.generate_hf_shrink_script(
            "Qwen/Qwen2.5-0.5B-Instruct",
            quants=["Q8_0", "Q4_K_M", "Q3_K_S"],
            use_imatrix=True,
            target_budget_gb=2.0,
            include_mlx=True,
            run_perplexity=True,
        )
        compile(script, "<generated_shrink_script>", "exec")
        self.assertIn("llama-imatrix", script)
        self.assertIn("llama-quantize", script)
        self.assertIn("mlx_lm.convert", script)
        self.assertIn("llama-perplexity", script)
        self.assertIn(colab_hf.SHRINK_REPORT_MARKER, script)

        out_path = self.tmp_dir / "shrink.py"
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = nearai_agy.main([
                "colab", "shrink-hf", "Qwen/Qwen2.5-0.5B-Instruct",
                "--quants", "Q4_K_M,Q2_K",
                "--no-imatrix",
                "--output", str(out_path),
            ])
        self.assertEqual(rc, 0)
        self.assertTrue(out_path.is_file())
        src = out_path.read_text(encoding="utf-8")
        compile(src, str(out_path), "exec")
        self.assertIn("USE_IMATRIX = False", src)

        with self.assertRaises(ValueError):
            colab_hf.generate_hf_shrink_script("Qwen/Qwen2.5-0.5B-Instruct", quants=["INVALID_Q"])

    def test_finetune_hf_script_generation_and_cli_validation(self):
        script = colab_hf.generate_hf_finetune_script(
            "Qwen/Qwen2.5-1.5B-Instruct",
            dataset_path="/content/outage.jsonl",
            lora_r=8,
            lora_alpha=16,
            epochs=2,
            learning_rate=1e-4,
            quant_gguf="Q4_K_M",
        )
        compile(script, "<generated_finetune_script>", "exec")
        self.assertIn("LoraConfig", script)
        self.assertIn("SFTTrainer", script)
        self.assertIn("merge_and_unload", script)
        self.assertIn(colab_hf.FINETUNE_REPORT_MARKER, script)

        ds_file = self.tmp_dir / "valid_ft.jsonl"
        ds_file.write_text(
            json.dumps({"instruction": "Check reserve", "output": "Reserve is healthy."}) + "\n",
            encoding="utf-8",
        )

        buf_val = io.StringIO()
        with redirect_stdout(buf_val):
            rc_val = nearai_agy.main([
                "colab", "finetune-hf",
                "--validate-dataset", str(ds_file),
                "--validate-only",
                "--json",
            ])
        self.assertEqual(rc_val, 0)
        vrep = json.loads(buf_val.getvalue())
        self.assertTrue(vrep["valid"])

        out_path = self.tmp_dir / "finetune.py"
        buf_gen = io.StringIO()
        with redirect_stdout(buf_gen):
            rc_gen = nearai_agy.main([
                "colab", "finetune-hf", "Qwen/Qwen2.5-1.5B-Instruct",
                "--validate-dataset", str(ds_file),
                "--output", str(out_path),
            ])
        self.assertEqual(rc_gen, 0)
        self.assertTrue(out_path.is_file())
        compile(out_path.read_text(encoding="utf-8"), str(out_path), "exec")

        with self.assertRaises(ValueError):
            colab_hf.generate_hf_finetune_script("Qwen/Qwen2.5-1.5B-Instruct", lora_r=0)

    def test_parse_shrink_and_finetune_benchmark_reports(self):
        shrink_stdout = (
            "Building llama.cpp...\n"
            f"{colab_hf.SHRINK_REPORT_MARKER}\n"
            '{"model_id": "Qwen/Qwen2.5-0.5B-Instruct", "imatrix_used": true, '
            '"recommended_quant": "Q4_K_M", "tiers": [{"quant": "Q4_K_M", "size_mb": 380.2}]}\n'
            "Done.\n"
        )
        srep = colab_hf.parse_shrink_benchmark_report(shrink_stdout)
        self.assertEqual(srep["recommended_quant"], "Q4_K_M")
        self.assertTrue(srep["imatrix_used"])
        self.assertEqual(srep["tiers"][0]["size_mb"], 380.2)

        ft_stdout = (
            "Training complete.\n"
            f"{colab_hf.FINETUNE_REPORT_MARKER}\n"
            '{"model_id": "Qwen/Qwen2.5-1.5B-Instruct", "final_training_loss": 0.42, "epochs": 3}\n'
        )
        frep = colab_hf.parse_finetune_report(ft_stdout)
        self.assertEqual(frep["final_training_loss"], 0.42)
        self.assertEqual(frep["epochs"], 3)

        with self.assertRaises(ValueError):
            colab_hf.parse_shrink_benchmark_report("no marker here")

    def test_colab_serve_script_generation_and_cli(self):
        # 1. llama-server backend
        src_llama, tok_llama = colab_hf.generate_hf_serve_script(
            "Qwen/Qwen2.5-1.5B-Instruct",
            backend="llama-server",
            quant="Q4_K_M",
            context_length=4096,
            port=8080,
            tunnel="cloudflared",
            max_minutes=45,
            target="cli",
        )
        compile(src_llama, "<generated_serve_llama>", "exec")
        self.assertGreaterEqual(len(tok_llama), 32)
        self.assertIn("llama-server", src_llama)
        self.assertIn("--api-key", src_llama)
        self.assertIn("127.0.0.1", src_llama)
        self.assertIn("cloudflared", src_llama)
        self.assertIn(colab_hf.SERVE_INFO_MARKER, src_llama)

        # 2. vllm backend
        src_vllm, tok_vllm = colab_hf.generate_hf_serve_script(
            "Qwen/Qwen2.5-1.5B-Instruct",
            backend="vllm",
            quant="4bit",
            context_length=8192,
            port=8088,
            tunnel="none",
            max_minutes=30,
            target="ide",
        )
        compile(src_vllm, "<generated_serve_vllm>", "exec")
        self.assertNotEqual(tok_llama, tok_vllm)
        self.assertIn("vllm.entrypoints.openai.api_server", src_vllm)
        self.assertIn("bitsandbytes", src_vllm)

        # 3. Validation errors
        with self.assertRaises(ValueError):
            colab_hf.generate_hf_serve_script("Qwen/Qwen2.5-1.5B-Instruct", backend="invalid")
        with self.assertRaises(ValueError):
            colab_hf.generate_hf_serve_script("Qwen/Qwen2.5-1.5B-Instruct", port=80)
        with self.assertRaises(ValueError):
            colab_hf.generate_hf_serve_script("Qwen/Qwen2.5-1.5B-Instruct", max_minutes=999)
        with self.assertRaises(ValueError):
            colab_hf.generate_hf_serve_script("Qwen/Qwen2.5-1.5B-Instruct", bearer_token="bad token")

        # 4. CLI --output writes chmod 600 file and prints connect guidance
        out_path = self.tmp_dir / "serve_qwen.py"
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = nearai_agy.main([
                "colab", "serve", "Qwen/Qwen2.5-1.5B-Instruct",
                "--backend", "llama-server",
                "--quant", "Q4_K_M",
                "--context", "4096",
                "--target", "cli",
                "--output", str(out_path),
            ])
        self.assertEqual(rc, 0)
        self.assertTrue(out_path.is_file())
        self.assertEqual(out_path.stat().st_mode & 0o777, 0o600)
        compile(out_path.read_text(encoding="utf-8"), str(out_path), "exec")
        cli_out = buf.getvalue()
        self.assertIn("COLAB_SERVE_TOKEN=", cli_out)
        self.assertIn("local-model run", cli_out)

        # 5. Report parser
        sample_out = (
            "Booting server...\n"
            f"{colab_hf.SERVE_INFO_MARKER}\n"
            '{"model_id": "Qwen/Qwen2.5-1.5B-Instruct", "openai_base_url": "https://abc.trycloudflare.com/v1", "auth_required": true}\n'
        )
        parsed = colab_hf.parse_serve_info_report(sample_out)
        self.assertEqual(parsed["openai_base_url"], "https://abc.trycloudflare.com/v1")
        self.assertTrue(parsed["auth_required"])

    def test_uninstall_colab_plugin_refuses_non_plugin_dir_and_symlinks(self):
        non_plugin = self.tmp_dir / "user-docs"
        non_plugin.mkdir()
        (non_plugin / "important.txt").write_text("keep", encoding="utf-8")
        with self.assertRaises(ValueError):
            colab_hf.uninstall_colab_plugin(target_dir=non_plugin)
        self.assertTrue((non_plugin / "important.txt").is_file())

        sym_dir = self.tmp_dir / "sym-plugin"
        sym_dir.symlink_to(non_plugin)
        with self.assertRaises(ValueError):
            colab_hf.uninstall_colab_plugin(target_dir=sym_dir)

    def test_phase_c_dataset_decoded_secret_and_script_hardening(self):
        # 1. JSON unicode-escaped secret & Stripe/Google key detection (M6)
        ds = self.tmp_dir / "escaped_secret.jsonl"
        ds.write_text(
            '{"messages":[{"role":"user","content":"hi"},{"role":"assistant","content":"key=sk-\\u0041BCDEFGHIJKLMNOPQRSTUVWXYZ"}]}\n'
            '{"messages":[{"role":"user","content":"hi"},{"role":"assistant","content":"stripe=sk_live_1234567890abcdef1234"}]}\n',
            encoding="utf-8",
        )
        vres = colab_hf.validate_sft_dataset(ds)
        self.assertFalse(vres["valid"])
        self.assertGreaterEqual(vres["secret_hits"], 2)

        # 2. Shrink script hardening (H6, H7, G-H10, G-M14)
        s_code = colab_hf.generate_hf_shrink_script("Qwen/Qwen2.5-1.5B-Instruct", eval_prompt="test $(whoami)")
        compile(s_code, "shrink.py", "exec")
        self.assertIn("_safe_extract_tar", s_code)
        self.assertIn("shlex.quote", s_code)
        self.assertIn("fidelity_order", s_code)

        # 3. Finetune script hardening (G-H10, M10, G-M14)
        ft_code = colab_hf.generate_hf_finetune_script(
            "Qwen/Qwen2.5-1.5B-Instruct",
            dataset_path='/content/bad"""path.jsonl',
            max_seq_len=2048,
        )
        compile(ft_code, "finetune.py", "exec")
        self.assertIn("max_seq_length", ft_code)
        self.assertIn("shlex.quote", ft_code)

        # 4. Serve script hardening (H6, H8, M8, M11, G-H9, G-M13)
        srv_code, _ = colab_hf.generate_hf_serve_script("Qwen/Qwen2.5-1.5B-Instruct", backend="llama-server")
        compile(srv_code, "serve.py", "exec")
        self.assertIn("LLAMA_API_KEY", srv_code)
        self.assertIn("/content/cloudflared.log", srv_code)
        self.assertIn("start_new_session=True", srv_code)
        self.assertIn("os.killpg", srv_code)

        # 5. Marker parser ignores inline spoofed text (G-M14)
        spoofed = (
            f'Model said: "{colab_hf.SHRINK_REPORT_MARKER} fake"\n'
            f"{colab_hf.SHRINK_REPORT_MARKER}\n"
            '{"model_id": "Qwen/Qwen2.5-1.5B-Instruct", "ok": true}\n'
        )
        parsed = colab_hf.parse_shrink_benchmark_report(spoofed)
        self.assertTrue(parsed["ok"])

    def test_safe_extract_tar_allows_intra_archive_so_symlinks_only(self):
        import io
        import tarfile
        import textwrap

        s_code = colab_hf.generate_hf_shrink_script("Qwen/Qwen2.5-1.5B-Instruct")
        start = s_code.index("def _safe_extract_tar(tf, dest_dir):")
        end = s_code.index("def _safe_extract_zip(zf, dest_dir):")
        fn_src = textwrap.dedent(s_code[start:end])
        ns = {"Path": Path}
        exec(compile(fn_src, "safe_tar.py", "exec"), ns)
        safe_extract_tar = ns["_safe_extract_tar"]

        # Valid intra-archive .so symlink should extract cleanly
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            data = b"ELF"
            info = tarfile.TarInfo("llama-b13171/libllama-common.so.0")
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
            sym = tarfile.TarInfo("llama-b13171/libllama-common.so")
            sym.type = tarfile.SYMTYPE
            sym.linkname = "libllama-common.so.0"
            tf.addfile(sym)
        buf.seek(0)
        dest_ok = self.tmp_dir / "tar_ok"
        dest_ok.mkdir()
        with tarfile.open(fileobj=buf, mode="r:gz") as tf:
            safe_extract_tar(tf, dest_ok)
        self.assertTrue((dest_ok / "llama-b13171/libllama-common.so").is_symlink())

        # Escaping symlink must be rejected
        bad_buf = io.BytesIO()
        with tarfile.open(fileobj=bad_buf, mode="w:gz") as tf:
            sym = tarfile.TarInfo("llama-b13171/escape.so")
            sym.type = tarfile.SYMTYPE
            sym.linkname = "../../../../etc/passwd"
            tf.addfile(sym)
        bad_buf.seek(0)
        dest_bad = self.tmp_dir / "tar_bad"
        dest_bad.mkdir()
        with tarfile.open(fileobj=bad_buf, mode="r:gz") as tf:
            with self.assertRaises(ValueError):
                safe_extract_tar(tf, dest_bad)


class TestColabListHf(unittest.TestCase):
    def test_search_hf_models_filters_gated_and_maps_gpu_hints(self):
        sample_payload = [
            {
                "id": "meta-llama/Llama-3.1-8B-Instruct",
                "downloads": 500000,
                "likes": 1200,
                "gated": "auto",
                "pipeline_tag": "text-generation",
                "library_name": "transformers",
            },
            {
                "id": "Qwen/Qwen2.5-7B-Instruct",
                "downloads": 420000,
                "likes": 900,
                "gated": False,
                "pipeline_tag": "text-generation",
                "library_name": "transformers",
            },
            {
                "id": "Qwen/Qwen2.5-14B-Instruct",
                "downloads": 180000,
                "likes": 450,
                "gated": None,
                "pipeline_tag": "text-generation",
                "library_name": "transformers",
            },
        ]

        class _FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, _limit):
                return json.dumps(sample_payload).encode("utf-8")

        seen_urls = []

        def fake_open(req, timeout=20):
            seen_urls.append(req.full_url)
            return _FakeResp()

        with mock.patch.object(colab_hf._NO_REDIRECT_OPENER, "open", side_effect=fake_open):
            models = colab_hf.search_hf_models(
                search="Qwen",
                sort="trending",
                limit=5,
                open_only=True,
            )

        self.assertIn("sort=trendingScore", seen_urls[0])
        self.assertEqual([m["id"] for m in models], ["Qwen/Qwen2.5-7B-Instruct", "Qwen/Qwen2.5-14B-Instruct"])
        self.assertEqual(models[0]["param_hint_b"], 7.0)
        self.assertEqual(models[0]["gpu_hint"], "T4 (16 GB)")
        self.assertEqual(models[1]["gpu_hint"], "L4 (24 GB)")

    def test_cli_colab_list_hf_table_and_json_and_offline(self):
        fake_models = [
            {
                "id": "Qwen/Qwen2.5-7B-Instruct",
                "downloads": 4200000,
                "likes": 900,
                "gated": False,
                "pipeline_tag": "text-generation",
                "library_name": "transformers",
                "param_hint_b": 7.0,
                "gpu_hint": "T4 (16 GB)",
            }
        ]
        with mock.patch.object(colab_hf, "search_hf_models", return_value=fake_models):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = nearai_agy.main(["colab", "list-hf", "Qwen2.5", "--limit", "5", "--open-only"])
            self.assertEqual(rc, 0)
            out = buf.getvalue()
            self.assertIn("Qwen/Qwen2.5-7B-Instruct", out)
            self.assertIn("T4 (16 GB)", out)

            buf_json = io.StringIO()
            with redirect_stdout(buf_json):
                rc_json = nearai_agy.main(["colab", "list-hf", "Qwen2.5", "--json"])
            self.assertEqual(rc_json, 0)
            parsed = json.loads(buf_json.getvalue())
            self.assertEqual(parsed["models"][0]["id"], "Qwen/Qwen2.5-7B-Instruct")

        rc_off = nearai_agy.main(["colab", "list-hf", "--offline"])
        self.assertEqual(rc_off, 1)

    def test_hf_config_redirect_strips_token_and_blocks_untrusted_host(self):
        import urllib.error

        seen_reqs = []

        class _FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n=-1):
                return b'{"hidden_size": 1024}'

        def fake_open(req, timeout=15):
            seen_reqs.append((req.full_url, req.get_header("Authorization")))
            if len(seen_reqs) == 1:
                raise urllib.error.HTTPError(
                    req.full_url, 302, "Found",
                    {"Location": "https://cdn-lfs.hf.co/obj/config.json"},
                    None,
                )
            return _FakeResp()

        with mock.patch.object(colab_hf._NO_REDIRECT_OPENER, "open", side_effect=fake_open):
            cfg = colab_hf.fetch_hf_config("Qwen/Qwen2.5-0.5B", hf_token="test-token-value")
        self.assertEqual(cfg["hidden_size"], 1024)
        self.assertEqual(seen_reqs[0][1], "Bearer test-token-value")
        self.assertIsNone(seen_reqs[1][1])

        def fake_evil_redirect(req, timeout=15):
            raise urllib.error.HTTPError(
                req.full_url, 302, "Found",
                {"Location": "https://evil.example.com/steal"},
                None,
            )

        with mock.patch.object(colab_hf._NO_REDIRECT_OPENER, "open", side_effect=fake_evil_redirect):
            with self.assertRaises(RuntimeError):
                colab_hf.fetch_hf_config("Qwen/Qwen2.5-0.5B", hf_token="test-token-value")

    def test_search_hf_models_omits_token_for_non_hf_host_and_handles_bad_fields(self):
        seen_auth = []

        class _FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n=-1):
                return json.dumps([
                    {"id": "Qwen/Qwen2.5-7B", "downloads": "not-a-number", "likes": None, "gated": "false"}
                ]).encode("utf-8")

        def fake_open(req, timeout=20):
            seen_auth.append(req.get_header("Authorization"))
            return _FakeResp()

        with mock.patch.object(colab_hf._NO_REDIRECT_OPENER, "open", side_effect=fake_open):
            models = colab_hf.search_hf_models(
                search="Qwen",
                open_only=True,
                hf_token="test-token-value",
                base_url="https://mirror.example.com",
            )
        self.assertEqual(seen_auth, [None])
        self.assertEqual(len(models), 1)
        self.assertEqual(models[0]["downloads"], 0)
        self.assertEqual(models[0]["likes"], 0)
        self.assertFalse(models[0]["gated"])


if __name__ == "__main__":
    unittest.main()
