"""Catalog drift detection and upstream model-identity alias checks."""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agy_bridge.core.config import (
    CONFIG_DIR,
    PROFILE_DIR,
    is_router_profile,
    load_shipped_profiles,
)
from agy_bridge.core.fs_safe import safe_atomic_write_text
from agy_bridge.core.privacy import provider_trust_class
from agy_bridge.core.trust import _collect_legacy_model_ids

DEFAULT_BASELINE_PATH = CONFIG_DIR / "catalog_baseline.json"
DRIFT_SCHEMA_VERSION = 1


def _normalize_price(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num) or num < 0.0:
        return None
    return num


def _normalize_int(val: Any) -> int:
    if val is None or isinstance(val, bool):
        return 0
    try:
        num = int(val)
    except (TypeError, ValueError):
        return 0
    return max(0, num)


def _normalize_model_record(model_id: str, entry: dict[str, Any]) -> dict[str, Any]:
    raw_trust = str(entry.get("provider_trust") or "").strip().lower()
    if raw_trust not in ("tee", "external", "unknown"):
        raw_trust = provider_trust_class(entry)
    return {
        "provider_trust": raw_trust,
        "attestable": bool(entry.get("attestable") is True),
        "context": _normalize_int(entry.get("context")),
        "max_output": _normalize_int(entry.get("max_output")),
        "prompt_price": _normalize_price(entry.get("prompt_price")),
        "completion_price": _normalize_price(entry.get("completion_price")),
        "has_tools": bool(entry.get("has_tools")),
        "is_chat": bool(entry.get("is_chat", True)),
    }


def _normalize_models_map(snapshot_or_catalog: dict[str, Any]) -> dict[str, dict[str, Any]]:
    raw_models = snapshot_or_catalog.get("models") if isinstance(snapshot_or_catalog, dict) else None
    out: dict[str, dict[str, Any]] = {}
    if isinstance(raw_models, dict):
        for mid, entry in raw_models.items():
            if not isinstance(mid, str) or not isinstance(entry, dict):
                continue
            key = mid.strip().lower()
            if not key:
                continue
            out[key] = _normalize_model_record(key, entry)
    elif isinstance(raw_models, list):
        for entry in raw_models:
            if not isinstance(entry, dict):
                continue
            mid = entry.get("id")
            if not isinstance(mid, str) or not mid.strip():
                continue
            key = mid.strip().lower()
            out[key] = _normalize_model_record(key, entry)
    return out


def build_catalog_snapshot(catalog: dict[str, Any], *, source: str = "catalog") -> dict[str, Any]:
    """Build a normalized, JSON-serializable catalog baseline snapshot."""
    models_map = _normalize_models_map(catalog if isinstance(catalog, dict) else {})
    ordered_models = {k: models_map[k] for k in sorted(models_map)}
    return {
        "schema_version": DRIFT_SCHEMA_VERSION,
        "captured_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": str(source or "catalog"),
        "models": ordered_models,
    }


def save_catalog_snapshot(snapshot: dict[str, Any], path: Path | None = None) -> Path:
    """Persist a catalog snapshot atomically with ``0o600`` permissions."""
    target = Path(path).expanduser() if path is not None else DEFAULT_BASELINE_PATH
    payload = json.dumps(snapshot, indent=2, sort_keys=True) + "\n"
    return safe_atomic_write_text(target, payload, mode=0o600)


