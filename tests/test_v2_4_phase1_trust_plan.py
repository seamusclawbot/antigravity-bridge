"""Offline tests for v2.4 Phase 1: canonical trust vocabulary and compiled execution plan."""
from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import pytest

from agy_bridge.core import readiness
from agy_bridge.core.trust import (
    ATTESTATION_STATES,
    DATA_POLICIES,
    ELIGIBILITY_STATES,
    EXECUTION_LOCATIONS,
    READINESS_STATES,
    ROUTING_STATES,
    TRANSPORT_MODES,
    CompiledExecutionPlan,
    CompiledRouteCheck,
    TrustDescriptor,
    classify_route_trust,
    compile_execution_plan,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def _sample_catalog() -> dict:
    return {
        "models": [
            {"id": "Qwen/Qwen3.8-27B", "provider_type": "vllm", "attestable": True},
            {"id": "Qwen/Qwen3.8-27B-abliterated", "provider_type": "vllm", "attestable": True},
            {"id": "deepseek-ai/DeepSeek-V4.1-Flash-1017", "provider_type": "tinfoil", "attestable": True},
            {"id": "z-ai/glm-5.3-flash", "provider_type": "chutes", "attestable": True},
            {"id": "openai/gpt-6.3-astra", "provider_type": "openai", "attestable": False},
            {"id": "anthropic/claude-sonnet-5-5", "provider_type": "anthropic", "attestable": False},
        ]
    }


def test_trust_allowlists_match_contract():
    assert EXECUTION_LOCATIONS == frozenset({"local", "lan", "external", "provider_tee"})
    assert ELIGIBILITY_STATES == frozenset({"eligible", "ineligible", "unknown"})
    assert ATTESTATION_STATES == frozenset({"unchecked", "evidence_collected", "verified", "failed"})
    assert TRANSPORT_MODES == frozenset({"tls", "e2ee", "plaintext_local", "plaintext_lan"})
    assert DATA_POLICIES == frozenset({"public", "sanitized", "confidential"})
    assert ROUTING_STATES == frozenset({"selected", "restricted_fallback", "blocked"})
    assert READINESS_STATES == frozenset({"unchecked", "skipped", "unavailable", "ready"})


def test_trust_descriptor_valid_and_to_dict():
    td = TrustDescriptor(
        execution_location="provider_tee",
        eligibility="eligible",
        attestation="unchecked",
        transport="tls",
        data_policy="confidential",
        routing="selected",
    )
    assert td.to_dict() == {
        "execution_location": "provider_tee",
        "eligibility": "eligible",
        "attestation": "unchecked",
        "transport": "tls",
        "data_policy": "confidential",
        "routing": "selected",
    }
    with pytest.raises(AttributeError):
        td.attestation = "verified"  # type: ignore[misc]


@pytest.mark.parametrize(
    "field,bad_value",
    [
        ("execution_location", "cloud"),
        ("eligibility", "maybe"),
        ("attestation", "trusted"),
        ("transport", "http"),
        ("data_policy", "secret"),
        ("routing", "fallback"),
    ],
)
def test_trust_descriptor_rejects_invalid_enums(field: str, bad_value: str):
    kwargs = {
        "execution_location": "external",
        "eligibility": "ineligible",
        "attestation": "unchecked",
        "transport": "tls",
        "data_policy": "sanitized",
        "routing": "selected",
    }
    kwargs[field] = bad_value
    with pytest.raises(ValueError, match=field):
        TrustDescriptor(**kwargs)


@pytest.mark.parametrize("eligibility", ["ineligible", "unknown"])
def test_trust_descriptor_rejects_verified_when_not_eligible(eligibility: str):
    with pytest.raises(ValueError, match="attestation='verified' requires eligibility='eligible'"):
        TrustDescriptor(
            execution_location="external",
            eligibility=eligibility,
            attestation="verified",
            transport="tls",
            data_policy="sanitized",
            routing="selected",
        )


def test_classify_route_trust_matrix():
    tee_tls = classify_route_trust(trust_tier="tee")
    assert tee_tls.execution_location == "provider_tee"
    assert tee_tls.eligibility == "eligible"
    assert tee_tls.attestation == "unchecked"
    assert tee_tls.transport == "tls"
    assert tee_tls.data_policy == "sanitized"
    assert tee_tls.routing == "selected"

    tee_e2ee = classify_route_trust(
        trust_tier="tee",
        e2ee=True,
        attestation_state="evidence_collected",
        data_policy="confidential",
    )
    assert tee_e2ee.execution_location == "provider_tee"
    assert tee_e2ee.eligibility == "eligible"
    assert tee_e2ee.attestation == "evidence_collected"
    assert tee_e2ee.transport == "e2ee"
    assert tee_e2ee.data_policy == "confidential"

    local_loopback = classify_route_trust(trust_tier="local", transport_class="loopback")
    assert local_loopback.execution_location == "local"
    assert local_loopback.eligibility == "ineligible"
    assert local_loopback.transport == "plaintext_local"

    local_lan = classify_route_trust(trust_tier="local", transport_class="lan")
    assert local_lan.execution_location == "lan"
    assert local_lan.eligibility == "ineligible"
    assert local_lan.transport == "plaintext_lan"

    ext = classify_route_trust(trust_tier="external", transport_class="remote_https")
    assert ext.execution_location == "external"
    assert ext.eligibility == "ineligible"
    assert ext.transport == "tls"

    unk = classify_route_trust(trust_tier="unknown", transport_class="remote_https")
    assert unk.execution_location == "external"
    assert unk.eligibility == "unknown"
    assert unk.transport == "tls"

    with pytest.raises(ValueError, match="trust_tier"):
        classify_route_trust(trust_tier="bogus")
    with pytest.raises(ValueError, match="transport_class"):
        classify_route_trust(trust_tier="external", transport_class="ftp")


def test_eligibility_never_implies_verified():
    td = classify_route_trust(trust_tier="tee", data_policy="confidential")
    assert td.eligibility == "eligible"
    assert td.attestation != "verified"
    assert td.attestation == "unchecked"


def test_compile_execution_plan_router_checks_all_physical_routes():
    swarm_tee = json.loads((REPO_ROOT / "profiles" / "swarm-tee.json").read_text(encoding="utf-8"))
    catalog = _sample_catalog()

    plan_online = compile_execution_plan(
        swarm_tee,
        profile_name="swarm-tee",
        catalog=catalog,
        offline=False,
        env={},
    )
    assert isinstance(plan_online, CompiledExecutionPlan)
    assert plan_online.kind == "router"
    assert plan_online.attestation_required is True
    assert plan_online.blocking_reasons == ()
    assert [r.physical_model for r in plan_online.routes] == [
        "Qwen/Qwen3.8-27B",
        "Qwen/Qwen3.8-27B-abliterated",
        "deepseek-ai/DeepSeek-V4.1-Flash-1017",
        "z-ai/glm-5.3-flash",
    ]
    for r in plan_online.routes:
        assert isinstance(r, CompiledRouteCheck)
        assert r.trust.execution_location == "provider_tee"
        assert r.trust.eligibility == "eligible"
        assert r.trust.attestation == "unchecked"
        assert r.trust.data_policy == "confidential"
        assert r.readiness == "unchecked"

    plan_offline = compile_execution_plan(
        swarm_tee,
        profile_name="swarm-tee",
        catalog=catalog,
        offline=True,
        env={},
    )
    assert plan_offline.blocking_reasons == ()
    assert all(r.readiness == "skipped" for r in plan_offline.routes)

    swarm_hybrid = json.loads((REPO_ROOT / "profiles" / "swarm-hybrid.json").read_text(encoding="utf-8"))
    hybrid_plan = compile_execution_plan(
        swarm_hybrid,
        profile_name="swarm-hybrid",
        catalog=catalog,
        offline=True,
        env={},
    )
    assert hybrid_plan.kind == "router"
    assert hybrid_plan.blocking_reasons == ()
    by_vid = {r.virtual_id: r for r in hybrid_plan.routes}
    assert by_vid["tee/qwen-27b"].trust.execution_location == "provider_tee"
    assert by_vid["tee/qwen-27b"].trust.eligibility == "eligible"
    assert by_vid["tee/qwen-27b"].trust.attestation == "unchecked"
    assert by_vid["nearai/gpt-6.3-astra"].trust.execution_location == "external"
    assert by_vid["nearai/gpt-6.3-astra"].trust.eligibility == "ineligible"
    assert by_vid["local/ollama-coder"].trust.execution_location == "local"
    assert by_vid["local/ollama-coder"].trust.transport == "plaintext_local"
    assert by_vid["openai/gpt-6.3-astra-direct"].readiness == "unavailable"
    assert by_vid["openai/gpt-6.3-astra-direct"].trust.routing == "blocked"
    assert by_vid["grok/grok-4.7-direct"].readiness == "unavailable"
    assert by_vid["grok/grok-4.7-direct"].trust.routing == "blocked"

    # Non-dict / invalid router profile fails into blocking_reasons without crashing
    bad_plan = compile_execution_plan(
        {"schema_version": 1, "kind": "router", "attestation_required": True, "routes": []},
        profile_name="broken",
        catalog=catalog,
    )
    assert bad_plan.blocking_reasons
    assert bad_plan.routes == ()


def test_compile_execution_plan_legacy_profile():
    legacy = json.loads((REPO_ROOT / "profiles" / "frontier.json").read_text(encoding="utf-8"))
    plan = compile_execution_plan(
        legacy,
        profile_name="frontier",
        catalog=_sample_catalog(),
        offline=True,
    )
    assert plan.kind == "legacy"
    assert plan.attestation_required is False
    by_vid = {r.virtual_id: r for r in plan.routes}
    assert "openai/gpt-6.3-astra" in by_vid
    assert by_vid["openai/gpt-6.3-astra"].trust.execution_location == "external"
    assert by_vid["anthropic/claude-sonnet-5-5"].trust.execution_location == "external"
    assert by_vid["google/gemini-3.8-flash"].trust.eligibility == "unknown"
    assert all(r.readiness == "ready" for r in plan.routes)


def test_readiness_router_profile_evaluates_all_tee_physical_models(monkeypatch):
    catalog = _sample_catalog()
    expected_models = [
        "Qwen/Qwen3.8-27B",
        "Qwen/Qwen3.8-27B-abliterated",
        "deepseek-ai/DeepSeek-V4.1-Flash-1017",
        "z-ai/glm-5.3-flash",
    ]
    checked: list[str] = []

    def fake_eval(*, gateway, model="", provider="", verify_crypto=False, accepted_tcb_statuses=None):
        checked.append(model)
        if model == "z-ai/glm-5.3-flash":
            return {"mode": "opt_in_attestation_route_check", "status": "fail_closed", "failed": ["gateway_quote"]}
        return {"mode": "opt_in_attestation_route_check", "status": "eligible", "failed": []}

    monkeypatch.setattr(readiness, "_evaluate_attestation_route", fake_eval)
    monkeypatch.setattr(readiness, "validate_custom_models_configured", lambda models: [])
    monkeypatch.setattr(readiness, "load_config", lambda: {})

    report = readiness.collect_swarm_readiness(
        offline=False,
        profile_name="swarm-tee",
        include_quota=False,
        include_colab_leases=False,
        catalog=catalog,
    )
    assert checked == expected_models
    assert "tee/qwen-27b" not in checked
    assert report["ready"] is False
    assert any("z-ai/glm-5.3-flash" in issue for issue in report["blocking_issues"])
    p_check = report["checks"]["profile_check"]
    assert p_check["status"] == "failed"
    assert p_check["attestation_required"] is True
    assert p_check["preflight"]["status"] == "fail_closed"
    assert set(p_check["preflight"]["models"].keys()) == set(expected_models)
    assert p_check["execution_plan"]["kind"] == "router"
    assert len(p_check["execution_plan"]["routes"]) == 4

    # Offline mode performs zero attestation evaluations and marks routes skipped
    checked.clear()
    offline_report = readiness.collect_swarm_readiness(
        offline=True,
        profile_name="swarm-tee",
        include_quota=False,
        include_colab_leases=False,
        catalog=catalog,
    )
    assert checked == []
    off_check = offline_report["checks"]["profile_check"]
    assert off_check["status"] == "skipped_offline"
    assert off_check["preflight"] == {"status": "skipped_offline"}
    assert all(r["readiness"] == "skipped" for r in off_check["execution_plan"]["routes"])
