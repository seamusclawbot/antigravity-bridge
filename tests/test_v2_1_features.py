"""Offline unit tests for Phase V2.1: floating selectors, trust-preserving fallback, circuit breaker, and two-layer DLP."""
from __future__ import annotations

import argparse
import http.server
import io
import json
import threading
import time
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from unittest import mock

import nearai_agy as n
from agy_bridge.core import catalog as _catalog
from agy_bridge.core import privacy as _privacy
from agy_bridge.core import proxy as _proxy


def _make_catalog_models():
    return [
        {
            "id": "openai/gpt-6.2-astra",
            "family": "openai",
            "owned_by": "openai",
            "context": 256000,
            "max_output": 32768,
            "inputs": ["text"],
            "outputs": ["text"],
            "features": ["tools"],
            "is_ready": True,
            "prompt_price": 5e-6,
            "completion_price": 15e-6,
            "description": "",
            "is_chat": True,
            "has_tools": True,
            "provider_type": "openai",
            "provider_trust": "external",
            "attestable": False,
            "verifiable": False,
        },
        {
            "id": "openai/gpt-6.3-astra",
            "family": "openai",
            "owned_by": "openai",
            "context": 256000,
            "max_output": 32768,
            "inputs": ["text"],
            "outputs": ["text"],
            "features": [],
            "is_ready": True,
            "prompt_price": 6e-6,
            "completion_price": 18e-6,
            "description": "",
            "is_chat": True,
            "has_tools": False,  # Upstream metadata omits tools; probe verifies tool_call_ok
            "provider_type": "openai",
            "provider_trust": "external",
            "attestable": False,
            "verifiable": False,
        },
        {
            "id": "anthropic/claude-fable-5-2",
            "family": "anthropic",
            "owned_by": "anthropic",
            "context": 200000,
            "max_output": 16384,
            "inputs": ["text"],
            "outputs": ["text"],
            "features": ["tools"],
            "is_ready": True,
            "prompt_price": 4e-6,
            "completion_price": 12e-6,
            "description": "",
            "is_chat": True,
            "has_tools": True,
            "provider_type": "anthropic",
            "provider_trust": "external",
            "attestable": False,
            "verifiable": False,
        },
        {
            "id": "z-ai/glm-5.3",
            "family": "z-ai",
            "owned_by": "z-ai",
            "context": 200000,
            "max_output": 16384,
            "inputs": ["text"],
            "outputs": ["text"],
            "features": ["tools"],
            "is_ready": True,
            "prompt_price": 1e-6,
            "completion_price": 3e-6,
            "description": "",
            "is_chat": True,
            "has_tools": True,
            "provider_type": "tinfoil",
            "provider_trust": "tee",
            "attestable": True,
            "verifiable": True,
        },
        {
            "id": "Qwen/Qwen3.8-27B",
            "family": "qwen",
            "owned_by": "qwen",
            "context": 131072,
            "max_output": 16384,
            "inputs": ["text"],
            "outputs": ["text"],
            "features": ["tools"],
            "is_ready": True,
            "prompt_price": 0.5e-6,
            "completion_price": 1e-6,
            "description": "",
            "is_chat": True,
            "has_tools": True,
            "provider_type": "vllm",
            "provider_trust": "tee",
            "attestable": True,
            "verifiable": True,
        },
    ]