def load_catalog_snapshot(path: Path | None = None) -> dict[str, Any]:
    """Load and validate a catalog snapshot JSON file, refusing symlinks."""
    target = Path(path).expanduser() if path is not None else DEFAULT_BASELINE_PATH
    if target.is_symlink():
        raise ValueError(f"Refusing to read symlinked catalog baseline: {target}")
    if not target.is_file():
        raise FileNotFoundError(f"Catalog baseline not found: {target}")
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise ValueError(f"Invalid catalog baseline JSON in {target}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("models"), (dict, list)):
        raise ValueError(f"Invalid catalog baseline schema in {target}: missing 'models'")
    return data


def _extract_profile_model_ids(profile_data: dict[str, Any]) -> list[str]:
    if not isinstance(profile_data, dict):
        return []
    seen: set[str] = set()
    out: list[str] = []
    if is_router_profile(profile_data):
        routes = profile_data.get("routes")
        if isinstance(routes, dict):
            for spec in routes.values():
                if not isinstance(spec, dict):
                    continue
                cand_list: list[Any] = [spec.get("model")]
                fallbacks = spec.get("fallbacks")
                if isinstance(fallbacks, list):
                    cand_list.extend(fallbacks)
                for item in cand_list:
                    if isinstance(item, str):
                        clean = item.strip().lower()
                        if clean and clean not in seen:
                            seen.add(clean)
                            out.append(clean)
    else:
        for mid in _collect_legacy_model_ids(profile_data):
            clean = mid.strip().lower()
            if clean and clean not in seen:
                seen.add(clean)
                out.append(clean)
    return sorted(out)


def collect_profile_models(profile_dir: Path | None = None) -> dict[str, list[str]]:
    """Collect normalized lowercase model IDs referenced by shipped and user profiles."""
    profiles: dict[str, dict[str, Any]] = dict(load_shipped_profiles())
    eff_dir = Path(profile_dir).expanduser() if profile_dir is not None else PROFILE_DIR
    if eff_dir.is_dir():
        for p in sorted(eff_dir.glob("*.json")):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, ValueError):
                continue
            if isinstance(data, dict):
                profiles[p.stem] = data
    return {name: _extract_profile_model_ids(data) for name, data in sorted(profiles.items())}


