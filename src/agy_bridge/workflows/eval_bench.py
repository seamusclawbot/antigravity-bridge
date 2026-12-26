"""Two-tier empirical model and team benchmarking (UC18), Harbor export & OTel ingest.

Zero runtime dependencies (Python 3.10+ stdlib only). Separates Tier 1 transport
qualification from Tier 2 empirical cost-per-successful-task evaluation, preserves
honest pricing (never coercing unknown/trial/subscription costs to ``$0.00``),
guards NVIDIA NIM against high-concurrency benchmark loops, and provides sanitized
Cloud Harbor JSON export and OpenTelemetry span ingestion.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import stat
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

try:
    import fcntl as _fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    _fcntl = None

from agy_bridge.attestation.evidence import redact_secrets
from agy_bridge.core.config import CACHE_DIR, _append_private_line
from agy_bridge.core.fs_safe import safe_atomic_write_text
from agy_bridge.core.privacy import scan_text_for_secrets
from agy_bridge.core.providers import get_provider
from agy_bridge.core.trust import classify_route_trust
from agy_bridge.peers.local import NIM_MAX_RPM

EVAL_SCHEMA_VERSION = 1
HARBOR_SPEC_VERSION = "1.0"
GCS_HARBOR_DISCLOSURE_NOTICE = (
    "Cloud Harbor exports evaluation trajectories, prompts, and logs to "
    "Google Cloud Storage (GCS). Export only sanitized/public tasks and fixtures."
)
VALID_SANDBOX_MODES: tuple[str, ...] = (
    "disposable_tempdir",
    "worktree_only",
    "external_harbor",
)
VALID_PROMPT_PROFILES: tuple[str, ...] = ("full", "lightweight")
EVAL_HISTORY_PATH: Path = CACHE_DIR / "eval_history.jsonl"
MAX_EVAL_INPUT_BYTES = 8 * 1024 * 1024  # 8 MiB safety cap

_NON_AGENTIC_TASK_CLASSES = frozenset({"chat_only", "completion", "text"})
_STRUCTURED_TASK_CLASSES = frozenset({"agentic", "structured", "json", "extraction"})

_ALLOWED_HISTORY_FIELDS = frozenset({
    "timestamp_utc",
    "candidate_id",
    "model_id",
    "team_id",
    "provider",
    "peer",
    "task_class",
    "passed_tasks",
    "total_tasks",
    "pass_rate",
    "cost_per_successful_task_usd",
    "total_measured_cost_usd",
    "pricing_status",
    "pricing_incomplete",
    "ttft_ms_p50",
    "duration_ms_avg",
    "prompt_profile",
    "sandbox_mode",
    "non_equivalent_comparison",
    "trust",
    "prototyping_only",
    "max_rpm",
    "source",
})


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _finite_nonneg_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num) or num < 0.0:
        return None
    return num


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 4)
    idx = (pct / 100.0) * (len(ordered) - 1)
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return round(ordered[lo], 4)
    frac = idx - lo
    return round(ordered[lo] * (1.0 - frac) + ordered[hi] * frac, 4)


def _is_nim(provider: str, peer: str) -> bool:
    p = (provider or "").strip().lower()
    pr = (peer or "").strip().lower()
    return p == "nim" or pr == "nim"


def _resolve_provider_defaults(candidate: dict[str, Any]) -> tuple[str, str, str, str, str]:
    """Return (provider_id, peer, trust_tier, transport_class, pricing_status)."""
    raw_provider = str(candidate.get("provider") or "").strip().lower()
    raw_peer = str(candidate.get("peer") or "").strip().lower()
    desc = get_provider(raw_provider) or get_provider(raw_peer)

    provider_id = raw_provider or (desc.provider_id if desc else (raw_peer or "unknown"))
    peer = raw_peer or (desc.peer if desc else provider_id)

    explicit_transport = str(candidate.get("transport_class") or "").strip().lower()
    if explicit_transport in ("loopback", "lan", "remote_https"):
        transport_class = explicit_transport
    elif desc is not None and desc.kind == "local":
        transport_class = "loopback"
    else:
        transport_class = "remote_https"

    explicit_trust = str(candidate.get("trust_tier") or "").strip().lower()
    if explicit_trust in ("tee", "local", "external", "unknown"):
        trust_tier = explicit_trust
    elif desc is not None and desc.kind == "local":
        trust_tier = "local"
    elif (provider_id == "nearai" or peer == "nearai") and bool(candidate.get("tee_eligible", False)):
        trust_tier = "tee"
    elif _is_nim(provider_id, peer):
        trust_tier = "external"
    elif desc is not None and desc.kind == "cloud":
        trust_tier = "external"
    else:
        trust_tier = "unknown"

    explicit_pricing = str(candidate.get("pricing_status") or "").strip().lower()
    if _is_nim(provider_id, peer):
        pricing_status = "unknown_rate_limited_trial"
    elif explicit_pricing:
        pricing_status = explicit_pricing
    elif desc is not None and desc.pricing_source == "free_local":
        pricing_status = "free_local"
    elif desc is not None and desc.pricing_source == "catalog":
        if (
            _finite_nonneg_float(candidate.get("prompt_price")) is not None
            and _finite_nonneg_float(candidate.get("completion_price")) is not None
        ) or _finite_nonneg_float(candidate.get("cost_usd")) is not None:
            pricing_status = "catalog"
        else:
            pricing_status = "catalog"
    elif desc is not None:
        pricing_status = desc.pricing_source
    else:
        pricing_status = "unknown"

    return provider_id, peer, trust_tier, transport_class, pricing_status


def _classify_candidate_trust(candidate: dict[str, Any], trust_tier: str, transport_class: str) -> dict[str, str]:
    data_policy = "confidential" if trust_tier == "tee" else "sanitized"
    descriptor = classify_route_trust(
        trust_tier=trust_tier,
        transport_class=transport_class,
        e2ee=bool(candidate.get("e2ee", False)),
        attestation_state="unchecked",
        data_policy=data_policy,
        routing="selected",
    )
    return descriptor.to_dict()


# ---------------------------------------------------------------------------
# Tier 1 — Transport & capability qualification
# ---------------------------------------------------------------------------

def qualify_candidates(
    candidates: list[dict[str, Any]],
    *,
    task_class: str = "agentic",
    min_context: int = 4096,
    probe_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    offline: bool = False,
) -> list[dict[str, Any]]:
    """Qualify candidates for transport/agent capabilities before empirical evals."""
    eff_task_class = (task_class or "agentic").strip().lower()
    results: list[dict[str, Any]] = []

    for raw in candidates or ():
        if not isinstance(raw, dict):
            continue
        cand = dict(raw)
        if probe_fn is not None and not offline:
            probe_data = probe_fn(cand)
            if isinstance(probe_data, dict):
                cand.update(probe_data)

        model_id = str(cand.get("model_id") or "").strip()
        if not model_id:
            raise ValueError("Candidate is missing required non-empty 'model_id'")

        provider_id, peer, trust_tier, transport_class, pricing_status = _resolve_provider_defaults(cand)
        trust = _classify_candidate_trust(cand, trust_tier, transport_class)
        is_nim_cand = _is_nim(provider_id, peer)
        prototyping_only = bool(cand.get("prototyping_only", False) or is_nim_cand)
        max_rpm: int | None = NIM_MAX_RPM if is_nim_cand else (
            int(cand["max_rpm"]) if isinstance(cand.get("max_rpm"), int) and not isinstance(cand.get("max_rpm"), bool) else None
        )

        tool_calling_ok = cand.get("tool_calling_ok")
        structured_json_ok = cand.get("structured_json_ok")
        streaming_ok = cand.get("streaming_ok")
        ctx_raw = cand.get("context_window")
        context_window = int(ctx_raw) if isinstance(ctx_raw, int) and not isinstance(ctx_raw, bool) else None
        ttft_ms = _finite_nonneg_float(cand.get("ttft_ms"))

        exclusion_reasons: list[str] = []
        if eff_task_class not in _NON_AGENTIC_TASK_CLASSES and tool_calling_ok is False:
            exclusion_reasons.append("tool_calling_unsupported")
        if eff_task_class in _STRUCTURED_TASK_CLASSES and structured_json_ok is False:
            exclusion_reasons.append("structured_json_unsupported")
        if context_window is not None and context_window < int(min_context):
            exclusion_reasons.append(f"context_window_below_minimum:{context_window}<{int(min_context)}")

        results.append({
            "model_id": model_id,
            "provider": provider_id,
            "peer": peer,
            "trust": trust,
            "tool_calling_ok": tool_calling_ok,
            "structured_json_ok": structured_json_ok,
            "streaming_ok": streaming_ok,
            "context_window": context_window,
            "ttft_ms": ttft_ms,
            "pricing_status": pricing_status,
            "eligible": len(exclusion_reasons) == 0,
            "exclusion_reasons": exclusion_reasons,
            "prototyping_only": prototyping_only,
            "max_rpm": max_rpm,
            "task_class": eff_task_class,
        })
    return results


# ---------------------------------------------------------------------------
# Tier 2 — Cost-per-successful-task & empirical evaluation
# ---------------------------------------------------------------------------

def _hop_measured_cost(hop: dict[str, Any]) -> tuple[float | None, str]:
    """Return ``(cost_usd_or_none, normalized_pricing_status)`` without coercing unknown to 0."""
    provider_id, peer, _trust_tier, _transport_class, pricing_status = _resolve_provider_defaults(hop)
    if _is_nim(provider_id, peer):
        return None, "unknown_rate_limited_trial"
    if pricing_status == "free_local" or peer == "local":
        return 0.0, "free_local"
    if pricing_status == "catalog":
        direct_cost = _finite_nonneg_float(hop.get("cost_usd"))
        if direct_cost is not None:
            return direct_cost, "catalog"
        p_price = _finite_nonneg_float(hop.get("prompt_price"))
        c_price = _finite_nonneg_float(hop.get("completion_price"))
        in_tok = _finite_nonneg_float(hop.get("input_tokens"))
        out_tok = _finite_nonneg_float(hop.get("output_tokens"))
        if p_price is not None and c_price is not None and in_tok is not None and out_tok is not None:
            return (in_tok * p_price) + (out_tok * c_price), "catalog"
        return None, "unknown"
    if pricing_status == "unknown_rate_limited_trial":
        return None, "unknown_rate_limited_trial"
    return None, "unknown"


def compute_cost_per_successful_task(
    *,
    passed_tasks: int,
    total_tasks: int,
    hops: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compute honest cost per successfully completed task.

    Never coerces unknown, trial, or subscription pricing to ``$0.00``.
    """
    passed = max(0, int(passed_tasks))
    total = max(0, int(total_tasks))
    measured_total = 0.0
    pricing_incomplete = False
    statuses: set[str] = set()

    if not hops:
        return {
            "passed_tasks": passed,
            "total_tasks": total,
            "total_measured_cost_usd": None,
            "cost_per_successful_task_usd": None,
            "pricing_status": "unknown",
            "pricing_incomplete": True,
        }

    for hop in hops:
        if not isinstance(hop, dict):
            pricing_incomplete = True
            statuses.add("unknown")
            continue
        cost, st = _hop_measured_cost(hop)
        statuses.add(st)
        if cost is None:
            pricing_incomplete = True
        else:
            measured_total += cost

    if "unknown_rate_limited_trial" in statuses:
        agg_status = "unknown_rate_limited_trial"
    elif pricing_incomplete or "unknown" in statuses:
        agg_status = "unknown"
        pricing_incomplete = True
    elif statuses == {"free_local"}:
        agg_status = "free_local"
    elif statuses == {"catalog", "free_local"}:
        agg_status = "mixed_catalog_and_free_local"
    elif statuses == {"catalog"}:
        agg_status = "catalog"
    else:
        agg_status = "unknown"
        pricing_incomplete = True

    total_out = round(measured_total, 8) if not pricing_incomplete else None
    if passed > 0 and not pricing_incomplete:
        cost_per_ok: float | None = round(measured_total / passed, 8)
    else:
        cost_per_ok = None

    return {
        "passed_tasks": passed,
        "total_tasks": total,
        "total_measured_cost_usd": total_out,
        "cost_per_successful_task_usd": cost_per_ok,
        "pricing_status": agg_status,
        "pricing_incomplete": pricing_incomplete,
    }


