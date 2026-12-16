"""Offline unit tests for Phase V2.3: universal provider presets, codex, and claude peers."""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from agy_bridge.cli import main as cli_main
from agy_bridge.core import config as agy_config
from agy_bridge.core import ledger as agy_ledger
from agy_bridge.core.proxy import GatewayProxy
from agy_bridge.peers import claude as claude_peer
from agy_bridge.peers import codex as codex_peer
from agy_bridge.peers import local as local_peer


class _FakeHTTPResponse:
    def __init__(self, payload: dict):
        self._buf = io.BytesIO(json.dumps(payload).encode("utf-8"))

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False


class TestUniversalProviderPresets(unittest.TestCase):
    def test_resolve_all_seven_presets(self):
        base_args = SimpleNamespace(url=None, api_key=None, api_key_env=None, context=None)
        for preset in ("ollama", "mlx", "lmstudio", "llama-server", "openrouter", "openai", "anthropic"):
            cfg = local_peer.resolve_connect_preset(preset, base_args)
            self.assertEqual(cfg["preset"], preset)
            self.assertTrue(str(cfg["url"]).startswith("http"))
            self.assertGreaterEqual(int(cfg["context"]), 4096)

        with self.assertRaises(ValueError):
            local_peer.resolve_connect_preset("unknown-provider", base_args)

    def test_ollama_host_env_override(self):
        args = SimpleNamespace(url=None, api_key=None, api_key_env=None, context=None)
        with mock.patch.dict(os.environ, {"OLLAMA_HOST": "127.0.0.1:11435"}, clear=False):
            cfg = local_peer.resolve_connect_preset("ollama", args)
        self.assertEqual(cfg["url"], "http://127.0.0.1:11435/v1")

    def test_discover_ollama_models_from_api_tags(self):
        tags_payload = {
            "models": [
                {"name": "qwen2.5-coder:7b"},
                {"name": "llama3.2:3b"},
                {"name": "qwen2.5-coder:7b"},
            ]
        }
        with mock.patch.object(
            local_peer._NO_REDIRECT_OPENER,
            "open",
            return_value=_FakeHTTPResponse(tags_payload),
        ) as mocked_open:
            models = local_peer._discover_ollama_models("http://127.0.0.1:11434/v1")
        self.assertEqual(models, ["qwen2.5-coder:7b", "llama3.2:3b"])
        req = mocked_open.call_args[0][0]
        self.assertEqual(req.full_url, "http://127.0.0.1:11434/api/tags")

    def test_connect_dry_run_json_presets(self):
        stdout = io.StringIO()
        with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-test-real-key-12345"}, clear=False):
            with mock.patch("sys.stdout", stdout):
                rc = cli_main.main([
                    "connect", "openrouter",
                    "--model", "openai/gpt-6.3-astra,anthropic/claude-sonnet-5-5",
                    "--dry-run", "--json",
                ])
        self.assertEqual(rc, 0)
        plan = json.loads(stdout.getvalue())
        self.assertEqual(plan["peer"], "openrouter")
        self.assertEqual(plan["upstream_url"], "https://openrouter.ai/api/v1")
        self.assertEqual(plan["default_model"], "openai/gpt-6.3-astra")
        self.assertEqual(plan["fallback_models"], ["anthropic/claude-sonnet-5-5"])
        self.assertTrue(plan["auth_configured"])

    def test_connect_llama_server_allow_lan_dry_run(self):
        stdout = io.StringIO()
        with mock.patch("sys.stdout", stdout):
            rc = cli_main.main([
                "connect", "llama-server",
                "--url", "http://192.168.12.113:8080/v1",
                "--allow-lan",
                "--model", "qwen3.5-2b",
                "--dry-run", "--json",
            ])
        self.assertEqual(rc, 0)
        plan = json.loads(stdout.getvalue())
        self.assertEqual(plan["peer"], "local")
        self.assertTrue(plan["allow_lan"])
        self.assertEqual(plan["maxTokens"], 4096)


