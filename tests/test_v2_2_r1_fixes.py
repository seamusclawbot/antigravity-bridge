"""Regression tests for Gate R1 (v2.2.0 release readiness fixes)."""
from __future__ import annotations

import http.server
import json
import sys
import tempfile
import threading
import unittest
import urllib.request
import uuid
from pathlib import Path
from unittest import mock

from agy_bridge.core.ack import ArtifactSink
from agy_bridge.core.fs_safe import safe_atomic_write_text
from agy_bridge.core.proxy import GatewayProxy
from agy_bridge.core.router import _validate_physical_model_id, compile_router_profile


class TestR12MacOSOsLevelSymlinks(unittest.TestCase):
    """Real filesystem/symlink regression tests for fs_safe and ArtifactSink."""

    def _run_writer_variants(self, writer_name: str, dest: Path, allowed_root: Path | None) -> Path:
        if writer_name == "safe_atomic_write_text":
            return safe_atomic_write_text(dest, "ok\n", allowed_root=allowed_root)
        sink = ArtifactSink(dest, allowed_root=allowed_root)
        with sink:
            sink.write_chunk("ok\n")
            sink.commit()
        assert sink.path is not None
        return sink.path

    def test_tmp_direct_file_allowed_across_roots_on_darwin(self) -> None:
        if sys.platform != "darwin":
            self.skipTest("macOS /tmp -> /private/tmp symlink check")
        roots: list[Path | None] = [None, Path("/tmp"), Path("/private/tmp"), Path("/")]
        for writer_name in ("safe_atomic_write_text", "ArtifactSink"):
            for root in roots:
                fname = f"agy_bridge_r12_{uuid.uuid4().hex}.txt"
                dest = Path("/tmp") / fname
                try:
                    written = self._run_writer_variants(writer_name, dest, root)
                    self.assertEqual(written.read_text(encoding="utf-8"), "ok\n")
                finally:
                    dest.unlink(missing_ok=True)

    def test_user_symlink_dir_and_file_and_escape_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            real_dir = base / "real_dir"
            real_dir.mkdir()
            link_dir = base / "link_dir"
            link_dir.symlink_to(real_dir)

            target_file = real_dir / "target.txt"
            target_file.write_text("KEEP", encoding="utf-8")
            link_file = real_dir / "link.txt"
            link_file.symlink_to(target_file)

            escape_dir = base / "outside"
            escape_dir.mkdir()
            escape_dest = real_dir / ".." / "outside" / "escape.txt"

            for writer_name in ("safe_atomic_write_text", "ArtifactSink"):
                # Symlink parent directory (even under allowed_root=base)
                with self.assertRaises(ValueError):
                    self._run_writer_variants(writer_name, link_dir / "child.txt", base)
                # Symlink parent directory with allowed_root=None
                with self.assertRaises(ValueError):
                    self._run_writer_variants(writer_name, link_dir / "child.txt", None)
                # Symlink destination file
                with self.assertRaises(ValueError):
                    self._run_writer_variants(writer_name, link_file, real_dir)
                # '..' escape outside allowed_root
                with self.assertRaises(ValueError):
                    self._run_writer_variants(writer_name, escape_dest, real_dir)

            # Strict policy: even a user-created symlink allowed_root is rejected
            # as a direct parent directory or via nested symlink / '..' escape.
            for writer_name in ("safe_atomic_write_text", "ArtifactSink"):
                inside = link_dir / f"inside_{writer_name}.txt"
                with self.assertRaises(ValueError):
                    self._run_writer_variants(writer_name, inside, link_dir)
                with self.assertRaises(ValueError):
                    self._run_writer_variants(writer_name, link_dir / ".." / "outside" / "esc.txt", link_dir)
                nested_real = real_dir / "nested"
                nested_real.mkdir(exist_ok=True)
                nested_link = real_dir / "nested_link"
                if not nested_link.exists():
                    nested_link.symlink_to(nested_real)
                with self.assertRaises(ValueError):
                    self._run_writer_variants(writer_name, link_dir / "nested_link" / "bad.txt", link_dir)

    def test_user_symlink_under_tmp_rejected(self) -> None:
        if sys.platform != "darwin":
            self.skipTest("macOS /tmp -> /private/tmp symlink check")
        token = uuid.uuid4().hex
        real_dir = Path("/private/tmp") / f"agy_bridge_r12_real_{token}"
        sym_dir = Path("/tmp") / f"agy_bridge_r12_sym_{token}"
        real_dir.mkdir()
        sym_dir.symlink_to(real_dir)
        try:
            for writer_name in ("safe_atomic_write_text", "ArtifactSink"):
                for root in (None, Path("/tmp"), Path("/private/tmp"), Path("/")):
                    with self.assertRaises(ValueError):
                        self._run_writer_variants(writer_name, sym_dir / "out.txt", root)
        finally:
            sym_dir.unlink(missing_ok=True)
            real_dir.rmdir()