class TestFloatingSelectorsAndRefresh(unittest.TestCase):
    def test_resolve_floating_selector_natural_version_and_pipe_fallback(self):
        models = _make_catalog_models()
        self.assertEqual(
            _catalog.resolve_floating_selector("latest:openai/gpt-*-astra", models),
            "openai/gpt-6.3-astra",
        )
        self.assertEqual(
            _catalog.resolve_floating_selector("latest:anthropic/claude-fable-*", models),
            "anthropic/claude-fable-5-2",
        )
        self.assertEqual(
            _catalog.resolve_floating_selector("latest:z-ai/glm-*", models, tee_only=True),
            "z-ai/glm-5.3",
        )
        # Missing primary selector falls back across `|`
        self.assertEqual(
            _catalog.resolve_floating_selector(
                "latest:openai/gpt-*-nonexistent|openai/gpt-6.2-astra", models
            ),
            "openai/gpt-6.2-astra",
        )

    def test_apply_filters_accepts_tool_verified_when_metadata_lacks_tools(self):
        models = _make_catalog_models()
        args = argparse.Namespace(tools_only=True, chat_only=True)
        with mock.patch.object(_catalog, "load_probe_cache", return_value={}):
            filtered_no_probe = [m["id"] for m in _catalog.apply_filters(models, args)]
        self.assertNotIn("openai/gpt-6.3-astra", filtered_no_probe)

        with mock.patch.object(
            _catalog,
            "load_probe_cache",
            return_value={"openai/gpt-6.3-astra": {"ok": True, "tool_call_ok": True}},
        ):
            filtered_with_probe = [m["id"] for m in _catalog.apply_filters(models, args)]
        self.assertIn("openai/gpt-6.3-astra", filtered_with_probe)

    def test_resolve_profile_models_resolves_floating_selectors(self):
        models = _make_catalog_models()
        profile = {
            "select": {"tools_only": True},
            "tiers": {
                "pro": "latest:openai/gpt-*-astra",
                "flash": "latest:anthropic/claude-fable-*",
                "flash_lite": "latest:z-ai/glm-*",
            },
            "launch": {"model": "latest:openai/gpt-*-astra", "strip_effort": True},
            "include": ["latest:openai/gpt-*-astra", "latest:anthropic/claude-fable-*"],
        }
        with mock.patch.object(_catalog, "load_probe_cache", return_value={}):
            plan, default_model, strip_effort, _ = n.resolve_profile_models(
                profile, {"models": models}, {}
            )
        self.assertTrue(strip_effort)
        self.assertEqual(default_model, "openai/gpt-6.3-astra")
        self.assertEqual(plan["tiers"]["pro"], "openai/gpt-6.3-astra")
        self.assertEqual(plan["tiers"]["flash"], "anthropic/claude-fable-5-2")
        self.assertEqual(plan["tiers"]["flash_lite"], "z-ai/glm-5.3")
        self.assertIn("openai/gpt-6.3-astra", plan["models"])

    def test_cmd_refresh_frontiers_offline_json(self):
        models = _make_catalog_models()
        args = argparse.Namespace(offline=True, force=False, no_probe=True, validate_tools=True, json=True)
        buf = io.StringIO()
        with mock.patch.object(_catalog, "load_catalog", return_value={"models": models, "source": "cache", "fetched_at": 1.0}), \
             mock.patch.object(_catalog, "load_probe_cache", return_value={"openai/gpt-6.3-astra": {"ok": True, "tool_call_ok": True}}), \
             redirect_stdout(buf):
            rc = _catalog.cmd_refresh_frontiers(args)
        self.assertEqual(rc, 0)
        out = json.loads(buf.getvalue())
        self.assertEqual(out["resolved_selectors"]["latest:openai/gpt-*-astra"], "openai/gpt-6.3-astra")
        self.assertEqual(out["resolved_selectors"]["latest:anthropic/claude-fable-*"], "anthropic/claude-fable-5-2")
        self.assertEqual(out["resolved_selectors"]["latest:z-ai/glm-*"], "z-ai/glm-5.3")


