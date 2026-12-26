"""Pure standalone multi-upstream virtual router compiler, policy engine, and reservation SpendFuse.

Zero runtime dependencies (Python 3.10+ stdlib only). Designed to be imported and
exhaustively unit-tested independently of ``GatewayProxy`` and CLI wiring.
"""
from __future__ import annotations

import json
import math
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from agy_bridge.core.catalog import plan_slots
from agy_bridge.core.config import (
    CAP_FALLBACK,
    DEFAULT_GATEWAY,
    ID_RE,
    TIER_APPEND_ORDER,
    _NO_REDIRECT_OPENER,
    _is_loopback_host,
    _is_private_lan_host,
    _validate_gateway_url,
)
from agy_bridge.core.fs_safe import safe_atomic_write_text
from agy_bridge.core.privacy import (
    _is_tee_model,
    evaluate_router_fallback_allowed,
)
from agy_bridge.core.providers import (
    PROVIDERS,
    trusted_cloud_origins,
)

# ---------------------------------------------------------------------------
# Constants & schema allowlists
# ---------------------------------------------------------------------------

ROUTER_SCHEMA_VERSION = 1
ROUTER_KIND = "router"

LOCAL_PRESETS: frozenset[str] = frozenset(
    pid for pid, p in PROVIDERS.items() if p.kind == "local"
)
CLOUD_PRESETS: frozenset[str] = frozenset(
    pid for pid, p in PROVIDERS.items() if p.kind == "cloud"
)
ALL_PRESETS: frozenset[str] = LOCAL_PRESETS | CLOUD_PRESETS

VALID_POLICIES: frozenset[str] = frozenset({"tee_required", "local_restricted", "general"})
VALID_TRUST_TIERS: frozenset[str] = frozenset({"tee", "local", "external", "unknown"})
VALID_TRANSPORT_CLASSES: frozenset[str] = frozenset({"loopback", "lan", "remote_https"})

# Official credential-to-origin bindings for built-in cloud presets.
# Repo profiles may NEVER pair these env vars with arbitrary URLs.
TRUSTED_PRESET_ORIGINS: dict[str, tuple[tuple[str, str, int], str, str]] = trusted_cloud_origins()

BOUND_KEY_ENV_TO_PRESET: dict[str, str] = {
    env_var: preset for preset, (_origin, env_var, _url) in TRUSTED_PRESET_ORIGINS.items()
}

DEFAULT_LOCAL_URLS: dict[str, str] = {
    pid: p.default_url for pid, p in PROVIDERS.items() if p.kind == "local"
}

PRESET_DEFAULT_PEER: dict[str, str] = {
    pid: p.peer for pid, p in PROVIDERS.items()
}

# Offline fallback list of known NEAR AI TEE model IDs (lowercase), used ONLY when
# explicitly offline=True AND attestation_required=False AND catalog cache lacks the entry.
KNOWN_TEE_MODELS_OFFLINE: frozenset[str] = frozenset({
    "qwen/qwen3.8-27b",
    "qwen/qwen3.8-27b-abliterated",
    "deepseek-ai/deepseek-v4.1-flash-1017",
    "deepseek/deepseek-v4.1-flash-1017",
    "deepseek-ai/deepseek-v4.1-flash-1214",
    "deepseek-ai/deepseek-v4.1-flash-1214-abliterated",
    "z-ai/glm-5.3-flash",
    "moonshotai/kimi-k3",
    "moonshotai/kimi-k3.1-pro",
    "moonshotai/kimi-k3.1-pro-abliterated",
    "qwen/qwen3-vl-30b-a3b-instruct",
    "qwen/qwen3-embedding-0.6b",
    "qwen/qwen3-reranker-0.6b",
    "openai/whisper-large-v3",
})

_ENV_VAR_RE = re.compile(r"^[A-Z_][A-Z0-9_]*$")
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

_TOP_LEVEL_KEYS: frozenset[str] = frozenset({
    "schema_version",
    "kind",
    "description",
    "attestation_required",
    "max_spend_usd",
    "upstreams",
    "routes",
    "tiers",
    "launch",
})

_UPSTREAM_KEYS: frozenset[str] = frozenset({
    "preset",
    "url",
    "api_key_env",
    "upstream_ref",
    "optional",
    "max_concurrency",
    "upstream_timeout",
    "force_strip_effort",
    "peer",
})

_ROUTE_KEYS: frozenset[str] = frozenset({
    "virtual_model_id",
    "upstream",
    "physical_model_id",
    "policy",
    "e2ee",
    "tools",
    "streaming",
    "context_length",
    "max_output_tokens",
    "prompt_price",
    "completion_price",
    "free",
    "fallback_models",
    "allow_local_to_external",
})

_LAUNCH_KEYS: frozenset[str] = frozenset({"model"})
_DEFAULT_UPSTREAM_TIMEOUT = 180.0
_MAX_UPSTREAM_TIMEOUT = 600.0
_MAX_CONCURRENCY_LIMIT = 256


# ---------------------------------------------------------------------------
# Strict JSON parsing helpers (local to avoid circular imports with proxy.py)
# ---------------------------------------------------------------------------


def _reject_json_constant(val: str) -> Any:
    raise ValueError("Invalid JSON constant: %s" % val)


def _reject_nonfinite_float(val: str) -> float:
    f = float(val)
    if not math.isfinite(f):
        raise ValueError("Non-finite JSON float: %s" % val)
    return f


def _strict_object_pairs_hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError("Duplicate JSON key: %s" % k)
        obj[k] = v
    return obj


def parse_router_profile_json(raw_text: str) -> dict[str, Any]:
    """Parse a router profile JSON string with strict duplicate/constant/non-finite rejection."""
    data = json.loads(
        raw_text,
        parse_constant=_reject_json_constant,
        parse_float=_reject_nonfinite_float,
        object_pairs_hook=_strict_object_pairs_hook,
    )
    if not isinstance(data, dict):
        raise ValueError("Router profile JSON must be an object at top level")
    return data