def _validate_sandbox_mode(sandbox_mode: str | None) -> str:
    mode = str(sandbox_mode or "").strip().lower()
    if mode not in VALID_SANDBOX_MODES:
        raise ValueError(
            f"Invalid sandbox_mode {sandbox_mode!r}: must be one of {', '.join(VALID_SANDBOX_MODES)}"
        )
    return mode


def _candidate_uses_nim(candidate: dict[str, Any]) -> bool:
    provider_id, peer, _t, _tr, _p = _resolve_provider_defaults(candidate)
    if _is_nim(provider_id, peer):
        return True
    roles = candidate.get("roles")
    if isinstance(roles, dict):
        for role_spec in roles.values():
            if isinstance(role_spec, dict):
                rp, rpeer, _rt, _rtr, _rpr = _resolve_provider_defaults(role_spec)
                if _is_nim(rp, rpeer):
                    return True
    return False


def _ranking_sort_key(item: dict[str, Any]) -> tuple[Any, ...]:
    pass_rate = float(item.get("pass_rate") or 0.0)
    cost = _finite_nonneg_float(item.get("cost_per_successful_task_usd"))
    ttft = _finite_nonneg_float(item.get("ttft_ms_p50"))
    cid = str(item.get("candidate_id") or item.get("team_id") or item.get("model_id") or "")
    return (
        -pass_rate,
        (cost is None, cost if cost is not None else float("inf")),
        (ttft is None, ttft if ttft is not None else float("inf")),
        cid,
    )