class TestTrustFallbackAndCircuitBreaker(unittest.TestCase):
    def test_trust_tier_invariant(self):
        self.assertTrue(_privacy.is_fallback_allowed("tee", "tee"))
        self.assertFalse(_privacy.is_fallback_allowed("tee", "external"))
        self.assertFalse(_privacy.is_fallback_allowed("tee", "unknown"))
        self.assertTrue(_privacy.is_fallback_allowed("external", "external"))
        self.assertTrue(_privacy.is_fallback_allowed("external", "tee"))

        trust_map = _privacy.build_model_trust_map(_make_catalog_models())
        # TEE primary must drop external & unknown candidates
        tee_chain = _privacy.filter_fallback_chain(
            "Qwen/Qwen3.8-27B",
            ["openai/gpt-6.3-astra", "unknown/model", "z-ai/glm-5.3"],
            trust_map,
        )
        self.assertEqual(tee_chain, ["z-ai/glm-5.3"])

        # External primary can fall back to external or TEE
        ext_chain = _privacy.filter_fallback_chain(
            "openai/gpt-6.3-astra",
            ["anthropic/claude-fable-5-2", "z-ai/glm-5.3"],
            trust_map,
        )
        self.assertEqual(ext_chain, ["anthropic/claude-fable-5-2", "z-ai/glm-5.3"])

    def test_circuit_breaker_lifecycle(self):
        cb = _proxy.CircuitBreaker(failure_threshold=2, cooldown_seconds=0.05)
        self.assertEqual(cb.state("m1"), "closed")
        cb.record_failure("m1")
        self.assertFalse(cb.is_open("m1"))
        cb.record_failure("m1")
        self.assertTrue(cb.is_open("m1"))
        self.assertEqual(cb.state("m1"), "open")
        time.sleep(0.06)
        self.assertFalse(cb.is_open("m1"))
        self.assertEqual(cb.state("m1"), "half_open")
        cb.record_success("m1")
        self.assertEqual(cb.state("m1"), "closed")

    def test_proxy_fallback_and_tee_strict_refusal(self):
        recorded_models = []
        fail_models = {"openai/gpt-6.3-astra", "Qwen/Qwen3.8-27B"}

        class _MockUpstream(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or "0")
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
                model = payload.get("model")
                recorded_models.append(model)
                if model in fail_models:
                    body = json.dumps({"error": {"message": "overloaded"}}).encode("utf-8")
                    self.send_response(503)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                body = json.dumps({"id": "ok", "model": model}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MockUpstream)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            trust_map = _privacy.build_model_trust_map(_make_catalog_models())
            cb = _proxy.CircuitBreaker(failure_threshold=1, cooldown_seconds=30.0)
            with _proxy.GatewayProxy(
                f"http://127.0.0.1:{srv.server_address[1]}/v1",
                "sk-upstream",
                model_trust_map=trust_map,
                default_fallbacks=["openai/gpt-6.2-astra"],
                circuit_breaker=cb,
                dlp_mode="off",
            ) as gp:
                # 1. External primary 503 -> falls back to external gpt-6.2-astra
                req1 = urllib.request.Request(
                    gp.gateway_url + "/chat/completions",
                    data=json.dumps({"model": "openai/gpt-6.3-astra", "messages": [{"role": "user", "content": "hi"}]}).encode("utf-8"),
                    headers={"Authorization": "Bearer " + gp.session_token, "Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req1, timeout=5) as resp:
                    res1 = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(res1["model"], "openai/gpt-6.2-astra")

                # 2. Subsequent call skips tripped gpt-6.3-astra via circuit breaker
                recorded_models.clear()
                with urllib.request.urlopen(req1, timeout=5) as resp:
                    res2 = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(res2["model"], "openai/gpt-6.2-astra")
                self.assertEqual(recorded_models, ["openai/gpt-6.2-astra"])

                # 3. TEE primary 503 MUST NOT fall back to external gpt-6.2-astra -> returns 503
                req_tee = urllib.request.Request(
                    gp.gateway_url + "/chat/completions",
                    data=json.dumps({"model": "Qwen/Qwen3.8-27B", "messages": [{"role": "user", "content": "hi"}]}).encode("utf-8"),
                    headers={"Authorization": "Bearer " + gp.session_token, "Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(req_tee, timeout=5)
                self.assertEqual(ctx.exception.code, 503)
        finally:
            srv.shutdown()
            srv.server_close()
            th.join(timeout=2)


class TestTwoLayerDLP(unittest.TestCase):
    def test_layer_a_scanner_patterns_and_modes(self):
        fake_gh = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2"
        fake_aws = "AKIA" + "IOSFODNN7EXAMPLE"
        fake_oai = "sk-proj-" + "AbCdEfGhIjKlMnOpQrStUvWxYz12"
        payload = {
            "model": "openai/gpt-6.3-astra",
            "messages": [{"role": "user", "content": f"keys: {fake_gh} {fake_aws} {fake_oai}"}],
        }

        off_out, off_hits = _privacy.scan_and_redact_payload(payload, "off")
        self.assertEqual(off_hits, [])
        self.assertIn(fake_gh, off_out["messages"][0]["content"])

        warn_out, warn_hits = _privacy.scan_and_redact_payload(payload, "warn")
        self.assertGreaterEqual(len(warn_hits), 3)
        self.assertIn(fake_gh, warn_out["messages"][0]["content"])

        red_out, red_hits = _privacy.scan_and_redact_payload(payload, "redact")
        self.assertGreaterEqual(len(red_hits), 3)
        red_text = red_out["messages"][0]["content"]
        self.assertNotIn(fake_gh, red_text)
        self.assertNotIn(fake_aws, red_text)
        self.assertNotIn(fake_oai, red_text)
        self.assertIn("[REDACTED:github_token]", red_text)

    def test_proxy_dlp_modes_and_privacy_filter(self):
        seen_bodies = []
        pf_flagged = {"flag": False, "error": False}

        class _MockUpstream(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or "0")
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
                if self.path.endswith("/privacy/classify"):
                    if pf_flagged["error"]:
                        self.send_response(500)
                        self.end_headers()
                        return
                    body = json.dumps({
                        "flagged": pf_flagged["flag"],
                        "categories": ["pii"] if pf_flagged["flag"] else [],
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                seen_bodies.append(payload)
                body = json.dumps({"ok": True}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MockUpstream)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            url = f"http://127.0.0.1:{srv.server_address[1]}/v1"
            trust_map = _privacy.build_model_trust_map(_make_catalog_models())
            fake_secret = "ghp_" + "Z9y8X7w6V5u4T3s2R1q0P9o8"

            # 1. block mode rejects non-TEE with 403, but allows TEE route
            with _proxy.GatewayProxy(url, "sk-up", model_trust_map=trust_map, dlp_mode="block") as gp:
                req_ext = urllib.request.Request(
                    gp.gateway_url + "/chat/completions",
                    data=json.dumps({"model": "openai/gpt-6.3-astra", "messages": [{"role": "user", "content": fake_secret}]}).encode("utf-8"),
                    headers={"Authorization": "Bearer " + gp.session_token, "Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(req_ext, timeout=5)
                self.assertEqual(ctx.exception.code, 403)

                req_tee = urllib.request.Request(
                    gp.gateway_url + "/chat/completions",
                    data=json.dumps({"model": "Qwen/Qwen3.8-27B", "messages": [{"role": "user", "content": fake_secret}]}).encode("utf-8"),
                    headers={"Authorization": "Bearer " + gp.session_token, "Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_tee, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)

            # 2. redact mode scrubs secret before non-TEE upstream
            seen_bodies.clear()
            with _proxy.GatewayProxy(url, "sk-up", model_trust_map=trust_map, dlp_mode="redact") as gp:
                req_red = urllib.request.Request(
                    gp.gateway_url + "/chat/completions",
                    data=json.dumps({"model": "openai/gpt-6.3-astra", "messages": [{"role": "user", "content": "tok=" + fake_secret}]}).encode("utf-8"),
                    headers={"Authorization": "Bearer " + gp.session_token, "Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_red, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                self.assertNotIn(fake_secret, seen_bodies[-1]["messages"][0]["content"])
                self.assertIn("[REDACTED:github_token]", seen_bodies[-1]["messages"][0]["content"])

            # 3. Layer B privacy-filter blocks when flagged=True, passes when flagged=False
            with _proxy.GatewayProxy(url, "sk-up", model_trust_map=trust_map, dlp_mode="off", privacy_filter=True) as gp:
                req_pf = urllib.request.Request(
                    gp.gateway_url + "/chat/completions",
                    data=json.dumps({"model": "openai/gpt-6.3-astra", "messages": [{"role": "user", "content": "customer SSN 123-45-6789"}]}).encode("utf-8"),
                    headers={"Authorization": "Bearer " + gp.session_token, "Content-Type": "application/json"},
                    method="POST",
                )
                pf_flagged["flag"] = True
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(req_pf, timeout=5)
                self.assertEqual(ctx.exception.code, 403)

                pf_flagged["flag"] = False
                with urllib.request.urlopen(req_pf, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
        finally:
            srv.shutdown()
            srv.server_close()
            th.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
