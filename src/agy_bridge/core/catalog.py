"""Unified model catalog loading, probing, filtering, slot planning, and formatting."""
from __future__ import annotations

import argparse
import fnmatch
import getpass
import hmac
import http.client
import http.server
import io
import ipaddress
import json
import math
import os
import posixpath
import random
import re
import secrets
import select
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from pathlib import Path
try:
    import fcntl as _fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    _fcntl = None
from agy_bridge.attestation.evidence import redact_secrets
from agy_bridge.core import config as _config
from agy_bridge.core.config import (
    bold, cyan, die, dim, err, green, info, red, warn, yellow,
    CAP_FALLBACK, DEFAULT_GATEWAY, DEFAULT_TTL, ID_RE, MAX_API_RESPONSE_BYTES,
    NON_CHAT_KEYWORDS, TIER_APPEND_ORDER, _NO_REDIRECT_OPENER, _NoRedirectHandler,
    _atomic_write_text, _read_http_bounded, _validate_gateway_url, resolve_api_key,
)
from agy_bridge.core.privacy import _is_tee_model, provider_trust_class

# agy does NOT always send `reasoning_effort`; it decides per model, and the
# decision is by *family prefix*, not by anything in the catalog. NEAR AI
# rejects the field outright for several families ("reasoning_effort: Extra
# inputs are not permitted"), so a catalog entry is not proof that agy can use
# the model. The only faithful test is to send the same body agy would send.
# (The table below was derived by pointing agy at a local logging gateway and
# recording the real request bodies -- it is observation, not guesswork.)
def agy_effort_for(model_id: str):
    """Return the `reasoning_effort` agy injects for this model, or None."""
    head = model_id.split("/")[0].lower()
    rest = model_id.lower()
    if head == "anthropic":
        return "medium"
    if head == "google":
        return "medium"
    if rest.startswith("openai/o3") or rest.startswith("openai/o4"):
        return "low"
    return None


# A 4-token completion reproduces agy's verdict in milliseconds, so sweeping the
# whole catalog costs a few seconds and a few hundred tokens.
PROBE_MAX_TOKENS = 4
PROBE_TIMEOUT = 25
PROBE_WORKERS = 8
PROBE_TTL_OK = 86400    # 24h for working models
PROBE_TTL_FAIL = 7200   # 2h adaptive TTL for incompatible models (fast upstream fix detection)
PROBE_TTL = PROBE_TTL_OK

# Function-calling probe constants: realistic schema and budget for tool invocation
PROBE_TOOL_MAX_TOKENS = 128
PROBE_TOOL_TIMEOUT = 35

PROBE_TOOL_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read contents of a file from disk.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Path to the file to read.",
                    }
                },
                "required": ["path"],
            },
        },
    }
]

PROBE_TOOL_MESSAGES = [
    {
        "role": "user",
        "content": "Please read the file '/workspace/config.json' using the read_file function.",
    }
]