def load_router_profile_file(path: Path | str) -> dict[str, Any]:
    """Load and strictly parse a router profile JSON file from disk."""
    p = Path(path)
    with open(p, "r", encoding="utf-8") as fh:
        raw = fh.read()
    return parse_router_profile_json(raw)


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------


def _reject_literal_api_key(obj: Any, path: str = "$") -> None:
    """Recursively reject any literal ``api_key`` field inside a profile JSON."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(k, str) and k.strip().lower() == "api_key":
                raise ValueError(
                    "Forbidden literal 'api_key' field at %s.%s; use preset binding or trusted user config"
                    % (path, k)
                )
            _reject_literal_api_key(v, "%s.%s" % (path, k))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _reject_literal_api_key(item, "%s[%d]" % (path, idx))


def _check_unknown_keys(obj: dict[str, Any], allowed: frozenset[str], context: str) -> None:
    unknown = sorted(set(obj.keys()) - allowed)
    if unknown:
        raise ValueError("Unknown key(s) in %s: %s" % (context, ", ".join(unknown)))


def _require_bool(val: Any, field_name: str) -> bool:
    if not isinstance(val, bool):
        raise ValueError("%s must be a boolean, got %s" % (field_name, type(val).__name__))
    return val


def _require_int(val: Any, field_name: str, *, min_value: int | None = None, max_value: int | None = None) -> int:
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError("%s must be an integer (not bool), got %s" % (field_name, type(val).__name__))
    if min_value is not None and val < min_value:
        raise ValueError("%s must be >= %d, got %d" % (field_name, min_value, val))
    if max_value is not None and val > max_value:
        raise ValueError("%s must be <= %d, got %d" % (field_name, max_value, val))
    return val


def _require_finite_decimal(
    val: Any,
    field_name: str,
    *,
    allow_zero: bool = True,
    strictly_positive: bool = False,
) -> Decimal:
    if isinstance(val, bool) or not isinstance(val, (int, float, str, Decimal)):
        raise ValueError("%s must be a numeric value (not bool), got %s" % (field_name, type(val).__name__))
    if isinstance(val, float) and not math.isfinite(val):
        raise ValueError("%s must be finite, got %r" % (field_name, val))
    try:
        dec = Decimal(str(val).strip()) if isinstance(val, (str, float)) else Decimal(val)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("%s is not a valid decimal number: %r" % (field_name, val)) from exc
    if not dec.is_finite():
        raise ValueError("%s must be finite, got %r" % (field_name, val))
    if strictly_positive and dec <= 0:
        raise ValueError("%s must be > 0, got %s" % (field_name, dec))
    if not allow_zero and dec == 0:
        raise ValueError("%s must be non-zero" % field_name)
    if dec < 0:
        raise ValueError("%s must be non-negative, got %s" % (field_name, dec))
    return dec


PHYSICAL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/:+-]*$")


def _validate_model_id(val: Any, field_name: str) -> str:
    if not isinstance(val, str):
        raise ValueError("%s must be a string" % field_name)
    cleaned = val.strip()
    if not cleaned or not ID_RE.match(cleaned) or ".." in cleaned:
        raise ValueError("Invalid %s: %r" % (field_name, val))
    return cleaned


def _validate_physical_model_id(val: Any, field_name: str) -> str:
    """Validate an upstream physical model ID, allowing Ollama-style ``:tag`` suffixes."""
    if not isinstance(val, str):
        raise ValueError("%s must be a string" % field_name)
    cleaned = val.strip()
    if not cleaned or not PHYSICAL_ID_RE.match(cleaned) or ".." in cleaned:
        raise ValueError("Invalid %s: %r" % (field_name, val))
    return cleaned


def _effective_origin(url: str) -> tuple[str, str, int]:
    p = urllib.parse.urlsplit(url)
    scheme = (p.scheme or "").lower()
    host = (p.hostname or "").lower().rstrip(".")
    port = p.port or (443 if scheme == "https" else 80)
    return scheme, host, port


def _is_trusted_nearai_host(url: str, configured_url: str) -> bool:
    """Allow NEAR AI credentials only to the configured origin or https://*.near.ai:443."""
    scheme, host, port = _effective_origin(url)
    cfg_scheme, cfg_host, cfg_port = _effective_origin(configured_url)
    if not host:
        return False
    if (scheme, host, port) == (cfg_scheme, cfg_host, cfg_port):
        return True
    if scheme == "https" and port == 443 and (host == "near.ai" or host.endswith(".near.ai")):
        return True
    return False


def _transport_class_for_url(url: str) -> str:
    """Derive transport_class strictly from a validated URL."""
    p = urllib.parse.urlsplit(url)
    host = (p.hostname or "").lower().rstrip(".")
    if _is_loopback_host(host):
        return "loopback"
    if _is_private_lan_host(host):
        return "lan"
    if p.scheme == "https":
        return "remote_https"
    raise ValueError("Unsupported transport for URL %r" % url)


def _is_host_in_trusted_lan(url: str, cfg: dict[str, Any]) -> bool:
    """Check if a private LAN host is explicitly listed in trusted user config."""
    raw = cfg.get("trusted_lan_hosts")
    if not isinstance(raw, (list, tuple, set, frozenset)):
        return False
    p = urllib.parse.urlsplit(url)
    host = (p.hostname or "").lower().rstrip(".")
    port = p.port or (443 if p.scheme == "https" else 80)
    host_port = "%s:%d" % (host, port)
    normalized = {str(h).strip().lower().rstrip(".") for h in raw if isinstance(h, str) and h.strip()}
    return host in normalized or host_port in normalized


def _normalize_catalog_index(catalog: Any) -> dict[str, dict[str, Any]]:
    """Build a lowercase model-id -> catalog-entry dict from list or dict catalog shapes."""
    items: list[Any] = []
    if isinstance(catalog, dict):
        raw_models = catalog.get("models")
        if isinstance(raw_models, list):
            items = raw_models
    elif isinstance(catalog, (list, tuple)):
        items = list(catalog)
    out: dict[str, dict[str, Any]] = {}
    for entry in items:
        if isinstance(entry, dict):
            mid = entry.get("id")
            if isinstance(mid, str) and mid.strip():
                out[mid.strip().lower()] = entry
    return out