class TestR13PhysicalModelIdOllamaTags(unittest.TestCase):
    """Ensure Ollama ':tag' syntax works for physical_model_id without loosening virtual_model_id."""

    def _base_profile(self, *, virtual_id: str, physical_id: str, url: str = "http://127.0.0.1:11434/v1") -> dict:
        return {
            "schema_version": 1,
            "kind": "router",
            "upstreams": {
                "ollama": {
                    "preset": "ollama",
                    "url": url,
                }
            },
            "routes": [
                {
                    "virtual_model_id": virtual_id,
                    "upstream": "ollama",
                    "physical_model_id": physical_id,
                    "policy": "local_restricted",
                    "tools": True,
                    "streaming": True,
                    "context_length": 32768,
                    "max_output_tokens": 8192,
                    "free": True,
                }
            ],
            "tiers": {
                "pro": virtual_id,
                "flash": virtual_id,
                "flash_lite": virtual_id,
            },
            "launch": {"model": virtual_id},
        }

    def test_validate_physical_model_id_accepts_tags_and_rejects_bad_chars(self) -> None:
        self.assertEqual(_validate_physical_model_id("qwen2.5-coder:7b", "phys"), "qwen2.5-coder:7b")
        self.assertEqual(_validate_physical_model_id("Qwen/Qwen3.8-27B:q4_k_m", "phys"), "Qwen/Qwen3.8-27B:q4_k_m")
        for bad in ("", "qwen..coder", "qwen;rm -rf /", "qwen coder:7b", ":7b", "../escape"):
            with self.assertRaises(ValueError):
                _validate_physical_model_id(bad, "phys")

    def test_virtual_model_id_still_rejects_colon(self) -> None:
        profile = self._base_profile(virtual_id="local/ollama:7b", physical_id="qwen2.5-coder:7b")
        with self.assertRaises(ValueError):
            compile_router_profile(profile, catalog={}, env={})

    def test_shipped_swarm_profiles_use_ollama_tag_and_e2e_proxy_forwards_intact(self) -> None:
        root = Path(__file__).resolve().parents[1]
        for name in ("swarm-budget.json", "swarm-hybrid.json"):
            data = json.loads((root / "profiles" / name).read_text(encoding="utf-8"))
            coder = [r for r in data["routes"] if r["virtual_model_id"] == "local/ollama-coder"]
            self.assertEqual(len(coder), 1)
            self.assertEqual(coder[0]["physical_model_id"], "qwen2.5-coder:7b")

        seen_models: list[str] = []
        ledger_calls: list[dict] = []

        class _Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(n).decode("utf-8"))
                seen_models.append(body.get("model", ""))
                resp = json.dumps({
                    "id": "ollama-1",
                    "model": body.get("model"),
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": "OK"}}],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7},
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        srv.daemon_threads = True
        port = srv.server_address[1]
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            profile = self._base_profile(
                virtual_id="local/ollama-coder",
                physical_id="qwen2.5-coder:7b",
                url=f"http://127.0.0.1:{port}/v1",
            )
            compiled = compile_router_profile(profile, catalog={}, env={})
            self.assertEqual(list(compiled.route_table.active_routes.keys()), ["local/ollama-coder"])
            self.assertEqual(
                compiled.route_table.active_routes["local/ollama-coder"].physical_model_id,
                "qwen2.5-coder:7b",
            )
            proxy = GatewayProxy(
                upstream_url=f"http://127.0.0.1:{port}/v1",
                upstream_key="",
                route_table=compiled.route_table,
            )
            with mock.patch(
                "agy_bridge.core.proxy.record_ledger_entry",
                side_effect=lambda *a, **kw: ledger_calls.append(kw),
            ):
                with proxy:
                    req = urllib.request.Request(
                        f"{proxy.gateway_url}/chat/completions",
                        data=json.dumps({
                            "model": "local/ollama-coder",
                            "messages": [{"role": "user", "content": "hi"}],
                        }).encode("utf-8"),
                        headers={
                            "Authorization": f"Bearer {proxy.session_token}",
                            "Content-Type": "application/json",
                        },
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=5) as resp:
                        self.assertEqual(resp.status, 200)
                        out = json.loads(resp.read().decode("utf-8"))
                        self.assertEqual(out["choices"][0]["message"]["content"], "OK")
            self.assertEqual(seen_models, ["qwen2.5-coder:7b"])
            self.assertEqual(len(ledger_calls), 1)
            self.assertEqual(ledger_calls[0].get("virtual_model"), "local/ollama-coder")
        finally:
            srv.shutdown()
            srv.server_close()
            thread.join(timeout=3)


class TestR14VersionConsistency(unittest.TestCase):
    """Ensure all peer plugin renderers, package metadata, and User-Agent use VERSION."""

    def test_all_versions_aligned(self) -> None:
        import inspect
        import re

        import agy_bridge
        from agy_bridge.core.config import VERSION
        from agy_bridge.peers import claude, codex, colab, grok

        root = Path(__file__).resolve().parents[1]
        pyproject_text = (root / "pyproject.toml").read_text(encoding="utf-8")
        m = re.search(r'^version\s*=\s*"([^"]+)"', pyproject_text, re.MULTILINE)
        self.assertIsNotNone(m)
        self.assertEqual(m.group(1), VERSION)
        self.assertEqual(agy_bridge.__version__, VERSION)

        for mod, fn_names in (
            (codex, ("render_codex_plugin_json", "install_codex_plugin", "cmd_codex_setup")),
            (claude, ("render_claude_plugin_json", "install_claude_plugin", "cmd_claude_setup")),
            (colab, ("render_colab_plugin_json", "install_colab_plugin", "cmd_colab_setup")),
            (grok, ("render_grok_plugin_json", "install_grok_plugin", "cmd_grok_setup")),
        ):
            for fn_name in fn_names:
                sig = inspect.signature(getattr(mod, fn_name))
                self.assertEqual(
                    sig.parameters["version"].default,
                    VERSION,
                    f"{mod.__name__}.{fn_name} default version drifted from VERSION={VERSION}",
                )

        self.assertEqual(json.loads(codex.render_codex_plugin_json())["version"], VERSION)
        self.assertEqual(json.loads(claude.render_claude_plugin_json())["version"], VERSION)
        self.assertEqual(json.loads(colab.render_colab_plugin_json())["version"], VERSION)
        self.assertEqual(json.loads(grok.render_grok_plugin_json())["version"], VERSION)

        colab_src = inspect.getsource(colab.search_hf_models)
        self.assertIn("antigravity-bridge/{VERSION}", colab_src)
        self.assertNotIn("antigravity-bridge/2.1.0", colab_src)


class TestR15PromptFirstSkills(unittest.TestCase):
    """Verify prompt-first skill recipes, honest trust/spend wording, and default AGENTS invariant."""

    def test_swarm_and_adjacent_skills_prompt_first_and_accurate(self) -> None:
        from agy_bridge.peers import colab, nearai

        swarm_md = nearai.render_swarm_skill()
        self.assertNotIn("100% hardware-TEE", swarm_md)
        self.assertIn("evidence-only", swarm_md)
        self.assertIn("SpendFuse", swarm_md)
        self.assertIn("--session <ID>", swarm_md)
        self.assertIn("agy-bridge quota", swarm_md)
        self.assertIn("agy-bridge build <name> --offline --dry-run", swarm_md)
        for line in swarm_md.splitlines():
            self.assertFalse(
                "--by-peer" in line and "--by-worktree" in line and line.strip().startswith("agy-bridge ledger"),
                f"Must not combine --by-peer and --by-worktree in text mode: {line}",
            )

        delegation_md = nearai.render_delegation_skill()
        self.assertIn("Quotas, Spend & Savings", delegation_md)
        self.assertIn("agy-bridge quota", delegation_md)
        self.assertIn("agy-bridge ledger --since 30d --json", delegation_md)
        self.assertIn("null", delegation_md)

        self.assertIn("--out", nearai.render_council_skill())
        self.assertIn("--ack-json", nearai.render_council_skill())
        self.assertIn("--out", nearai.render_review_skill())
        self.assertIn("--ack-json", nearai.render_review_skill())

        self.assertIn("colab lease", colab.render_colab_gpu_agent())
        self.assertIn("never auto-deletes", colab.render_colab_gpu_agent())
        self.assertIn("colab lease", colab.render_colab_runtime_skill())
        self.assertIn("never auto-deletes", colab.render_colab_runtime_skill())

        # Independent baseline check: default AGENTS.md rules omit opt-in swarm additions.
        rules_md = nearai.render_agents_rules()
        self.assertNotIn("agy-swarm", rules_md)
        self.assertNotIn("colab lease", rules_md)
        self.assertNotIn("SpendFuse", rules_md)


class TestR16RouterDoctorAndProfilePackaging(unittest.TestCase):
    """Verify bundled profiles match checkout, upgrade-safe seeding, and router-aware doctor."""

    def test_bundled_profiles_match_checkout_and_seed_without_overwrite(self) -> None:
        from agy_bridge.core.config import load_shipped_profiles, seed_default_profiles

        root = Path(__file__).resolve().parents[1]
        checkout_profiles = sorted((root / "profiles").glob("*.json"))
        bundled_dir = root / "src" / "agy_bridge" / "data" / "profiles"
        self.assertEqual(len(checkout_profiles), 11)
        for src in checkout_profiles:
            dst = bundled_dir / src.name
            self.assertTrue(dst.is_file(), f"Missing bundled profile: {dst}")
            self.assertEqual(
                src.read_text(encoding="utf-8"),
                dst.read_text(encoding="utf-8"),
                f"Bundled profile drifted from checkout: {src.name}",
            )

        shipped = load_shipped_profiles()
        self.assertEqual(
            set(shipped.keys()),
            {"anthropic", "frontier", "gemini", "grok", "lite", "nim", "private", "qwen", "swarm-budget", "swarm-hybrid", "swarm-tee"},
        )

        with tempfile.TemporaryDirectory() as td:
            pdir = Path(td)
            custom_file = pdir / "lite.json"
            custom_file.write_text('{"custom": true}\n', encoding="utf-8")
            written = seed_default_profiles(pdir, overwrite=False)
            self.assertEqual(len(written), 10)
            self.assertEqual(json.loads(custom_file.read_text(encoding="utf-8")), {"custom": True})
            self.assertTrue((pdir / "swarm-tee.json").is_file())
            self.assertTrue((pdir / "swarm-budget.json").is_file())
            self.assertTrue((pdir / "swarm-hybrid.json").is_file())
            self.assertTrue((pdir / "grok.json").is_file())
            self.assertTrue((pdir / "gemini.json").is_file())
            self.assertTrue((pdir / "nim.json").is_file())

    def test_doctor_validates_router_launchers_against_compiled_virtual_ids(self) -> None:
        import argparse
        import io
        from agy_bridge.cli import main as cli_main
        from agy_bridge.core.catalog import _normalize_model

        root = Path(__file__).resolve().parents[1]
        swarm_tee = json.loads((root / "profiles" / "swarm-tee.json").read_text(encoding="utf-8"))
        catalog = {
            "models": [
                _normalize_model(
                    {
                        "id": mid,
                        "architecture": {"inputModalities": ["text"], "outputModalities": ["text"]},
                        "supported_features": ["tools"],
                        "context_length": 262144,
                        "pricing": {"prompt": "0.0000001", "completion": "0.0000005"},
                    },
                    {"provider_type": "vllm", "verifiable": True, "attestation_supported": True},
                )
                for mid in (
                    "Qwen/Qwen3.8-27B",
                    "Qwen/Qwen3.8-27B-abliterated",
                    "deepseek-ai/DeepSeek-V4.1-Flash-1017",
                    "z-ai/glm-5.3-flash",
                )
            ]
        }

        with tempfile.TemporaryDirectory() as td:
            ldir = Path(td) / "bin"
            pdir = Path(td) / "profiles"
            ldir.mkdir()
            pdir.mkdir()
            (pdir / "swarm-tee.json").write_text(json.dumps(swarm_tee), encoding="utf-8")
            models_line = 'AGY_LLM_GATEWAY_MODELS="tee/qwen-27b,tee/qwen-27b-uncensored"\n'
            for lname in ("nearai-swarm-tee", "nearai-ide-swarm-tee", "nearai-app-swarm-tee"):
                (ldir / lname).write_text(
                    "#!/usr/bin/env bash\n# nearai-swarm-tee -- forwarder generated by nearai_agy.py on 2026-12-20\n"
                    + models_line,
                    encoding="utf-8",
                )
            out = io.StringIO()
            args = argparse.Namespace(offline=True, save_cap=False, swarm=False, profile=None, json=False)
            with (
                mock.patch.object(cli_main, "LAUNCHER_DIR", ldir),
                mock.patch.object(cli_main, "PROFILE_DIR", pdir),
                mock.patch.object(cli_main, "load_config", return_value={"api_key": "sk-test-fake"}),
                mock.patch.object(cli_main, "load_catalog", return_value=catalog),
                mock.patch.object(cli_main, "validate_custom_models_configured", return_value=[]),
                mock.patch.object(cli_main, "resolve_target_executable", return_value=(None, False)),
                mock.patch("sys.stdout", out),
            ):
                rc = cli_main.cmd_doctor(args)
            self.assertEqual(rc, 0)
            text = out.getvalue()
            for lname in ("nearai-swarm-tee", "nearai-ide-swarm-tee", "nearai-app-swarm-tee"):
                self.assertIn(lname, text)
            self.assertEqual(text.count("ok (router)"), 3)
            self.assertNotIn("stale", text)


if __name__ == "__main__":
    unittest.main()
