"""Offline data-flow inspector, DLP payload simulator, and privacy policy validator.

Zero runtime dependencies (Python 3.10+ stdlib only).

Enumerates both primary route hops (from ``compile_execution_plan``) and secondary
hops (Layer B TEE ``openai/privacy-filter``, remote ``semantic_search`` embeddings,
and advisories for Antigravity Auto-mode remote checks and fail-open hooks).
All functions are strictly offline and never echo raw secret values.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agy_bridge.core.privacy import (
    DEFAULT_PRIVACY_FILTER_MODEL,
    normalize_dlp_mode,
    redact_text_secrets,
)
from agy_bridge.core.trust import (
    TrustDescriptor,
    classify_route_trust,
    compile_execution_plan,
)

AUTO_MODE_ADVISORY = (
    "Antigravity Auto-mode may perform remote Flash-tier safety checks "
    "outside local and provider TEE boundaries."
)

HOOKS_FAIL_OPEN_ADVISORY = (
    "User and workspace hooks fail open on error or timeout since Antigravity CLI "
    "1.5.25 and cannot serve as the authoritative DLP boundary."
)


@dataclass(frozen=True)
class DataHop:
    """Immutable description of a single primary or secondary data-flow hop."""

    stage: str
    hop_kind: str
    destination: str
    peer: str
    trust: TrustDescriptor
    dlp_mode: str
    advisory: str = ""

    def __post_init__(self) -> None:
        if self.hop_kind not in ("primary", "secondary"):
            raise ValueError(
                f"Invalid hop_kind: {self.hop_kind!r} (expected 'primary' or 'secondary')"
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage": self.stage,
            "hop_kind": self.hop_kind,
            "destination": self.destination,
            "peer": self.peer,
            "trust": self.trust.to_dict(),
            "dlp_mode": self.dlp_mode,
            "advisory": self.advisory,
        }


def explain_profile_dataflow(
    profile_data: dict[str, Any],
    *,
    profile_name: str,
    catalog: Any = None,
    dlp_mode: str = "warn",
    privacy_filter: bool = False,
    include_search_hop: bool = False,
    search_backend: str = "tee",
    include_auto_mode_advisory: bool = True,
    offline: bool = True,
    allow_lan: bool = False,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Enumerate primary and secondary data-flow hops for a profile offline."""
    eff_search_backend = (search_backend or "tee").strip().lower()
    if eff_search_backend not in ("tee", "local"):
        raise ValueError(
            f"Invalid search_backend: {search_backend!r} (expected 'tee' or 'local')"
        )
    norm_dlp = normalize_dlp_mode(dlp_mode)
    plan = compile_execution_plan(
        profile_data,
        profile_name=profile_name,
        catalog=catalog,
        offline=offline,
        allow_lan=allow_lan,
        cfg=cfg,
    )

    primary_hops: list[DataHop] = []
    for route in plan.routes:
        destination = route.physical_model or route.virtual_id
        primary_hops.append(
            DataHop(
                stage=f"primary_route:{route.virtual_id}",
                hop_kind="primary",
                destination=destination,
                peer=route.peer,
                trust=route.trust,
                dlp_mode=norm_dlp,
                advisory=route.reason,
            )
        )

    secondary_hops: list[DataHop] = []
    has_external_primary = any(
        h.trust.execution_location == "external" for h in primary_hops
    )
    if privacy_filter and has_external_primary:
        secondary_hops.append(
            DataHop(
                stage="privacy_filter_tee",
                hop_kind="secondary",
                destination=DEFAULT_PRIVACY_FILTER_MODEL,
                peer="nearai",
                trust=classify_route_trust(
                    trust_tier="tee",
                    transport_class="remote_https",
                    e2ee=False,
                    attestation_state="unchecked",
                    data_policy="confidential",
                    routing="selected",
                ),
                dlp_mode=norm_dlp,
                advisory="Layer B TEE pre-flight runs before external dispatch",
            )
        )

    if include_search_hop:
        if eff_search_backend == "local":
            from agy_bridge.workflows.search import DEFAULT_LOCAL_EMBED_MODEL

            secondary_hops.append(
                DataHop(
                    stage="semantic_search_embed_local",
                    hop_kind="secondary",
                    destination=DEFAULT_LOCAL_EMBED_MODEL,
                    peer="local",
                    trust=classify_route_trust(
                        trust_tier="local",
                        transport_class="loopback",
                        data_policy="confidential",
                    ),
                    dlp_mode=norm_dlp,
                    advisory="Local SQLite search uses local loopback embeddings with zero remote embedding egress",
                )
            )
        else:
            from agy_bridge.workflows.search import DEFAULT_EMBED_MODEL

            secondary_hops.append(
                DataHop(
                    stage="semantic_search_embed",
                    hop_kind="secondary",
                    destination=DEFAULT_EMBED_MODEL,
                    peer="nearai",
                    trust=classify_route_trust(
                        trust_tier="tee",
                        transport_class="remote_https",
                        e2ee=False,
                        attestation_state="unchecked",
                        data_policy="confidential",
                        routing="selected",
                    ),
                    dlp_mode=norm_dlp,
                    advisory="Local SQLite search makes remote NEAR AI TEE embedding calls",
                )
            )

    secondary_advisories: list[str] = []
    if include_auto_mode_advisory:
        secondary_advisories.append(AUTO_MODE_ADVISORY)
    secondary_advisories.append(HOOKS_FAIL_OPEN_ADVISORY)

    all_hops = primary_hops + secondary_hops
    tee_eligible_hops = sum(1 for h in all_hops if h.trust.eligibility == "eligible")
    local_hops = sum(
        1 for h in all_hops if h.trust.execution_location in ("local", "lan")
    )
    external_hops = sum(
        1 for h in all_hops if h.trust.execution_location == "external"
    )
    unprotected_external_hops = (
        external_hops if norm_dlp in ("off", "warn") else 0
    )

    return {
        "profile_name": profile_name,
        "kind": plan.kind,
        "dlp_mode": norm_dlp,
        "privacy_filter": bool(privacy_filter),
        "include_search_hop": bool(include_search_hop),
        "hops": [h.to_dict() for h in all_hops],
        "secondary_advisories": secondary_advisories,
        "summary": {
            "primary_hops": len(primary_hops),
            "secondary_hops": len(secondary_hops),
            "tee_eligible_hops": tee_eligible_hops,
            "local_hops": local_hops,
            "external_hops": external_hops,
            "unprotected_external_hops": unprotected_external_hops,
        },
        "blocking_reasons": list(plan.blocking_reasons),
    }


