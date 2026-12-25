"""Canonical trust vocabulary and compiled execution plan (stdlib-only).

Shared across CLI, router, readiness, council, MCP, and Assistant surfaces.
Never promotes TEE eligibility to verified execution without explicit
contract verification.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

EXECUTION_LOCATIONS: frozenset[str] = frozenset({"local", "lan", "external", "provider_tee"})
ELIGIBILITY_STATES: frozenset[str] = frozenset({"eligible", "ineligible", "unknown"})
ATTESTATION_STATES: frozenset[str] = frozenset({"unchecked", "evidence_collected", "verified", "failed"})
TRANSPORT_MODES: frozenset[str] = frozenset({"tls", "e2ee", "plaintext_local", "plaintext_lan"})
DATA_POLICIES: frozenset[str] = frozenset({"public", "sanitized", "confidential"})
ROUTING_STATES: frozenset[str] = frozenset({"selected", "restricted_fallback", "blocked"})
READINESS_STATES: frozenset[str] = frozenset({"unchecked", "skipped", "unavailable", "ready"})


def _require_member(value: str, allowlist: frozenset[str], field_name: str) -> None:
    if not isinstance(value, str) or value not in allowlist:
        raise ValueError(
            f"Invalid {field_name}: {value!r} (expected one of {', '.join(sorted(allowlist))})"
        )


@dataclass(frozen=True)
class TrustDescriptor:
    """Immutable canonical trust classification for a single route."""

    execution_location: str
    eligibility: str
    attestation: str
    transport: str
    data_policy: str
    routing: str

    def __post_init__(self) -> None:
        _require_member(self.execution_location, EXECUTION_LOCATIONS, "execution_location")
        _require_member(self.eligibility, ELIGIBILITY_STATES, "eligibility")
        _require_member(self.attestation, ATTESTATION_STATES, "attestation")
        _require_member(self.transport, TRANSPORT_MODES, "transport")
        _require_member(self.data_policy, DATA_POLICIES, "data_policy")
        _require_member(self.routing, ROUTING_STATES, "routing")
        if self.attestation == "verified" and self.eligibility != "eligible":
            raise ValueError(
                f"attestation='verified' requires eligibility='eligible', got {self.eligibility!r}"
            )

    def to_dict(self) -> dict[str, str]:
        return {
            "execution_location": self.execution_location,
            "eligibility": self.eligibility,
            "attestation": self.attestation,
            "transport": self.transport,
            "data_policy": self.data_policy,
            "routing": self.routing,
        }


def classify_route_trust(
    *,
    trust_tier: str,
    transport_class: str = "remote_https",
    e2ee: bool = False,
    attestation_state: str = "unchecked",
    data_policy: str = "sanitized",
    routing: str = "selected",
) -> TrustDescriptor:
    """Map router/legacy trust tier and transport metadata to a ``TrustDescriptor``.

    Eligibility never implies verification: ``attestation_state`` defaults to
    ``"unchecked"`` and is never auto-promoted to ``"verified"``.
    """
    if trust_tier == "tee":
        execution_location = "provider_tee"
        eligibility = "eligible"
    elif trust_tier == "local":
        execution_location = "lan" if transport_class == "lan" else "local"
        eligibility = "ineligible"
    elif trust_tier == "external":
        execution_location = "external"
        eligibility = "ineligible"
    elif trust_tier == "unknown":
        execution_location = "external"
        eligibility = "unknown"
    else:
        raise ValueError(
            f"Invalid trust_tier: {trust_tier!r} (expected one of tee, local, external, unknown)"
        )

    if e2ee:
        transport = "e2ee"
    elif transport_class == "loopback":
        transport = "plaintext_local"
    elif transport_class == "lan":
        transport = "plaintext_lan"
    elif transport_class == "remote_https":
        transport = "tls"
    else:
        raise ValueError(
            f"Invalid transport_class: {transport_class!r} "
            "(expected one of loopback, lan, remote_https)"
        )

    return TrustDescriptor(
        execution_location=execution_location,
        eligibility=eligibility,
        attestation=attestation_state,
        transport=transport,
        data_policy=data_policy,
        routing=routing,
    )


@dataclass(frozen=True)
class CompiledRouteCheck:
    """Normalized readiness and trust entry for a single resolved route."""

    virtual_id: str
    physical_model: str
    upstream_name: str
    peer: str
    readiness: str
    trust: TrustDescriptor
    reason: str = ""

    def __post_init__(self) -> None:
        _require_member(self.readiness, READINESS_STATES, "readiness")

    def to_dict(self) -> dict[str, Any]:
        return {
            "virtual_id": self.virtual_id,
            "physical_model": self.physical_model,
            "upstream_name": self.upstream_name,
            "peer": self.peer,
            "readiness": self.readiness,
            "trust": self.trust.to_dict(),
            "reason": self.reason,
        }


@dataclass(frozen=True)
class CompiledExecutionPlan:
    """Compiled route/trust/readiness plan reused across diagnostics and launch."""

    profile_name: str
    kind: str
    attestation_required: bool
    routes: tuple[CompiledRouteCheck, ...]
    blocking_reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        if self.kind not in ("router", "legacy"):
            raise ValueError(f"Invalid plan kind: {self.kind!r} (expected 'router' or 'legacy')")

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile_name": self.profile_name,
            "kind": self.kind,
            "attestation_required": self.attestation_required,
            "routes": [r.to_dict() for r in self.routes],
            "blocking_reasons": list(self.blocking_reasons),
        }


def _collect_legacy_model_ids(profile_data: dict[str, Any]) -> list[str]:
    """Collect ordered unique concrete model IDs from a legacy profile dict."""
    raw_specs: list[Any] = []
    raw_specs.extend(profile_data.get("include") or [])
    sel = profile_data.get("select")
    if isinstance(sel, dict):
        raw_specs.extend(sel.get("include") or [])
    tiers = profile_data.get("tiers")
    if isinstance(tiers, dict):
        raw_specs.extend(tiers.values())
    launch = profile_data.get("launch")
    if isinstance(launch, dict):
        raw_specs.append(launch.get("model"))

    seen: set[str] = set()
    models: list[str] = []
    for spec in raw_specs:
        if not isinstance(spec, str):
            continue
        cleaned = spec.strip()
        if not cleaned:
            continue
        if cleaned.startswith("latest:"):
            if "|" not in cleaned:
                continue
            cleaned = cleaned.split("|", 1)[1].strip()
            if not cleaned:
                continue
        if cleaned not in seen:
            seen.add(cleaned)
            models.append(cleaned)
    return models


def compile_execution_plan(
    profile_data: dict[str, Any],
    *,
    profile_name: str,
    catalog: Any = None,
    offline: bool = False,
    allow_lan: bool = False,
    gateway_url: str = "",
    cfg: dict[str, Any] | None = None,
    env: dict[str, str] | None = None,
) -> CompiledExecutionPlan:
    """Compile a router or legacy profile into one normalized execution plan."""
    from agy_bridge.core.privacy import _is_tee_model
    from agy_bridge.core.router import (
        KNOWN_TEE_MODELS_OFFLINE,
        LOCAL_PRESETS,
        PRESET_DEFAULT_PEER,
        _normalize_catalog_index,
        compile_router_profile,
    )

    is_router = isinstance(profile_data, dict) and profile_data.get("kind") == "router"
    att_req = bool(profile_data.get("attestation_required")) if isinstance(profile_data, dict) else False

    if is_router:
        eff_cfg = dict(cfg) if isinstance(cfg, dict) else {}
        if gateway_url and not eff_cfg.get("gateway_url"):
            eff_cfg["gateway_url"] = gateway_url
        try:
            compiled = compile_router_profile(
                profile_data,
                cfg=eff_cfg,
                catalog=catalog,
                allow_lan=allow_lan,
                runtime_check=False,
                offline=offline,
                env=env,
            )
        except ValueError as exc:
            return CompiledExecutionPlan(
                profile_name=profile_name,
                kind="router",
                attestation_required=att_req,
                routes=(),
                blocking_reasons=(str(exc),),
            )

        checks: list[CompiledRouteCheck] = []
        for route in compiled.route_table.active_routes.values():
            target = compiled.route_table.targets[route.upstream_name]
            data_policy = "confidential" if route.policy == "tee_required" else "sanitized"
            trust = classify_route_trust(
                trust_tier=route.effective_trust,
                transport_class=target.transport_class,
                e2ee=route.e2ee,
                attestation_state="unchecked",
                data_policy=data_policy,
                routing="selected",
            )
            if compiled.attestation_required:
                if offline:
                    readiness = "skipped"
                    reason = "offline: attestation preflight skipped"
                else:
                    readiness = "unchecked"
                    reason = "attestation preflight pending"
            elif target.api_key_env and not target.api_key:
                readiness = "unavailable"
                reason = f"missing {target.api_key_env}"
            else:
                readiness = "ready"
                reason = ""
            checks.append(
                CompiledRouteCheck(
                    virtual_id=route.virtual_model_id,
                    physical_model=route.physical_model_id,
                    upstream_name=route.upstream_name,
                    peer=target.peer,
                    readiness=readiness,
                    trust=trust,
                    reason=reason,
                )
            )

        skipped_set = set(compiled.skipped_upstreams)
        raw_upstreams = profile_data.get("upstreams") if isinstance(profile_data.get("upstreams"), dict) else {}
        for rspec in profile_data.get("routes") or []:
            if not isinstance(rspec, dict):
                continue
            up_name = rspec.get("upstream")
            if not isinstance(up_name, str) or up_name not in skipped_set:
                continue
            up_spec = raw_upstreams.get(up_name) if isinstance(raw_upstreams.get(up_name), dict) else {}
            preset = str(up_spec.get("preset") or "").strip().lower()
            peer = str(up_spec.get("peer") or PRESET_DEFAULT_PEER.get(preset, up_name)).strip().lower()
            transport_class = "loopback" if preset in LOCAL_PRESETS else "remote_https"
            if preset in LOCAL_PRESETS:
                trust_tier = "local"
            elif preset and preset != "nearai":
                trust_tier = "external"
            else:
                trust_tier = "unknown"
            data_policy = "confidential" if rspec.get("policy") == "tee_required" else "sanitized"
            trust = classify_route_trust(
                trust_tier=trust_tier,
                transport_class=transport_class,
                e2ee=bool(rspec.get("e2ee", False)),
                attestation_state="unchecked",
                data_policy=data_policy,
                routing="blocked",
            )
            checks.append(
                CompiledRouteCheck(
                    virtual_id=str(rspec.get("virtual_model_id") or ""),
                    physical_model=str(rspec.get("physical_model_id") or ""),
                    upstream_name=up_name,
                    peer=peer,
                    readiness="unavailable",
                    trust=trust,
                    reason=f"optional upstream '{up_name}' skipped",
                )
            )

        return CompiledExecutionPlan(
            profile_name=profile_name,
            kind="router",
            attestation_required=compiled.attestation_required,
            routes=tuple(checks),
            blocking_reasons=(),
        )

    # Legacy profile compilation
    catalog_index = _normalize_catalog_index(catalog)
    model_ids = _collect_legacy_model_ids(profile_data) if isinstance(profile_data, dict) else []
    data_policy = "confidential" if att_req else "sanitized"
    readiness = "skipped" if (att_req and offline) else ("unchecked" if att_req else "ready")
    reason = (
        "offline: attestation preflight skipped"
        if (att_req and offline)
        else ("attestation preflight pending" if att_req else "")
    )

    checks = []
    for mid in model_ids:
        if mid.startswith("local:"):
            trust_tier = "local"
            transport_class = "loopback"
            peer = "local"
            upstream_name = "local"
        else:
            peer = "nearai"
            upstream_name = "nearai"
            transport_class = "remote_https"
            entry = catalog_index.get(mid.lower())
            if entry is not None:
                if _is_tee_model(entry):
                    trust_tier = "tee"
                else:
                    provider = str(entry.get("provider_type") or "").strip().lower()
                    trust_tier = "unknown" if provider in ("", "unknown", "legacy", "sglang") else "external"
            elif offline and not att_req and mid.lower() in KNOWN_TEE_MODELS_OFFLINE:
                trust_tier = "tee"
            else:
                trust_tier = "unknown"

        trust = classify_route_trust(
            trust_tier=trust_tier,
            transport_class=transport_class,
            e2ee=False,
            attestation_state="unchecked",
            data_policy=data_policy,
            routing="selected",
        )
        checks.append(
            CompiledRouteCheck(
                virtual_id=mid,
                physical_model=mid,
                upstream_name=upstream_name,
                peer=peer,
                readiness=readiness,
                trust=trust,
                reason=reason,
            )
        )

    return CompiledExecutionPlan(
        profile_name=profile_name,
        kind="legacy",
        attestation_required=att_req,
        routes=tuple(checks),
        blocking_reasons=(),
    )