# ---------------------------------------------------------------------------
# Errors & Core Data Structures
# ---------------------------------------------------------------------------


class PricingUnavailableError(ValueError):
    """Raised when a non-free route lacks prompt/completion pricing under an active SpendFuse."""


@dataclass(frozen=True)
class UpstreamTarget:
    """Validated physical upstream destination. Secret ``api_key`` is never shown in ``__repr__``."""

    name: str
    preset: str
    base_url: str
    peer: str
    transport_class: str
    api_key_env: str = ""
    api_key: str = ""
    optional: bool = False
    max_concurrency: int | None = None
    upstream_timeout: float = _DEFAULT_UPSTREAM_TIMEOUT
    force_strip_effort: bool = False
    is_local_ref: bool = False
    semaphore: threading.Semaphore | None = field(default=None, compare=False, hash=False, repr=False)

    def __repr__(self) -> str:
        return (
            "UpstreamTarget(name=%r, preset=%r, base_url=%r, peer=%r, "
            "transport_class=%r, api_key_env=%r, api_key=%r, optional=%r, "
            "max_concurrency=%r, upstream_timeout=%r, force_strip_effort=%r)"
            % (
                self.name,
                self.preset,
                self.base_url,
                self.peer,
                self.transport_class,
                self.api_key_env,
                "***" if self.api_key else "",
                self.optional,
                self.max_concurrency,
                self.upstream_timeout,
                self.force_strip_effort,
            )
        )


@dataclass(frozen=True)
class ModelRoute:
    """Validated virtual model route bound to an ``UpstreamTarget``."""

    virtual_model_id: str
    upstream_name: str
    physical_model_id: str
    policy: str
    effective_trust: str
    e2ee: bool
    tools: bool
    streaming: bool
    context_length: int
    max_output_tokens: int
    prompt_price: Decimal | None
    completion_price: Decimal | None
    free: bool
    fallback_models: tuple[str, ...]
    allow_local_to_external: bool = False


@dataclass(frozen=True)
class RouteTable:
    """Compiled immutable routing lookup table for a single router session."""

    targets: dict[str, UpstreamTarget]
    active_routes: dict[str, ModelRoute]
    _lower_to_id: dict[str, str] = field(default_factory=dict, repr=False)

    def get_route(self, virtual_model_id: str) -> ModelRoute | None:
        if not isinstance(virtual_model_id, str):
            return None
        if virtual_model_id in self.active_routes:
            return self.active_routes[virtual_model_id]
        canon = self._lower_to_id.get(virtual_model_id.strip().lower())
        return self.active_routes.get(canon) if canon else None

    def get_fallbacks(self, virtual_model_id: str) -> tuple[ModelRoute, ...]:
        route = self.get_route(virtual_model_id)
        if route is None:
            return ()
        out: list[ModelRoute] = []
        for fb_id in route.fallback_models:
            fb_route = self.get_route(fb_id)
            if fb_route is not None:
                out.append(fb_route)
        return tuple(out)


@dataclass(frozen=True)
class CompiledRouterLaunch:
    """Result of compiling and validating a ``kind: 'router'`` profile."""

    route_table: RouteTable
    plan: dict[str, Any]
    default_model: str
    synthetic_catalog: list[dict[str, Any]]
    scrub_env_vars: frozenset[str]
    max_spend_usd: Decimal | None
    attestation_required: bool
    warnings: list[str]
    skipped_upstreams: list[str]
    has_nearai_upstream: bool
    has_e2ee_route: bool


# ---------------------------------------------------------------------------
# Adapter for settings_sync.py
# ---------------------------------------------------------------------------


def route_to_catalog_model(route: ModelRoute) -> dict[str, Any]:
    """Emit the exact catalog metadata shape consumed by ``settings_sync.py``."""
    return {
        "id": route.virtual_model_id,
        "context_length": route.context_length,
        "max_output_length": route.max_output_tokens,
        "prompt_price": float(route.prompt_price) if route.prompt_price is not None else None,
        "completion_price": float(route.completion_price) if route.completion_price is not None else None,
    }


# ---------------------------------------------------------------------------
# Reservation-based SpendFuse (Decimal arithmetic, per-GatewayProxy session)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SpendReservation:
    reservation_id: str
    reserved_usd: Decimal
    created_at: float


