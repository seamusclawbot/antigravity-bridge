"""Zero-network, crash-proof live Antigravity CLI ``statusLine`` renderer.

Reads only the stdin JSON payload provided by the Antigravity CLI TUI plus local
``usage_ledger.jsonl``, ``colab_leases.json``, and ``ui_state.json`` state.
Zero runtime dependencies (Python 3.10+ stdlib only), zero network calls, and
zero subprocess invocations.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
import os
import re
import stat
import urllib.parse
from typing import Any

from agy_bridge.core.config import _is_loopback_host, _is_private_lan_host
from agy_bridge.core.ledger import load_ledger_entries
from agy_bridge.core.privacy import scan_text_for_secrets
from agy_bridge.core.providers import PROVIDERS
from agy_bridge.core.router import KNOWN_TEE_MODELS_OFFLINE
from agy_bridge.core.ui_state import load_ui_state
from agy_bridge.peers.colab import get_colab_lease_status

REDACTED_LINE = "[agy-bridge] status redacted"
INVALID_INPUT_LINE = "[agy-bridge] invalid statusline input"
DEFAULT_MAX_WIDTH = 120
MIN_WIDTH = 24
MAX_INPUT_BYTES = 262_144

_EXTERNAL_MODEL_PREFIXES = (
    "ext/",
    "grok/",
    "gemini/",
    "openai/",
    "anthropic/",
    "openrouter/",
)

_SAFE_BUCKET_RE = re.compile(r"^[A-Za-z0-9._-]{1,12}$")


def _as_finite_float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    fval = float(value)
    return fval if math.isfinite(fval) else None


def _as_positive_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value > 0 else None


def _as_nonneg_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value >= 0 else None


def _format_reset_duration(seconds: float) -> str:
    """Format a positive reset duration compactly (e.g., ``18000`` -> ``5h``)."""
    secs = max(1, int(round(seconds)))
    if secs < 60:
        return f"{secs}s"
    if secs < 3600:
        return f"{max(1, int(round(secs / 60.0)))}m"
    if secs < 86400:
        hours = secs / 3600.0
        rounded = round(hours)
        if abs(hours - rounded) < 0.05:
            return f"{int(rounded)}h"
        return f"{hours:.1f}h"
    days = secs / 86400.0
    rounded = round(days)
    if abs(days - rounded) < 0.05:
        return f"{int(rounded)}d"
    return f"{days:.1f}d"


def _scrub_field_str(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split())
    if not cleaned:
        return None
    if scan_text_for_secrets(cleaned):
        return "[REDACTED]"
    return cleaned


def _contains_secret(value: Any) -> bool:
    if isinstance(value, str):
        return bool(scan_text_for_secrets(value))
    return False


def _is_tee_hint(model_id: str) -> bool:
    low = model_id.strip().lower()
    if not low:
        return False
    return low.startswith("tee/") or low in KNOWN_TEE_MODELS_OFFLINE


def _is_local_hint(model_id: str) -> bool:
    return model_id.strip().lower().startswith("local/")


def _is_external_hint(model_id: str) -> bool:
    low = model_id.strip().lower()
    return any(low.startswith(prefix) for prefix in _EXTERNAL_MODEL_PREFIXES)


def _split_models_env(raw: str) -> list[str]:
    return [m.strip() for m in raw.split(",") if m.strip()]


def _infer_route_context(
    payload: dict[str, Any],
    env: dict[str, str],
) -> tuple[str, bool, bool, str | None]:
    """Infer ``(trust_tag, has_local_route, has_backup_peer, model_name)`` without network calls."""
    model_obj = payload.get("model")
    model_display = None
    model_id = None
    if isinstance(model_obj, dict):
        model_display = _scrub_field_str(model_obj.get("display_name"))
        raw_id = model_obj.get("id")
        if isinstance(raw_id, str) and raw_id.strip():
            model_id = raw_id.strip()

    models_list = _split_models_env(str(env.get("AGY_LLM_GATEWAY_MODELS") or ""))
    has_local_model = any(_is_local_hint(m) for m in models_list)

    explicit_trust = str(env.get("AGY_BRIDGE_TRUST") or "").strip().lower()
    trust_tag: str | None = None
    if explicit_trust == "tee":
        trust_tag = "TEE"
    elif explicit_trust == "local":
        trust_tag = "LOCAL"
    elif explicit_trust in ("ext", "external"):
        trust_tag = "EXT"

    if trust_tag is None:
        hints: list[str] = []
        for env_key in ("AGY_LLM_GATEWAY_TIER_PRO", "AGY_LLM_GATEWAY_TIER_FLASH"):
            val = str(env.get(env_key) or "").strip()
            if val:
                hints.append(val)
        if models_list:
            hints.append(models_list[0])
        if model_id:
            hints.append(model_id)
        if isinstance(model_obj, dict) and isinstance(model_obj.get("display_name"), str):
            raw_display = model_obj["display_name"].strip()
            if raw_display:
                hints.append(raw_display)

        for hint in hints:
            if _is_tee_hint(hint):
                trust_tag = "TEE"
                break
            if _is_local_hint(hint):
                trust_tag = "LOCAL"
                break
            if _is_external_hint(hint):
                trust_tag = "EXT"
                break

    if trust_tag is None:
        gw_url = str(env.get("AGY_LLM_GATEWAY_URL") or "").strip()
        if gw_url:
            try:
                parsed = urllib.parse.urlsplit(gw_url)
                host = (parsed.hostname or "").lower().rstrip(".")
            except ValueError:
                parsed = None
                host = ""
            if host and (_is_loopback_host(host) or _is_private_lan_host(host)):
                if models_list and all(_is_tee_hint(m) for m in models_list):
                    trust_tag = "TEE"
                elif models_list and any(_is_external_hint(m) for m in models_list):
                    trust_tag = "EXT"
                else:
                    trust_tag = "LOCAL"
            elif parsed is not None and parsed.scheme.lower() == "https":
                trust_tag = "EXT"

    if trust_tag is None:
        trust_tag = "EXT"

    has_local_route = (
        has_local_model
        or trust_tag == "LOCAL"
        or bool(str(env.get("OLLAMA_HOST") or "").strip())
    )
    has_cloud_key = any(
        p.kind == "cloud" and p.api_key_env and bool(str(env.get(p.api_key_env) or "").strip())
        for p in PROVIDERS.values()
    )
    has_backup_peer = len(models_list) > 1 or has_cloud_key
    return trust_tag, has_local_route, has_backup_peer, (model_display or _scrub_field_str(model_id))


def _extract_min_quota(payload: dict[str, Any]) -> tuple[str | None, float | None, float | None]:
    """Return ``(bucket_name, min_remaining_fraction, reset_in_seconds)`` from ``payload['quota']``."""
    quota = payload.get("quota")
    buckets = []
    if isinstance(quota, dict):
        buckets.extend(quota.items())
        buckets.append((quota.get("bucket", "quota"), quota))
    command = payload.get("command")
    data = command.get("data") if isinstance(command, dict) else payload
    groups = data.get("groups") if isinstance(data, dict) else None
    for group in groups if isinstance(groups, list) else []:
        if not isinstance(group, dict):
            continue
        items = group.get("buckets", [group])
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict):
                name = item.get("bucket") or item.get("id") or item.get("window") or group.get("name") or "quota"
                buckets.append((name, item))

    best_key: tuple[float, float, str] | None = None
    best_result: tuple[str | None, float | None, float | None] = (None, None, None)
    for bucket_name, bucket_data in buckets:
        if not isinstance(bucket_name, str) or not isinstance(bucket_data, dict):
            continue
        rem = _as_finite_float(bucket_data.get("remaining_fraction"))
        if rem is None:
            percentage = _as_finite_float(bucket_data.get("remaining_percentage"))
            if percentage is not None:
                rem = percentage / 100
        if rem is None or rem < 0.0 or rem > 1.0:
            continue
        reset_raw = _as_finite_float(bucket_data.get("reset_in_seconds"))
        reset_val = reset_raw if (reset_raw is not None and reset_raw >= 0.0) else None
        stamp = bucket_data.get("reset_time")
        if reset_val is None and isinstance(stamp, str):
            try:
                when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                reset_val = max(0.0, (when - datetime.now(timezone.utc)).total_seconds())
            except (TypeError, ValueError, OverflowError):
                pass
        sort_reset = reset_val if (reset_val is not None and reset_val > 0.0) else float("inf")
        rank = (rem, sort_reset, bucket_name)
        if best_key is None or rank < best_key:
            best_key = rank
            best_result = (bucket_name, rem, reset_val)
    return best_result


def recommend_quota_action(
    *,
    min_remaining_fraction: float | None,
    reset_in_seconds: float | None,
    has_local_route: bool = False,
    has_backup_peer: bool = False,
) -> str:
    """Return compact quota guidance token for the CLI statusLine."""
    rem = _as_finite_float(min_remaining_fraction)
    if rem is None or rem > 0.20:
        return ""
    reset = _as_finite_float(reset_in_seconds)
    if reset is not None and 0.0 < reset <= 3600.0:
        mins = max(1, int(round(reset / 60.0)))
        if mins >= 60:
            return f"wait {reset / 3600.0:.1f}h"
        return f"wait {mins}m"
    if has_local_route:
        return "local"
    if has_backup_peer:
        return "failover"
    return "low-quota"


def render_statusline_settings_snippet(*, stack_with_default: bool = False) -> dict[str, Any]:
    """Return the Antigravity CLI ``settings.json`` ``statusLine`` snippet."""
    return {
        "statusLine": {
            "type": "command",
            "command": "agy-bridge statusline",
            "stack_with_default": bool(stack_with_default),
        }
    }


def _as_finite_float_or_str(value: Any) -> float | None:
    try:
        number = _as_finite_float(float(value) if isinstance(value, str) else value)
    except (OverflowError, ValueError):
        return None
    return number if number is not None and number >= 0 else None


def _session_spend(env: dict[str, str]) -> tuple[float | None, float | None]:
    raw_path = str(env.get("AGY_BRIDGE_SPEND_FILE") or "").strip()
    if raw_path:
        try:
            path = Path(raw_path)
            st = os.lstat(path)
            if stat.S_ISREG(st.st_mode) and st.st_size <= MAX_INPUT_BYTES:
                state = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(state, dict):
                    committed = _as_finite_float_or_str(state.get("committed_usd"))
                    cap = _as_finite_float_or_str(state.get("max_spend_usd"))
                    if committed is not None and cap is not None:
                        return committed, cap
        except (OSError, ValueError, TypeError, RecursionError):
            pass
    return None, _as_finite_float_or_str(env.get("AGY_BRIDGE_SPEND_CAP_USD"))


def render_statusline(
    payload: dict | None,
    *,
    show_model: bool = False,
    window: str = "24h",
    cap_usd: float | None = None,
    max_width: int | None = None,
    ledger_entries: list | None = None,
    colab_leases: dict | None = None,
    active_route_env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Render a compact, deterministic single-line status widget with zero network calls."""
    safe_payload = payload if isinstance(payload, dict) else {}
    env = dict(active_route_env) if active_route_env is not None else dict(os.environ)

    caller_injected = (ledger_entries is not None) or (colab_leases is not None)

    if ledger_entries is None:
        try:
            loaded_entries = load_ledger_entries(since=window)
        except Exception:
            loaded_entries = []
    else:
        loaded_entries = ledger_entries if isinstance(ledger_entries, list) else []

    if colab_leases is None:
        try:
            loaded_leases = get_colab_lease_status(read_only=True)
        except Exception:
            loaded_leases = {}
    else:
        loaded_leases = colab_leases if isinstance(colab_leases, dict) else {}

    session_cost = None
    effective_cap = _as_finite_float(cap_usd)
    if cap_usd is None and not caller_injected:
        session_cost, effective_cap = _session_spend(env)
    if effective_cap is not None and effective_cap < 0.0:
        effective_cap = None
    if effective_cap is None and not caller_injected:
        try:
            ui_state = load_ui_state()
            if isinstance(ui_state, dict) and not ui_state.get("corrupt"):
                defaults = ui_state.get("defaults")
                swarm_defaults = defaults.get("swarm") if isinstance(defaults, dict) else None
                raw_target = (
                    swarm_defaults.get("budget_target_usd")
                    if isinstance(swarm_defaults, dict)
                    else None
                )
                target_val = _as_finite_float(raw_target)
                if target_val is not None and target_val >= 0.0:
                    effective_cap = target_val
        except Exception:
            pass

    trust_tag, has_local_route, has_backup_peer, model_name = _infer_route_context(safe_payload, env)

    # Check raw nested strings for secrets as well so injected secrets always trigger redaction.
    raw_secret_detected = False
    model_obj = safe_payload.get("model")
    if isinstance(model_obj, dict):
        if _contains_secret(model_obj.get("display_name")) or _contains_secret(model_obj.get("id")):
            raw_secret_detected = True

    ctx_obj = safe_payload.get("context_window")
    ctx_pct: float | None = None
    if isinstance(ctx_obj, dict):
        raw_pct = _as_finite_float(ctx_obj.get("used_percentage"))
        if raw_pct is not None:
            ctx_pct = max(0.0, min(100.0, raw_pct))

    min_bucket, min_rem, min_reset = _extract_min_quota(safe_payload)
    if _contains_secret(min_bucket):
        raw_secret_detected = True
    safe_bucket = _scrub_field_str(min_bucket)

    spend_usd = 0.0
    for entry in loaded_entries:
        if not isinstance(entry, dict):
            continue
        cost = _as_finite_float(entry.get("cost_usd"))
        if cost is not None and cost >= 0.0:
            spend_usd += cost

    if session_cost is not None:
        spend_usd = session_cost

    active_leases = _as_nonneg_int(loaded_leases.get("active_lease_count"))
    if active_leases is None:
        raw_active_list = loaded_leases.get("active_leases")
        active_leases = len(raw_active_list) if isinstance(raw_active_list, list) else 0

    guidance = recommend_quota_action(
        min_remaining_fraction=min_rem,
        reset_in_seconds=min_reset,
        has_local_route=has_local_route,
        has_backup_peer=has_backup_peer,
    )

    segments: list[str] = [f"[{trust_tag}]"]
    if show_model and model_name and model_name != "[REDACTED]":
        segments.append(model_name.rsplit("/", 1)[-1][:24])
    if ctx_pct is not None:
        segments.append(f"ctx {round(ctx_pct)}%")
    if min_rem is not None:
        q_pct = round(min_rem * 100.0)
        suffix = ""
        if min_reset is not None and min_reset > 0.0:
            suffix = _format_reset_duration(min_reset)
        elif safe_bucket and _SAFE_BUCKET_RE.fullmatch(safe_bucket):
            suffix = safe_bucket
        if suffix:
            segments.append(f"q {q_pct}% ({suffix})")
        else:
            segments.append(f"q {q_pct}%")
    if effective_cap is not None:
        segments.append(f"${spend_usd:.2f}/${effective_cap:.2f}")
    else:
        segments.append(f"${spend_usd:.2f}")
    if active_leases > 0:
        segments.append(f"colab:{active_leases}")
    if guidance:
        segments.append(guidance)

    term_w = _as_positive_int(safe_payload.get("terminal_width"))
    max_w = _as_positive_int(max_width)
    if term_w is not None and max_w is not None:
        width = min(term_w, max_w)
    elif term_w is not None:
        width = term_w
    elif max_w is not None:
        width = max_w
    else:
        width = DEFAULT_MAX_WIDTH
    width = max(MIN_WIDTH, width)

    line = " | ".join(segments)
    if len(line) > width:
        line = line[: width - 3].rstrip() + "..."

    redacted = False
    if raw_secret_detected or scan_text_for_secrets(line):
        line = REDACTED_LINE
        redacted = True

    agent_state = _scrub_field_str(safe_payload.get("agent_state"))
    cycle_mode = _scrub_field_str(safe_payload.get("cycle_mode"))

    fields: dict[str, Any] = {
        "trust": trust_tag,
        "model": model_name,
        "spend_source": "session_fuse" if session_cost is not None else "ledger",
        "context_used_percentage": ctx_pct,
        "quota_bucket": safe_bucket,
        "quota_remaining_fraction": min_rem,
        "quota_reset_in_seconds": min_reset,
        "window": window,
        "spend_usd": round(spend_usd, 6),
        "cap_usd": effective_cap,
        "active_colab_leases": active_leases,
        "guidance": guidance,
        "agent_state": agent_state,
        "cycle_mode": cycle_mode,
        "width": width,
        "redacted": redacted,
    }
    return {"line": line, "fields": fields}