def _worst_trust(trusts: list[dict[str, str]]) -> dict[str, str]:
    """Return the most conservative trust descriptor across team roles."""
    if not trusts:
        return classify_route_trust(trust_tier="unknown", transport_class="remote_https").to_dict()
    rank = {"external": 0, "unknown": 1, "lan": 2, "local": 3, "provider_tee": 4}
    return min(trusts, key=lambda t: rank.get(t.get("execution_location", "unknown"), 1))


def run_empirical_eval(
    *,
    candidates: list[dict[str, Any]],
    tasks: list[dict[str, Any]],
    sandbox_mode: str | None = None,
    task_class: str = "agentic",
    max_workers: int = 1,
    executor: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Evaluate single models or multi-model teams on ``tasks`` with sandbox & NIM guards."""
    base_sandbox = _validate_sandbox_mode(sandbox_mode)
    if isinstance(max_workers, bool) or not isinstance(max_workers, int) or max_workers < 1:
        raise ValueError("max_workers must be a positive integer")
    if not candidates:
        raise ValueError("candidates must contain at least one model or team definition")
    if not tasks:
        raise ValueError("tasks must contain at least one evaluation task")

    nim_present = any(_candidate_uses_nim(c) for c in candidates if isinstance(c, dict))
    if nim_present and max_workers > 1:
        raise ValueError(
            f"Refusing concurrent benchmark loop (max_workers={max_workers}) against NVIDIA NIM; "
            f"set max_workers=1 to respect NIM_MAX_RPM={NIM_MAX_RPM}."
        )
    pacing_metadata: dict[str, Any] = (
        {
            "nim_guarded": True,
            "max_workers": 1,
            "max_rpm": NIM_MAX_RPM,
            "min_interval_s": round(60.0 / NIM_MAX_RPM, 3),
        }
        if nim_present
        else {"nim_guarded": False, "max_workers": max_workers}
    )

    eff_task_class = (task_class or "agentic").strip().lower()
    evaluated: list[dict[str, Any]] = []
    seen_profiles: set[str] = set()
    seen_sandboxes: set[str] = set()

    for raw_cand in candidates:
        if not isinstance(raw_cand, dict):
            raise ValueError("Each candidate entry must be a dict")
        cand = dict(raw_cand)
        eff_sandbox = _validate_sandbox_mode(cand.get("sandbox_mode") or base_sandbox)
        prompt_profile = str(cand.get("prompt_profile") or "full").strip().lower()
        seen_profiles.add(prompt_profile)
        seen_sandboxes.add(eff_sandbox)

        is_team = isinstance(cand.get("roles"), dict) and bool(cand.get("team_id"))
        if is_team:
            candidate_id = str(cand["team_id"]).strip()
            team_id: str | None = candidate_id
            model_id = candidate_id
            roles_map: dict[str, dict[str, Any]] = {
                str(r): dict(spec)
                for r, spec in cand["roles"].items()
                if isinstance(spec, dict)
            }
            role_trusts: list[dict[str, str]] = []
            for spec in roles_map.values():
                _rp, _rpeer, rtier, rtr, _rpr = _resolve_provider_defaults(spec)
                role_trusts.append(_classify_candidate_trust(spec, rtier, rtr))
            trust = _worst_trust(role_trusts)
            provider_id = "team"
            peer = "team"
        else:
            model_id = str(cand.get("model_id") or "").strip()
            if not model_id:
                raise ValueError("Single-model candidate requires non-empty 'model_id'")
            candidate_id = str(cand.get("candidate_id") or model_id).strip()
            team_id = None
            roles_map = {}
            provider_id, peer, ttier, ttr, _tpr = _resolve_provider_defaults(cand)
            trust = _classify_candidate_trust(cand, ttier, ttr)

        is_nim_cand = _candidate_uses_nim(cand)
        prototyping_only = bool(cand.get("prototyping_only", False) or is_nim_cand)
        max_rpm: int | None = NIM_MAX_RPM if is_nim_cand else None

        pre_recorded = cand.get("task_results")
        if executor is None and not isinstance(pre_recorded, list):
            raise ValueError(
                f"Candidate {candidate_id!r} has no embedded 'task_results' and no executor was provided"
            )
        pre_by_id: dict[str, dict[str, Any]] = {}
        if isinstance(pre_recorded, list):
            for idx, entry in enumerate(pre_recorded):
                if isinstance(entry, dict):
                    tid = str(entry.get("task_id") or idx)
                    pre_by_id[tid] = entry

        all_hops: list[dict[str, Any]] = []
        role_breakdown: dict[str, dict[str, Any]] = {}
        ttfts: list[float] = []
        durations: list[float] = []
        total_in_tokens = 0
        total_out_tokens = 0
        passed_tasks = 0

        for idx, task in enumerate(tasks):
            tid = str(task.get("id") or task.get("task_id") or idx)
            if executor is not None:
                outcome = executor(candidate=cand, task=task, sandbox_mode=eff_sandbox)
            else:
                outcome = pre_by_id.get(tid)
                if outcome is None:
                    raise ValueError(
                        f"Missing pre-recorded result for task {tid!r} on candidate {candidate_id!r}"
                    )

            passed = bool(outcome.get("passed", False))
            if passed:
                passed_tasks += 1
            ttft_val = _finite_nonneg_float(outcome.get("ttft_ms"))
            if ttft_val is not None:
                ttfts.append(ttft_val)
            dur_val = _finite_nonneg_float(outcome.get("duration_ms"))
            if dur_val is not None:
                durations.append(dur_val)

            raw_hops = outcome.get("hops")
            if isinstance(raw_hops, list) and raw_hops:
                hop_list = [h for h in raw_hops if isinstance(h, dict)]
            else:
                hop_list = [{
                    "role": outcome.get("role") or ("default" if not is_team else "team"),
                    "model_id": outcome.get("model_id") or model_id,
                    "provider": outcome.get("provider") or provider_id,
                    "peer": outcome.get("peer") or peer,
                    "input_tokens": outcome.get("input_tokens", 0),
                    "output_tokens": outcome.get("output_tokens", 0),
                    "cost_usd": outcome.get("cost_usd"),
                    "prompt_price": outcome.get("prompt_price", cand.get("prompt_price")),
                    "completion_price": outcome.get("completion_price", cand.get("completion_price")),
                    "pricing_status": outcome.get("pricing_status", cand.get("pricing_status")),
                }]

            for hop in hop_list:
                role_name = str(hop.get("role") or "default").strip()
                role_spec = roles_map.get(role_name, {})
                merged_hop = {
                    **role_spec,
                    **hop,
                }
                if not is_team and "provider" not in hop:
                    merged_hop["provider"] = provider_id
                if not is_team and "peer" not in hop:
                    merged_hop["peer"] = peer
                if not is_team and "pricing_status" not in hop and cand.get("pricing_status"):
                    merged_hop["pricing_status"] = cand["pricing_status"]

                h_in = int(_finite_nonneg_float(merged_hop.get("input_tokens")) or 0)
                h_out = int(_finite_nonneg_float(merged_hop.get("output_tokens")) or 0)
                total_in_tokens += h_in
                total_out_tokens += h_out
                all_hops.append(merged_hop)

                h_cost, h_status = _hop_measured_cost(merged_hop)
                hp, hpeer, _ht, _htr, _hpst = _resolve_provider_defaults(merged_hop)
                if role_name not in role_breakdown:
                    role_breakdown[role_name] = {
                        "model_id": str(merged_hop.get("model_id") or role_spec.get("model_id") or model_id),
                        "provider": hp,
                        "peer": hpeer,
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "cost_usd": 0.0,
                        "pricing_status": h_status,
                        "pricing_incomplete": False,
                        "calls": 0,
                    }
                rb = role_breakdown[role_name]
                rb["input_tokens"] += h_in
                rb["output_tokens"] += h_out
                rb["calls"] += 1
                if h_cost is None:
                    rb["pricing_incomplete"] = True
                    rb["cost_usd"] = None
                    if h_status == "unknown_rate_limited_trial" or rb["pricing_status"] != "unknown_rate_limited_trial":
                        rb["pricing_status"] = h_status
                elif not rb["pricing_incomplete"] and rb["cost_usd"] is not None:
                    rb["cost_usd"] = round(float(rb["cost_usd"]) + h_cost, 8)

        total_tasks = len(tasks)
        cost_summary = compute_cost_per_successful_task(
            passed_tasks=passed_tasks,
            total_tasks=total_tasks,
            hops=all_hops,
        )

        evaluated.append({
            "candidate_id": candidate_id,
            "model_id": model_id,
            "team_id": team_id,
            "provider": provider_id,
            "peer": peer,
            "task_class": eff_task_class,
            "passed_tasks": passed_tasks,
            "total_tasks": total_tasks,
            "pass_rate": round(passed_tasks / total_tasks, 4),
            "cost_per_successful_task_usd": cost_summary["cost_per_successful_task_usd"],
            "total_measured_cost_usd": cost_summary["total_measured_cost_usd"],
            "pricing_status": cost_summary["pricing_status"],
            "pricing_incomplete": cost_summary["pricing_incomplete"],
            "input_tokens": total_in_tokens,
            "output_tokens": total_out_tokens,
            "ttft_ms_p50": _percentile(ttfts, 50.0),
            "duration_ms_avg": round(sum(durations) / len(durations), 2) if durations else None,
            "prompt_profile": prompt_profile,
            "sandbox_mode": eff_sandbox,
            "trust": trust,
            "prototyping_only": prototyping_only,
            "max_rpm": max_rpm,
            "role_breakdown": role_breakdown if is_team else {},
        })

    non_equivalence_reasons: list[str] = []
    if len(seen_profiles) > 1:
        non_equivalence_reasons.append(
            f"prompt_profile_mismatch:{','.join(sorted(seen_profiles))}"
        )
    if len(seen_sandboxes) > 1:
        non_equivalence_reasons.append(
            f"sandbox_mode_mismatch:{','.join(sorted(seen_sandboxes))}"
        )
    non_equivalent = len(non_equivalence_reasons) > 0
    for row in evaluated:
        row["non_equivalent_comparison"] = non_equivalent

    ranked = sorted(evaluated, key=_ranking_sort_key)
    return {
        "schema_version": EVAL_SCHEMA_VERSION,
        "generated_at_utc": _utc_now_iso(),
        "task_class": eff_task_class,
        "sandbox_mode": base_sandbox,
        "pacing": pacing_metadata,
        "non_equivalent_comparison": non_equivalent,
        "non_equivalence_reasons": non_equivalence_reasons,
        "results": ranked,
    }


# ---------------------------------------------------------------------------
# Cloud Harbor Export (secret-gated + GCS disclosure)
# ---------------------------------------------------------------------------

def _iter_strings(obj: Any):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _iter_strings(v)
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            yield from _iter_strings(item)


def export_harbor_bundle(tasks: list[dict[str, Any]], out_path: Path | str) -> dict[str, Any]:
    """Export sanitized evaluation tasks into a Cloud Harbor JSON bundle (mode 0600)."""
    if not isinstance(tasks, list) or not tasks:
        raise ValueError("tasks must be a non-empty list of task objects")

    for idx, task in enumerate(tasks):
        if not isinstance(task, dict):
            raise ValueError(f"Task at index {idx} must be a dict")
        tid = str(task.get("id") or task.get("task_id") or idx)
        found_kinds: set[str] = set()
        for text in _iter_strings(task):
            for hit in scan_text_for_secrets(text):
                found_kinds.add(str(hit.get("kind") or "secret"))
        if found_kinds:
            raise ValueError(
                f"Refusing Harbor export: detected secret(s) ({', '.join(sorted(found_kinds))}) "
                f"in task {tid!r}."
            )

    bundle = {
        "harbor_spec_version": HARBOR_SPEC_VERSION,
        "exported_at_utc": _utc_now_iso(),
        "gcs_disclosure_notice": GCS_HARBOR_DISCLOSURE_NOTICE,
        "task_count": len(tasks),
        "tasks": tasks,
    }
    serialized = json.dumps(bundle, indent=2) + "\n"
    dest = safe_atomic_write_text(Path(out_path), serialized, mode=0o600, overwrite=True)
    digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    return {
        "out_path": str(dest),
        "harbor_spec_version": HARBOR_SPEC_VERSION,
        "task_count": len(tasks),
        "gcs_disclosure_notice": GCS_HARBOR_DISCLOSURE_NOTICE,
        "sha256": digest,
    }


# ---------------------------------------------------------------------------
# OpenTelemetry JSON Trace Ingestion
# ---------------------------------------------------------------------------

def _read_safe_json_file(path: Path | str) -> Any:
    target = Path(path).expanduser()
    try:
        st = os.lstat(target)
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"Input file not found: {target}") from exc
    if stat.S_ISLNK(st.st_mode):
        raise ValueError(f"Refusing to read symlinked file: {target}")
    if not stat.S_ISREG(st.st_mode):
        raise ValueError(f"Input path is not a regular file: {target}")
    if st.st_size > MAX_EVAL_INPUT_BYTES:
        raise ValueError(f"Input file exceeds {MAX_EVAL_INPUT_BYTES}-byte limit: {target}")
    return json.loads(target.read_text(encoding="utf-8"))


def _unpack_otel_attrs(raw_attrs: Any) -> dict[str, Any]:
    if isinstance(raw_attrs, dict):
        return dict(raw_attrs)
    out: dict[str, Any] = {}
    if isinstance(raw_attrs, list):
        for entry in raw_attrs:
            if not isinstance(entry, dict):
                continue
            key = entry.get("key")
            val_obj = entry.get("value")
            if not isinstance(key, str) or not isinstance(val_obj, dict):
                continue
            if "stringValue" in val_obj:
                out[key] = val_obj["stringValue"]
            elif "intValue" in val_obj:
                try:
                    out[key] = int(val_obj["intValue"])
                except (TypeError, ValueError):
                    out[key] = val_obj["intValue"]
            elif "doubleValue" in val_obj:
                out[key] = float(val_obj["doubleValue"])
            elif "boolValue" in val_obj:
                out[key] = bool(val_obj["boolValue"])
    return out


def _extract_spans(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [s for s in payload if isinstance(s, dict)]
    if not isinstance(payload, dict):
        raise ValueError("OTel trace payload must be a JSON object or list of spans")
    if isinstance(payload.get("spans"), list):
        return [s for s in payload["spans"] if isinstance(s, dict)]
    spans: list[dict[str, Any]] = []
    for rs in payload.get("resourceSpans") or []:
        if not isinstance(rs, dict):
            continue
        for ss in rs.get("scopeSpans") or rs.get("instrumentationLibrarySpans") or []:
            if not isinstance(ss, dict):
                continue
            for sp in ss.get("spans") or []:
                if isinstance(sp, dict):
                    spans.append(sp)
    return spans


def ingest_otel_eval_trace(trace_path_or_data: Path | str | dict[str, Any] | list[Any]) -> list[dict[str, Any]]:
    """Parse OTel JSON spans into canonical ranked ``EvalCandidateResult`` entries."""
    if isinstance(trace_path_or_data, (Path, str)):
        payload = _read_safe_json_file(trace_path_or_data)
    else:
        payload = trace_path_or_data

    spans = _extract_spans(payload)
    if not spans:
        return []

    grouped: dict[str, dict[str, Any]] = {}
    for sp in spans:
        attrs = _unpack_otel_attrs(sp.get("attributes"))
        model_id = str(attrs.get("gen_ai.request.model") or attrs.get("model_id") or "").strip()
        if not model_id:
            continue
        team_id_raw = attrs.get("agy.team_id")
        team_id = str(team_id_raw).strip() if team_id_raw else None
        raw_provider = str(
            attrs.get("agy.provider")
            or attrs.get("gen_ai.system")
            or ""
        ).strip().lower()
        raw_peer = str(attrs.get("agy.peer") or "").strip().lower()
        provider_id, peer, ttier, ttr, pricing_status = _resolve_provider_defaults({
            "provider": raw_provider,
            "peer": raw_peer,
            "pricing_status": attrs.get("agy.pricing_status"),
            "tee_eligible": bool(attrs.get("agy.tee_eligible", False)),
        })

        key = f"team:{team_id}" if team_id else f"{provider_id}:{model_id}"
        in_tok = int(_finite_nonneg_float(attrs.get("gen_ai.usage.input_tokens")) or 0)
        out_tok = int(_finite_nonneg_float(attrs.get("gen_ai.usage.output_tokens")) or 0)
        passed = bool(attrs.get("agy.task.passed", False))
        ttft_ms = _finite_nonneg_float(attrs.get("agy.ttft_ms"))

        dur_ms = _finite_nonneg_float(attrs.get("duration_ms"))
        if dur_ms is None:
            start_ns = _finite_nonneg_float(sp.get("startTimeUnixNano"))
            end_ns = _finite_nonneg_float(sp.get("endTimeUnixNano"))
            if start_ns is not None and end_ns is not None and end_ns >= start_ns:
                dur_ms = round((end_ns - start_ns) / 1_000_000.0, 2)

        cost_val = _finite_nonneg_float(attrs.get("agy.cost_usd"))
        eff_pricing_status = str(attrs.get("agy.pricing_status") or pricing_status).strip().lower()
        if _is_nim(provider_id, peer):
            eff_pricing_status = "unknown_rate_limited_trial"
            cost_val = None
        elif eff_pricing_status == "catalog" and cost_val is None:
            eff_pricing_status = "unknown"

        if key not in grouped:
            trust = _classify_candidate_trust(
                {"tee_eligible": bool(attrs.get("agy.tee_eligible", False))},
                ttier,
                ttr,
            )
            grouped[key] = {
                "candidate_id": team_id or model_id,
                "model_id": team_id or model_id,
                "team_id": team_id,
                "provider": "team" if team_id else provider_id,
                "peer": "team" if team_id else peer,
                "task_class": str(attrs.get("agy.task.class") or "agentic").strip().lower(),
                "prompt_profile": str(attrs.get("agy.prompt_profile") or "full").strip().lower(),
                "sandbox_mode": str(attrs.get("agy.sandbox_mode") or "external_harbor").strip().lower(),
                "trust": trust,
                "prototyping_only": _is_nim(provider_id, peer),
                "max_rpm": NIM_MAX_RPM if _is_nim(provider_id, peer) else None,
                "passed_tasks": 0,
                "total_tasks": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "ttfts": [],
                "durations": [],
                "hops": [],
            }
        bucket = grouped[key]
        bucket["total_tasks"] += 1
        if passed:
            bucket["passed_tasks"] += 1
        bucket["input_tokens"] += in_tok
        bucket["output_tokens"] += out_tok
        if ttft_ms is not None:
            bucket["ttfts"].append(ttft_ms)
        if dur_ms is not None:
            bucket["durations"].append(dur_ms)
        if _is_nim(provider_id, peer):
            bucket["prototyping_only"] = True
            bucket["max_rpm"] = NIM_MAX_RPM
        bucket["hops"].append({
            "role": str(attrs.get("agy.role") or "default"),
            "model_id": model_id,
            "provider": provider_id,
            "peer": peer,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "cost_usd": cost_val,
            "pricing_status": eff_pricing_status,
        })

    results: list[dict[str, Any]] = []
    for bucket in grouped.values():
        cost_summary = compute_cost_per_successful_task(
            passed_tasks=bucket["passed_tasks"],
            total_tasks=bucket["total_tasks"],
            hops=bucket["hops"],
        )
        durations = bucket["durations"]
        results.append({
            "candidate_id": bucket["candidate_id"],
            "model_id": bucket["model_id"],
            "team_id": bucket["team_id"],
            "provider": bucket["provider"],
            "peer": bucket["peer"],
            "task_class": bucket["task_class"],
            "passed_tasks": bucket["passed_tasks"],
            "total_tasks": bucket["total_tasks"],
            "pass_rate": round(bucket["passed_tasks"] / bucket["total_tasks"], 4),
            "cost_per_successful_task_usd": cost_summary["cost_per_successful_task_usd"],
            "total_measured_cost_usd": cost_summary["total_measured_cost_usd"],
            "pricing_status": cost_summary["pricing_status"],
            "pricing_incomplete": cost_summary["pricing_incomplete"],
            "input_tokens": bucket["input_tokens"],
            "output_tokens": bucket["output_tokens"],
            "ttft_ms_p50": _percentile(bucket["ttfts"], 50.0),
            "duration_ms_avg": round(sum(durations) / len(durations), 2) if durations else None,
            "prompt_profile": bucket["prompt_profile"],
            "sandbox_mode": bucket["sandbox_mode"],
            "non_equivalent_comparison": False,
            "trust": bucket["trust"],
            "prototyping_only": bucket["prototyping_only"],
            "max_rpm": bucket["max_rpm"],
            "source": "otel_ingest",
        })

    return sorted(results, key=_ranking_sort_key)


# ---------------------------------------------------------------------------
# User-controlled local eval history (0600, flock-locked, symlink-safe)
# ---------------------------------------------------------------------------

@contextmanager
def _eval_history_lock(path: Path):
    lock_path = path.with_name(path.name + ".lock")
    lock_path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(str(lock_path), flags, 0o600)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f"Refusing to lock non-regular file: {lock_path}")
        try:
            os.fchmod(fd, 0o600)
        except OSError:
            pass
        if _fcntl is not None:
            _fcntl.flock(fd, _fcntl.LOCK_EX)
        try:
            yield
        finally:
            if _fcntl is not None:
                try:
                    _fcntl.flock(fd, _fcntl.LOCK_UN)
                except OSError:
                    pass
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def _sanitize_history_record(record: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(record, dict):
        raise ValueError("Eval history record must be a dict")
    clean = {k: record[k] for k in _ALLOWED_HISTORY_FIELDS if k in record}
    clean.setdefault("timestamp_utc", _utc_now_iso())
    clean.setdefault("source", "eval_bench")
    provider = str(clean.get("provider") or "").strip().lower()
    peer = str(clean.get("peer") or "").strip().lower()
    if _is_nim(provider, peer):
        clean["prototyping_only"] = True
        clean["max_rpm"] = NIM_MAX_RPM
        clean["pricing_status"] = "unknown_rate_limited_trial"
        clean["cost_per_successful_task_usd"] = None
        clean["total_measured_cost_usd"] = None
        clean["pricing_incomplete"] = True
    return clean


def append_eval_history(
    record: dict[str, Any],
    *,
    history_path: Path | None = None,
) -> dict[str, Any]:
    """Append one sanitized summary eval record to ``eval_history.jsonl`` (0600, locked)."""
    target = Path(history_path).expanduser() if history_path is not None else EVAL_HISTORY_PATH
    try:
        st = os.lstat(target)
    except FileNotFoundError:
        st = None
    if st is not None and (stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode)):
        raise ValueError(f"Refusing to append to symlink or non-regular eval history: {target}")

    clean = _sanitize_history_record(record)
    line = json.dumps(clean, separators=(",", ":"))
    hits = scan_text_for_secrets(line)
    if hits:
        kinds = sorted({str(h.get("kind") or "secret") for h in hits})
        raise ValueError(f"Refusing to store secret(s) ({', '.join(kinds)}) in eval history")

    with _eval_history_lock(target):
        _append_private_line(target, line + "\n")
    return clean


def load_eval_history(*, history_path: Path | None = None) -> list[dict[str, Any]]:
    """Load sanitized eval summary entries from ``eval_history.jsonl`` (symlink-safe)."""
    target = Path(history_path).expanduser() if history_path is not None else EVAL_HISTORY_PATH
    try:
        st = os.lstat(target)
    except FileNotFoundError:
        return []
    if stat.S_ISLNK(st.st_mode):
        raise ValueError(f"Refusing to read symlinked eval history: {target}")
    if not stat.S_ISREG(st.st_mode):
        raise ValueError(f"Eval history path is not a regular file: {target}")

    rows: list[dict[str, Any]] = []
    for raw_line in target.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    return rows


def rank_from_eval_history(
    *,
    task_class: str | None = None,
    tee_only: bool = False,
    exclude_prototyping: bool = True,
    history_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Rank recorded eval summaries by (pass_rate desc, cost_per_task asc None last, ttft asc)."""
    rows = load_eval_history(history_path=history_path)
    tc_filter = task_class.strip().lower() if isinstance(task_class, str) and task_class.strip() else None
    filtered: list[dict[str, Any]] = []
    for row in rows:
        if tc_filter and str(row.get("task_class") or "").strip().lower() != tc_filter:
            continue
        provider = str(row.get("provider") or "").strip().lower()
        peer = str(row.get("peer") or "").strip().lower()
        is_proto = bool(row.get("prototyping_only", False)) or _is_nim(provider, peer)
        if exclude_prototyping and is_proto:
            continue
        if tee_only:
            trust = row.get("trust") if isinstance(row.get("trust"), dict) else {}
            if trust.get("execution_location") != "provider_tee" or trust.get("eligibility") != "eligible":
                continue
        filtered.append(row)
    return sorted(filtered, key=_ranking_sort_key)


def purge_eval_history(*, history_path: Path | None = None) -> dict[str, Any]:
    """Safely delete ``eval_history.jsonl`` after symlink verification."""
    target = Path(history_path).expanduser() if history_path is not None else EVAL_HISTORY_PATH
    try:
        st = os.lstat(target)
    except FileNotFoundError:
        return {"status": "not_found", "path": str(target), "removed": False}
    if stat.S_ISLNK(st.st_mode):
        raise ValueError(f"Refusing to purge symlinked eval history: {target}")
    if not stat.S_ISREG(st.st_mode):
        raise ValueError(f"Refusing to purge non-regular eval history: {target}")

    with _eval_history_lock(target):
        try:
            target.unlink()
            removed = True
        except FileNotFoundError:
            removed = False
    return {
        "status": "purged" if removed else "not_found",
        "path": str(target),
        "removed": removed,
    }


# ---------------------------------------------------------------------------
# CLI Handler: `agy-bridge eval {qualify,run,rank,export-harbor,ingest-otel,history}`
# ---------------------------------------------------------------------------

def _load_json_or_jsonl(path: Path | str) -> list[dict[str, Any]]:
    target = Path(path).expanduser()
    try:
        st = os.lstat(target)
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"Input file not found: {target}") from exc
    if stat.S_ISLNK(st.st_mode):
        raise ValueError(f"Refusing to read symlinked file: {target}")
    if not stat.S_ISREG(st.st_mode):
        raise ValueError(f"Input path is not a regular file: {target}")
    if st.st_size > MAX_EVAL_INPUT_BYTES:
        raise ValueError(f"Input file exceeds {MAX_EVAL_INPUT_BYTES}-byte limit: {target}")

    raw = target.read_text(encoding="utf-8")
    if target.suffix.lower() == ".jsonl":
        items: list[dict[str, Any]] = []
        for lineno, line in enumerate(raw.splitlines(), start=1):
            s = line.strip()
            if not s:
                continue
            obj = json.loads(s)
            if not isinstance(obj, dict):
                raise ValueError(f"Line {lineno} in {target} must be a JSON object")
            items.append(obj)
        return items

    parsed = json.loads(raw)
    if isinstance(parsed, list):
        return [x for x in parsed if isinstance(x, dict)]
    if isinstance(parsed, dict):
        for key in ("candidates", "tasks", "items"):
            if isinstance(parsed.get(key), list):
                return [x for x in parsed[key] if isinstance(x, dict)]
        return [parsed]
    raise ValueError(f"Expected JSON object or array in {target}")


