"""Enterprise Gateway inspection, admin_settings.json fragment generation, and validation.

Zero runtime dependencies (Python 3.10+ stdlib only).

Note on Antigravity configuration surfaces:
- Local Method 1 launches keep using ``core/settings_sync.py`` (``customModels`` +
  ``jetski_state.pbtxt``) because ``agy 1.6.4`` ``--settings`` rejects ``models``
  and ``customModels``.
- ``generate_admin_settings_fragment`` produces an Enterprise Gateway
  ``admin_settings.json`` (MDM) fragment in memory only; this module never writes
  to system MDM paths or user ``settings.json``.
"""
from __future__ import annotations

import json
from typing import Any

from agy_bridge.core.catalog import agy_effort_for
from agy_bridge.core.config import DEFAULT_GATEWAY
from agy_bridge.core.privacy import scan_text_for_secrets
from agy_bridge.core.router import _normalize_catalog_index
from agy_bridge.core.settings_sync import _clamp_token_limits
from agy_bridge.core.trust import compile_execution_plan

MAX_GATEWAY_MODEL_SLOTS = 32
VALID_WIRE_PROTOCOLS: tuple[str, ...] = ("openai", "genai")
SETTING_PRECEDENCE: tuple[str, ...] = (
    "env (AGY_LLM_GATEWAY_*)",
    "admin_settings.json (MDM)",
    "user settings.json + jetski_state.pbtxt",
)

_THINKING_FAMILY_SUBSTRINGS: tuple[str, ...] = (
    "deepseek",
    "qwen3",
    "kimi",
    "glm-5",
    "o3",
    "o4",
    "gpt-5",
    "gpt-6",
    "claude",
    "gemini-2.5",
    "gemini-3",
)

_FORBIDDEN_SECRET_KEYS: frozenset[str] = frozenset({
    "apikey",
    "token",
    "accesstoken",
    "authtoken",
    "bearertoken",
    "authorization",
    "secret",
    "clientsecret",
    "password",
})

_AUTH_HEADER_KEYS: frozenset[str] = frozenset({
    "authorization",
    "proxyauthorization",
    "xapikey",
    "apikey",
    "xauthtoken",
    "cookie",
})


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _normalize_key(key: str) -> str:
    return key.strip().lower().replace("_", "").replace("-", "")


