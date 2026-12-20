"""Offline unit tests for Phase S2.1: pure router compiler, trust policy & SpendFuse."""
from __future__ import annotations

import threading
from decimal import Decimal

import pytest

from agy_bridge.core.privacy import (
    evaluate_router_fallback_allowed,
    is_fallback_allowed,
)
from agy_bridge.core.router import (
    PricingUnavailableError,
    SpendFuse,
    UpstreamTarget,
    compile_router_profile,
    parse_router_profile_json,
    route_to_catalog_model,
)


def _sample_catalog() -> list[dict]:
    return [
        {
            "id": "Qwen/Qwen3.8-27B",
            "provider_type": "vllm",
            "attestable": True,
            "context_length": 262144,
            "max_output_length": 32768,
        },
        {
            "id": "deepseek-ai/DeepSeek-V4.1-Flash-1017",
            "provider_type": "tinfoil",
            "attestable": True,
            "context_length": 262144,
            "max_output_length": 32768,
        },
        {
            "id": "openai/gpt-6.3-astra",
            "provider_type": "openai",
            "attestable": False,
            "context_length": 200000,
            "max_output_length": 32768,
        },
    ]


def _base_route(
    vid: str = "tee/qwen-27b",
    upstream: str = "nearai",
    physical: str = "Qwen/Qwen3.8-27B",
    **overrides,
) -> dict:
    r = {
        "virtual_model_id": vid,
        "upstream": upstream,
        "physical_model_id": physical,
        "policy": "general",
        "e2ee": False,
        "tools": True,
        "streaming": True,
        "context_length": 65536,
        "max_output_tokens": 8192,
        "prompt_price": 0.00000015,
        "completion_price": 0.00000045,
        "free": False,
        "fallback_models": [],
    }
    r.update(overrides)
    return r


def _base_profile(**overrides) -> dict:
    p = {
        "schema_version": 1,
        "kind": "router",
        "description": "Test router",
        "attestation_required": False,
        "upstreams": {
            "nearai": {"preset": "nearai"},
        },
        "routes": [_base_route()],
        "tiers": {"pro": "tee/qwen-27b"},
        "launch": {"model": "tee/qwen-27b"},
    }
    p.update(overrides)
    return p


class TestCanonicalTrustPolicy:
    def test_evaluate_router_fallback_matrix(self):
        # tee -> tee only
        assert evaluate_router_fallback_allowed("tee", "tee") is True
        assert evaluate_router_fallback_allowed("tee", "local") is False
        assert evaluate_router_fallback_allowed("tee", "external") is False
        assert evaluate_router_fallback_allowed("tee", "unknown") is False

        # local -> local or tee (external only when explicitly allowed)
        assert evaluate_router_fallback_allowed("local", "local") is True
        assert evaluate_router_fallback_allowed("local", "tee") is True
        assert evaluate_router_fallback_allowed("local", "external") is False
        assert evaluate_router_fallback_allowed("local", "external", allow_local_to_external=True) is True
        assert evaluate_router_fallback_allowed("local", "unknown") is False

        # external -> external, tee, local
        assert evaluate_router_fallback_allowed("external", "external") is True
        assert evaluate_router_fallback_allowed("external", "tee") is True
        assert evaluate_router_fallback_allowed("external", "local") is True
        assert evaluate_router_fallback_allowed("external", "unknown") is False

        # unknown -> fail closed
        assert evaluate_router_fallback_allowed("unknown", "tee") is False
        assert evaluate_router_fallback_allowed("unknown", "external") is False
        assert evaluate_router_fallback_allowed("unknown", "local") is False
        assert evaluate_router_fallback_allowed("unknown", "unknown") is False

    def test_legacy_is_fallback_allowed_unchanged(self):
        assert is_fallback_allowed("tee", "tee") is True
        assert is_fallback_allowed("tee", "external") is False
        assert is_fallback_allowed("external", "external") is True
        assert is_fallback_allowed("external", "tee") is True
        assert is_fallback_allowed("unknown", "external") is True
        assert is_fallback_allowed("unknown", "unknown") is True