class SpendFuse:
    """Thread-safe, reservation-based per-session USD spend fuse using ``Decimal``."""

    def __init__(self, max_spend_usd: Decimal | float | str | int, state_file: Path | None = None) -> None:
        self.max_spend_usd = _require_finite_decimal(
            max_spend_usd, "max_spend_usd", allow_zero=False, strictly_positive=True
        )
        self._lock = threading.Lock()
        self._committed = Decimal("0")
        self._reservations: dict[str, Decimal] = {}

        self._state_file = state_file
        self._write_lock = threading.Lock()
        self._publish()

    def _publish(self) -> None:
        if self._state_file is None:
            return
        # Serialize publishers before sampling so an older snapshot cannot win.
        with self._write_lock:
            state = self.snapshot()
            state["updated_at"] = datetime.now(timezone.utc).isoformat()
            try:
                safe_atomic_write_text(self._state_file, json.dumps(state), mode=0o600)
            except (OSError, ValueError):
                pass

    def estimate_max_attempt_cost(
        self,
        route: ModelRoute,
        request_body_bytes: int,
        requested_max_output: int | None = None,
    ) -> tuple[Decimal, int]:
        """Compute conservative upper-bound attempt cost (USD) and effective output token cap."""
        if requested_max_output is not None:
            if isinstance(requested_max_output, bool) or not isinstance(requested_max_output, int):
                raise ValueError("requested_max_output must be an integer or None")
            eff_max_out = min(max(1, requested_max_output), route.max_output_tokens)
        else:
            eff_max_out = route.max_output_tokens

        if route.free:
            return Decimal("0"), eff_max_out

        if route.prompt_price is None or route.completion_price is None:
            raise PricingUnavailableError(
                "Pricing unavailable for non-free route %r under active SpendFuse" % route.virtual_model_id
            )

        # Conservative text/multimodal upper-bound heuristic: treat ~2 bytes as 1 token
        # plus fixed framing overhead, clamped to route.context_length so large base64
        # image/audio payloads stay finite and never overflow Decimal or over-reserve.
        body_bytes = max(0, int(request_body_bytes))
        in_tok = min(route.context_length, max(1, (body_bytes // 2) + 256))
        max_cost = (Decimal(in_tok) * route.prompt_price) + (Decimal(eff_max_out) * route.completion_price)
        return max_cost, eff_max_out

    def reserve(self, max_cost_usd: Decimal) -> SpendReservation | None:
        """Atomically reserve ``max_cost_usd`` against remaining session budget."""
        amount = _require_finite_decimal(max_cost_usd, "max_cost_usd", allow_zero=True)
        with self._lock:
            outstanding = sum(self._reservations.values(), Decimal("0"))
            if self._committed + outstanding + amount > self.max_spend_usd:
                return None
            rid = secrets.token_hex(12)
            self._reservations[rid] = amount
            reservation = SpendReservation(reservation_id=rid, reserved_usd=amount, created_at=time.monotonic())
        self._publish()
        return reservation

    def settle(self, reservation: SpendReservation, actual_cost_usd: Decimal | None) -> None:
        """Settle a reservation at most once (idempotent).

        When ``actual_cost_usd`` is ``None`` (missing usage / mid-stream abort on a
        potentially billable call), the conservative reservation is retained in
        ``_committed``.
        """
        with self._lock:
            reserved = self._reservations.pop(reservation.reservation_id, None)
            if reserved is None:
                return
            if actual_cost_usd is None:
                self._committed += reserved
            else:
                actual = _require_finite_decimal(actual_cost_usd, "actual_cost_usd", allow_zero=True)
                self._committed += actual
        self._publish()

    def snapshot(self) -> dict[str, str]:
        """Return a thread-safe stringified snapshot of fuse accounting."""
        with self._lock:
            outstanding = sum(self._reservations.values(), Decimal("0"))
            remaining = max(Decimal("0"), self.max_spend_usd - self._committed - outstanding)
            return {
                "max_spend_usd": str(self.max_spend_usd),
                "committed_usd": str(self._committed),
                "outstanding_reserved_usd": str(outstanding),
                "remaining_usd": str(remaining),
                "active_reservations": str(len(self._reservations)),
            }


# ---------------------------------------------------------------------------
# Upstream resolution & trust derivation
# ---------------------------------------------------------------------------


def _probe_upstream_reachable(url: str, timeout: float = 2.0) -> bool:
    """Fast best-effort GET <url>/models reachability check for optional runtime pruning."""
    req = urllib.request.Request(url.rstrip("/") + "/models", method="GET")
    try:
        with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as resp:
            return 200 <= getattr(resp, "status", 200) < 500
    except urllib.error.HTTPError as exc:
        # 401/403 proves the server is reachable even if unauthenticated
        return exc.code in (401, 403, 404, 405)
    except Exception:
        return False


def _derive_effective_trust(
    *,
    target: UpstreamTarget,
    physical_model_id: str,
    catalog_index: dict[str, dict[str, Any]],
    offline: bool,
    attestation_required: bool,
) -> str:
    """Derive authoritative effective trust strictly from verified origin + catalog metadata."""
    if target.preset == "nearai":
        entry = catalog_index.get(physical_model_id.strip().lower())
        if entry is not None:
            if _is_tee_model(entry):
                return "tee"
            provider = str(entry.get("provider_type") or "").strip().lower()
            if provider in ("", "unknown", "legacy", "sglang"):
                return "unknown"
            return "external"
        if offline and not attestation_required:
            if physical_model_id.strip().lower() in KNOWN_TEE_MODELS_OFFLINE:
                return "tee"
        return "unknown"

    if target.transport_class in ("loopback", "lan") and (target.preset in LOCAL_PRESETS or target.is_local_ref):
        return "local"

    if target.transport_class == "remote_https":
        return "external"

    return "unknown"


def _resolve_upstream(
    name: str,
    spec: Any,
    *,
    cfg: dict[str, Any],
    env: dict[str, str],
    allow_lan: bool,
) -> tuple[UpstreamTarget, set[str]]:
    """Validate and resolve one upstream entry; return ``(target, scrub_env_vars)``."""
    if not _NAME_RE.match(name):
        raise ValueError("Invalid upstream name: %r" % name)
    if not isinstance(spec, dict):
        raise ValueError("Upstream %r must be a JSON object" % name)
    _check_unknown_keys(spec, _UPSTREAM_KEYS, "upstream %r" % name)

    optional = _require_bool(spec.get("optional", False), "upstream.%s.optional" % name)
    raw_max_conc = spec.get("max_concurrency")
    max_concurrency: int | None = None
    if raw_max_conc is not None:
        max_concurrency = _require_int(
            raw_max_conc,
            "upstream.%s.max_concurrency" % name,
            min_value=1,
            max_value=_MAX_CONCURRENCY_LIMIT,
        )

    raw_timeout = spec.get("upstream_timeout", _DEFAULT_UPSTREAM_TIMEOUT)
    timeout_dec = _require_finite_decimal(
        raw_timeout, "upstream.%s.upstream_timeout" % name, allow_zero=False, strictly_positive=True
    )
    upstream_timeout = float(timeout_dec)
    if upstream_timeout > _MAX_UPSTREAM_TIMEOUT:
        raise ValueError(
            "upstream.%s.upstream_timeout exceeds maximum %.1fs" % (name, _MAX_UPSTREAM_TIMEOUT)
        )

    force_strip_effort = _require_bool(
        spec.get("force_strip_effort", False), "upstream.%s.force_strip_effort" % name
    )

    scrub_vars: set[str] = set()
    upstream_ref = spec.get("upstream_ref")
    preset_raw = spec.get("preset")
    raw_url = spec.get("url")
    raw_key_env = spec.get("api_key_env")

    # Case 1: Trusted user-config upstream_ref
    if upstream_ref is not None:
        if preset_raw is not None or raw_url is not None or raw_key_env is not None:
            raise ValueError(
                "upstream %r using 'upstream_ref' must not also specify preset/url/api_key_env" % name
            )
        if not isinstance(upstream_ref, str) or not _NAME_RE.match(upstream_ref):
            raise ValueError("upstream.%s.upstream_ref is invalid: %r" % (name, upstream_ref))
        cfg_upstreams = cfg.get("upstreams")
        if not isinstance(cfg_upstreams, dict) or upstream_ref not in cfg_upstreams:
            raise ValueError(
                "upstream %r references unknown user config upstream_ref %r" % (name, upstream_ref)
            )
        ref_cfg = cfg_upstreams[upstream_ref]
        if not isinstance(ref_cfg, dict):
            raise ValueError("user config upstreams.%s must be an object" % upstream_ref)
        ref_url = ref_cfg.get("url")
        if not isinstance(ref_url, str) or not ref_url.strip():
            raise ValueError("user config upstreams.%s must define 'url'" % upstream_ref)
        ref_allow_lan = bool(allow_lan or ref_cfg.get("allow_lan") is True or _is_host_in_trusted_lan(ref_url, cfg))
        validated_url = _validate_gateway_url(ref_url, allow_lan=ref_allow_lan)
        transport = _transport_class_for_url(validated_url)
        ref_key_env = str(ref_cfg.get("api_key_env") or "").strip()
        api_key = ""
        if ref_key_env:
            if not _ENV_VAR_RE.match(ref_key_env):
                raise ValueError("user config upstreams.%s has invalid api_key_env %r" % (upstream_ref, ref_key_env))
            scrub_vars.add(ref_key_env)
            api_key = (env.get(ref_key_env) or "").strip()
        ref_peer = str(spec.get("peer") or ref_cfg.get("peer") or ("local" if transport in ("loopback", "lan") else upstream_ref)).strip().lower()
        ref_strip = force_strip_effort or bool(ref_cfg.get("force_strip_effort") is True)
        target = UpstreamTarget(
            name=name,
            preset="custom_ref",
            base_url=validated_url,
            peer=ref_peer,
            transport_class=transport,
            api_key_env=ref_key_env,
            api_key=api_key,
            optional=optional,
            max_concurrency=max_concurrency,
            upstream_timeout=upstream_timeout,
            force_strip_effort=ref_strip,
            is_local_ref=(transport in ("loopback", "lan")),
            semaphore=threading.Semaphore(max_concurrency) if max_concurrency is not None else None,
        )
        return target, scrub_vars

    # Case 2: Preset-based upstream
    if not isinstance(preset_raw, str) or preset_raw.strip().lower() not in ALL_PRESETS:
        raise ValueError(
            "upstream %r must specify a valid 'preset' (%s) or 'upstream_ref'"
            % (name, ", ".join(sorted(ALL_PRESETS)))
        )
    preset = preset_raw.strip().lower()
    peer = str(spec.get("peer") or PRESET_DEFAULT_PEER[preset]).strip().lower()

    if preset == "nearai":
        configured_near = str(cfg.get("gateway_url") or DEFAULT_GATEWAY).strip()
        candidate_url = str(raw_url).strip() if raw_url is not None else configured_near
        validated_url = _validate_gateway_url(candidate_url, allow_lan=False)
        if not _is_trusted_nearai_host(validated_url, configured_near):
            raise ValueError(
                "upstream %r with preset 'nearai' cannot bind NEAR AI credentials to untrusted origin %r"
                % (name, validated_url)
            )
        if raw_key_env is not None and str(raw_key_env).strip() not in ("", "NEAR_AI_KEY"):
            raise ValueError(
                "upstream %r with preset 'nearai' may only use 'NEAR_AI_KEY' (or omit api_key_env)" % name
            )
        scrub_vars.add("NEAR_AI_KEY")
        api_key = (env.get("NEAR_AI_KEY") or str(cfg.get("api_key") or "")).strip()
        target = UpstreamTarget(
            name=name,
            preset=preset,
            base_url=validated_url,
            peer=peer,
            transport_class=_transport_class_for_url(validated_url),
            api_key_env="NEAR_AI_KEY",
            api_key=api_key,
            optional=optional,
            max_concurrency=max_concurrency,
            upstream_timeout=upstream_timeout,
            force_strip_effort=force_strip_effort,
            semaphore=threading.Semaphore(max_concurrency) if max_concurrency is not None else None,
        )
        return target, scrub_vars

    if preset in TRUSTED_PRESET_ORIGINS:
        expected_origin, expected_env, default_url = TRUSTED_PRESET_ORIGINS[preset]
        candidate_url = str(raw_url).strip() if raw_url is not None else default_url
        validated_url = _validate_gateway_url(candidate_url, allow_lan=False)
        actual_origin = _effective_origin(validated_url)
        if actual_origin != expected_origin:
            raise ValueError(
                "upstream %r preset %r requires origin %s://%s:%d, got %r"
                % (name, preset, expected_origin[0], expected_origin[1], expected_origin[2], validated_url)
            )
        if raw_key_env is not None:
            key_env = str(raw_key_env).strip()
            if key_env != expected_env:
                raise ValueError(
                    "upstream %r preset %r requires api_key_env=%r, got %r"
                    % (name, preset, expected_env, key_env)
                )
        scrub_vars.add(expected_env)
        api_key = (env.get(expected_env) or "").strip()
        target = UpstreamTarget(
            name=name,
            preset=preset,
            base_url=validated_url,
            peer=peer,
            transport_class=_transport_class_for_url(validated_url),
            api_key_env=expected_env,
            api_key=api_key,
            optional=optional,
            max_concurrency=max_concurrency,
            upstream_timeout=upstream_timeout,
            force_strip_effort=(force_strip_effort or preset == "anthropic"),
            semaphore=threading.Semaphore(max_concurrency) if max_concurrency is not None else None,
        )
        return target, scrub_vars

    # Local presets (ollama, mlx, lmstudio, llama-server)
    if raw_key_env is not None:
        key_env = str(raw_key_env).strip()
        if key_env in BOUND_KEY_ENV_TO_PRESET or key_env == "NEAR_AI_KEY":
            raise ValueError(
                "upstream %r local preset %r cannot use cloud credential env var %r"
                % (name, preset, key_env)
            )
        raise ValueError(
            "upstream %r local preset %r cannot specify arbitrary api_key_env %r in a profile; "
            "use trusted user config upstream_ref" % (name, preset, key_env)
        )

    candidate_url = str(raw_url).strip() if raw_url is not None else DEFAULT_LOCAL_URLS[preset]
    p_cand = urllib.parse.urlsplit(candidate_url)
    host = (p_cand.hostname or "").lower().rstrip(".")
    lan_authorized = bool(allow_lan or _is_host_in_trusted_lan(candidate_url, cfg))
    if _is_private_lan_host(host) and not lan_authorized:
        raise ValueError(
            "upstream %r targets private LAN host %r without authorization; "
            "pass --allow-lan or add host to trusted_lan_hosts in user config" % (name, host)
        )
    validated_url = _validate_gateway_url(candidate_url, allow_lan=lan_authorized)
    transport = _transport_class_for_url(validated_url)
    if transport == "remote_https":
        raise ValueError(
            "upstream %r local preset %r must target loopback or authorized LAN, not remote host %r"
            % (name, preset, validated_url)
        )
    target = UpstreamTarget(
        name=name,
        preset=preset,
        base_url=validated_url,
        peer=peer,
        transport_class=transport,
        api_key_env="",
        api_key="",
        optional=optional,
        max_concurrency=max_concurrency,
        upstream_timeout=upstream_timeout,
        force_strip_effort=force_strip_effort,
        semaphore=threading.Semaphore(max_concurrency) if max_concurrency is not None else None,
    )
    return target, scrub_vars


# ---------------------------------------------------------------------------
# Fallback cycle detection & validation
# ---------------------------------------------------------------------------


def _detect_fallback_cycles(routes: dict[str, ModelRoute]) -> None:
    """Reject self-fallback and any cycle in the fallback graph."""
    visiting: set[str] = set()
    visited: set[str] = set()

    def dfs(vid: str, stack: list[str]) -> None:
        visiting.add(vid)
        route = routes[vid]
        for fb in route.fallback_models:
            if fb == vid:
                raise ValueError("Route %r cannot fall back to itself" % vid)
            if fb not in routes:
                continue
            if fb in visiting:
                cycle = " -> ".join(stack[stack.index(fb):] + [fb]) if fb in stack else "%s -> %s" % (vid, fb)
                raise ValueError("Fallback cycle detected: %s" % cycle)
            if fb not in visited:
                dfs(fb, stack + [fb])
        visiting.discard(vid)
        visited.add(vid)

    for vid in routes:
        if vid not in visited:
            dfs(vid, [vid])


def _validate_fallbacks(routes: dict[str, ModelRoute]) -> None:
    """Validate flat single-hop fallback policy, capability parity, and E2EE preservation."""
    for vid, primary in routes.items():
        for fb_id in primary.fallback_models:
            if fb_id.lower() == vid.lower():
                raise ValueError("Route %r cannot fall back to itself" % vid)
            cand = routes.get(fb_id)
            if cand is None:
                raise ValueError("Route %r references unknown fallback model %r" % (vid, fb_id))
            if not evaluate_router_fallback_allowed(
                primary.effective_trust,
                cand.effective_trust,
                allow_local_to_external=primary.allow_local_to_external,
            ):
                raise ValueError(
                    "Disallowed fallback %r (%s) -> %r (%s) under canonical trust policy"
                    % (vid, primary.effective_trust, fb_id, cand.effective_trust)
                )
            if primary.e2ee and not cand.e2ee:
                raise ValueError(
                    "Disallowed E2EE-to-plaintext fallback: %r (e2ee=True) -> %r (e2ee=False)"
                    % (vid, fb_id)
                )
            if cand.context_length < primary.context_length:
                raise ValueError(
                    "Fallback %r context_length (%d) < primary %r (%d)"
                    % (fb_id, cand.context_length, vid, primary.context_length)
                )
            if cand.max_output_tokens < primary.max_output_tokens:
                raise ValueError(
                    "Fallback %r max_output_tokens (%d) < primary %r (%d)"
                    % (fb_id, cand.max_output_tokens, vid, primary.max_output_tokens)
                )
            if primary.tools and not cand.tools:
                raise ValueError("Fallback %r lacks required tools capability of %r" % (fb_id, vid))
            if primary.streaming and not cand.streaming:
                raise ValueError("Fallback %r lacks required streaming capability of %r" % (fb_id, vid))

    _detect_fallback_cycles(routes)


# ---------------------------------------------------------------------------
# Main compiler entry point
# ---------------------------------------------------------------------------


def compile_router_profile(
    profile_dict: dict[str, Any],
    *,
    cfg: dict[str, Any] | None = None,
    catalog: Any = None,
    allow_lan: bool = False,
    runtime_check: bool = False,
    offline: bool = False,
    env: dict[str, str] | None = None,
    cap: int = CAP_FALLBACK,
) -> CompiledRouterLaunch:
    """Strictly validate and compile a ``schema_version: 1, kind: 'router'`` profile."""
    if not isinstance(profile_dict, dict):
        raise ValueError("Router profile must be a JSON object")

    _reject_literal_api_key(profile_dict)
    _check_unknown_keys(profile_dict, _TOP_LEVEL_KEYS, "router profile")

    schema_ver = _require_int(profile_dict.get("schema_version"), "schema_version")
    if schema_ver != ROUTER_SCHEMA_VERSION:
        raise ValueError(
            "Unsupported router schema_version %r (expected %d)" % (schema_ver, ROUTER_SCHEMA_VERSION)
        )
    kind = profile_dict.get("kind")
    if kind != ROUTER_KIND:
        raise ValueError("Expected kind=%r, got %r" % (ROUTER_KIND, kind))

    attestation_required = _require_bool(profile_dict.get("attestation_required", False), "attestation_required")

    max_spend_usd: Decimal | None = None
    if profile_dict.get("max_spend_usd") is not None:
        max_spend_usd = _require_finite_decimal(
            profile_dict["max_spend_usd"], "max_spend_usd", allow_zero=False, strictly_positive=True
        )

    raw_upstreams = profile_dict.get("upstreams")
    if not isinstance(raw_upstreams, dict) or not raw_upstreams:
        raise ValueError("Router profile 'upstreams' must be a non-empty object")

    raw_routes = profile_dict.get("routes")
    if not isinstance(raw_routes, list) or not raw_routes:
        raise ValueError("Router profile 'routes' must be a non-empty list")

    raw_tiers = profile_dict.get("tiers") or {}
    if not isinstance(raw_tiers, dict):
        raise ValueError("Router profile 'tiers' must be an object")
    unknown_tiers = sorted(set(raw_tiers.keys()) - set(TIER_APPEND_ORDER))
    if unknown_tiers:
        raise ValueError("Unknown tier key(s): %s" % ", ".join(unknown_tiers))

    raw_launch = profile_dict.get("launch") or {}
    if not isinstance(raw_launch, dict):
        raise ValueError("Router profile 'launch' must be an object")
    _check_unknown_keys(raw_launch, _LAUNCH_KEYS, "launch")

    eff_cfg = cfg if isinstance(cfg, dict) else {}
    eff_env = dict(os.environ) if env is None else env
    catalog_index = _normalize_catalog_index(catalog)

    warnings: list[str] = []
    skipped_upstreams: list[str] = []
    scrub_env_vars: set[str] = set()
    active_targets: dict[str, UpstreamTarget] = {}

    for up_name, up_spec in raw_upstreams.items():
        target, up_scrub = _resolve_upstream(up_name, up_spec, cfg=eff_cfg, env=eff_env, allow_lan=allow_lan)
        # Always scrub every upstream env var (including optional/skipped targets)
        scrub_env_vars.update(up_scrub)

        if target.optional:
            if target.api_key_env and not target.api_key:
                skipped_upstreams.append(up_name)
                warnings.append(
                    "Skipped optional upstream %r: env var %s is unset" % (up_name, target.api_key_env)
                )
                continue
            if runtime_check and not _probe_upstream_reachable(target.base_url):
                skipped_upstreams.append(up_name)
                warnings.append(
                    "Skipped optional upstream %r: unreachable at %s" % (up_name, target.base_url)
                )
                continue

        active_targets[up_name] = target

    # Parse all routes first to enforce global syntax and case-insensitive ID uniqueness
    skipped_set = set(skipped_upstreams)
    skipped_route_ids: set[str] = set()
    seen_ids_lower: dict[str, str] = {}
    parsed_routes: list[tuple[str, str, dict[str, Any]]] = []

    for idx, rspec in enumerate(raw_routes):
        ctx = "routes[%d]" % idx
        if not isinstance(rspec, dict):
            raise ValueError("%s must be a JSON object" % ctx)
        _check_unknown_keys(rspec, _ROUTE_KEYS, ctx)

        vid = _validate_model_id(rspec.get("virtual_model_id"), "%s.virtual_model_id" % ctx)
        vid_low = vid.lower()
        if vid_low in seen_ids_lower:
            raise ValueError(
                "Duplicate virtual_model_id (case-insensitive): %r conflicts with %r"
                % (vid, seen_ids_lower[vid_low])
            )
        seen_ids_lower[vid_low] = vid

        up_name = rspec.get("upstream")
        if not isinstance(up_name, str) or up_name not in raw_upstreams:
            raise ValueError("%s.upstream %r is not defined in 'upstreams'" % (ctx, up_name))

        _validate_physical_model_id(rspec.get("physical_model_id"), "%s.physical_model_id" % ctx)
        if up_name in skipped_set:
            skipped_route_ids.add(vid)
            continue
        parsed_routes.append((vid, up_name, rspec))

    if not parsed_routes:
        raise ValueError("No active routes remain after pruning optional upstreams")

    # Build validated active ModelRoute objects
    active_routes: dict[str, ModelRoute] = {}
    for vid, up_name, rspec in parsed_routes:
        ctx = "route %r" % vid
        target = active_targets[up_name]
        phys_id = _validate_physical_model_id(rspec["physical_model_id"], "%s.physical_model_id" % ctx)

        policy = rspec.get("policy", "general")
        if not isinstance(policy, str) or policy not in VALID_POLICIES:
            raise ValueError("%s.policy must be one of %s" % (ctx, ", ".join(sorted(VALID_POLICIES))))

        e2ee = _require_bool(rspec.get("e2ee", False), "%s.e2ee" % ctx)
        tools = _require_bool(rspec.get("tools", True), "%s.tools" % ctx)
        streaming = _require_bool(rspec.get("streaming", True), "%s.streaming" % ctx)
        free = _require_bool(rspec.get("free", False), "%s.free" % ctx)
        allow_l2e = _require_bool(rspec.get("allow_local_to_external", False), "%s.allow_local_to_external" % ctx)

        context_length = _require_int(rspec.get("context_length"), "%s.context_length" % ctx, min_value=2)
        max_output_tokens = _require_int(rspec.get("max_output_tokens"), "%s.max_output_tokens" % ctx, min_value=1)
        if context_length <= max_output_tokens:
            raise ValueError(
                "%s context_length (%d) must be > max_output_tokens (%d)"
                % (ctx, context_length, max_output_tokens)
            )

        prompt_price: Decimal | None = None
        if rspec.get("prompt_price") is not None:
            prompt_price = _require_finite_decimal(rspec["prompt_price"], "%s.prompt_price" % ctx, allow_zero=True)
        completion_price: Decimal | None = None
        if rspec.get("completion_price") is not None:
            completion_price = _require_finite_decimal(
                rspec["completion_price"], "%s.completion_price" % ctx, allow_zero=True
            )

        raw_fbs = rspec.get("fallback_models") or []
        if not isinstance(raw_fbs, list):
            raise ValueError("%s.fallback_models must be a list" % ctx)
        fbs: list[str] = []
        seen_fb: set[str] = set()
        for fb in raw_fbs:
            fb_id = _validate_model_id(fb, "%s.fallback_models[]" % ctx)
            if fb_id.lower() == vid.lower():
                raise ValueError("Route %r cannot fall back to itself" % vid)
            if fb_id in skipped_route_ids:
                warnings.append(
                    "Pruned fallback %r from route %r (optional upstream skipped)" % (fb_id, vid)
                )
                continue
            if fb_id.lower() not in seen_fb:
                seen_fb.add(fb_id.lower())
                fbs.append(fb_id)

        effective_trust = _derive_effective_trust(
            target=target,
            physical_model_id=phys_id,
            catalog_index=catalog_index,
            offline=offline,
            attestation_required=attestation_required,
        )

        if policy == "tee_required" and effective_trust != "tee":
            raise ValueError(
                "Route %r requires policy='tee_required', but derived effective_trust is %r "
                "(upstream=%r, physical_model_id=%r)"
                % (vid, effective_trust, target.name, phys_id)
            )
        if policy == "local_restricted" and effective_trust not in ("local", "tee"):
            raise ValueError(
                "Route %r requires policy='local_restricted', but derived effective_trust is %r"
                % (vid, effective_trust)
            )

        active_routes[vid] = ModelRoute(
            virtual_model_id=vid,
            upstream_name=up_name,
            physical_model_id=phys_id,
            policy=policy,
            effective_trust=effective_trust,
            e2ee=e2ee,
            tools=tools,
            streaming=streaming,
            context_length=context_length,
            max_output_tokens=max_output_tokens,
            prompt_price=prompt_price,
            completion_price=completion_price,
            free=free,
            fallback_models=tuple(fbs),
            allow_local_to_external=allow_l2e,
        )

    # Validate fallback policy, capabilities, E2EE preservation, and cycle freedom
    _validate_fallbacks(active_routes)

    # Strict attestation enforcement across every reachable route
    if attestation_required:
        for vid, route in active_routes.items():
            if route.effective_trust != "tee":
                raise ValueError(
                    "Profile has attestation_required=True, but route %r has effective_trust=%r"
                    % (vid, route.effective_trust)
                )

    # Revalidate tiers (prune references to skipped optional routes, error on unknown IDs)
    resolved_tiers: dict[str, str] = {}
    for tier in TIER_APPEND_ORDER:
        tval = raw_tiers.get(tier)
        if tval is None or tval == "":
            continue
        t_id = _validate_model_id(tval, "tiers.%s" % tier)
        if t_id in skipped_route_ids:
            warnings.append("Pruned tier %s=%r (optional upstream skipped)" % (tier, t_id))
            continue
        if t_id not in active_routes:
            raise ValueError("Tier %s references unknown virtual_model_id %r" % (tier, t_id))
        resolved_tiers[tier] = t_id

    # Revalidate default launch model deterministically
    selected_ids = list(active_routes.keys())
    raw_default = raw_launch.get("model")
    if raw_default is not None:
        default_id = _validate_model_id(raw_default, "launch.model")
        if default_id in skipped_route_ids:
            default_model = selected_ids[0]
            warnings.append(
                "Default launch.model %r was on a skipped optional upstream; selected %r instead"
                % (default_id, default_model)
            )
        elif default_id not in active_routes:
            raise ValueError("launch.model references unknown virtual_model_id %r" % default_id)
        else:
            default_model = default_id
    else:
        default_model = selected_ids[0]

    # Exact slot cap enforcement (no silent eviction in router v1)
    # Note: plan_slots keeps unique selected_ids + distinct tier-only models; check both!
    all_slot_ids = list(selected_ids)
    for t_id in resolved_tiers.values():
        if t_id not in active_routes and t_id not in all_slot_ids:
            all_slot_ids.append(t_id)

    plan = plan_slots(selected_ids, resolved_tiers, cap)
    if not plan["fits"]:
        evicted = list(plan.get("evicted_models") or []) + [
            "%s (tier)" % t for t in (plan.get("evicted_tiers") or [])
        ]
        raise ValueError(
            "Router profile exceeds %d-model slot cap (%d total); evicted: %s"
            % (cap, plan["total"], ", ".join(evicted) or "unknown")
        )

    lower_to_id = {vid.lower(): vid for vid in active_routes}
    route_table = RouteTable(
        targets=active_targets,
        active_routes=active_routes,
        _lower_to_id=lower_to_id,
    )
    synthetic_catalog = [route_to_catalog_model(r) for r in active_routes.values()]
    has_nearai = any(t.preset == "nearai" for t in active_targets.values())
    has_e2ee = any(r.e2ee for r in active_routes.values())

    return CompiledRouterLaunch(
        route_table=route_table,
        plan=plan,
        default_model=default_model,
        synthetic_catalog=synthetic_catalog,
        scrub_env_vars=frozenset(scrub_env_vars),
        max_spend_usd=max_spend_usd,
        attestation_required=attestation_required,
        warnings=warnings,
        skipped_upstreams=skipped_upstreams,
        has_nearai_upstream=has_nearai,
        has_e2ee_route=has_e2ee,
    )