def _parse_candidates_arg(spec: str | None, *, offline: bool = False) -> list[dict[str, Any]]:
    if not spec or not spec.strip():
        if offline:
            return [
                {"provider": "nearai", "model_id": "deepseek-ai/DeepSeek-V4.1-Flash-1017", "tee_eligible": True, "tool_calling_ok": True, "structured_json_ok": True, "streaming_ok": True, "context_window": 1000000},
                {"provider": "ollama", "model_id": "qwen2.5-coder:7b", "tool_calling_ok": True, "structured_json_ok": True, "streaming_ok": True, "context_window": 32768},
                {"provider": "nim", "model_id": "meta/llama-3.1-70b-instruct", "tool_calling_ok": True, "structured_json_ok": True, "streaming_ok": True, "context_window": 131072},
            ]
        raise ValueError("--candidates is required (path to JSON/JSONL or comma-separated provider:model_id)")

    raw = spec.strip()
    cand_path = Path(raw).expanduser()
    if cand_path.exists() or raw.endswith((".json", ".jsonl")):
        return _load_json_or_jsonl(cand_path)

    out: list[dict[str, Any]] = []
    for token in raw.split(","):
        tok = token.strip()
        if not tok:
            continue
        if ":" in tok:
            prov, mid = tok.split(":", 1)
            out.append({"provider": prov.strip(), "model_id": mid.strip()})
        else:
            out.append({"provider": "unknown", "model_id": tok})
    return out