class TestProxyUnifiedLedgerHook(unittest.TestCase):
    def test_proxy_records_local_ledger_savings(self):
        import http.server
        import threading

        class _UpstreamHandler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length") or "0")
                _ = self.rfile.read(length)
                body = json.dumps({
                    "id": "chatcmpl-1",
                    "model": "qwen2.5-coder:7b",
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}}],
                    "usage": {"prompt_tokens": 1000, "completion_tokens": 500},
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format, *args):
                pass

        upstream = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _UpstreamHandler)
        t = threading.Thread(target=upstream.serve_forever, daemon=True)
        t.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                ledger_file = Path(tmp) / "usage_ledger.jsonl"
                with mock.patch.object(agy_config, "LEDGER_PATH", ledger_file), \
                     mock.patch.object(agy_ledger, "LEDGER_PATH", ledger_file), \
                     mock.patch.object(agy_ledger, "load_config", return_value={}), \
                     mock.patch.object(agy_ledger, "load_catalog", return_value={"models": []}):
                    with GatewayProxy(
                        f"http://127.0.0.1:{upstream.server_address[1]}/v1",
                        "",
                        ledger_peer="local",
                        ledger_caller="connect:ollama",
                    ) as proxy:
                        req = urllib.request.Request(
                            f"{proxy.gateway_url}/chat/completions",
                            data=json.dumps({
                                "model": "qwen2.5-coder:7b",
                                "messages": [{"role": "user", "content": "hi"}],
                            }).encode("utf-8"),
                            headers={
                                "Content-Type": "application/json",
                                "Authorization": f"Bearer {proxy.session_token}",
                            },
                            method="POST",
                        )
                        with urllib.request.urlopen(req, timeout=5) as resp:
                            self.assertEqual(resp.status, 200)

                lines = ledger_file.read_text(encoding="utf-8").strip().splitlines()
                self.assertEqual(len(lines), 1)
                entry = json.loads(lines[0])
                self.assertEqual(entry["peer"], "local")
                self.assertEqual(entry["caller"], "connect:ollama")
                self.assertEqual(entry["cost_usd"], 0.0)
                self.assertGreater(entry["estimated_savings_usd"], 0.0)
        finally:
            upstream.shutdown()
            upstream.server_close()


class TestCodexAndClaudePeers(unittest.TestCase):
    def _make_fake_bin(self, directory: Path, name: str) -> str:
        bin_path = directory / name
        bin_path.write_text("#!/bin/sh\necho '1.0.0'\n", encoding="utf-8")
        bin_path.chmod(0o755)
        return str(bin_path)

    def test_codex_dual_auth_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            fake_bin = self._make_fake_bin(root, "codex")

            st_none = codex_peer.detect_codex_auth(
                env={}, home_dir=home, cli_binary="", probe_version=False
            )
            self.assertEqual(st_none["preferred_mode"], "unconfigured")

            st_unauth = codex_peer.detect_codex_auth(
                env={}, home_dir=home, cli_binary=fake_bin, probe_version=False
            )
            self.assertEqual(st_unauth["preferred_mode"], "oauth_cli_unauthenticated")

            (home / ".codex").mkdir()
            st_oauth = codex_peer.detect_codex_auth(
                env={}, home_dir=home, cli_binary=fake_bin, probe_version=False
            )
            self.assertEqual(st_oauth["preferred_mode"], "oauth_cli")

            st_dual = codex_peer.detect_codex_auth(
                env={"OPENAI_API_KEY": "sk-test-real-key-12345"},
                home_dir=home,
                cli_binary=fake_bin,
                probe_version=False,
            )
            self.assertEqual(st_dual["preferred_mode"], "dual")

    def test_claude_dual_auth_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            fake_bin = self._make_fake_bin(root, "claude")

            st_key = claude_peer.detect_claude_auth(
                env={"ANTHROPIC_API_KEY": "sk-test-real-key-12345"},
                home_dir=home,
                cli_binary="",
                probe_version=False,
            )
            self.assertEqual(st_key["preferred_mode"], "api_key")

            (home / ".claude").mkdir()
            st_dual = claude_peer.detect_claude_auth(
                env={"ANTHROPIC_API_KEY": "sk-test-real-key-12345"},
                home_dir=home,
                cli_binary=fake_bin,
                probe_version=False,
            )
            self.assertEqual(st_dual["preferred_mode"], "dual")

    def test_install_uninstall_and_strict_plugin_validation(self):
        agy_bin = shutil.which("agy")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            codex_dir = root / "codex"
            claude_dir = root / "claude-code"

            res_c = codex_peer.install_codex_plugin(target_dir=codex_dir, force=True)
            self.assertEqual(len(res_c["written"]), 4)
            agent_c = (codex_dir / "agents" / "codex-astra.md").read_text(encoding="utf-8")
            for legacy_alias in ("read_file", "write_file", "edit_file"):
                self.assertNotIn(legacy_alias, agent_c)

            res_cl = claude_peer.install_claude_plugin(target_dir=claude_dir, force=True)
            self.assertEqual(len(res_cl["written"]), 4)
            agent_cl = (claude_dir / "agents" / "claude-code.md").read_text(encoding="utf-8")
            for legacy_alias in ("read_file", "write_file", "edit_file"):
                self.assertNotIn(legacy_alias, agent_cl)

            if agy_bin:
                for pdir in (codex_dir, claude_dir):
                    proc = subprocess.run(
                        [agy_bin, "plugin", "validate", "--strict", str(pdir)],
                        capture_output=True,
                        text=True,
                        timeout=15,
                        check=False,
                    )
                    self.assertEqual(
                        proc.returncode, 0,
                        f"agy plugin validate failed for {pdir}: {proc.stdout}\n{proc.stderr}",
                    )

            un_c = codex_peer.uninstall_codex_plugin(target_dir=codex_dir)
            self.assertTrue(un_c["removed"])
            self.assertFalse(codex_dir.exists())


if __name__ == "__main__":
    unittest.main()
