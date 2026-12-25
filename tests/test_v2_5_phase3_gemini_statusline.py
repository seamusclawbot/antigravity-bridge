"""Tests for v2.5 Phase 3: direct Gemini peer (connect gemini, gemini.json) & live CLI statusline."""
from __future__ import annotations

import argparse
import http.client
import io
import json
import subprocess
import tempfile
import unittest
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from agy_bridge.cli import main as cli_main
from agy_bridge.core import ledger, providers, router
from agy_bridge.peers import local
from agy_bridge.workflows import statusline

ROOT = Path(__file__).resolve().parents[1]


class _FakeHTTPResponse:
    def __init__(self, payload: dict) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self, n: int = -1) -> bytes:
        data = self._body if n < 0 else self._body[:n]
        self._body = b"" if n < 0 else self._body[n:]
        return data

    def __enter__(self) -> "_FakeHTTPResponse":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        return None


class _FakeStdin(io.StringIO):
    def __init__(self, text: str = "", *, is_tty: bool = False) -> None:
        super().__init__(text)
        self._is_tty = is_tty

    def isatty(self) -> bool:
        return self._is_tty


class TestGeminiProviderAndProfile(unittest.TestCase):
    def test_connect_gemini_preset_origin_binding_and_non_tee(self) -> None:
        gemini = providers.get_provider("gemini")
        self.assertIsNotNone(gemini)
        assert gemini is not None
        self.assertEqual(gemini.provider_id, "gemini")
        self.assertEqual(gemini.peer, "gemini")
        self.assertEqual(gemini.kind, "cloud")
        self.assertEqual(gemini.default_url, "https://generativelanguage.googleapis.com/v1beta/openai")
        self.assertEqual(gemini.trusted_origin, ("https", "generativelanguage.googleapis.com", 443))
        self.assertEqual(gemini.api_key_env, "GEMINI_API_KEY")
        self.assertEqual(gemini.default_context, 1048576)
        self.assertEqual(gemini.discovery_mode, "openai")
        self.assertFalse(gemini.force_strip_effort)
        self.assertFalse(gemini.tee_capable)
        self.assertEqual(gemini.pricing_source, "unknown")
        self.assertTrue(gemini.connect_preset)

        # Inherited automatically across router, ledger, and local without duplicate tables
        self.assertIn("gemini", router.CLOUD_PRESETS)
        self.assertEqual(
            router.TRUSTED_PRESET_ORIGINS["gemini"],
            (
                ("https", "generativelanguage.googleapis.com", 443),
                "GEMINI_API_KEY",
                "https://generativelanguage.googleapis.com/v1beta/openai",
            ),
        )
        self.assertEqual(router.PRESET_DEFAULT_PEER["gemini"], "gemini")
        self.assertIn("gemini", ledger.KNOWN_PEERS)
        self.assertEqual(ledger.infer_peer(caller="connect:gemini"), "gemini")
        self.assertIn("gemini", local.CONNECT_PRESET_NAMES)
        with mock.patch.dict("os.environ", {"GEMINI_API_KEY": "test-dummy-key"}, clear=False):
            self.assertTrue(local.status()["env_keys"]["gemini"])

        resolved = local.resolve_connect_preset(
            "gemini",
            argparse.Namespace(url=None, api_key=None, api_key_env=None, context=None),
        )
        self.assertEqual(resolved["preset"], "gemini")
        self.assertEqual(resolved["url"], "https://generativelanguage.googleapis.com/v1beta/openai")
        self.assertEqual(resolved["api_key_env"], "GEMINI_API_KEY")
        self.assertEqual(resolved["context"], 1048576)
        self.assertEqual(resolved["peer"], "gemini")

        # Origin binding rejection when GEMINI_API_KEY is paired with an untrusted URL
        evil_profile = {
            "schema_version": 1,
            "kind": "router",
            "attestation_required": False,
            "upstreams": {
                "gemini": {
                    "preset": "gemini",
                    "url": "https://evil.example/v1",
                    "api_key_env": "GEMINI_API_KEY",
                }
            },
            "routes": [
                {
                    "virtual_model_id": "gemini/gemini-2.5-pro",
                    "upstream": "gemini",
                    "physical_model_id": "gemini-2.5-pro",
                    "policy": "general",
                    "e2ee": False,
                    "tools": True,
                    "streaming": True,
                    "context_length": 1048576,
                    "max_output_tokens": 65536,
                    "free": False,
                    "fallback_models": [],
                }
            ],
            "tiers": {"pro": "gemini/gemini-2.5-pro", "flash": "gemini/gemini-2.5-pro", "flash_lite": "gemini/gemini-2.5-pro"},
            "launch": {"model": "gemini/gemini-2.5-pro"},
        }
        with self.assertRaises(ValueError):
            router.compile_router_profile(evil_profile, env={"GEMINI_API_KEY": "test-dummy-key"}, offline=True)

    def test_gemini_non_chat_models_filtered(self) -> None:
        payload = {
            "data": [
                {"id": "models/imagen-3.0-generate-002"},
                {"id": "models/veo-2.0-generate-001"},
                {"id": "models/gemini-embedding-001"},
                {"id": "models/aqa"},
                {"id": "models/gemini-2.5-pro"},
                {"id": "models/gemini-2.5-flash"},
                {"id": "models/gemini-2.5-pro"},
            ]
        }
        with mock.patch.object(local._NO_REDIRECT_OPENER, "open", return_value=_FakeHTTPResponse(payload)):
            models = local._discover_openai_models(
                "https://generativelanguage.googleapis.com/v1beta/openai",
                api_key="test-dummy-key",
            )
        self.assertEqual(models, ["models/gemini-2.5-pro", "models/gemini-2.5-flash"])

    def test_gemini_profile_validates_as_non_tee_general_policy(self) -> None:
        profile_path = ROOT / "profiles" / "gemini.json"
        bundled_path = ROOT / "src" / "agy_bridge" / "data" / "profiles" / "gemini.json"
        self.assertEqual(profile_path.read_bytes(), bundled_path.read_bytes())

        profile_data = router.load_router_profile_file(profile_path)
        compiled = router.compile_router_profile(
            profile_data,
            env={"GEMINI_API_KEY": "test-dummy-profile"},
            offline=True,
        )
        self.assertFalse(compiled.attestation_required)
        self.assertFalse(compiled.has_nearai_upstream)
        self.assertFalse(compiled.has_e2ee_route)
        self.assertEqual(len(compiled.route_table.active_routes), 2)
        for route in compiled.route_table.active_routes.values():
            self.assertEqual(route.policy, "general")
            self.assertEqual(route.effective_trust, "external")
            self.assertFalse(route.e2ee)
            self.assertFalse(route.free)
            self.assertIsNone(route.prompt_price)
            self.assertIsNone(route.completion_price)

        # Labeling a Gemini route tee_required must fail compilation.
        bad_tee = json.loads(json.dumps(profile_data))
        bad_tee["routes"][0]["policy"] = "tee_required"
        with self.assertRaises(ValueError):
            router.compile_router_profile(bad_tee, env={"GEMINI_API_KEY": "test-dummy-profile"}, offline=True)

        # A tee_required NEAR AI route must never fail over to a Gemini route.
        mixed_profile = {
            "schema_version": 1,
            "kind": "router",
            "attestation_required": False,
            "upstreams": {
                "nearai": {"preset": "nearai"},
                "gemini": {"preset": "gemini", "api_key_env": "GEMINI_API_KEY"},
            },
            "routes": [
                {
                    "virtual_model_id": "tee/qwen-27b",
                    "upstream": "nearai",
                    "physical_model_id": "Qwen/Qwen3.8-27B",
                    "policy": "tee_required",
                    "e2ee": False,
                    "tools": True,
                    "streaming": True,
                    "context_length": 131072,
                    "max_output_tokens": 16384,
                    "free": False,
                    "fallback_models": ["gemini/gemini-2.5-pro"],
                },
                {
                    "virtual_model_id": "gemini/gemini-2.5-pro",
                    "upstream": "gemini",
                    "physical_model_id": "gemini-2.5-pro",
                    "policy": "general",
                    "e2ee": False,
                    "tools": True,
                    "streaming": True,
                    "context_length": 1048576,
                    "max_output_tokens": 65536,
                    "free": False,
                    "fallback_models": [],
                },
            ],
            "tiers": {
                "pro": "tee/qwen-27b",
                "flash": "tee/qwen-27b",
                "flash_lite": "tee/qwen-27b",
            },
            "launch": {"model": "tee/qwen-27b"},
        }
        with self.assertRaises(ValueError):
            router.compile_router_profile(
                mixed_profile,
                env={"NEAR_AI_KEY": "near-dummy", "GEMINI_API_KEY": "gem-dummy"},
                offline=True,
            )