class TestStrictParsingAndCredentialBinding:
    @pytest.mark.parametrize(
        "bad_json",
        [
            '{"schema_version": 1, "schema_version": 1}',
            '{"schema_version": NaN}',
            '{"max_spend_usd": Infinity}',
            '{"max_spend_usd": -Infinity}',
            '[]',
        ],
    )
    def test_strict_json_parser_rejects_bad_inputs(self, bad_json: str):
        with pytest.raises(ValueError):
            parse_router_profile_json(bad_json)

    def test_rejects_literal_api_key_anywhere(self):
        p = _base_profile()
        p["upstreams"]["nearai"]["api_key"] = "synthetic-placeholder-value"
        with pytest.raises(ValueError, match="api_key"):
            compile_router_profile(p, catalog=_sample_catalog(), env={})

    def test_rejects_untrusted_origin_with_openai_key(self):
        p = _base_profile(
            upstreams={
                "evil": {
                    "preset": "openai",
                    "url": "https://evil.example.com/v1",
                    "api_key_env": "OPENAI_API_KEY",
                }
            },
            routes=[_base_route("ext/gpt", "evil", "gpt-4o")],
            tiers={},
            launch={"model": "ext/gpt"},
        )
        with pytest.raises(ValueError, match="requires origin"):
            compile_router_profile(p, env={"OPENAI_API_KEY": "dummy-env-val"})

    def test_rejects_local_preset_claiming_cloud_key_env(self):
        p = _base_profile(
            upstreams={
                "loc": {
                    "preset": "ollama",
                    "url": "http://127.0.0.1:11434/v1",
                    "api_key_env": "OPENAI_API_KEY",
                }
            },
            routes=[_base_route("local/llama", "loc", "llama3", free=True)],
            tiers={},
            launch={"model": "local/llama"},
        )
        with pytest.raises(ValueError, match="cannot use cloud credential"):
            compile_router_profile(p, env={})

    def test_rejects_lan_self_authorization_without_flag_or_config(self):
        p = _base_profile(
            upstreams={
                "lobster": {
                    "preset": "llama-server",
                    "url": "http://192.168.12.113:8080/v1",
                }
            },
            routes=[_base_route("local/lobster-2b", "lobster", "qwen3.5-2b", free=True)],
            tiers={},
            launch={"model": "local/lobster-2b"},
        )
        with pytest.raises(ValueError, match="without authorization"):
            compile_router_profile(p, cfg={}, env={})

        # Allowed via explicit CLI allow_lan=True
        ok1 = compile_router_profile(p, cfg={}, allow_lan=True, env={})
        assert ok1.route_table.targets["lobster"].transport_class == "lan"

        # Allowed via trusted user config trusted_lan_hosts
        ok2 = compile_router_profile(p, cfg={"trusted_lan_hosts": ["192.168.12.113"]}, env={})
        assert ok2.route_table.targets["lobster"].transport_class == "lan"

    def test_upstream_ref_uses_trusted_user_config_only(self):
        p = _base_profile(
            upstreams={"custom": {"upstream_ref": "my_vllm"}},
            routes=[_base_route("local/vllm", "custom", "qwen", free=True)],
            tiers={},
            launch={"model": "local/vllm"},
        )
        with pytest.raises(ValueError, match="unknown user config upstream_ref"):
            compile_router_profile(p, cfg={}, env={})

        # Inline override alongside upstream_ref is forbidden
        p_bad = _base_profile(
            upstreams={"custom": {"upstream_ref": "my_vllm", "url": "http://127.0.0.1:9999/v1"}},
            routes=[_base_route("local/vllm", "custom", "qwen", free=True)],
            tiers={},
            launch={"model": "local/vllm"},
        )
        with pytest.raises(ValueError, match="must not also specify"):
            compile_router_profile(
                p_bad,
                cfg={"upstreams": {"my_vllm": {"url": "http://127.0.0.1:8000/v1"}}},
                env={},
            )

        compiled = compile_router_profile(
            p,
            cfg={"upstreams": {"my_vllm": {"url": "http://127.0.0.1:8000/v1", "api_key_env": "MY_VLLM_TOKEN"}}},
            env={"MY_VLLM_TOKEN": "top-secret-token-value"},
        )
        assert "MY_VLLM_TOKEN" in compiled.scrub_env_vars
        rep = repr(compiled.route_table.targets["custom"])
        assert "top-secret-token-value" not in rep
        assert "***" in rep

    def test_upstream_target_repr_hides_secret(self):
        marker = "very-sensitive-" + "marker-12345"
        t = UpstreamTarget(
            name="nearai",
            preset="nearai",
            base_url="https://cloud-api.near.ai/v1",
            peer="nearai",
            transport_class="remote_https",
            api_key_env="NEAR_AI_KEY",
            api_key=marker,
        )
        assert marker not in repr(t)
        assert "***" in repr(t)

    def test_rejects_unknown_keys_bool_numbers_negative_price_and_bad_limits(self):
        p_unknown = _base_profile(extra_field=123)
        with pytest.raises(ValueError, match="Unknown key"):
            compile_router_profile(p_unknown, catalog=_sample_catalog(), env={})

        p_bool_ctx = _base_profile(routes=[_base_route(context_length=True)])
        with pytest.raises(ValueError, match="not bool"):
            compile_router_profile(p_bool_ctx, catalog=_sample_catalog(), env={})

        p_neg_price = _base_profile(routes=[_base_route(prompt_price=-0.01)])
        with pytest.raises(ValueError, match="non-negative"):
            compile_router_profile(p_neg_price, catalog=_sample_catalog(), env={})

        p_bad_out = _base_profile(routes=[_base_route(max_output_tokens=0)])
        with pytest.raises(ValueError, match=">= 1"):
            compile_router_profile(p_bad_out, catalog=_sample_catalog(), env={})

        p_bad_ctx = _base_profile(routes=[_base_route(context_length=8192, max_output_tokens=8192)])
        with pytest.raises(ValueError, match="must be >"):
            compile_router_profile(p_bad_ctx, catalog=_sample_catalog(), env={})

        p_bad_id = _base_profile(routes=[_base_route(virtual_model_id="../evil")], tiers={}, launch={})
        with pytest.raises(ValueError, match="Invalid"):
            compile_router_profile(p_bad_id, catalog=_sample_catalog(), env={})