def _clean_model_selector(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    cleaned = value.strip()
    if not cleaned:
        return ""
    if cleaned.startswith("latest:"):
        if "|" not in cleaned:
            return ""
        cleaned = cleaned.split("|", 1)[1].strip()
    return cleaned


def infer_supports_thinking(model_id: str, meta: dict[str, Any] | None = None) -> bool:
    """Return whether a model is expected to support thinking/reasoning budgets."""
    if isinstance(meta, dict):
        for key in ("supports_thinking", "supportsThinking", "reasoning"):
            val = meta.get(key)
            if isinstance(val, bool):
                return val
    mid = (model_id or "").strip()
    if not mid:
        return False
    if agy_effort_for(mid) is not None:
        return True
    low = mid.lower()
    return any(sub in low for sub in _THINKING_FAMILY_SUBSTRINGS)


def _infer_input_modalities(model_id: str, meta: dict[str, Any] | None = None) -> list[str]:
    """Infer supported input modalities for an admin_settings.json model entry."""
    if isinstance(meta, dict):
        for key in ("input_modalities", "inputs"):
            raw = meta.get(key)
            if isinstance(raw, list):
                cleaned = [str(item).strip().lower() for item in raw if isinstance(item, str) and item.strip()]
                if cleaned:
                    return cleaned
    low = (model_id or "").lower()
    if "-vl" in low or "vision" in low:
        return ["text", "image"]
    return ["text"]


def _infer_output_modalities(meta: dict[str, Any] | None = None) -> list[str]:
    if isinstance(meta, dict):
        for key in ("output_modalities", "outputs"):
            raw = meta.get(key)
            if isinstance(raw, list):
                cleaned = [str(item).strip().lower() for item in raw if isinstance(item, str) and item.strip()]
                if cleaned:
                    return cleaned
    return ["text"]


def _router_route_spec_map(profile_data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    if not isinstance(profile_data, dict) or profile_data.get("kind") != "router":
        return {}
    raw_routes = profile_data.get("routes")
    if not isinstance(raw_routes, list):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for spec in raw_routes:
        if isinstance(spec, dict) and isinstance(spec.get("virtual_model_id"), str):
            vid = spec["virtual_model_id"].strip()
            if vid:
                out[vid] = spec
    return out


def _resolve_route_token_limits(
    route_spec: dict[str, Any] | None,
    cat_entry: dict[str, Any] | None,
) -> tuple[int, int, str | None]:
    """Return ``(max_tokens, max_output_tokens, raw_budget_error)`` for a route."""
    raw_ctx = None
    raw_out = None
    if isinstance(route_spec, dict):
        raw_ctx = route_spec.get("context_length")
        raw_out = route_spec.get("max_output_tokens")

    raw_error: str | None = None
    if raw_ctx is not None and (not _is_strict_int(raw_ctx) or raw_ctx <= 0):
        raw_error = f"invalid context_length: {raw_ctx!r} (must be positive integer)"
    elif raw_out is not None and (not _is_strict_int(raw_out) or raw_out < 0):
        raw_error = f"invalid max_output_tokens: {raw_out!r} (must be non-negative integer)"
    elif (
        _is_strict_int(raw_ctx)
        and _is_strict_int(raw_out)
        and raw_out >= raw_ctx
    ):
        raw_error = (
            f"invalid token budget: max_output_tokens ({raw_out}) >= context_length ({raw_ctx})"
        )

    if raw_ctx is None and isinstance(cat_entry, dict):
        raw_ctx = cat_entry.get("context")
        if raw_ctx is None:
            raw_ctx = cat_entry.get("context_length")
    if raw_out is None and isinstance(cat_entry, dict):
        raw_out = cat_entry.get("max_output")
        if raw_out is None:
            raw_out = cat_entry.get("max_output_length")

    ctx, out_tok = _clamp_token_limits(raw_ctx, raw_out)
    return ctx, out_tok, raw_error


def gateway_capabilities() -> dict[str, Any]:
    """Return structured surface compatibility and setting precedence diagnostics."""
    return {
        "cli_method1": {"supported": True},
        "hub_method1": {
            "supported": True,
            "requires_separator": "--",
            "caveats": [
                "excludes sidecars",
                "treats opened workspaces as trusted",
                "excludes --print and shared-server flags",
            ],
        },
        "acp": {
            "supported": False,
            "reason": (
                "ACP requires genai wire protocol; OpenAI-compatible gateway configs "
                "fail to connect"
            ),
        },
        "shared_remote_control": {
            "supported": False,
            "reason": (
                "Shared local CLI server (agy remote-control serve) excludes custom "
                "model-backend overrides"
            ),
        },
        "setting_precedence": list(SETTING_PRECEDENCE),
    }


def inspect_gateway_profile(
    profile_data: dict[str, Any],
    *,
    profile_name: str,
    catalog: Any = None,
    offline: bool = True,
    allow_lan: bool = False,
    gateway_url: str = "",
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Inspect a legacy or router profile for Enterprise Gateway compatibility."""
    plan = compile_execution_plan(
        profile_data,
        profile_name=profile_name,
        catalog=catalog,
        offline=offline,
        allow_lan=allow_lan,
        gateway_url=gateway_url,
        cfg=cfg,
    )
    catalog_index = _normalize_catalog_index(catalog)
    spec_map = _router_route_spec_map(profile_data)

    routes: list[dict[str, Any]] = []
    invalid_budgets: list[dict[str, Any]] = []
    active_ids: list[str] = []
    seen_active: set[str] = set()

    for route in plan.routes:
        spec = spec_map.get(route.virtual_id)
        cat_entry = catalog_index.get(route.physical_model.lower()) or catalog_index.get(
            route.virtual_id.lower()
        )
        max_tokens, max_output_tokens, raw_err = _resolve_route_token_limits(spec, cat_entry)
        budget_ok = (
            raw_err is None
            and _is_strict_int(max_tokens)
            and _is_strict_int(max_output_tokens)
            and max_tokens > 0
            and 0 <= max_output_tokens < max_tokens
        )
        if not budget_ok:
            invalid_budgets.append({
                "modelId": route.virtual_id,
                "maxTokens": max_tokens,
                "maxOutputTokens": max_output_tokens,
                "reason": raw_err or "maxOutputTokens must satisfy 0 <= maxOutputTokens < maxTokens",
            })

        if route.trust.routing != "blocked" and route.virtual_id not in seen_active:
            seen_active.add(route.virtual_id)
            active_ids.append(route.virtual_id)

        routes.append({
            "modelId": route.virtual_id,
            "physical_model": route.physical_model,
            "provider": route.peer,
            "maxTokens": max_tokens,
            "maxOutputTokens": max_output_tokens,
            "readiness": route.readiness,
            "trust": route.trust.to_dict(),
            "reason": route.reason,
        })

    if not plan.routes and spec_map:
        for vid, spec in spec_map.items():
            raw_ctx = spec.get("context_length")
            raw_out = spec.get("max_output_tokens")
            _, _, raw_err = _resolve_route_token_limits(spec, catalog_index.get(vid.lower()))
            if raw_err is not None:
                invalid_budgets.append({
                    "modelId": vid,
                    "maxTokens": raw_ctx,
                    "maxOutputTokens": raw_out,
                    "reason": raw_err,
                })

    slot_count = len(active_ids)
    if (
        not plan.routes
        and isinstance(profile_data, dict)
        and isinstance(profile_data.get("routes"), list)
        and any("slot cap" in r.lower() for r in plan.blocking_reasons)
    ):
        slot_count = len(profile_data["routes"])

    slot_limit_ok = slot_count <= MAX_GATEWAY_MODEL_SLOTS and not any(
        "slot cap" in r.lower() for r in plan.blocking_reasons
    )

    return {
        "profile_name": profile_name,
        "kind": plan.kind,
        "slot_count": slot_count,
        "max_slots": MAX_GATEWAY_MODEL_SLOTS,
        "slot_limit_ok": slot_limit_ok,
        "invalid_budgets": invalid_budgets,
        "routes": routes,
        "setting_precedence": list(SETTING_PRECEDENCE),
        "surface_compatibility": gateway_capabilities(),
        "execution_plan": plan.to_dict(),
    }


def generate_admin_settings_fragment(
    profile_data: dict[str, Any],
    *,
    profile_name: str,
    catalog: Any = None,
    gateway_url: str = "",
    wire_protocol: str = "openai",
    list_source_url: str | None = None,
    offline: bool = True,
    allow_lan: bool = False,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generate an Enterprise Gateway ``admin_settings.json`` fragment in memory."""
    if not isinstance(wire_protocol, str) or wire_protocol not in VALID_WIRE_PROTOCOLS:
        raise ValueError(
            f"Unsupported wire_protocol {wire_protocol!r} "
            f"(expected one of {', '.join(VALID_WIRE_PROTOCOLS)})"
        )

    cfg_url = cfg.get("gateway_url") if isinstance(cfg, dict) else ""
    resolved_url = str(gateway_url or cfg_url or DEFAULT_GATEWAY).strip()
    if not resolved_url:
        raise ValueError("Gateway URL must be a non-empty string")

    plan = compile_execution_plan(
        profile_data,
        profile_name=profile_name,
        catalog=catalog,
        offline=offline,
        allow_lan=allow_lan,
        gateway_url=resolved_url,
        cfg=cfg,
    )
    if plan.blocking_reasons:
        raise ValueError("; ".join(plan.blocking_reasons))

    catalog_index = _normalize_catalog_index(catalog)
    spec_map = _router_route_spec_map(profile_data)

    unique_routes = []
    seen_ids: set[str] = set()
    for route in plan.routes:
        if route.trust.routing == "blocked":
            continue
        if not route.virtual_id or route.virtual_id in seen_ids:
            continue
        seen_ids.add(route.virtual_id)
        unique_routes.append(route)

    if len(unique_routes) > MAX_GATEWAY_MODEL_SLOTS:
        raise ValueError(
            f"Profile {profile_name!r} has {len(unique_routes)} unique models, "
            f"exceeding the {MAX_GATEWAY_MODEL_SLOTS}-slot gateway limit"
        )

    entries: list[dict[str, Any]] = []
    for route in unique_routes:
        spec = spec_map.get(route.virtual_id)
        cat_entry = catalog_index.get(route.physical_model.lower()) or catalog_index.get(
            route.virtual_id.lower()
        )
        max_tokens, max_output_tokens, raw_err = _resolve_route_token_limits(spec, cat_entry)
        if raw_err is not None:
            raise ValueError(f"Route {route.virtual_id!r}: {raw_err}")
        supports_thinking = infer_supports_thinking(route.physical_model, cat_entry)
        thinking_budget = min(8192, max(1, max_output_tokens // 2)) if supports_thinking else 0
        entries.append({
            "modelId": route.virtual_id,
            "displayName": route.virtual_id,
            "provider": route.peer,
            "maxTokens": max_tokens,
            "maxOutputTokens": max_output_tokens,
            "supportsThinking": supports_thinking,
            "thinkingBudget": thinking_budget,
            "inputModalities": _infer_input_modalities(route.physical_model, cat_entry),
            "outputModalities": _infer_output_modalities(cat_entry),
        })

    launch_model = ""
    if isinstance(profile_data, dict):
        launch_cfg = profile_data.get("launch")
        if isinstance(launch_cfg, dict):
            launch_model = _clean_model_selector(launch_cfg.get("model"))
    if launch_model and launch_model in seen_ids:
        default_model_id = launch_model
    elif entries:
        default_model_id = entries[0]["modelId"]
    else:
        default_model_id = ""

    models_section: dict[str, Any] = {
        "defaultModelId": default_model_id,
        "list": entries,
    }
    if isinstance(list_source_url, str) and list_source_url.strip():
        models_section["listSource"] = list_source_url.strip()

    fragment: dict[str, Any] = {
        "gateway": {
            "url": resolved_url,
            "wireProtocol": wire_protocol,
        },
        "models": models_section,
    }

    secret_hits = scan_text_for_secrets(json.dumps(fragment, sort_keys=True))
    if secret_hits:
        kinds = sorted({str(hit.get("kind") or "secret") for hit in secret_hits})
        raise ValueError(
            "Refusing to emit gateway fragment containing potential secret material: "
            + ", ".join(kinds)
        )

    return fragment


def _find_forbidden_keys(obj: Any, path: str = "$") -> list[str]:
    findings: list[str] = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            if not isinstance(key, str):
                continue
            norm = _normalize_key(key)
            child_path = f"{path}.{key}"
            if norm in _FORBIDDEN_SECRET_KEYS:
                findings.append(f"Forbidden secret-bearing key at {child_path}")
            elif norm == "headers" and isinstance(value, dict):
                for hkey in value:
                    if isinstance(hkey, str) and _normalize_key(hkey) in _AUTH_HEADER_KEYS:
                        findings.append(f"Forbidden auth header key at {child_path}.{hkey}")
            findings.extend(_find_forbidden_keys(value, child_path))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            findings.extend(_find_forbidden_keys(item, f"{path}[{idx}]"))
    return findings


def validate_gateway_fragment(fragment: Any) -> dict[str, Any]:
    """Validate an Enterprise Gateway ``admin_settings.json`` fragment."""
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(fragment, dict):
        return {
            "valid": False,
            "errors": ["Top-level gateway fragment must be a JSON object"],
            "warnings": warnings,
            "slot_count": 0,
        }

    errors.extend(_find_forbidden_keys(fragment))

    gateway_cfg = fragment.get("gateway")
    if not isinstance(gateway_cfg, dict):
        errors.append("Missing or invalid 'gateway' object")
    else:
        wire_protocol = gateway_cfg.get("wireProtocol")
        if not isinstance(wire_protocol, str) or wire_protocol not in VALID_WIRE_PROTOCOLS:
            errors.append(
                f"Invalid gateway.wireProtocol: {wire_protocol!r} "
                f"(expected one of {', '.join(VALID_WIRE_PROTOCOLS)})"
            )
        url_val = gateway_cfg.get("url")
        if not isinstance(url_val, str) or not url_val.strip():
            errors.append("gateway.url must be a non-empty string")

    models_cfg = fragment.get("models")
    slot_count = 0
    seen_model_ids: set[str] = set()
    if not isinstance(models_cfg, dict):
        errors.append("Missing or invalid 'models' object")
    else:
        model_list = models_cfg.get("list")
        if not isinstance(model_list, list):
            errors.append("models.list must be a list")
        else:
            slot_count = len(model_list)
            if slot_count == 0:
                warnings.append("models.list is empty")
            if slot_count > MAX_GATEWAY_MODEL_SLOTS:
                errors.append(
                    f"models.list has {slot_count} entries, exceeding the "
                    f"{MAX_GATEWAY_MODEL_SLOTS}-slot limit"
                )
            for idx, item in enumerate(model_list):
                if not isinstance(item, dict):
                    errors.append(f"models.list[{idx}] must be an object")
                    continue
                mid = item.get("modelId")
                if not isinstance(mid, str) or not mid.strip():
                    errors.append(f"models.list[{idx}].modelId must be a non-empty string")
                elif mid in seen_model_ids:
                    errors.append(f"Duplicate modelId in models.list: {mid!r}")
                else:
                    seen_model_ids.add(mid)

                max_tokens = item.get("maxTokens")
                max_output = item.get("maxOutputTokens")
                if not _is_strict_int(max_tokens) or max_tokens <= 0:
                    errors.append(
                        f"models.list[{idx}].maxTokens must be a positive integer"
                    )
                elif not _is_strict_int(max_output) or not (0 <= max_output < max_tokens):
                    errors.append(
                        f"models.list[{idx}].maxOutputTokens must satisfy "
                        f"0 <= maxOutputTokens < maxTokens"
                    )

            default_mid = models_cfg.get("defaultModelId")
            if isinstance(default_mid, str) and default_mid.strip() and model_list:
                if default_mid not in seen_model_ids:
                    warnings.append(
                        f"models.defaultModelId {default_mid!r} is not present in models.list"
                    )

    try:
        serialized = json.dumps(fragment, sort_keys=True, default=str)
    except (TypeError, ValueError) as exc:
        errors.append(f"Fragment is not JSON-serializable: {exc}")
    else:
        secret_hits = scan_text_for_secrets(serialized)
        if secret_hits:
            kinds = sorted({str(hit.get("kind") or "secret") for hit in secret_hits})
            errors.append(
                "Potential secret material detected in fragment: " + ", ".join(kinds)
            )

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "slot_count": slot_count,
    }