def diff_catalog_snapshots(
    baseline: dict[str, Any],
    current: dict[str, Any],
    *,
    profile_models: dict[str, list[str]] | None = None,
    price_jump_pct: float = 20.0,
) -> dict[str, Any]:
    """Compare two catalog snapshots and report retirements, TEE downgrades, regressions, and pricing shifts."""
    base_map = _normalize_models_map(baseline)
    curr_map = _normalize_models_map(current)
    base_ids = set(base_map)
    curr_ids = set(curr_map)

    removed_models = sorted(base_ids - curr_ids)
    added_models = sorted(curr_ids - base_ids)
    common_ids = sorted(base_ids & curr_ids)

    tee_downgrades: list[dict[str, Any]] = []
    context_regressions: list[dict[str, Any]] = []
    pricing_changes: list[dict[str, Any]] = []

    jump_threshold = float(price_jump_pct)

    for mid in common_ids:
        b = base_map[mid]
        c = curr_map[mid]

        att_drop = bool(b["attestable"] is True and not c["attestable"])
        trust_drop = bool(b["provider_trust"] == "tee" and c["provider_trust"] != "tee")
        if att_drop or trust_drop:
            tee_downgrades.append(
                {
                    "model": mid,
                    "baseline_provider_trust": b["provider_trust"],
                    "current_provider_trust": c["provider_trust"],
                    "baseline_attestable": b["attestable"],
                    "current_attestable": c["attestable"],
                }
            )

        if b["context"] > 0 and c["context"] < b["context"]:
            context_regressions.append(
                {
                    "model": mid,
                    "baseline_context": b["context"],
                    "current_context": c["context"],
                    "delta": c["context"] - b["context"],
                }
            )

        for field in ("prompt_price", "completion_price"):
            bp = b[field]
            cp = c[field]
            if bp is not None and cp is None:
                pricing_changes.append(
                    {
                        "model": mid,
                        "field": field,
                        "baseline_price": bp,
                        "current_price": None,
                        "pct_change": None,
                        "reason": "known_to_unknown",
                    }
                )
            elif bp == 0.0 and cp is not None and cp > 0.0:
                pricing_changes.append(
                    {
                        "model": mid,
                        "field": field,
                        "baseline_price": bp,
                        "current_price": cp,
                        "pct_change": None,
                        "reason": "free_to_paid",
                    }
                )
            elif bp is not None and bp > 0.0 and cp is not None:
                pct = ((cp - bp) / bp) * 100.0
                if pct >= jump_threshold:
                    pricing_changes.append(
                        {
                            "model": mid,
                            "field": field,
                            "baseline_price": bp,
                            "current_price": cp,
                            "pct_change": round(pct, 2),
                            "reason": "price_jump",
                        }
                    )

    impacted_ids: set[str] = set(removed_models)
    for item in tee_downgrades:
        impacted_ids.add(item["model"])
    for item in context_regressions:
        impacted_ids.add(item["model"])
    for item in pricing_changes:
        impacted_ids.add(item["model"])

    affected_profiles: dict[str, list[str]] = {}
    removed_set = set(removed_models)
    profile_hit_by_removal = False
    if profile_models:
        for pname, mids in sorted(profile_models.items()):
            norm_mids = {str(m).strip().lower() for m in mids if isinstance(m, str) and m.strip()}
            hits = sorted(norm_mids & impacted_ids)
            if hits:
                affected_profiles[pname] = hits
            if norm_mids & removed_set:
                profile_hit_by_removal = True

    if tee_downgrades or profile_hit_by_removal:
        severity = "critical"
    elif removed_models or context_regressions or pricing_changes:
        severity = "warning"
    elif added_models:
        severity = "info"
    else:
        severity = "none"

    recommendations: list[str] = []
    if tee_downgrades:
        models_str = ", ".join(d["model"] for d in tee_downgrades)
        recommendations.append(
            f"Pause sensitive workloads on downgraded TEE model(s): {models_str}. "
            "Replace them in affected profiles before re-running confidential jobs."
        )
    if profile_hit_by_removal:
        affected_names = ", ".join(
            pname
            for pname, mids in sorted(affected_profiles.items())
            if set(mids) & removed_set
        )
        recommendations.append(
            f"Update profiles referencing retired model(s): {affected_names}."
        )
    elif removed_models:
        recommendations.append(
            f"Review {len(removed_models)} retired catalog model(s) not currently pinned by profiles."
        )
    if context_regressions:
        recommendations.append(
            "Re-run `agy-bridge sync-settings` after verifying reduced context windows."
        )
    if pricing_changes:
        recommendations.append(
            "Audit session `--max-spend-usd` caps and budget profiles for pricing changes."
        )
    if severity != "none":
        recommendations.append(
            "Once reviewed, refresh the baseline with `agy-bridge drift snapshot --baseline <path>` "
            "or roll back by restoring your previous `catalog_baseline.json`."
        )

    return {
        "schema_version": DRIFT_SCHEMA_VERSION,
        "severity": severity,
        "baseline_captured_at_utc": baseline.get("captured_at_utc"),
        "current_captured_at_utc": current.get("captured_at_utc"),
        "removed_models": removed_models,
        "added_models": added_models,
        "tee_downgrades": tee_downgrades,
        "context_regressions": context_regressions,
        "pricing_changes": pricing_changes,
        "affected_profiles": affected_profiles,
        "recommendations": recommendations,
    }


def check_model_identity_drift(requested_model: str, observed_model: str | None) -> dict[str, Any]:
    """Flag silent upstream model aliasing (e.g. ``grok-4`` served as ``grok-4.3``)."""
    req = str(requested_model or "").strip()
    if not req or not isinstance(observed_model, str):
        return {"drifted": False, "requested": req, "observed": None}
    obs = observed_model.strip()
    if not obs:
        return {"drifted": False, "requested": req, "observed": None}
    return {
        "drifted": req.lower() != obs.lower(),
        "requested": req,
        "observed": obs,
    }