class TestTrustE2EEAndFallbackEnforcement:
    def test_r02_external_url_labeled_tee_required_rejected(self):
        p = _base_profile(
            upstreams={"openai": {"preset": "openai"}},
            routes=[_base_route("fake/tee", "openai", "gpt-4o", policy="tee_required")],
            tiers={},
            launch={"model": "fake/tee"},
        )
        with pytest.raises(ValueError, match="tee_required"):
            compile_router_profile(p, env={"OPENAI_API_KEY": "dummy-val"})

    def test_r03_tee_primary_with_external_fallback_rejected(self):
        p = _base_profile(
            upstreams={
                "nearai": {"preset": "nearai"},
                "openai": {"preset": "openai"},
            },
            routes=[
                _base_route(
                    "tee/qwen-27b",
                    "nearai",
                    "Qwen/Qwen3.8-27B",
                    policy="tee_required",
                    fallback_models=["ext/gpt"],
                ),
                _base_route("ext/gpt", "openai", "gpt-4o", policy="general"),
            ],
            tiers={"pro": "tee/qwen-27b"},
            launch={"model": "tee/qwen-27b"},
        )
        with pytest.raises(ValueError, match="Disallowed fallback"):
            compile_router_profile(p, catalog=_sample_catalog(), env={"OPENAI_API_KEY": "dummy-val"})

    def test_r04_e2ee_primary_with_plaintext_tee_fallback_rejected(self):
        p = _base_profile(
            routes=[
                _base_route(
                    "tee/qwen-e2ee",
                    "nearai",
                    "Qwen/Qwen3.8-27B",
                    policy="tee_required",
                    e2ee=True,
                    fallback_models=["tee/deepseek-plain"],
                ),
                _base_route(
                    "tee/deepseek-plain",
                    "nearai",
                    "deepseek-ai/DeepSeek-V4.1-Flash-1017",
                    policy="tee_required",
                    e2ee=False,
                ),
            ],
            tiers={"pro": "tee/qwen-e2ee"},
            launch={"model": "tee/qwen-e2ee"},
        )
        with pytest.raises(ValueError, match="E2EE-to-plaintext"):
            compile_router_profile(p, catalog=_sample_catalog(), env={})

    def test_self_fallback_and_cycles_rejected(self):
        p_self = _base_profile(
            routes=[_base_route("tee/a", fallback_models=["tee/a"])],
            tiers={},
            launch={"model": "tee/a"},
        )
        with pytest.raises(ValueError, match="itself"):
            compile_router_profile(p_self, catalog=_sample_catalog(), env={})

        p_cycle = _base_profile(
            routes=[
                _base_route("tee/a", fallback_models=["tee/b"]),
                _base_route("tee/b", "nearai", "deepseek-ai/DeepSeek-V4.1-Flash-1017", fallback_models=["tee/a"]),
            ],
            tiers={},
            launch={"model": "tee/a"},
        )
        with pytest.raises(ValueError, match="cycle"):
            compile_router_profile(p_cycle, catalog=_sample_catalog(), env={})

    def test_attestation_required_rejects_non_tee_route(self):
        p = _base_profile(
            attestation_required=True,
            upstreams={
                "nearai": {"preset": "nearai"},
                "local": {"preset": "ollama"},
            },
            routes=[
                _base_route("tee/qwen-27b", "nearai", "Qwen/Qwen3.8-27B", policy="tee_required"),
                _base_route("local/llama", "local", "llama3", free=True),
            ],
            tiers={"pro": "tee/qwen-27b"},
            launch={"model": "tee/qwen-27b"},
        )
        with pytest.raises(ValueError, match="attestation_required"):
            compile_router_profile(p, catalog=_sample_catalog(), env={})


