"""Tests for v2.4 Phase 2.1 provider descriptor registry and 2.2 model discovery."""
from __future__ import annotations

import json
import unittest
from unittest import mock

from agy_bridge.core import ledger, providers, router
from agy_bridge.peers import local


class TestProviderRegistry(unittest.TestCase):
    def test_provider_registry_invariants(self) -> None:
        all_providers = providers.PROVIDERS
        expected_ids = {
            "nearai",
            "ollama",
            "mlx",
            "lmstudio",
            "llama-server",
            "openrouter",
            "openai",
            "anthropic",
            "grok",
            "gemini",
            "litert",
            "nim",
        }
        self.assertEqual(set(all_providers.keys()), expected_ids)

        # Only NEAR AI is TEE-capable; every cloud provider with api_key_env binds https origin.
        for pid, desc in all_providers.items():
            self.assertEqual(desc.provider_id, pid)
            if pid == "nearai":
                self.assertTrue(desc.tee_capable)
            else:
                self.assertFalse(desc.tee_capable, f"non-NEAR AI provider {pid} must not be tee_capable")
            if desc.kind == "cloud" and desc.api_key_env:
                self.assertIsNotNone(desc.trusted_origin, f"cloud provider {pid} missing trusted_origin")
                scheme, host, port = desc.trusted_origin
                self.assertEqual(scheme, "https")
                self.assertTrue(host)
                self.assertEqual(port, 443)
            if desc.kind == "local":
                self.assertEqual(desc.pricing_source, "free_local")
                self.assertEqual(desc.peer, "local")

        # Grok descriptor constraints
        grok = providers.get_provider("grok")
        self.assertIsNotNone(grok)
        assert grok is not None
        self.assertTrue(grok.connect_preset)
        self.assertEqual(grok.default_url, "https://api.x.ai/v1")
        self.assertEqual(grok.trusted_origin, ("https", "api.x.ai", 443))
        self.assertEqual(grok.api_key_env, "XAI_API_KEY")
        self.assertEqual(grok.default_context, 131072)
        self.assertFalse(grok.tee_capable)
        self.assertEqual(grok.pricing_source, "unknown")

        # Case-insensitive lookup and unknown returns None
        self.assertEqual(providers.get_provider("  GROK "), grok)
        self.assertIsNone(providers.get_provider("nonexistent-provider"))

        # router.py constants match PROVIDERS
        self.assertEqual(
            router.LOCAL_PRESETS,
            frozenset(pid for pid, p in all_providers.items() if p.kind == "local"),
        )
        self.assertEqual(
            router.CLOUD_PRESETS,
            frozenset(pid for pid, p in all_providers.items() if p.kind == "cloud"),
        )
        self.assertEqual(router.TRUSTED_PRESET_ORIGINS, providers.trusted_cloud_origins())
        self.assertEqual(
            router.DEFAULT_LOCAL_URLS,
            {pid: p.default_url for pid, p in all_providers.items() if p.kind == "local"},
        )
        self.assertEqual(
            router.PRESET_DEFAULT_PEER,
            {pid: p.peer for pid, p in all_providers.items()},
        )

        # local.py constants match PROVIDERS
        self.assertEqual(local.PROVIDER_PRESETS, providers.connect_presets())
        self.assertEqual(
            local.CONNECT_PRESET_NAMES,
            tuple(pid for pid, p in all_providers.items() if p.connect_preset),
        )
        self.assertIn("grok", local.CONNECT_PRESET_NAMES)
        self.assertNotIn("nearai", local.CONNECT_PRESET_NAMES)

        # ledger.py KNOWN_PEERS matches PROVIDERS unique peer buckets
        self.assertEqual(set(ledger.KNOWN_PEERS), {p.peer for p in all_providers.values()})
        self.assertEqual(ledger.KNOWN_PEERS, providers.known_peers())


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


class TestCapabilityAwareDiscovery(unittest.TestCase):
    def test_discover_openai_models_filters_non_chat_grok_and_media_models(self) -> None:
        payload = {
            "data": [
                {"id": "grok-imagine-image"},
                {"id": "grok-imagine-video-1.5"},
                {"id": "text-embedding-3-small"},
                {"id": "custom-art-gen", "output_modalities": ["image"]},
                {"id": "custom-audio-only", "type": "audio"},
                {"id": "custom-no-chat", "capabilities": {"chat": False}},
                {"id": "grok-4.7"},
                {"id": "grok-4.20-0309-reasoning"},
                {"id": "grok-4.7"},  # duplicate
            ]
        }
        with mock.patch.object(local._NO_REDIRECT_OPENER, "open", return_value=_FakeHTTPResponse(payload)):
            models = local._discover_openai_models("https://api.x.ai/v1", api_key="xai-test")
        self.assertEqual(models, ["grok-4.7", "grok-4.20-0309-reasoning"])

    def test_discover_openai_models_falls_back_if_all_filtered(self) -> None:
        payload = {
            "data": [
                {"id": "custom-embedding-local-v1"},
                {"id": "bge-experimental"},
            ]
        }
        with (
            mock.patch.object(local._NO_REDIRECT_OPENER, "open", return_value=_FakeHTTPResponse(payload)),
            mock.patch.object(local, "warn") as warn_mock,
        ):
            models = local._discover_openai_models("http://127.0.0.1:8080/v1")
        self.assertEqual(models, ["custom-embedding-local-v1", "bge-experimental"])
        warn_mock.assert_called_once()


if __name__ == "__main__":
    unittest.main()