def cmd_eval(args) -> int:
    """CLI handler for ``agy-bridge eval {qualify,run,rank,export-harbor,ingest-otel,history}``."""
    subcmd = getattr(args, "eval_command", None)
    json_out = bool(getattr(args, "json_out", False))
    offline = bool(getattr(args, "offline", False))

    try:
        if subcmd == "qualify":
            cands = _parse_candidates_arg(getattr(args, "candidates", None), offline=offline)
            qualified = qualify_candidates(
                cands,
                task_class=str(getattr(args, "task_class", "agentic") or "agentic"),
                min_context=int(getattr(args, "min_context", 4096)),
                offline=offline,
            )
            if json_out:
                print(json.dumps({"task_class": str(getattr(args, "task_class", "agentic") or "agentic"), "offline": offline, "candidates": qualified}, indent=2))
            else:
                print(f"Tier 1 Qualification ({len(qualified)} candidate(s), offline={offline}):")
                for row in qualified:
                    state = "ELIGIBLE" if row["eligible"] else f"EXCLUDED ({', '.join(row['exclusion_reasons'])})"
                    proto = " [PROTOTYPING ONLY]" if row["prototyping_only"] else ""
                    print(f"  - {row['provider']}:{row['model_id']} | {state} | pricing={row['pricing_status']}{proto}")
            return 0

        if subcmd == "run":
            cands = _parse_candidates_arg(getattr(args, "candidates", None), offline=False)
            tasks_arg = getattr(args, "tasks", None)
            if not tasks_arg:
                raise ValueError("--tasks is required")
            tasks = _load_json_or_jsonl(tasks_arg)
            sandbox_mode = getattr(args, "sandbox_mode", None)
            report = run_empirical_eval(
                candidates=cands,
                tasks=tasks,
                sandbox_mode=sandbox_mode,
                task_class=str(getattr(args, "task_class", "agentic") or "agentic"),
                max_workers=int(getattr(args, "max_workers", 1)),
            )
            if bool(getattr(args, "record_history", False)):
                hist_arg = getattr(args, "history", None)
                hist_path = Path(hist_arg).expanduser() if hist_arg else None
                for row in report["results"]:
                    append_eval_history(row, history_path=hist_path)
            out_path = getattr(args, "out", None)
            if out_path:
                safe_atomic_write_text(Path(out_path), json.dumps(report, indent=2) + "\n", mode=0o600, overwrite=True)
            if json_out:
                print(json.dumps(report, indent=2))
            else:
                print(f"Tier 2 Empirical Eval (sandbox={report['sandbox_mode']}, non_equivalent={report['non_equivalent_comparison']}):")
                for row in report["results"]:
                    cost_str = (
                        f"${row['cost_per_successful_task_usd']:.6f}/ok"
                        if row["cost_per_successful_task_usd"] is not None
                        else f"incomplete ({row['pricing_status']})"
                    )
                    proto = " [PROTOTYPING]" if row["prototyping_only"] else ""
                    print(
                        f"  - {row['candidate_id']}: {row['passed_tasks']}/{row['total_tasks']} "
                        f"({row['pass_rate'] * 100:.1f}%) | cost={cost_str} | p50_ttft={row['ttft_ms_p50']}ms{proto}"
                    )
            return 0

        if subcmd == "rank":
            hist_arg = getattr(args, "history", None)
            hist_path = Path(hist_arg).expanduser() if hist_arg else None
            ranked = rank_from_eval_history(
                task_class=getattr(args, "task_class", None),
                tee_only=bool(getattr(args, "tee_only", False)),
                exclude_prototyping=not bool(getattr(args, "include_prototyping", False)),
                history_path=hist_path,
            )
            if json_out:
                print(json.dumps({"results": ranked, "count": len(ranked)}, indent=2))
            else:
                print(f"Eval History Ranking ({len(ranked)} entry/entries):")
                for row in ranked:
                    cost_str = (
                        f"${row['cost_per_successful_task_usd']:.6f}/ok"
                        if row.get("cost_per_successful_task_usd") is not None
                        else f"incomplete ({row.get('pricing_status', 'unknown')})"
                    )
                    print(
                        f"  - {row.get('candidate_id')}: pass_rate={row.get('pass_rate')} "
                        f"| cost={cost_str} | p50_ttft={row.get('ttft_ms_p50')}ms"
                    )
            return 0

        if subcmd == "export-harbor":
            tasks_arg = getattr(args, "tasks", None)
            out_arg = getattr(args, "out", None)
            if not tasks_arg or not out_arg:
                raise ValueError("--tasks and --out are required")
            tasks = _load_json_or_jsonl(tasks_arg)
            summary = export_harbor_bundle(tasks, out_arg)
            if json_out:
                print(json.dumps(summary, indent=2))
            else:
                print(f"Exported Harbor bundle ({summary['task_count']} tasks) -> {summary['out_path']}")
                print(f"  notice: {summary['gcs_disclosure_notice']}")
            return 0

        if subcmd == "ingest-otel":
            inp_arg = getattr(args, "input", None)
            if not inp_arg:
                raise ValueError("--input is required")
            records = ingest_otel_eval_trace(inp_arg)
            if bool(getattr(args, "record_history", False)):
                hist_arg = getattr(args, "history", None)
                hist_path = Path(hist_arg).expanduser() if hist_arg else None
                for row in records:
                    append_eval_history(row, history_path=hist_path)
            if json_out:
                print(json.dumps({"results": records, "count": len(records)}, indent=2))
            else:
                print(f"Ingested {len(records)} canonical candidate result(s) from OTel trace.")
                for row in records:
                    print(f"  - {row['candidate_id']}: {row['passed_tasks']}/{row['total_tasks']} ({row['pass_rate'] * 100:.1f}%) | pricing={row['pricing_status']}")
            return 0

        if subcmd == "history":
            action = str(getattr(args, "action", "show") or "show").strip().lower()
            hist_arg = getattr(args, "history", None)
            hist_path = Path(hist_arg).expanduser() if hist_arg else None
            if action == "purge":
                res = purge_eval_history(history_path=hist_path)
                if json_out:
                    print(json.dumps(res, indent=2))
                else:
                    print(f"Eval history {res['status']}: {res['path']}")
                return 0
            rows = load_eval_history(history_path=hist_path)
            limit = int(getattr(args, "limit", 50))
            if limit > 0:
                rows = rows[-limit:]
            if json_out:
                print(json.dumps({"path": str(hist_path or EVAL_HISTORY_PATH), "count": len(rows), "entries": rows}, indent=2))
            else:
                print(f"Eval history ({len(rows)} entry/entries):")
                for row in rows:
                    print(f"  - {row.get('timestamp_utc', '')} | {row.get('candidate_id')} | pass_rate={row.get('pass_rate')} | pricing={row.get('pricing_status')}")
            return 0

        sys.stderr.write("error: expected eval {qualify,run,rank,export-harbor,ingest-otel,history}\n")
        return 2
    except (OSError, ValueError, FileExistsError) as exc:
        msg = str(redact_secrets(str(exc)))
        if json_out:
            print(json.dumps({"status": "error", "error": msg}))
        else:
            sys.stderr.write(f"agy-bridge eval: {msg}\n")
        return 2