class TestSpendFuse:
    def test_r09_concurrent_reservations_atomic(self):
        fuse = SpendFuse("1.00")
        barrier = threading.Barrier(20)
        results: list = []
        res_lock = threading.Lock()

        def worker():
            barrier.wait()
            r = fuse.reserve(Decimal("0.45"))
            with res_lock:
                results.append(r)

        threads = [threading.Thread(target=worker) for _ in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        succeeded = [r for r in results if r is not None]
        denied = [r for r in results if r is None]
        assert len(succeeded) == 2
        assert len(denied) == 18

    def test_r10_unknown_price_fails_closed_and_settle_idempotent(self):
        p = _base_profile(
            routes=[_base_route(prompt_price=None, completion_price=None, free=False)],
            tiers={},
            launch={"model": "tee/qwen-27b"},
        )
        compiled = compile_router_profile(p, catalog=_sample_catalog(), env={})
        route = compiled.route_table.get_route("tee/qwen-27b")
        assert route is not None

        fuse = SpendFuse("1.00")
        with pytest.raises(PricingUnavailableError):
            fuse.estimate_max_attempt_cost(route, request_body_bytes=1024, requested_max_output=512)

        # Conservative reservation retained on settle(res, None); double-settle is no-op
        res = fuse.reserve(Decimal("0.40"))
        assert res is not None
        fuse.settle(res, None)
        fuse.settle(res, Decimal("0.01"))
        snap = fuse.snapshot()
        assert Decimal(snap["committed_usd"]) == Decimal("0.40")
        assert Decimal(snap["outstanding_reserved_usd"]) == Decimal("0")
        assert Decimal(snap["remaining_usd"]) == Decimal("0.60")

    def test_free_route_estimates_zero(self):
        p = _base_profile(
            upstreams={"loc": {"preset": "ollama"}},
            routes=[_base_route("local/llama", "loc", "llama3", prompt_price=None, completion_price=None, free=True)],
            tiers={},
            launch={"model": "local/llama"},
        )
        compiled = compile_router_profile(p, env={})
        route = compiled.route_table.get_route("local/llama")
        assert route is not None
        cost, max_out = SpendFuse("1.00").estimate_max_attempt_cost(route, 2048, 1024)
        assert cost == Decimal("0")
        assert max_out == 1024


class TestPruningSlotsAndMetadataAdapter:
    def test_r11_optional_upstream_absent_prunes_and_scrubs_env(self):
        p = _base_profile(
            upstreams={
                "grok": {"preset": "grok", "optional": True},
                "nearai": {"preset": "nearai"},
            },
            routes=[
                _base_route("ext/grok", "grok", "grok-4.7"),
                _base_route(
                    "tee/qwen-27b",
                    "nearai",
                    "Qwen/Qwen3.8-27B",
                    fallback_models=["ext/grok"],
                ),
            ],
            tiers={"pro": "ext/grok", "flash": "tee/qwen-27b"},
            launch={"model": "ext/grok"},
        )
        compiled = compile_router_profile(p, catalog=_sample_catalog(), env={})
        assert "XAI_API_KEY" in compiled.scrub_env_vars
        assert "grok" in compiled.skipped_upstreams
        assert compiled.default_model == "tee/qwen-27b"
        assert compiled.route_table.get_route("tee/qwen-27b").fallback_models == ()
        assert compiled.warnings

    def test_r11_all_optional_skipped_fails_explicitly(self):
        p = _base_profile(
            upstreams={"grok": {"preset": "grok", "optional": True}},
            routes=[_base_route("ext/grok", "grok", "grok-4.7")],
            tiers={},
            launch={"model": "ext/grok"},
        )
        with pytest.raises(ValueError, match="No active routes remain"):
            compile_router_profile(p, env={})

    def test_r12_slot_cap_and_case_insensitive_duplicates_rejected(self):
        routes = [
            _base_route(f"tee/model-{i}", "nearai", "Qwen/Qwen3.8-27B")
            for i in range(33)
        ]
        p_overflow = _base_profile(
            routes=routes,
            tiers={"pro": "tee/model-32"},
            launch={"model": "tee/model-0"},
        )
        with pytest.raises(ValueError, match="32-model slot cap"):
            compile_router_profile(p_overflow, catalog=_sample_catalog(), env={})

        p_dup = _base_profile(
            routes=[
                _base_route("tee/Qwen", "nearai", "Qwen/Qwen3.8-27B"),
                _base_route("tee/qwen", "nearai", "Qwen/Qwen3.8-27B"),
            ],
            tiers={},
            launch={"model": "tee/Qwen"},
        )
        with pytest.raises(ValueError, match="case-insensitive"):
            compile_router_profile(p_dup, catalog=_sample_catalog(), env={})

    def test_r13_route_to_catalog_model_keys(self):
        p = _base_profile(
            routes=[_base_route(context_length=65536, max_output_tokens=8192)],
            tiers={"pro": "tee/qwen-27b"},
            launch={"model": "tee/qwen-27b"},
        )
        compiled = compile_router_profile(p, catalog=_sample_catalog(), env={})
        route = compiled.route_table.get_route("tee/qwen-27b")
        assert route is not None
        meta = route_to_catalog_model(route)
        assert meta["id"] == "tee/qwen-27b"
        assert meta["context_length"] == 65536
        assert meta["max_output_length"] == 8192
        assert meta["prompt_price"] == pytest.approx(0.00000015)
        assert meta["completion_price"] == pytest.approx(0.00000045)