def _fetch_privacy_metadata(url: str, key: str = "", timeout: int = 15, *, return_status: bool = False):
    """Fetch TEE / privacy tier metadata from GET {gateway}/model/list.

    Returns {model_id: {"provider_type": str, "verifiable": bool,
                        "attestation_supported": bool}} (or (dict, ok_bool) when return_status=True).
    Best-effort: if the endpoint fails, returns {} (and ok=False) so catalog loading never breaks.
    """
    try:
        base = _validate_gateway_url(url).rstrip("/")
    except ValueError:
        return ({}, False) if return_status else {}
    out = {}
    offset = 0
    limit = 100
    max_pages = 50
    headers = {"Accept": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    ok = False
    try:
        for _ in range(max_pages):
            req = urllib.request.Request(
                "%s/model/list?limit=%d&offset=%d" % (base, limit, offset),
                headers=headers,
            )
            with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as resp:
                payload = json.loads(_read_http_bounded(resp).decode("utf-8"))
            if not isinstance(payload, dict):
                break
            items = payload.get("models")
            if not isinstance(items, list):
                break
            ok = True
            for item in items:
                if not isinstance(item, dict):
                    continue
                mid = item.get("modelId") or item.get("id")
                meta = item.get("metadata") or {}
                if mid and isinstance(meta, dict):
                    out[mid] = {
                        "provider_type": meta.get("providerType") or "",
                        "verifiable": meta.get("verifiable") is True,
                        "attestation_supported": meta.get("attestationSupported") is True,
                    }
            raw_total = payload.get("total")
            try:
                total = int(raw_total) if raw_total is not None else 0
            except (TypeError, ValueError):
                total = 0
            offset += len(items)
            if not items or len(items) < limit or (total > 0 and offset >= total):
                break
    except (urllib.error.URLError, urllib.error.HTTPError, http.client.HTTPException, OSError, ValueError):
        ok = False
    return (out, ok) if return_status else out


def _fetch_catalog(url: str, key: str, timeout: int = 20, *, return_privacy_ok: bool = False):
    safe_url = _validate_gateway_url(url).rstrip("/")
    req = urllib.request.Request(
        safe_url + "/models",
        headers={"Authorization": "Bearer " + key, "Accept": "application/json"},
    )
    with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as resp:
        payload = json.loads(_read_http_bounded(resp).decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("catalog response is not a JSON object")
    if payload.get("error"):
        raise ValueError("catalog response returned error: %s" % redact_secrets(str(payload.get("error"))[:200]))
    raw = payload.get("data")
    if not isinstance(raw, list):
        raise ValueError("catalog response missing 'data' list")
    privacy, privacy_ok = _fetch_privacy_metadata(safe_url, key=key, timeout=timeout, return_status=True)
    models = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        mid = entry.get("id")
        if mid:
            models.append(_normalize_model(entry, privacy.get(mid)))
    if not models:
        raise ValueError("catalog response contained no valid models")
    return (models, privacy_ok) if return_privacy_ok else models


def _is_chat_model(mid: str, inputs: list, outputs: list) -> bool:
    """True when the model speaks /chat/completions rather than a specialized endpoint."""
    if "text" not in outputs or "text" not in inputs:
        return False
    low = mid.lower()
    if any(k in low for k in NON_CHAT_KEYWORDS):
        return False
    return True


def _normalize_model(entry: dict, privacy: dict = None) -> dict:
    """Flatten one catalog entry into the handful of fields we display."""
    arch = entry.get("architecture") or {}
    inputs = arch.get("inputModalities") or entry.get("input_modalities") or []
    outputs = arch.get("outputModalities") or entry.get("output_modalities") or []
    pricing = entry.get("pricing") or {}
    features = entry.get("supported_features") or []
    mid = entry.get("id", "")
    priv = privacy or {}
    provider_type = priv.get("provider_type") or entry.get("provider_type") or ""
    attestable = (
        priv["attestation_supported"] is True
        if "attestation_supported" in priv
        else entry.get("attestation_supported") is True
    )
    verifiable = (
        priv["verifiable"] is True
        if "verifiable" in priv
        else entry.get("verifiable") is True
    )
    return {
        "id": mid,
        "family": mid.split("/")[0].lower() if "/" in mid else mid.lower(),
        "owned_by": entry.get("owned_by") or "",
        "context": entry.get("context_length") or 0,
        "max_output": entry.get("max_output_length") or 0,
        "inputs": list(inputs),
        "outputs": list(outputs),
        "features": list(features),
        "is_ready": entry.get("is_ready"),
        "prompt_price": pricing.get("prompt"),
        "completion_price": pricing.get("completion"),
        "description": entry.get("description") or "",
        "is_chat": _is_chat_model(mid, inputs, outputs),
        "has_tools": "tools" in features,
        "provider_type": provider_type,
        "provider_trust": provider_trust_class({"provider_type": provider_type}),
        "attestable": attestable,
        "verifiable": verifiable,
    }


_CATALOG_CACHE_SCHEMA_VERSION = 2
_PROBE_CACHE_THREAD_LOCK = threading.Lock()


def _normalize_gateway_identity(gateway_url: str | None) -> str:
    """Return a credential-free normalized gateway identity string."""
    raw = (gateway_url or DEFAULT_GATEWAY or "").strip()
    if not raw:
        return ""
    parsed = urllib.parse.urlsplit(raw)
    scheme = (parsed.scheme or "https").lower()
    host = (parsed.hostname or "").lower()
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    netloc = f"{host}:{parsed.port}" if parsed.port else host
    path = (parsed.path or "").rstrip("/")
    return urllib.parse.urlunsplit((scheme, netloc, path, "", ""))


def _validate_catalog_cache(raw: object, *, gateway_id: str = "") -> dict | None:
    """Validate catalog cache schema and optional gateway identity."""
    if not isinstance(raw, dict):
        return None
    fetched_at = raw.get("fetched_at")
    if (
        isinstance(fetched_at, bool)
        or not isinstance(fetched_at, (int, float))
        or not math.isfinite(float(fetched_at))
    ):
        return None
    models = raw.get("models")
    if not isinstance(models, list):
        return None
    for m in models:
        if not isinstance(m, dict) or not isinstance(m.get("id"), str) or not m.get("id"):
            return None
    cached_gw = raw.get("gateway")
    if gateway_id and isinstance(cached_gw, str) and cached_gw.strip():
        if _normalize_gateway_identity(cached_gw) != gateway_id:
            return None
    return raw


@contextmanager
def _probe_cache_lock(cache_path: Path):
    """Acquire a process- and thread-safe lock for probe cache updates."""
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = cache_path.with_name(cache_path.name + ".lock")
    with _PROBE_CACHE_THREAD_LOCK:
        with open(lock_path, "a+", encoding="utf-8") as fh:
            if _fcntl is not None:
                _fcntl.flock(fh.fileno(), _fcntl.LOCK_EX)
            try:
                yield
            finally:
                if _fcntl is not None:
                    try:
                        _fcntl.flock(fh.fileno(), _fcntl.LOCK_UN)
                    except OSError:
                        pass


def load_catalog(cfg: dict, force_refresh: bool = False, offline: bool = False) -> dict:
    """Return {'models': [...], 'fetched_at': float, 'source': 'api'|'cache'|'stale'}."""
    gateway = (cfg or {}).get("gateway_url") or DEFAULT_GATEWAY
    gw_id = _normalize_gateway_identity(gateway)
    cache = None
    try:
        with open(_config.CACHE_PATH, "r", encoding="utf-8") as fh:
            raw_cache = json.load(fh)
        cache = _validate_catalog_cache(raw_cache, gateway_id=gw_id)
        if raw_cache is not None and cache is None:
            warn("ignoring invalid or mismatched catalog cache")
    except (OSError, ValueError):
        cache = None

    ttl = int((cfg or {}).get("cache_ttl") or DEFAULT_TTL)
    has_privacy_field = bool(cache) and any(
        "provider_type" in m for m in (cache.get("models") or [])[:1]
    )
    privacy_complete = bool(cache) and cache.get("privacy_complete", has_privacy_field)
    fresh = bool(cache) and privacy_complete and (time.time() - float(cache.get("fetched_at", 0))) < ttl

    if cache and fresh and not force_refresh:
        for m in cache["models"]:
            m["is_chat"] = _is_chat_model(m.get("id", ""), m.get("inputs") or [], m.get("outputs") or [])
        return {"models": cache["models"], "fetched_at": cache["fetched_at"], "source": "cache"}

    if offline:
        if cache:
            return {"models": cache["models"], "fetched_at": cache["fetched_at"], "source": "stale"}
        raise SystemExit("error: no cached catalog and --offline was requested")

    key = resolve_api_key(cfg)
    if not key:
        if cache:
            warn("no API key; using cached catalog")
            return {"models": cache["models"], "fetched_at": cache["fetched_at"], "source": "stale"}
        raise SystemExit("error: no API key. Run `./nearai_agy.py init` or set NEAR_AI_KEY.")

    try:
        models, privacy_ok = _fetch_catalog(
            gateway, key, return_privacy_ok=True
        )
    except (urllib.error.URLError, urllib.error.HTTPError, http.client.HTTPException, OSError, ValueError) as exc:
        safe_exc = redact_secrets(str(exc))
        if cache:
            warn("catalog refresh failed (%s); using cached copy" % safe_exc)
            return {"models": cache["models"], "fetched_at": cache["fetched_at"], "source": "stale"}
        raise SystemExit("error: could not reach the catalog: %s" % safe_exc)

    stamp = time.time()
    try:
        _atomic_write_text(
            _config.CACHE_PATH,
            json.dumps({
                "schema_version": _CATALOG_CACHE_SCHEMA_VERSION,
                "gateway": gw_id,
                "fetched_at": stamp,
                "models": models,
                "privacy_complete": bool(privacy_ok),
            }),
            mode=0o600,
            dir_mode=0o700,
        )
    except OSError:
        pass
    return {"models": models, "fetched_at": stamp, "source": "api"}


# ---------------------------------------------------------------------------
# request probe: does agy actually work with this model?
# ---------------------------------------------------------------------------


def load_probe_cache() -> dict:
    try:
        with open(_config.PROBE_CACHE_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_probe_cache(data: dict) -> None:
    try:
        with _probe_cache_lock(_config.PROBE_CACHE_PATH):
            _atomic_write_text(
                _config.PROBE_CACHE_PATH,
                json.dumps(data, indent=1, sort_keys=True),
                mode=0o600,
                dir_mode=0o700,
            )
    except OSError:
        pass


def update_probe_cache(updates: dict, *, gateway: str = "") -> dict:
    """Safely merge probe updates into PROBE_CACHE_PATH under a process/thread lock."""
    gw_id = _normalize_gateway_identity(gateway) if gateway else ""
    try:
        with _probe_cache_lock(_config.PROBE_CACHE_PATH):
            current = load_probe_cache()
            for mid, new_entry in (updates or {}).items():
                if not isinstance(new_entry, dict):
                    continue
                entry = dict(new_entry)
                if gw_id and not entry.get("gateway"):
                    entry["gateway"] = gw_id
                existing = current.get(mid)
                if isinstance(existing, dict):
                    new_at = float(entry.get("at") or 0)
                    old_at = float(existing.get("at") or 0)
                    if old_at > new_at:
                        continue
                    if old_at == new_at and "tool_call_ok" in existing and "tool_call_ok" not in entry:
                        continue
                current[mid] = entry
            _atomic_write_text(
                _config.PROBE_CACHE_PATH,
                json.dumps(current, indent=1, sort_keys=True),
                mode=0o600,
                dir_mode=0o700,
            )
            return current
    except OSError:
        return {}


def validate_tool_response(data: dict) -> tuple[bool, str]:
    """Verify that an OpenAI chat completion response contains well-formed tool_calls."""
    if not isinstance(data, dict):
        return False, "response is not a JSON object"
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        return False, "no choices in response"
    msg = choices[0].get("message")
    if not isinstance(msg, dict):
        return False, "no message in choice"
    tool_calls = msg.get("tool_calls")
    if not isinstance(tool_calls, list) or not tool_calls:
        content = msg.get("content") or ""
        reason = choices[0].get("finish_reason") or "unknown"
        return False, "no tool_calls emitted (finish_reason=%s, content=%r)" % (reason, content[:60])

    for call in tool_calls:
        if not isinstance(call, dict):
            return False, "tool_call is not an object"
        fn = call.get("function")
        if not isinstance(fn, dict):
            return False, "tool_call missing function object"
        name = fn.get("name")
        if name != "read_file":
            return False, "unexpected function called: %s" % name
        raw_args = fn.get("arguments")
        if not raw_args:
            return False, "empty arguments in tool_call"
        try:
            args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
        except Exception as exc:
            return False, "invalid JSON arguments: %s" % exc
        if not isinstance(args, dict) or "path" not in args:
            return False, "missing 'path' argument: %r" % args
    return True, ""


def probe_one(gateway: str, key: str, model_id: str, strip_effort: bool = False,
              validate_tools: bool = False, timeout: Optional[int] = None) -> dict:
    """Send one request shaped exactly as agy shapes it for this model.

    When `strip_effort` is True (--what-if / --strip-effort), omit the
    `reasoning_effort` field for families that reject it (`anthropic/*`) to
    test whether the model works through the local stripper shim.

    When `validate_tools` is True, send a realistic function-calling schema and
    verify that the model correctly emits structured OpenAI tool_calls.

    Returns {"ok": bool, "code": int, "error": str, "verdict": bool,
             "tool_call_ok": bool, "tool_call_error": str}.
    HTTP 200 means agy will be able to use the model. A 400 is a verdict about
    the request shape and is treated as permanent; other 4xx/5xx/network errors
    are reported as "unknown" because they say nothing about the model.
    """
    if validate_tools:
        payload = {
            "model": model_id,
            "messages": PROBE_TOOL_MESSAGES,
            "tools": PROBE_TOOL_SCHEMA,
            "tool_choice": "auto",
            "max_completion_tokens": PROBE_TOOL_MAX_TOKENS,
            "stream": False,
        }
    else:
        payload = {
            "model": model_id,
            "messages": [{"role": "user", "content": "hi"}],
            "max_completion_tokens": PROBE_MAX_TOKENS,
            "stream": False,
        }
    effort = agy_effort_for(model_id)
    if effort and not (strip_effort and model_id.lower().startswith("anthropic/")):
        payload["reasoning_effort"] = effort
    body = json.dumps(payload).encode("utf-8")
    try:
        safe_gw = _validate_gateway_url(gateway).rstrip("/")
    except ValueError as exc:
        out = {"ok": False, "code": 0, "error": str(exc)[:200], "verdict": False}
        if validate_tools:
            out["tool_call_ok"] = False
            out["tool_call_error"] = str(exc)[:200]
        return out
    req = urllib.request.Request(
        safe_gw + "/chat/completions",
        data=body,
        headers={"Authorization": "Bearer " + key,
                 "Content-Type": "application/json",
                 "Accept": "application/json"},
        method="POST",
    )
    req_timeout = timeout if (timeout is not None and timeout > 0) else (PROBE_TOOL_TIMEOUT if validate_tools else PROBE_TIMEOUT)
    try:
        with _NO_REDIRECT_OPENER.open(req, timeout=req_timeout) as resp:
            raw = _read_http_bounded(resp)
            out = {"ok": True, "code": resp.status, "error": "", "verdict": True}
            if validate_tools:
                try:
                    data = json.loads(raw.decode("utf-8", "replace"))
                    tok, terr = validate_tool_response(data)
                    out["tool_call_ok"] = tok
                    out["tool_call_error"] = terr
                except Exception as exc:
                    out["tool_call_ok"] = False
                    out["tool_call_error"] = "json parse error: %s" % exc
            return out
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            resp_payload = json.loads(_read_http_bounded(exc, 64 * 1024).decode("utf-8", "replace"))
            err_obj = resp_payload.get("error")
            detail = (err_obj.get("message") if isinstance(err_obj, dict) else str(err_obj)) or ""
        except (ValueError, OSError):
            detail = ""
        detail = str(redact_secrets(detail))
        # A 400 is a verdict about the request shape, not a blip. 429 and 5xx
        # are transient, so they must not be cached as a permanent "no".
        verdict = exc.code == 400
        out = {"ok": False, "code": exc.code, "error": detail[:200], "verdict": verdict}
        if verdict and any(key in detail.lower() for key in (
            "reasoning_effort", "max_completion_tokens", "parallel_tool_calls"
        )):
            out["shim_recoverable"] = True
        if validate_tools:
            out["tool_call_ok"] = False
            out["tool_call_error"] = detail[:200]
        return out
    except (urllib.error.URLError, OSError, ValueError) as exc:
        safe_err = str(redact_secrets(str(exc)))[:200]
        out = {"ok": False, "code": 0, "error": safe_err, "verdict": False}
        if validate_tools:
            out["tool_call_ok"] = False
            out["tool_call_error"] = safe_err
        return out


def probe_verdict(entry) -> str:
    """Classify a probe result as 'ok', 'incompatible', or 'unknown'."""
    if entry is None:
        return "unknown"
    if entry.get("ok"):
        return "ok"
    if entry.get("verdict"):
        return "incompatible"
    return "unknown"


def probe_entry_ttl(entry: dict, base_ttl: int = PROBE_TTL_OK) -> int:
    """Return adaptive TTL based on verdict class.

    - 'ok' (usable): base_ttl (default: 24h)
    - 'incompatible' (fail): min(base_ttl, PROBE_TTL_FAIL) (2h) to discover upstream fixes quickly
    - 'unknown' (transient error / timeout): 0 (always re-probe)
    """
    if not isinstance(entry, dict):
        return 0
    verd = probe_verdict(entry)
    if verd == "ok":
        return base_ttl
    elif verd == "incompatible":
        return min(base_ttl, PROBE_TTL_FAIL)
    return 0


def _should_reprobe(
    hit: object,
    *,
    is_stripped_target: bool,
    force: bool,
    is_fresh: bool,
    retry_transient: bool,
    validate_tools: bool,
    gateway_id: str = "",
) -> bool:
    """Determine whether a model must be probed rather than reusing a cached entry.

    Precedence:
      1. Forced refresh or modified request shape (`strip_effort` on anthropic/*)
      2. Missing/invalid entry or expired TTL
      3. Gateway identity mismatch (when the cached entry records a gateway)
      4. Requested tool-call validation missing from cached entry
      5. Transient retry requested and cached entry is not a positive verdict
    """
    if force or is_stripped_target:
        return True
    if not isinstance(hit, dict) or not is_fresh:
        return True
    cached_gw = hit.get("gateway")
    if gateway_id and isinstance(cached_gw, str) and cached_gw.strip():
        if _normalize_gateway_identity(cached_gw) != gateway_id:
            return True
    if validate_tools and "tool_call_ok" not in hit:
        return True
    if retry_transient and not hit.get("verdict", False):
        return True
    return False


def run_probes(gateway: str, key: str, ids: list, cache: dict,
               force: bool = False, ttl: int = PROBE_TTL,
               progress=None, strip_effort: bool = False,
               retry_transient: bool = False,
               validate_tools: bool = False) -> dict:
    """Probe `ids` in parallel, reusing cached verdicts that are still fresh.

    Note: when `strip_effort` is True, results for `anthropic/*` are NOT written
    into the default probe cache, so the default probe cache always stays
    faithful to unmodified `agy`.
    """
    now = time.time()
    gw_id = _normalize_gateway_identity(gateway)
    results = {}
    todo = []
    for mid in ids:
        is_stripped_target = strip_effort and mid.lower().startswith("anthropic/")
        hit = cache.get(mid)
        eff_ttl = probe_entry_ttl(hit, base_ttl=ttl)
        is_fresh = bool(eff_ttl > 0 and isinstance(hit, dict) and (now - float(hit.get("at") or 0) < eff_ttl))

        if _should_reprobe(
            hit,
            is_stripped_target=is_stripped_target,
            force=force,
            is_fresh=is_fresh,
            retry_transient=retry_transient,
            validate_tools=validate_tools,
            gateway_id=gw_id,
        ):
            todo.append(mid)
        else:
            results[mid] = hit

    if not todo:
        return results

    done = 0
    lock = threading.Lock()

    def work(mid):
        nonlocal done
        outcome = probe_one(gateway, key, mid, strip_effort=strip_effort,
                            validate_tools=validate_tools)
        outcome["at"] = time.time()
        if gw_id:
            outcome["gateway"] = gw_id
        with lock:
            results[mid] = outcome
            if not (strip_effort and mid.lower().startswith("anthropic/")):
                cache[mid] = outcome
            done += 1
            if progress:
                progress(done, len(todo), mid)

    workers = max(1, min(PROBE_WORKERS, len(todo)))
    threads = []
    for mid in todo:
        th = threading.Thread(target=work, args=(mid,), daemon=True)
        th.start()
        threads.append(th)
        # Simple throttle: keep at most `workers` in flight.
        while sum(1 for t in threads if t.is_alive()) >= workers:
            time.sleep(0.02)
    for th in threads:
        th.join()
    return results


# Every failure we have observed falls into one of these buckets.  A dropped
# model is only useful information if it comes with *why* it was dropped, so
# both `probe` and `build` group their casualties by these keys.
REASONS = {
    "effort": ("agy sends reasoning_effort; the gateway rejects that field",
               "Fixable via local stripper shim (`build --strip-effort` or "
               "`probe --what-if`): agy injects the field for anthropic/* and "
               "the upstream validator rejects it with HTTP 400."),
    "route": ("it is served on a dedicated non-chat endpoint (404 at /chat/completions)",
              "Not a chat model: served on /v1/images/generations, "
              "/v1/audio/transcriptions, /v1/rerank, or /v1/privacy/classify."),
    "systemone": ("it lives on a different endpoint (/v1/systemone)",
                  "The gateway answers 'Decision models require /v1/systemone', "
                  "so this model is not reachable through the chat path agy uses."),
    "transient": ("upstream says it is temporarily unavailable or rate-limited",
                  "Not a verdict about the model; retry with `probe --retry-transient`. "
                  "Never cached as a permanent no."),
    "auth": ("the gateway rejected the API key",
             "Check `./nearai_agy.py doctor`."),
    "network": ("the gateway did not answer",
                "Connection problem or timeout, not a verdict about the model."),
    "other": ("rejected with an unclassified error", ""),
}


def probe_reason(entry) -> str:
    """Bucket a failing probe result into a key from REASONS.

    Matching is on the error text the gateway returned.  Order matters: the
    reasoning_effort check must come first because those responses also carry a
    400 status that would otherwise be claimed by the catch-all.
    """
    if not entry or entry.get("ok"):
        return ""
    err = (entry.get("error") or "").lower()
    code = entry.get("code") or 0
    if "reasoning_effort" in err:
        return "effort"
    if "systemone" in err:
        return "systemone"
    if "404 not found" in err or "upstream request failed with status 404" in err:
        return "route"
    if "currently unavailable" in err or "rate limit" in err or code in (429, 502, 503, 504):
        return "transient"
    if code in (401, 403):
        return "auth"
    if code == 0:
        return "network"
    return "other"


def reason_label(key: str) -> str:
    """Human-readable one-liner for a REASONS key."""
    return (REASONS.get(key) or REASONS["other"])[0]


def reason_note(key: str) -> str:
    """Longer explanation for a REASONS key (may be empty)."""
    return (REASONS.get(key) or REASONS["other"])[1]


def group_by_reason(ids, results) -> list:
    """Group failing model ids by reason, largest bucket first.

    Returns [(reason_key, [model_id, ...]), ...] so callers can report classes
    of failure instead of one flat alphabetical list of names.
    """
    buckets = {}
    for mid in ids:
        buckets.setdefault(probe_reason(results.get(mid)), []).append(mid)
    return sorted(buckets.items(), key=lambda kv: (-len(kv[1]), kv[0]))


def error_gist(entry, limit: int = 56) -> str:
    """The informative part of the gateway's error string.

    NEAR AI prefixes every message with "Provider failed for model '<id>': ",
    which is pure noise once the model id is already printed beside it.
    """
    err = (entry or {}).get("error") or ""
    marker = "': "
    if err.startswith("Provider failed for model ") and marker in err:
        err = err.split(marker, 1)[1]
    err = " ".join(err.split())
    return err if len(err) <= limit else err[: limit - 1] + "\u2026"


def report_drops(ids, results, limit: int = 6) -> None:
    """Print every dropped model with the reason it was dropped.

    This goes to stderr and is never suppressed: if the tool silently removes
    models the user asked for, they need to see which ones and why.  Long lists
    are collapsed per reason with a pointer to `probe` rather than flooding the
    terminal.
    """
    if not ids:
        return
    sys.stderr.write(yellow("  dropped ") + "%d model(s) agy cannot use:\n" % len(ids))
    for key, group in group_by_reason(ids, results):
        sys.stderr.write("    " + bold("%d x " % len(group)) + reason_label(key) + "\n")
        shown = group if len(group) <= limit else group[:limit]
        for mid in shown:
            sys.stderr.write("        %-40s %s\n"
                             % (mid, dim(error_gist(results.get(mid)))))
        if len(group) > len(shown):
            sys.stderr.write(dim("        ... and %d more (./nearai_agy.py probe)\n")
                             % (len(group) - len(shown)))
    sys.stderr.write(dim("    why: ./nearai_agy.py probe   "
                         "background: ArchitectureGuide.md\n"))


# ---------------------------------------------------------------------------
# filtering / selection
# ---------------------------------------------------------------------------



def apply_filters(models: list, args) -> list:
    """Apply list/build filters in a fixed, predictable order."""
    out = []
    providers = [p.lower() for p in (getattr(args, "provider", None) or [])]
    families = [f.lower() for f in (getattr(args, "family", None) or [])]
    excludes = set(getattr(args, "exclude", None) or [])
    tee_only = getattr(args, "tee_only", False) or getattr(args, "private_only", False)
    tools_only = getattr(args, "tools_only", False)
    tools_verified = getattr(args, "tools_verified", False)
    probe_cache = load_probe_cache() if (tools_verified or tools_only) else None

    for m in models:
        if getattr(args, "chat_only", True) and not m["is_chat"]:
            continue
        if tools_only and not m["has_tools"]:
            if not probe_cache or (probe_cache.get(m["id"]) or {}).get("tool_call_ok") is not True:
                continue
        if tools_verified and (not probe_cache or (probe_cache.get(m["id"]) or {}).get("tool_call_ok") is not True):
            continue
        if tee_only and not _is_tee_model(m):
            continue
        if getattr(args, "ready_only", False) and m["is_ready"] is not True:
            continue
        if providers and m["owned_by"].lower() not in providers and m["family"] not in providers:
            continue
        if families and m["family"] not in families:
            continue
        if m["id"] in excludes:
            continue
        out.append(m)
    return out



def _price_key(m: dict, field: str):
    """Sort key for a price field, ascending; unknown prices sort last."""
    value = m.get(field)
    try:
        return (0, float(value))
    except (TypeError, ValueError):
        return (1, 0.0)


def _price_desc(m: dict, field: str):
    """Sort key for a price field, descending; unknown prices still sort last."""
    unknown, value = _price_key(m, field)
    return (unknown, -value)


SORT_KEYS = {
    "catalog": None,                       # leave in catalog order
    "cheap": lambda m: (_price_key(m, "prompt_price"), _price_key(m, "completion_price")),
    "expensive": lambda m: (_price_desc(m, "completion_price"), _price_desc(m, "prompt_price")),
    "context": lambda m: -(m.get("context") or 0),
    "name": lambda m: m["id"].lower(),
    "price_prompt": lambda m: _price_key(m, "prompt_price"),
    "price_completion": lambda m: _price_key(m, "completion_price"),
}


def sort_models(models: list, how: str) -> list:
    """Sort a model list by a named key. 'catalog' is a no-op."""
    key = SORT_KEYS.get(how)
    if key is None or how == "catalog":
        return models
    return sorted(models, key=key)


def take_slice(models: list, first=None, last=None) -> list:
    if first is not None:
        return models[:first]
    if last is not None:
        return models[-last:] if last > 0 else models
    return models


# ---------------------------------------------------------------------------
# the 32-slot budget
# ---------------------------------------------------------------------------


_TIER_OUTPUT_ORDER = ("pro", "flash", "flash_lite")


def plan_slots(selected_ids: list, tiers: dict, cap: int) -> dict:
    """Replicate agy's slot accounting in O((N + T) * S) time so we can warn instead of silently losing models.

    agy keeps the first `cap` entries of: MODELS..., then tier models in
    TIER_APPEND_ORDER that are not already present.
    """
    models = []
    seen = set()
    for mid in selected_ids:
        if mid not in seen:
            seen.add(mid)
            models.append(mid)

    tiers_map = tiers or {}
    extras = []
    for tier in TIER_APPEND_ORDER:
        value = tiers_map.get(tier) or ""
        if value and value not in seen:
            seen.add(value)
            extras.append(value)

    total = len(models) + len(extras)
    if total <= cap:
        kept_models = models
        evicted_models = []
        evicted_tiers = []
        allowed = seen
    else:
        room = max(0, cap - len(extras))
        if len(models) > room:
            kept_models = models[:room]
            evicted_models = models[room:]
        else:
            kept_models = models
            evicted_models = []
        keep_tiers = max(0, cap - len(kept_models))
        kept_tiers = extras[:keep_tiers]
        evicted_tiers = extras[keep_tiers:]
        allowed = set(kept_models)
        allowed.update(kept_tiers)

    final_tiers = {}
    for tier in _TIER_OUTPUT_ORDER:
        value = tiers_map.get(tier) or ""
        final_tiers[tier] = value if (value and value in allowed) else ""

    return {
        "models": kept_models,
        "tiers": final_tiers,
        "evicted_models": evicted_models,
        "evicted_tiers": evicted_tiers,
        "total": total,
        "cap": cap,
        "fits": total <= cap,
    }


def report_evictions(plan: dict) -> None:
    if plan["fits"]:
        return
    warn("%d models requested but agy only keeps %d; these will NOT be registered:"
         % (plan["total"], plan["cap"]))
    for mid in plan["evicted_models"]:
        sys.stderr.write("           - %s\n" % mid)
    for tier in plan["evicted_tiers"]:
        sys.stderr.write("           - %s (tier)\n" % tier)
    sys.stderr.write("           reduce the count or add --strict to fail instead\n")


# ---------------------------------------------------------------------------
# numbering: catalog order is the truncation order, so show it
# ---------------------------------------------------------------------------


def index_models(models: list) -> dict:
    return {m["id"]: i + 1 for i, m in enumerate(models)}


def fmt_ctx(value: int) -> str:
    if not value:
        return "-"
    if value >= 1000000:
        return "%.1fM" % (value / 1000000.0)
    if value >= 1000:
        return "%dK" % round(value / 1000.0)
    return str(value)


def fmt_price(m: dict) -> str:
    prompt, completion = m.get("prompt_price"), m.get("completion_price")
    try:
        if prompt is None or completion is None:
            return "-"
        return "%g>%g" % (float(prompt) * 1e6, float(completion) * 1e6)
    except (TypeError, ValueError):
        return "-"


def fmt_tee(m: dict) -> str:
    """Return a conservative provider trust display label."""
    trust = m.get("provider_trust") or provider_trust_class(m)
    pt = m.get("provider_type") or ""
    if trust == "tee":
        return pt
    if trust == "external":
        return "ext"
    return "?"


def print_table(models: list, index: dict, show_all_note: bool = True,
                probes: dict = None) -> None:
    if not models:
        print("(no models matched)")
        return
    widest = max(len(m["id"]) for m in models)
    name_w = min(max(widest, 24), 52)
    if probes is not None:
        print(bold("%4s  %-*s  %6s  %5s  %-7s  %6s  %-11s  %s"
                   % ("#", name_w, "model", "ctx", "tools", "tee", "agy", "$/Mtok", "flags")))
        print(dim("-" * (name_w + 60)))
    else:
        print(bold("%4s  %-*s  %6s  %5s  %-7s  %5s  %-11s  %s"
                   % ("#", name_w, "model", "ctx", "tools", "tee", "ready", "$/Mtok", "flags")))
        print(dim("-" * (name_w + 53)))
    for m in models:
        flags = []
        if not m["is_chat"]:
            flags.append("non-chat")
        if m["outputs"] and "image" in m["outputs"]:
            flags.append("image-out")
        if not m["has_tools"]:
            flags.append("no-tools")
        name = m["id"]
        if len(name) > name_w:
            name = name[: name_w - 1] + "~"
        tee_raw = fmt_tee(m)
        tee_pad = "%-7s" % tee_raw
        tee_txt = cyan(tee_pad) if m.get("attestable") else dim(tee_pad)

        if probes is not None:
            p_res = probes.get(m["id"]) or {}
            state = probe_verdict(p_res)
            agy_txt = {"ok": green("yes"), "incompatible": red("FAIL"),
                       "unknown": dim("?")}[state]
            if state == "incompatible":
                flags.append("agy-incompatible")
            elif p_res.get("tool_call_ok") is True:
                flags.append("tool-verified")
            elif p_res.get("tool_call_ok") is False and m["has_tools"]:
                flags.append("tool-failed")

            tools_disp = "yes" if m["has_tools"] else "-"
            if p_res.get("tool_call_ok") is True:
                tools_disp = green("pass")
            elif p_res.get("tool_call_ok") is False and m["has_tools"]:
                tools_disp = yellow("fail")

            line = "%4d  %-*s  %6s  %5s  %s  %6s  %-11s  %s" % (
                index.get(m["id"], 0), name_w, name, fmt_ctx(m["context"]),
                tools_disp, tee_txt, agy_txt, fmt_price(m),
                ", ".join(flags),
            )
            if state == "incompatible":
                line = dim(line)
        else:
            ready = m["is_ready"]
            ready_txt = "-" if ready is None else ("yes" if ready else "no")
            line = "%4d  %-*s  %6s  %5s  %s  %5s  %-11s  %s" % (
                index.get(m["id"], 0), name_w, name, fmt_ctx(m["context"]),
                "yes" if m["has_tools"] else "-", tee_txt, ready_txt, fmt_price(m),
                ", ".join(flags),
            )
            if m["is_ready"] is False:
                line = dim(line)
        print(line)
    if show_all_note:
        print(dim("\n# = catalog position. agy keeps the first %d of the order you pass it."
                  % CAP_FALLBACK))
        print(dim("tee = hardware attestation tier (vllm/chutes/tinfoil = TEE; ext = external non-TEE)."))
        if probes is not None:
            print(dim("agy = whether a real request in agy's own shape succeeds "
                      "(not the catalog's is_ready flag)."))


# ---------------------------------------------------------------------------
# customModels sync for ~/.gemini/antigravity-cli/settings.json & jetski_state.pbtxt
# ---------------------------------------------------------------------------



def _probe_models(cfg, models, force=False, quiet=False, strip_effort=False,
                  retry_transient=False, validate_tools=False):
    """Probe the given models, printing progress to stderr."""
    key = resolve_api_key(cfg)
    if not key:
        raise SystemExit("error: probing needs an API key. Run `./nearai_agy.py init` "
                         "or set NEAR_AI_KEY.")
    gateway = cfg.get("gateway_url") or DEFAULT_GATEWAY
    cache = load_probe_cache()
    ids = [m["id"] for m in models]

    def progress(done, total, mid):
        if not quiet:
            sys.stderr.write("\r  probing %d/%d  %-46s" % (done, total, mid[:46]))
            sys.stderr.flush()

    results = run_probes(gateway, key, ids, cache, force=force, progress=progress,
                         strip_effort=strip_effort, retry_transient=retry_transient,
                         validate_tools=validate_tools)
    if not quiet:
        sys.stderr.write("\r" + " " * 72 + "\r")
        bad = [i for i in ids if probe_verdict(results.get(i)) == "incompatible"]
        unk = [i for i in ids if probe_verdict(results.get(i)) == "unknown"]
        good = len(ids) - len(bad) - len(unk)
        suffix = " [what-if: strip reasoning_effort]" if strip_effort else (" (cached %ds)" % PROBE_TTL)
        if validate_tools:
            t_good = sum(1 for i in ids if (results.get(i) or {}).get("tool_call_ok") is True)
            info("%d usable (%d verified tool-calling), %d agy-incompatible, %d unknown%s"
                 % (good, t_good, len(bad), len(unk), suffix))
        else:
            info("%d usable, %d agy-incompatible, %d unknown%s"
                 % (good, len(bad), len(unk), suffix))
    updates = {
        mid: res
        for mid, res in results.items()
        if not (strip_effort and mid.lower().startswith("anthropic/"))
    }
    if updates:
        update_probe_cache(updates, gateway=gateway)
    return results


# --- picker ----------------------------------------------------------------


def _extract_models(script_text: str) -> list:
    for line in script_text.splitlines():
        if line.startswith("_MODELS_CSV="):
            value = line.split("=", 1)[1].strip().strip('"')
            return [m for m in value.split(",") if m]
    return []


# ---------------------------------------------------------------------------
# floating selectors (latest:*) & dynamic frontier refresh
# ---------------------------------------------------------------------------

DEFAULT_FRONTIER_PATTERNS = (
    "openai/gpt-*-astra",
    "openai/gpt-*-sol",
    "anthropic/claude-fable-*",
    "anthropic/claude-sonnet-*",
    "anthropic/claude-opus-*",
    "z-ai/glm-*",
    "google/gemini-*",
)


def _version_sort_key(model_id: str) -> tuple:
    """Extract numeric version tuple for descending natural-version ranking."""
    nums = tuple(int(n) for n in re.findall(r"\d+", model_id or ""))
    return (nums, (model_id or "").lower())


def resolve_floating_selector(
    selector: str,
    models: list,
    *,
    probe_cache: dict = None,
    tee_only: bool = False,
) -> str:
    """Resolve `latest:<glob>` (and optional `|` fallbacks) to the newest matching model ID.

    Examples:
        `latest:openai/gpt-*-astra` -> `openai/gpt-6.3-astra`
        `latest:anthropic/claude-fable-*|anthropic/claude-sonnet-5-5`
    """
    raw = (selector or "").strip()
    if not raw:
        return ""
    by_id = {m["id"]: m for m in models if isinstance(m, dict) and m.get("id")}
    for branch in raw.split("|"):
        cand = branch.strip()
        if not cand:
            continue
        if not cand.startswith("latest:"):
            m = by_id.get(cand)
            if m is not None and m.get("is_chat", True):
                if not tee_only or _is_tee_model(m):
                    return cand
            elif "|" not in raw:
                return cand
            continue
        pattern = cand[len("latest:"):].strip().lower()
        if not pattern:
            continue
        matches = []
        for m in models:
            if not isinstance(m, dict) or not m.get("id"):
                continue
            if not m.get("is_chat", True):
                continue
            if tee_only and not _is_tee_model(m):
                continue
            if fnmatch.fnmatchcase(m["id"].lower(), pattern):
                matches.append(m)
        if not matches:
            continue
        def _rank(m: dict) -> tuple:
            mid = m["id"]
            p = (probe_cache or {}).get(mid) or {}
            tool_verified = 1 if p.get("tool_call_ok") is True else 0
            not_incompat = 0 if probe_verdict(p) == "incompatible" else 1
            ready = 1 if m.get("is_ready") is not False else 0
            return (not_incompat, ready, tool_verified, _version_sort_key(mid))
        matches.sort(key=_rank, reverse=True)
        return matches[0]["id"]
    return ""


def find_frontier_candidates(models: list, patterns: tuple = DEFAULT_FRONTIER_PATTERNS) -> list:
    """Return chat models matching any frontier glob pattern, deduplicated in catalog order."""
    out = []
    seen = set()
    low_patterns = [p.lower() for p in patterns]
    for m in models:
        if not isinstance(m, dict) or not m.get("id") or not m.get("is_chat", True):
            continue
        mid = m["id"]
        if mid in seen:
            continue
        low = mid.lower()
        if any(fnmatch.fnmatchcase(low, pat) for pat in low_patterns):
            seen.add(mid)
            out.append(m)
    return out


def cmd_refresh_frontiers(args) -> int:
    """Refresh catalog, probe frontier models with tool validation, and resolve latest:* selectors."""
    cfg = _config.load_config()
    offline = bool(getattr(args, "offline", False))
    catalog = load_catalog(cfg, force_refresh=not offline, offline=offline)
    candidates = find_frontier_candidates(catalog["models"])

    validate_tools = bool(getattr(args, "validate_tools", True))
    no_probe = bool(getattr(args, "no_probe", False))
    force = bool(getattr(args, "force", False))
    quiet = bool(getattr(args, "json", False))

    probes = load_probe_cache()
    if not offline and not no_probe and candidates:
        try:
            probes = _probe_models(
                cfg,
                candidates,
                force=force,
                quiet=quiet,
                strip_effort=True,
                validate_tools=validate_tools,
            )
        except SystemExit as exc:
            if not quiet:
                warn("frontier probe skipped: %s" % exc)

    resolved_selectors = {
        "latest:openai/gpt-*-astra": resolve_floating_selector(
            "latest:openai/gpt-*-astra", catalog["models"], probe_cache=probes
        ),
        "latest:anthropic/claude-fable-*": resolve_floating_selector(
            "latest:anthropic/claude-fable-*", catalog["models"], probe_cache=probes
        ),
        "latest:z-ai/glm-*": resolve_floating_selector(
            "latest:z-ai/glm-*", catalog["models"], probe_cache=probes, tee_only=True
        ),
    }

    if getattr(args, "json", False):
        print(json.dumps({
            "source": catalog.get("source"),
            "candidate_count": len(candidates),
            "resolved_selectors": resolved_selectors,
            "candidates": [
                {
                    "id": m["id"],
                    "has_tools_metadata": bool(m.get("has_tools")),
                    "tool_call_ok": (probes.get(m["id"]) or {}).get("tool_call_ok"),
                    "agy_ok": probe_verdict(probes.get(m["id"])) == "ok",
                    "provider_trust": m.get("provider_trust") or provider_trust_class(m),
                    "provider_type": m.get("provider_type") or "",
                }
                for m in candidates
            ],
        }, indent=2))
        return 0

    print()
    print(bold("Frontier Model Refresh (%d candidates, source=%s)" % (len(candidates), catalog.get("source"))))
    for sel, target in resolved_selectors.items():
        print("  %-34s -> %s" % (cyan(sel), green(target) if target else dim("(no match)")))
    print()
    if candidates:
        print_table(candidates, index_models(catalog["models"]), show_all_note=False, probes=probes or None)
    return 0



