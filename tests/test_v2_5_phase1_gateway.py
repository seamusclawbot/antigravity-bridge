"""Tests for v2.5 Phase 1: Enterprise Gateway module, ?format=antigravity, and CLI."""
from __future__ import annotations

import http.client
import json
import stat
import tempfile
import unittest
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

from agy_bridge.cli import main as cli_main
from agy_bridge.core.gateway import (
    MAX_GATEWAY_MODEL_SLOTS,
    SETTING_PRECEDENCE,
    gateway_capabilities,
    generate_admin_settings_fragment,
    inspect_gateway_profile,
    validate_gateway_fragment,
)
from agy_bridge.core.proxy import GatewayProxy
from agy_bridge.core.router import ModelRoute, RouteTable, UpstreamTarget


def _sample_catalog() -> dict:
    return {
        "models": [
            {
                "id": "z-ai/glm-5.3-flash",
                "context": 1_000_000,
                "max_output": 1_000_000,
                "is_chat": True,
                "has_tools": True,
                "attestable": True,
                "provider_type": "vllm",
                "inputs": ["text"],
                "outputs": ["text"],
            },
            {
                "id": "openai/gpt-5.4-nano",
                "context": 400_000,
                "max_output": 16_384,
                "is_chat": True,
                "has_tools": True,
                "attestable": False,
                "provider_type": "external",
                "inputs": ["text"],
                "outputs": ["text"],
            },
            {
                "id": "Qwen/Qwen3-VL-30B-A3B-Instruct",
                "context": 131_072,
                "max_output": 16_384,
                "is_chat": True,
                "has_tools": False,
                "attestable": True,
                "provider_type": "vllm",
                "inputs": ["text", "image"],
                "outputs": ["text"],
            },
        ]
    }


def _make_legacy_profile(count: int) -> dict:
    models = [f"openai/model-{i}" for i in range(count)]
    return {
        "include": models,
        "launch": {"model": models[0] if models else ""},
    }


def _make_router_route_table() -> RouteTable:
    t_near = UpstreamTarget(
        name="nearai",
        preset="nearai",
        base_url="https://cloud-api.near.ai/v1",
        peer="nearai",
        transport_class="remote_https",
        api_key="test-placeholder",
    )
    t_local = UpstreamTarget(
        name="ollama",
        preset="ollama",
        base_url="http://127.0.0.1:11434/v1",
        peer="local",
        transport_class="loopback",
    )
    r1 = ModelRoute(
        virtual_model_id="tee-glm",
        upstream_name="nearai",
        physical_model_id="z-ai/glm-5.3-flash",
        policy="tee_required",
        effective_trust="tee",
        e2ee=False,
        tools=True,
        streaming=True,
        context_length=1_000_000,
        max_output_tokens=1_000_000,  # intentionally equal to context to verify clamping
        prompt_price=None,
        completion_price=None,
        free=False,
        fallback_models=(),
    )
    r2 = ModelRoute(
        virtual_model_id="local-coder",
        upstream_name="ollama",
        physical_model_id="qwen2.5-coder:7b",
        policy="local_restricted",
        effective_trust="local",
        e2ee=False,
        tools=True,
        streaming=True,
        context_length=32768,
        max_output_tokens=4096,
        prompt_price=None,
        completion_price=None,
        free=True,
        fallback_models=(),
    )
    return RouteTable(
        targets={t_near.name: t_near, t_local.name: t_local},
        active_routes={r1.virtual_model_id: r1, r2.virtual_model_id: r2},
        _lower_to_id={r1.virtual_model_id.lower(): r1.virtual_model_id, r2.virtual_model_id.lower(): r2.virtual_model_id},
    )