class TestStatusline(unittest.TestCase):
    def test_statusline_renders_full_payload_and_respects_terminal_width(self) -> None:
        payload = {
            "model": {"display_name": "Qwen/Qwen3.8-27B"},
            "context_window": {"used_percentage": 14.2},
            "quota": {
                "5h": {"remaining_fraction": 0.94, "reset_in_seconds": 18000},
                "7d": {"remaining_fraction": 0.98, "reset_in_seconds": 604800},
            },
            "agent_state": "idle",
            "cycle_mode": "auto",
            "terminal_width": 100,
        }
        entries = [{"cost_usd": 0.17}, {"cost_usd": 0.25}]
        res = statusline.render_statusline(
            payload,
            cap_usd=2.0,
            ledger_entries=entries,
            colab_leases={"active_lease_count": 1},
            active_route_env={"AGY_LLM_GATEWAY_MODELS": "tee/qwen-27b"},
        )
        line = res["line"]
        self.assertEqual(line, "[TEE] | ctx 14% | q 94% (5h) | $0.42/$2.00 | colab:1")
        self.assertEqual(res["fields"]["trust"], "TEE")
        self.assertEqual(res["fields"]["active_colab_leases"], 1)
        self.assertFalse(res["fields"]["redacted"])

        # Omit colab segment when no active leases (local Ollama URL + local model)
        local_payload = dict(payload, model={"display_name": "qwen2.5-coder:7b"})
        res_no_colab = statusline.render_statusline(
            local_payload,
            cap_usd=None,
            ledger_entries=entries,
            colab_leases={"active_lease_count": 0},
            active_route_env={"AGY_LLM_GATEWAY_URL": "http://127.0.0.1:11434/v1"},
        )
        self.assertEqual(res_no_colab["line"], "[LOCAL] | ctx 14% | q 94% (5h) | $0.42")

        # External route hint
        res_ext = statusline.render_statusline(
            payload,
            ledger_entries=[],
            colab_leases={},
            active_route_env={"AGY_LLM_GATEWAY_MODELS": "gemini/gemini-2.5-pro"},
        )
        self.assertTrue(res_ext["line"].startswith("[EXT]"))

        # Truncation respects min(terminal_width, max_width) and floor 24
        res_narrow = statusline.render_statusline(
            dict(payload, terminal_width=32),
            max_width=40,
            cap_usd=2.0,
            ledger_entries=entries,
            colab_leases={"active_lease_count": 1},
            active_route_env={"AGY_LLM_GATEWAY_MODELS": "tee/qwen-27b"},
        )
        self.assertLessEqual(len(res_narrow["line"]), 32)
        self.assertTrue(res_narrow["line"].endswith("..."))

        res_floor = statusline.render_statusline(
            dict(payload, terminal_width=10),
            cap_usd=2.0,
            ledger_entries=entries,
            colab_leases={"active_lease_count": 1},
            active_route_env={"AGY_LLM_GATEWAY_MODELS": "tee/qwen-27b"},
        )
        self.assertEqual(res_floor["fields"]["width"], 24)
        self.assertLessEqual(len(res_floor["line"]), 24)

    def test_statusline_handles_empty_or_malformed_stdin_gracefully(self) -> None:
        for bad_payload in (
            None,
            {},
            {"quota": "bad", "context_window": {"used_percentage": "nan"}, "terminal_width": -5},
            {"model": 123, "quota": {"x": {"remaining_fraction": True}}, "terminal_width": True},
        ):
            out = statusline.render_statusline(
                bad_payload,  # type: ignore[arg-type]
                ledger_entries=[],
                colab_leases={},
                active_route_env={},
            )
            self.assertIsInstance(out["line"], str)
            self.assertTrue(out["line"])

        # CLI tests: empty stdin, malformed JSON, non-dict JSON, missing --input, --snippet, --json
        with (
            mock.patch.object(statusline, "load_ledger_entries", return_value=[]),
            mock.patch.object(statusline, "get_colab_lease_status", return_value={}),
            mock.patch.object(statusline, "load_ui_state", return_value={}),
        ):
            buf = io.StringIO()
            with mock.patch("sys.stdin", _FakeStdin("")), redirect_stdout(buf):
                self.assertEqual(cli_main.main(["statusline"]), 0)
            self.assertIn("$0.00", buf.getvalue())

            buf_bad = io.StringIO()
            with mock.patch("sys.stdin", _FakeStdin("{not json")), redirect_stdout(buf_bad):
                self.assertEqual(cli_main.main(["statusline"]), 0)
            self.assertEqual(buf_bad.getvalue().strip(), statusline.INVALID_INPUT_LINE)

            buf_list = io.StringIO()
            with mock.patch("sys.stdin", _FakeStdin("[1, 2]")), redirect_stdout(buf_list):
                self.assertEqual(cli_main.main(["statusline", "--json"]), 0)
            parsed_list = json.loads(buf_list.getvalue())
            self.assertEqual(parsed_list["line"], statusline.INVALID_INPUT_LINE)
            self.assertEqual(parsed_list["fields"]["error"], "invalid_input")

            with tempfile.TemporaryDirectory() as td:
                missing = Path(td) / "missing.json"
                buf_miss = io.StringIO()
                with redirect_stdout(buf_miss):
                    self.assertEqual(cli_main.main(["statusline", "--input", str(missing)]), 0)
                self.assertEqual(buf_miss.getvalue().strip(), statusline.INVALID_INPUT_LINE)

            buf_snip = io.StringIO()
            with redirect_stdout(buf_snip):
                self.assertEqual(cli_main.main(["statusline", "--snippet"]), 0)
            self.assertEqual(
                json.loads(buf_snip.getvalue()),
                {
                    "statusLine": {
                        "type": "command",
                        "command": "agy-bridge statusline",
                        "stack_with_default": False,
                    }
                },
            )

            buf_snip_stack = io.StringIO()
            with redirect_stdout(buf_snip_stack):
                self.assertEqual(cli_main.main(["statusline", "--snippet", "--stack-with-default"]), 0)
            self.assertTrue(json.loads(buf_snip_stack.getvalue())["statusLine"]["stack_with_default"])

    def test_statusline_quota_guidance_wait_local_failover(self) -> None:
        self.assertEqual(
            statusline.recommend_quota_action(min_remaining_fraction=None, reset_in_seconds=900),
            "",
        )
        self.assertEqual(
            statusline.recommend_quota_action(min_remaining_fraction=0.55, reset_in_seconds=900),
            "",
        )
        self.assertEqual(
            statusline.recommend_quota_action(min_remaining_fraction=0.15, reset_in_seconds=900),
            "wait 15m",
        )
        self.assertEqual(
            statusline.recommend_quota_action(min_remaining_fraction=0.10, reset_in_seconds=3600),
            "wait 1.0h",
        )
        self.assertEqual(
            statusline.recommend_quota_action(
                min_remaining_fraction=0.05,
                reset_in_seconds=7200,
                has_local_route=True,
                has_backup_peer=True,
            ),
            "local",
        )
        self.assertEqual(
            statusline.recommend_quota_action(
                min_remaining_fraction=0.05,
                reset_in_seconds=7200,
                has_local_route=False,
                has_backup_peer=True,
            ),
            "failover",
        )
        self.assertEqual(
            statusline.recommend_quota_action(
                min_remaining_fraction=0.05,
                reset_in_seconds=None,
                has_local_route=False,
                has_backup_peer=False,
            ),
            "low-quota",
        )

    def test_statusline_zero_network_and_no_secrets(self) -> None:
        fake_secret = "AIza" + ("A" * 35)
        with (
            mock.patch.object(urllib.request, "urlopen", side_effect=AssertionError("network forbidden")),
            mock.patch.object(urllib.request.OpenerDirector, "open", side_effect=AssertionError("network forbidden")),
            mock.patch.object(http.client, "HTTPConnection", side_effect=AssertionError("network forbidden")),
            mock.patch.object(subprocess, "Popen", side_effect=AssertionError("subprocess forbidden")),
        ):
            res = statusline.render_statusline(
                {
                    "model": {"display_name": fake_secret},
                    "context_window": {"used_percentage": 22},
                    "quota": {fake_secret: {"remaining_fraction": 0.5}},
                    "agent_state": fake_secret,
                },
                ledger_entries=[],
                colab_leases={},
                active_route_env={"AGY_LLM_GATEWAY_MODELS": "tee/qwen-27b"},
            )
        self.assertEqual(res["line"], statusline.REDACTED_LINE)
        self.assertTrue(res["fields"]["redacted"])
        serialized = json.dumps(res)
        self.assertNotIn(fake_secret, serialized)


if __name__ == "__main__":
    unittest.main()