def simulate_payload_dataflow(
    text: str,
    *,
    profile_data: dict[str, Any],
    profile_name: str,
    route_id: str | None = None,
    dlp_mode: str = "warn",
    strict_dlp: bool = False,
    catalog: Any = None,
    offline: bool = True,
    allow_lan: bool = False,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Simulate Layer A DLP against a payload and target route without echoing secrets."""
    eff_dlp = normalize_dlp_mode(dlp_mode, strict=strict_dlp)
    raw_text = str(text or "")
    redacted_text, hits = redact_text_secrets(raw_text)

    report = explain_profile_dataflow(
        profile_data,
        profile_name=profile_name,
        catalog=catalog,
        dlp_mode=eff_dlp,
        offline=offline,
        allow_lan=allow_lan,
        cfg=cfg,
    )
    primary_hops = [h for h in report["hops"] if h.get("hop_kind") == "primary"]

    target_hop: dict[str, Any] | None = None
    if route_id is not None and str(route_id).strip():
        needle = str(route_id).strip()
        for hop in primary_hops:
            if hop.get("stage") == f"primary_route:{needle}" or hop.get("destination") == needle:
                target_hop = hop
                break
        if target_hop is None:
            raise ValueError(
                f"Route {needle!r} not found in profile {profile_name!r}"
            )
    elif primary_hops:
        target_hop = primary_hops[0]

    if not hits:
        action = "pass"
    elif eff_dlp == "block":
        action = "block"
    elif eff_dlp == "redact":
        action = "redact"
    elif eff_dlp == "warn":
        action = "warn"
    else:
        action = "pass"

    allowed = action != "block"
    finding_kinds = sorted({str(h["kind"]) for h in hits})

    return {
        "allowed": allowed,
        "action": action,
        "findings_count": len(hits),
        "finding_kinds": finding_kinds,
        "target_hop": target_hop,
        "redacted_preview_len": len(redacted_text),
    }


def validate_privacy_policy(
    report: dict[str, Any],
    *,
    require_zero_external: bool = False,
    require_dlp_on_external: bool = False,
) -> dict[str, Any]:
    """Validate an ``explain_profile_dataflow`` report against policy gates."""
    violations: list[str] = []
    if not isinstance(report, dict):
        return {"valid": False, "violations": ["Invalid data-flow report object"]}

    summary = report.get("summary") if isinstance(report.get("summary"), dict) else {}
    external_hops = int(summary.get("external_hops") or 0)
    unprotected = int(summary.get("unprotected_external_hops") or 0)

    if require_zero_external and external_hops > 0:
        violations.append(
            f"Policy violation: profile has {external_hops} external hop(s) "
            "(require_zero_external=True)"
        )
    if require_dlp_on_external and unprotected > 0:
        violations.append(
            f"Policy violation: profile has {unprotected} unprotected external hop(s) "
            f"(dlp_mode={report.get('dlp_mode', 'unknown')!r}; expected 'redact' or 'block')"
        )
    for reason in report.get("blocking_reasons") or ():
        violations.append(f"Execution plan blocked: {reason}")

    return {"valid": len(violations) == 0, "violations": violations}