class TestV25Phase1GatewayCore(unittest.TestCase):
    def test_inspect_gateway_profile_reports_slots_precedence_and_surface_diagnostics(self) -> None:
        profile = {
            "include": ["z-ai/glm-5.3-flash", "openai/gpt-5.4-nano"],
            "tiers": {"flash": "openai/gpt-5.4-nano"},
            "launch": {"model": "z-ai/glm-5.3-flash"},
        }
        report = inspect_gateway_profile(
            profile,
            profile_name="demo",
            catalog=_sample_catalog(),
            offline=True,
        )
        self.assertEqual(report["profile_name"], "demo")
        self.assertEqual(report["kind"], "legacy")
        self.assertEqual(report["slot_count"], 2)
        self.assertEqual(report["max_slots"], MAX_GATEWAY_MODEL_SLOTS)
        self.assertTrue(report["slot_limit_ok"])
        self.assertEqual(report["invalid_budgets"], [])
        self.assertEqual(report["setting_precedence"], list(SETTING_PRECEDENCE))

        caps = report["surface_compatibility"]
        self.assertEqual(caps, gateway_capabilities())
        self.assertTrue(caps["cli_method1"]["supported"])
        self.assertTrue(caps["hub_method1"]["supported"])
        self.assertEqual(caps["hub_method1"]["requires_separator"], "--")
        self.assertFalse(caps["acp"]["supported"])
        self.assertFalse(caps["shared_remote_control"]["supported"])

        # glm-5.3-flash has max_output == context in catalog -> clamped to positive input budget
        glm = next(r for r in report["routes"] if r["modelId"] == "z-ai/glm-5.3-flash")
        self.assertEqual(glm["maxTokens"], 1_000_000)
        self.assertLess(glm["maxOutputTokens"], glm["maxTokens"])
        self.assertGreater(glm["maxOutputTokens"], 0)
        self.assertEqual(glm["trust"]["execution_location"], "provider_tee")
        self.assertEqual(glm["trust"]["attestation"], "unchecked")

        # Also verify router profile with explicit invalid raw token budget is flagged
        bad_router = {
            "schema_version": 1,
            "kind": "router",
            "upstreams": {
                "local": {"preset": "ollama", "url": "http://127.0.0.1:11434/v1"},
            },
            "routes": [
                {
                    "virtual_model_id": "bad-budget",
                    "upstream": "local",
                    "physical_model_id": "qwen2.5:3b",
                    "policy": "local_restricted",
                    "context_length": 4096,
                    "max_output_tokens": 4096,
                }
            ],
            "launch": {"model": "bad-budget"},
        }
        bad_report = inspect_gateway_profile(bad_router, profile_name="bad", offline=True)
        self.assertEqual(bad_report["kind"], "router")
        self.assertGreaterEqual(len(bad_report["invalid_budgets"]), 1)

    def test_generate_admin_settings_fragment_schema_and_32_slot_limit(self) -> None:
        profile = {
            "include": ["z-ai/glm-5.3-flash", "Qwen/Qwen3-VL-30B-A3B-Instruct"],
            "launch": {"model": "Qwen/Qwen3-VL-30B-A3B-Instruct"},
        }
        fragment = generate_admin_settings_fragment(
            profile,
            profile_name="demo",
            catalog=_sample_catalog(),
            gateway_url="http://127.0.0.1:8787/v1",
            wire_protocol="openai",
            list_source_url="http://127.0.0.1:8787/v1/models?format=antigravity",
        )
        self.assertEqual(
            fragment["gateway"],
            {"url": "http://127.0.0.1:8787/v1", "wireProtocol": "openai"},
        )
        self.assertEqual(
            fragment["models"]["defaultModelId"],
            "Qwen/Qwen3-VL-30B-A3B-Instruct",
        )
        self.assertEqual(
            fragment["models"]["listSource"],
            "http://127.0.0.1:8787/v1/models?format=antigravity",
        )
        required_keys = {
            "modelId",
            "displayName",
            "provider",
            "maxTokens",
            "maxOutputTokens",
            "supportsThinking",
            "thinkingBudget",
            "inputModalities",
            "outputModalities",
        }
        for entry in fragment["models"]["list"]:
            self.assertEqual(set(entry.keys()), required_keys)
            self.assertGreater(entry["maxTokens"], entry["maxOutputTokens"])
        vl_entry = next(
            e for e in fragment["models"]["list"] if e["modelId"] == "Qwen/Qwen3-VL-30B-A3B-Instruct"
        )
        self.assertIn("image", vl_entry["inputModalities"])

        check = validate_gateway_fragment(fragment)
        self.assertTrue(check["valid"], check["errors"])
        self.assertEqual(check["slot_count"], 2)

        # Exceeding 32 slots must fail closed
        with self.assertRaises(ValueError):
            generate_admin_settings_fragment(
                _make_legacy_profile(33),
                profile_name="too-big",
                catalog=_sample_catalog(),
            )

        # Invalid wire protocol must fail closed
        with self.assertRaises(ValueError):
            generate_admin_settings_fragment(
                profile,
                profile_name="bad-proto",
                catalog=_sample_catalog(),
                wire_protocol="anthropic",
            )

    def test_validate_gateway_fragment_rejects_oversized_or_zero_budget_or_secrets(self) -> None:
        oversized = {
            "gateway": {"url": "https://cloud-api.near.ai/v1", "wireProtocol": "openai"},
            "models": {
                "defaultModelId": "m-0",
                "list": [
                    {
                        "modelId": f"m-{i}",
                        "displayName": f"m-{i}",
                        "provider": "nearai",
                        "maxTokens": 8192,
                        "maxOutputTokens": 1024,
                    }
                    for i in range(33)
                ],
            },
        }
        res_over = validate_gateway_fragment(oversized)
        self.assertFalse(res_over["valid"])
        self.assertEqual(res_over["slot_count"], 33)
        self.assertTrue(any("32-slot" in e for e in res_over["errors"]))

        zero_budget = {
            "gateway": {"url": "https://cloud-api.near.ai/v1", "wireProtocol": "openai"},
            "models": {
                "defaultModelId": "zero",
                "list": [
                    {
                        "modelId": "zero",
                        "displayName": "zero",
                        "provider": "nearai",
                        "maxTokens": 8192,
                        "maxOutputTokens": 8192,
                    }
                ],
            },
        }
        res_zero = validate_gateway_fragment(zero_budget)
        self.assertFalse(res_zero["valid"])
        self.assertTrue(any("maxOutputTokens" in e for e in res_zero["errors"]))

        dup_id = {
            "gateway": {"url": "https://cloud-api.near.ai/v1", "wireProtocol": "genai"},
            "models": {
                "defaultModelId": "same",
                "list": [
                    {"modelId": "same", "maxTokens": 4096, "maxOutputTokens": 512},
                    {"modelId": "same", "maxTokens": 4096, "maxOutputTokens": 512},
                ],
            },
        }
        res_dup = validate_gateway_fragment(dup_id)
        self.assertFalse(res_dup["valid"])
        self.assertTrue(any("Duplicate" in e for e in res_dup["errors"]))

        # Dynamically assemble synthetic token so secret_hygiene test stays green
        fake_secret = "sk-" + "synthetic" + "1234567890abcdef123456"
        with_secret_key = {
            "gateway": {
                "url": "https://cloud-api.near.ai/v1",
                "wireProtocol": "openai",
                "apiKey": fake_secret,
            },
            "models": {
                "defaultModelId": "m-0",
                "list": [{"modelId": "m-0", "maxTokens": 4096, "maxOutputTokens": 512}],
            },
        }
        res_sec = validate_gateway_fragment(with_secret_key)
        self.assertFalse(res_sec["valid"])
        self.assertNotIn(fake_secret, " ".join(res_sec["errors"]))
        self.assertTrue(any("secret" in e.lower() for e in res_sec["errors"]))

        # Even inside an innocuous field name, raw secret text must fail validation
        with_embedded_secret = {
            "gateway": {"url": "https://cloud-api.near.ai/v1", "wireProtocol": "openai"},
            "models": {
                "defaultModelId": "m-0",
                "list": [
                    {
                        "modelId": "m-0",
                        "displayName": f"note {fake_secret}",
                        "maxTokens": 4096,
                        "maxOutputTokens": 512,
                    }
                ],
            },
        }
        res_emb = validate_gateway_fragment(with_embedded_secret)
        self.assertFalse(res_emb["valid"])
        self.assertNotIn(fake_secret, " ".join(res_emb["errors"]))

    def test_proxy_router_models_default_openai_unchanged(self) -> None:
        rt = _make_router_route_table()
        with GatewayProxy(
            "https://cloud-api.near.ai/v1",
            "test-placeholder",
            route_table=rt,
        ) as proxy:
            req = urllib.request.Request(
                f"{proxy.gateway_url}/models",
                headers={"Authorization": f"Bearer {proxy.session_token}"},
                method="GET",
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                payload = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(payload["object"], "list")
            self.assertEqual(
                payload["data"],
                [
                    {"id": "tee-glm", "object": "model", "created": 0, "owned_by": "nearai"},
                    {"id": "local-coder", "object": "model", "created": 0, "owned_by": "local"},
                ],
            )

            parsed = urllib.parse.urlsplit(proxy.gateway_url)
            conn = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=5)
            conn.request(
                "HEAD",
                f"{parsed.path}/models",
                headers={"Authorization": f"Bearer {proxy.session_token}"},
            )
            hresp = conn.getresponse()
            body = hresp.read()
            conn.close()
            self.assertEqual(hresp.status, 200)
            self.assertEqual(body, b"")
            self.assertGreater(int(hresp.getheader("Content-Length") or "0"), 0)

    def test_proxy_router_models_format_antigravity(self) -> None:
        rt = _make_router_route_table()
        with GatewayProxy(
            "https://cloud-api.near.ai/v1",
            "test-placeholder",
            route_table=rt,
        ) as proxy:
            req = urllib.request.Request(
                f"{proxy.gateway_url}/models?format=antigravity",
                headers={"Authorization": f"Bearer {proxy.session_token}"},
                method="GET",
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                payload = json.loads(resp.read().decode("utf-8"))
            self.assertIn("models", payload)
            self.assertNotIn("data", payload)
            self.assertEqual(len(payload["models"]), 2)

            by_id = {m["modelId"]: m for m in payload["models"]}
            glm = by_id["tee-glm"]
            self.assertEqual(glm["displayName"], "tee-glm")
            self.assertEqual(glm["provider"], "nearai")
            self.assertEqual(glm["maxTokens"], 1_000_000)
            self.assertLess(glm["maxOutputTokens"], glm["maxTokens"])
            self.assertGreater(glm["maxOutputTokens"], 0)
            self.assertTrue(glm["supportsThinking"])

            local = by_id["local-coder"]
            self.assertEqual(local["provider"], "local")
            self.assertEqual(local["maxTokens"], 32768)
            self.assertEqual(local["maxOutputTokens"], 4096)
            self.assertIsInstance(local["supportsThinking"], bool)

            parsed = urllib.parse.urlsplit(proxy.gateway_url)
            conn = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=5)
            conn.request(
                "HEAD",
                f"{parsed.path}/models?format=antigravity",
                headers={"Authorization": f"Bearer {proxy.session_token}"},
            )
            hresp = conn.getresponse()
            body = hresp.read()
            conn.close()
            self.assertEqual(hresp.status, 200)
            self.assertEqual(body, b"")
            self.assertGreater(int(hresp.getheader("Content-Length") or "0"), 0)

    def _run_cli(self, argv: list[str]) -> tuple[int, str, str]:
        import io
        from contextlib import redirect_stderr, redirect_stdout

        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cli_main.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_cli_gateway_inspect_generate_validate_capabilities_offline(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            out_file = base / "gateway_fragment.json"
            bad_file = base / "bad_fragment.json"
            oversized_profile = base / "oversized.json"
            oversized_profile.write_text(json.dumps(_make_legacy_profile(33)), encoding="utf-8")

            with (
                mock.patch("urllib.request.urlopen", side_effect=AssertionError("network called")),
                mock.patch(
                    "agy_bridge.core.config._NO_REDIRECT_OPENER.open",
                    side_effect=AssertionError("network called"),
                ),
                mock.patch(
                    "agy_bridge.core.catalog.load_catalog",
                    side_effect=SystemExit("error: no cached catalog and --offline was requested"),
                ),
            ):
                # capabilities
                rc, out, _ = self._run_cli(["gateway", "capabilities", "--json"])
                self.assertEqual(rc, 0)
                caps = json.loads(out)
                self.assertTrue(caps["hub_method1"]["supported"])
                self.assertFalse(caps["acp"]["supported"])

                # inspect offline (even with missing catalog cache)
                rc, out, _ = self._run_cli(
                    ["gateway", "inspect", "--profile", "lite", "--offline", "--json"]
                )
                self.assertEqual(rc, 0)
                insp = json.loads(out)
                self.assertEqual(insp["profile_name"], "lite")
                self.assertTrue(insp["slot_limit_ok"])

                # generate to stdout
                rc, out, _ = self._run_cli(
                    [
                        "gateway",
                        "generate",
                        "--profile",
                        "lite",
                        "--offline",
                        "--list-source",
                        "http://127.0.0.1:8787/v1/models?format=antigravity",
                        "--json",
                    ]
                )
                self.assertEqual(rc, 0)
                gen_stdout = json.loads(out)
                self.assertEqual(gen_stdout["gateway"]["wireProtocol"], "openai")
                self.assertEqual(
                    gen_stdout["models"]["listSource"],
                    "http://127.0.0.1:8787/v1/models?format=antigravity",
                )

                # generate to --out (mode 0600)
                rc, _, _ = self._run_cli(
                    [
                        "gateway",
                        "generate",
                        "--profile",
                        "lite",
                        "--offline",
                        "--out",
                        str(out_file),
                    ]
                )
                self.assertEqual(rc, 0)
                self.assertTrue(out_file.is_file())
                self.assertEqual(stat.S_IMODE(out_file.stat().st_mode), 0o600)

                # validate valid file
                rc, out, _ = self._run_cli(
                    ["gateway", "validate", "--file", str(out_file), "--json"]
                )
                self.assertEqual(rc, 0)
                val_ok = json.loads(out)
                self.assertTrue(val_ok["valid"])

                # validate invalid file -> exit 2
                bad_file.write_text(
                    json.dumps(
                        {
                            "gateway": {"url": "https://example.invalid/v1", "wireProtocol": "bad"},
                            "models": {"list": [{"modelId": "x", "maxTokens": 0, "maxOutputTokens": 0}]},
                        }
                    ),
                    encoding="utf-8",
                )
                rc, out, _ = self._run_cli(
                    ["gateway", "validate", "--file", str(bad_file), "--json"]
                )
                self.assertEqual(rc, 2)
                self.assertFalse(json.loads(out)["valid"])

                # generate with bad --wire-protocol -> exit 2
                rc, _, err = self._run_cli(
                    [
                        "gateway",
                        "generate",
                        "--profile",
                        "lite",
                        "--offline",
                        "--wire-protocol",
                        "anthropic",
                    ]
                )
                self.assertEqual(rc, 2)
                self.assertIn("wire_protocol", err)

                # generate with >32 slots -> exit 2
                rc, _, err = self._run_cli(
                    [
                        "gateway",
                        "generate",
                        "--file",
                        str(oversized_profile),
                        "--offline",
                    ]
                )
                self.assertEqual(rc, 2)
                self.assertIn("32", err)


if __name__ == "__main__":
    unittest.main()
