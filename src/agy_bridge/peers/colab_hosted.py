"""Hosted Colab MCP/REST lifecycle, owned-session registry, recovery, and artifact checks.

Stdlib-only (Python 3.10+) module enforcing:
1. Strict HTTPS-only allowlist of official Google Colab / Google Cloud API hosts.
2. Ownership-safe tracking of Bridge-created sessions vs. reused/shared runtimes:
   closing a session leaves the runtime active; deleting a runtime requires BOTH
   ``created_by_bridge is True`` (with no conflicting non-bridge record) AND an
   exact ``confirm_runtime_id == runtime_id`` match.
3. Conditional execution-ID recovery that never retries blindly on disconnect.
4. Constant-memory streaming SHA-256 verification of pulled artifacts.
"""
from __future__ import annotations

import contextlib
import hashlib
import hmac
import ipaddress
import json
import math
import os
import secrets
import stat
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Optional

from agy_bridge.attestation.evidence import redact_secrets
from agy_bridge.core.config import _NO_REDIRECT_OPENER, _read_http_bounded
from agy_bridge.core.fs_safe import safe_atomic_write_text
from agy_bridge.core.privacy import redact_text_secrets

try:
    import fcntl as _fcntl
except ImportError:  # Windows
    _fcntl = None

HOSTED_COLAB_ALLOWED_HOSTS: frozenset[str] = frozenset({
    "colab.research.google.com",
    "colab.googleapis.com",
    "colab.pa.googleapis.com",
    "content-colab.googleapis.com",
    "notebooks.googleapis.com",
    "compute.googleapis.com",
})

COLAB_SESSIONS_SCHEMA_VERSION = 1
MAX_ARTIFACT_VERIFY_BYTES = 32 * 1024**3  # 32 GiB default safety ceiling
ARTIFACT_HASH_CHUNK_BYTES = 1024 * 1024  # 1 MiB streaming chunks
DEFAULT_STALE_SESSION_SECONDS = 3600.0
_MAX_ID_CHARS = 128
_MAX_NOTE_CHARS = 240
_VALID_RECOVERY_STATES = frozenset({"running", "completed", "failed", "expired", "unknown"})
_SENSITIVE_KEY_TOKENS = frozenset({
    "access_token",
    "oauth_token",
    "bearer_token",
    "refresh_token",
    "id_token",
    "token",
    "authorization",
    "api_key",
    "apikey",
    "secret",
    "client_secret",
})

_DEFAULT_ACCELERATORS: tuple[dict[str, Any], ...] = (
    {
        "tier": "T4",
        "label": "NVIDIA T4 (16 GB)",
        "kind": "gpu",
        "memory_gb": 16.0,
        "compute_units_per_hour": 1.96,
        "pricing_source": "estimated_cu",
        "recommended_for": "Smoke checks, 0.5B-7B inference, small LoRA runs",
        "fallback_tier": None,
        "trust_tier": "external",
        "tee": False,
    },
    {
        "tier": "L4",
        "label": "NVIDIA L4 (24 GB)",
        "kind": "gpu",
        "memory_gb": 24.0,
        "compute_units_per_hour": 4.82,
        "pricing_source": "estimated_cu",
        "recommended_for": "7B-14B BF16/FP8 inference, quantization, LoRA fine-tuning",
        "fallback_tier": "T4",
        "trust_tier": "external",
        "tee": False,
    },
    {
        "tier": "A100",
        "label": "NVIDIA A100 (40/80 GB)",
        "kind": "gpu",
        "memory_gb": 40.0,
        "compute_units_per_hour": 11.77,
        "pricing_source": "estimated_cu",
        "recommended_for": "14B-32B BF16 models, heavy benchmarks, fast fine-tuning",
        "fallback_tier": "L4",
        "trust_tier": "external",
        "tee": False,
    },
    {
        "tier": "H100",
        "label": "NVIDIA H100 (80 GB)",
        "kind": "gpu",
        "memory_gb": 80.0,
        "compute_units_per_hour": 24.0,
        "pricing_source": "estimated_cu",
        "recommended_for": "High-throughput Hopper FP8/BF16 large-model runs",
        "fallback_tier": "A100",
        "trust_tier": "external",
        "tee": False,
    },
    {
        "tier": "TPU",
        "label": "Cloud TPU (v2-8 / v5e)",
        "kind": "tpu",
        "memory_gb": 64.0,
        "compute_units_per_hour": 3.5,
        "pricing_source": "estimated_cu",
        "recommended_for": "JAX / Flax / XLA workloads and TPU-compatible evaluations",
        "fallback_tier": "T4",
        "trust_tier": "external",
        "tee": False,
    },
)


def _colab_sessions_paths() -> tuple[Path, Path]:
    """Return ``(lock_path, state_path)`` inside the live ``CACHE_DIR``."""
    from agy_bridge.core import config as _cfg

    cache_dir = _cfg.CACHE_DIR
    return (cache_dir / "colab_sessions.lock", cache_dir / "colab_sessions.json")


def _validate_hosted_colab_url(url: str) -> str:
    """Validate that ``url`` is HTTPS and targets ``HOSTED_COLAB_ALLOWED_HOSTS`` only.

    Rejects HTTP, IP literals, embedded userinfo, fragments, control/whitespace
    or shell-unsafe characters, invalid ports, and non-allowlisted hosts.
    """
    raw = (url or "").strip()
    if not raw or any(ord(c) <= 0x20 or ord(c) == 0x7F for c in raw):
        raise ValueError("Hosted Colab URL must be non-empty without whitespace or control characters")
    if any(ch in raw for ch in ('"', "'", "`", "$", ";", "|", "\\")):
        raise ValueError("Hosted Colab URL contains unsafe characters")
    parsed = urllib.parse.urlsplit(raw)
    if parsed.scheme.lower() != "https":
        raise ValueError("Hosted Colab URL must use https://")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Hosted Colab URL must not contain embedded userinfo")
    if parsed.fragment:
        raise ValueError("Hosted Colab URL must not contain a fragment")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise ValueError("Hosted Colab URL must include a hostname")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError(f"Hosted Colab URL must not use an IP literal host: {host}")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Hosted Colab URL contains an invalid port") from exc
    if port is not None and not (1 <= port <= 65535):
        raise ValueError("Hosted Colab URL port out of range")
    if host not in HOSTED_COLAB_ALLOWED_HOSTS:
        raise ValueError(
            f"Hosted Colab host {host!r} is not in HOSTED_COLAB_ALLOWED_HOSTS"
        )
    return urllib.parse.urlunsplit(("https", parsed.netloc, parsed.path, parsed.query, ""))


def _validate_identifier(value: str, label: str) -> str:
    cleaned = (value or "").strip()
    if not cleaned:
        raise ValueError(f"{label} must be a non-empty string")
    if len(cleaned) > _MAX_ID_CHARS:
        raise ValueError(f"{label} exceeds {_MAX_ID_CHARS} characters")
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in cleaned):
        raise ValueError(f"{label} contains invalid control characters")
    return cleaned


def _redact_note(note: Optional[str]) -> str:
    if not note:
        return ""
    cleaned = str(redact_secrets(str(note)))
    cleaned, _hits = redact_text_secrets(cleaned)
    cleaned = " ".join(cleaned.replace("\r", " ").replace("\n", " ").split())
    return cleaned[:_MAX_NOTE_CHARS]


def _strip_sensitive_fields(obj: Any) -> Any:
    """Recursively remove OAuth/bearer/API-key fields before returning or caching."""
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            key_low = str(k).strip().lower()
            if key_low in _SENSITIVE_KEY_TOKENS or any(
                key_low.endswith(sfx) for sfx in ("_token", "_secret", "_api_key")
            ):
                continue
            out[k] = _strip_sensitive_fields(v)
        return out
    if isinstance(obj, list):
        return [_strip_sensitive_fields(item) for item in obj]
    if isinstance(obj, str):
        redacted = str(redact_secrets(obj))
        redacted, _hits = redact_text_secrets(redacted)
        return redacted
    return obj


def _normalize_accelerator_entry(raw: dict[str, Any]) -> dict[str, Any]:
    tier_raw = str(raw.get("tier") or raw.get("name") or raw.get("id") or "").strip().upper()
    tier = tier_raw or "UNKNOWN"
    defaults_by_tier = {d["tier"]: d for d in _DEFAULT_ACCELERATORS}
    base = dict(defaults_by_tier.get(tier, {}))
    mem = raw.get("memory_gb")
    if isinstance(mem, bool) or not isinstance(mem, (int, float)) or not math.isfinite(float(mem)):
        mem = base.get("memory_gb")
    rate = raw.get("compute_units_per_hour")
    if isinstance(rate, bool) or not isinstance(rate, (int, float)) or not math.isfinite(float(rate)):
        rate = base.get("compute_units_per_hour")
    available = raw.get("available")
    if not isinstance(available, bool):
        available = None
    return {
        "tier": tier,
        "label": str(raw.get("label") or base.get("label") or tier),
        "kind": str(raw.get("kind") or base.get("kind") or ("tpu" if "TPU" in tier else "gpu")),
        "memory_gb": float(mem) if mem is not None else None,
        "compute_units_per_hour": float(rate) if rate is not None else None,
        "pricing_source": "estimated_cu" if rate is not None else "unknown",
        "available": available,
        "recommended_for": str(raw.get("recommended_for") or base.get("recommended_for") or ""),
        "fallback_tier": raw.get("fallback_tier", base.get("fallback_tier")),
        "trust_tier": "external",
        "tee": False,
    }


def _default_http_get_json(url: str, *, timeout: float = 15.0) -> dict[str, Any]:
    safe_url = _validate_hosted_colab_url(url)
    req = urllib.request.Request(
        safe_url,
        headers={"Accept": "application/json", "User-Agent": "antigravity-bridge-colab-hosted/1.0"},
        method="GET",
    )
    with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as resp:
        raw = _read_http_bounded(resp, 2 * 1024 * 1024)
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Hosted Colab endpoint returned non-object JSON")
    return data


def discover_colab_accelerators(
    *,
    transport: Optional[Callable[..., Any]] = None,
    offline: bool = False,
    cache_path: Optional[Path] = None,
) -> dict[str, Any]:
    """Discover and normalize Hosted Colab accelerator tiers without leaking tokens."""
    source = "catalog_defaults"
    raw_items: list[dict[str, Any]] = [dict(x) for x in _DEFAULT_ACCELERATORS]
    warnings: list[str] = []

    if not offline and transport is not None:
        try:
            payload = transport("discover_accelerators")
            cleaned = _strip_sensitive_fields(payload)
            if isinstance(cleaned, dict):
                cand = cleaned.get("accelerators")
                if isinstance(cand, list) and cand:
                    raw_items = [x for x in cand if isinstance(x, dict)]
                    source = "live_transport"
            elif isinstance(cleaned, list) and cleaned:
                raw_items = [x for x in cleaned if isinstance(x, dict)]
                source = "live_transport"
        except Exception as exc:
            warnings.append(f"Live accelerator discovery failed; using static estimates: {_redact_note(str(exc))}")

    accelerators = [_normalize_accelerator_entry(item) for item in raw_items]
    result: dict[str, Any] = {
        "schema_version": COLAB_SESSIONS_SCHEMA_VERSION,
        "source": source,
        "offline": bool(offline),
        "trust_tier": "external",
        "tee": False,
        "accelerators": accelerators,
        "allowed_hosts": sorted(HOSTED_COLAB_ALLOWED_HOSTS),
        "warnings": warnings,
    }
    sanitized = _strip_sensitive_fields(result)

    if cache_path is not None:
        dest = Path(cache_path)
        safe_atomic_write_text(dest, json.dumps(sanitized, indent=2, sort_keys=True) + "\n", mode=0o600, overwrite=True)

    return sanitized


@contextlib.contextmanager
def _sessions_flock(lock_path: Path):
    if _fcntl is None:
        raise RuntimeError("fcntl file locking is unavailable on this platform")
    if lock_path.is_symlink():
        raise ValueError(f"Refusing to lock symlinked session lockfile: {lock_path}")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_CREAT | os.O_RDWR
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(str(lock_path), flags, 0o600)
    try:
        try:
            os.fchmod(fd, 0o600)
        except OSError:
            pass
        _fcntl.flock(fd, _fcntl.LOCK_EX)
        yield
    finally:
        try:
            _fcntl.flock(fd, _fcntl.LOCK_UN)
        except OSError:
            pass
        os.close(fd)


def _empty_sessions_state() -> dict[str, Any]:
    return {"schema_version": COLAB_SESSIONS_SCHEMA_VERSION, "sessions": []}


def _load_and_validate_sessions_state(state_path: Path) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    if state_path.is_symlink():
        return None, f"Refusing to read symlinked session state: {state_path}"
    if not state_path.exists():
        return _empty_sessions_state(), None
    if not state_path.is_file():
        return None, f"Session state path is not a regular file: {state_path}"
    try:
        raw = state_path.read_text(encoding="utf-8")
    except OSError as exc:
        return None, f"Failed to read session state: {exc}"
    try:
        data = json.loads(raw)
    except (ValueError, TypeError) as exc:
        return None, f"Malformed JSON in session state: {exc}"
    if not isinstance(data, dict):
        return None, "Session state root must be a JSON object"
    if data.get("schema_version") != COLAB_SESSIONS_SCHEMA_VERSION:
        return None, f"Unsupported session state schema_version: {data.get('schema_version')!r}"
    sessions = data.get("sessions")
    if not isinstance(sessions, list):
        return None, "Session state 'sessions' must be a JSON array"
    for entry in sessions:
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("session_id"), str)
            or not isinstance(entry.get("runtime_id"), str)
            or not isinstance(entry.get("created_by_bridge"), bool)
        ):
            return None, "Corrupt entry in session state"
    return {"schema_version": COLAB_SESSIONS_SCHEMA_VERSION, "sessions": list(sessions)}, None


def _save_sessions_state(state_path: Path, state: dict[str, Any]) -> None:
    sanitized = _strip_sensitive_fields(state)
    safe_atomic_write_text(
        state_path,
        json.dumps(sanitized, indent=2, sort_keys=True) + "\n",
        mode=0o600,
        overwrite=True,
    )


def record_owned_session(
    *,
    session_id: str,
    runtime_id: str,
    accelerator: str,
    created_by_bridge: bool,
    execution_id: Optional[str] = None,
    note: str = "",
    now: Optional[float] = None,
) -> dict[str, Any]:
    """Persist an owned/tracked Hosted Colab session record in ``colab_sessions.json``."""
    sid = _validate_identifier(session_id, "session_id")
    rid = _validate_identifier(runtime_id, "runtime_id")
    accel = _validate_identifier(accelerator, "accelerator").upper()
    if not isinstance(created_by_bridge, bool):
        raise ValueError("created_by_bridge must be a boolean")
    exec_id = _validate_identifier(execution_id, "execution_id") if execution_id else None
    ts = round(float(time.time() if now is None else now), 3)
    lock_path, state_path = _colab_sessions_paths()

    with _sessions_flock(lock_path):
        state, err_msg = _load_and_validate_sessions_state(state_path)
        if state is None:
            raise ValueError(err_msg or "Corrupt session state")
        sessions = state["sessions"]
        existing = next((s for s in sessions if s.get("session_id") == sid), None)
        if existing is not None:
            existing["runtime_id"] = rid
            existing["accelerator"] = accel
            # Never escalate ownership of an existing non-bridge record automatically.
            if not existing.get("created_by_bridge", False):
                existing["created_by_bridge"] = False
            else:
                existing["created_by_bridge"] = created_by_bridge
            if exec_id is not None:
                existing["execution_id"] = exec_id
            existing["state"] = "open"
            existing["updated_at"] = ts
            if note:
                existing["note"] = _redact_note(note)
            record = dict(existing)
        else:
            record = {
                "session_id": sid,
                "runtime_id": rid,
                "accelerator": accel,
                "created_by_bridge": created_by_bridge,
                "execution_id": exec_id,
                "state": "open",
                "runtime_deleted": False,
                "created_at": ts,
                "updated_at": ts,
                "closed_at": None,
                "note": _redact_note(note),
            }
            sessions.append(record)
        _save_sessions_state(state_path, state)
    return _strip_sensitive_fields(record)


def list_owned_sessions(
    *,
    read_only: bool = True,
    stale_after_seconds: float = DEFAULT_STALE_SESSION_SECONDS,
    now: Optional[float] = None,
) -> dict[str, Any]:
    """List tracked Hosted Colab sessions.

    When ``read_only=True``, never creates or modifies ``colab_sessions.lock``
    or ``colab_sessions.json``.
    """
    ref_now = float(time.time() if now is None else now)
    stale_limit = max(0.0, float(stale_after_seconds))
    lock_path, state_path = _colab_sessions_paths()

    def _corrupt(msg: str) -> dict[str, Any]:
        return {
            "schema_version": COLAB_SESSIONS_SCHEMA_VERSION,
            "status": "corrupt",
            "read_only": bool(read_only),
            "state_path": str(state_path),
            "sessions": [],
            "open_sessions": [],
            "stale_sessions": [],
            "open_count": 0,
            "stale_count": 0,
            "error": msg,
        }

    def _build_view() -> dict[str, Any]:
        state, err_msg = _load_and_validate_sessions_state(state_path)
        if state is None:
            return _corrupt(err_msg or "Corrupt session state")
        sessions = [_strip_sensitive_fields(dict(s)) for s in state["sessions"]]
        open_sessions: list[dict[str, Any]] = []
        stale_sessions: list[dict[str, Any]] = []
        for s in sessions:
            if s.get("state") == "open":
                open_sessions.append(s)
                updated = s.get("updated_at", s.get("created_at", ref_now))
                try:
                    age_s = max(0.0, ref_now - float(updated))
                except (TypeError, ValueError):
                    age_s = stale_limit + 1.0
                if age_s >= stale_limit:
                    stale_entry = dict(s)
                    stale_entry["age_seconds"] = round(age_s, 1)
                    stale_sessions.append(stale_entry)
        return {
            "schema_version": COLAB_SESSIONS_SCHEMA_VERSION,
            "status": "ok",
            "read_only": bool(read_only),
            "state_path": str(state_path),
            "sessions": sessions,
            "open_sessions": open_sessions,
            "stale_sessions": stale_sessions,
            "open_count": len(open_sessions),
            "stale_count": len(stale_sessions),
            "error": None,
        }

    if read_only:
        if state_path.is_symlink():
            return _corrupt(f"Refusing to read symlinked session state: {state_path}")
        if not state_path.exists():
            return {
                "schema_version": COLAB_SESSIONS_SCHEMA_VERSION,
                "status": "ok",
                "read_only": True,
                "state_path": str(state_path),
                "sessions": [],
                "open_sessions": [],
                "stale_sessions": [],
                "open_count": 0,
                "stale_count": 0,
                "error": None,
            }
        try:
            if _fcntl is not None and lock_path.exists() and not lock_path.is_symlink():
                with _sessions_flock(lock_path):
                    return _build_view()
            return _build_view()
        except (OSError, ValueError, RuntimeError) as exc:
            return _corrupt(str(exc))

    try:
        with _sessions_flock(lock_path):
            return _build_view()
    except (OSError, ValueError, RuntimeError) as exc:
        return _corrupt(str(exc))


def recover_colab_execution(
    session_id: str,
    execution_id: str,
    *,
    transport: Optional[Callable[..., Any]] = None,
    now: Optional[float] = None,
) -> dict[str, Any]:
    """Query status for a persisted ``(session_id, execution_id)`` without blind retry."""
    sid = _validate_identifier(session_id, "session_id")
    eid = _validate_identifier(execution_id, "execution_id")
    _ = now
    listing = list_owned_sessions(read_only=True)
    if listing.get("status") != "ok":
        raise ValueError(listing.get("error") or "Session state is unreadable or corrupt")

    match = next(
        (
            s
            for s in listing["sessions"]
            if s.get("session_id") == sid and s.get("execution_id") == eid
        ),
        None,
    )
    if match is None:
        return {
            "status": "unknown",
            "retried": False,
            "session_id": sid,
            "execution_id": eid,
            "found_in_registry": False,
            "note": "Exact (session_id, execution_id) not found in local registry; no retry issued.",
        }

    exec_status = "unknown"
    detail: Optional[str] = None
    if transport is not None:
        resp = transport("query_execution", session_id=sid, execution_id=eid)
        if isinstance(resp, dict):
            raw_state = str(resp.get("status") or resp.get("state") or "unknown").strip().lower()
            if raw_state in _VALID_RECOVERY_STATES:
                exec_status = raw_state
            else:
                exec_status = "unknown"
            if resp.get("message") or resp.get("detail"):
                detail = _redact_note(str(resp.get("message") or resp.get("detail")))
        elif isinstance(resp, str):
            raw_state = resp.strip().lower()
            exec_status = raw_state if raw_state in _VALID_RECOVERY_STATES else "unknown"
    else:
        detail = "No transport configured; status cannot be verified remotely (never retried automatically)."

    out: dict[str, Any] = {
        "status": exec_status,
        "retried": False,
        "session_id": sid,
        "execution_id": eid,
        "runtime_id": match.get("runtime_id"),
        "found_in_registry": True,
    }
    if detail:
        out["note"] = detail
    return out


def close_owned_session(
    session_id: str,
    *,
    transport: Optional[Callable[..., Any]] = None,
    now: Optional[float] = None,
) -> dict[str, Any]:
    """Close only the Jupyter session while leaving the underlying runtime intact."""
    sid = _validate_identifier(session_id, "session_id")
    ts = round(float(time.time() if now is None else now), 3)
    lock_path, state_path = _colab_sessions_paths()

    with _sessions_flock(lock_path):
        state, err_msg = _load_and_validate_sessions_state(state_path)
        if state is None:
            raise ValueError(err_msg or "Corrupt session state")
        target = next((s for s in state["sessions"] if s.get("session_id") == sid), None)
        if target is None:
            raise ValueError(f"Unknown session_id: {sid!r}")

        if transport is not None:
            transport("close_session", session_id=sid, runtime_id=target.get("runtime_id"))

        target["state"] = "closed"
        target["closed_at"] = ts
        target["updated_at"] = ts
        target["runtime_deleted"] = False
        _save_sessions_state(state_path, state)
        runtime_id = target.get("runtime_id")

    return {
        "status": "closed",
        "session_id": sid,
        "runtime_id": runtime_id,
        "runtime_deleted": False,
        "note": (
            f"Session '{sid}' closed. Underlying runtime '{runtime_id}' remains active "
            "until explicitly deleted with matching confirm_runtime_id."
        ),
    }


def delete_owned_runtime(
    runtime_id: str,
    *,
    confirm_runtime_id: str,
    transport: Optional[Callable[..., Any]] = None,
    now: Optional[float] = None,
) -> dict[str, Any]:
    """Delete a runtime VM ONLY if created by the bridge AND explicitly confirmed."""
    rid = _validate_identifier(runtime_id, "runtime_id")
    confirm = _validate_identifier(confirm_runtime_id, "confirm_runtime_id")
    if not hmac.compare_digest(confirm, rid):
        raise ValueError(
            "Refusing to delete runtime: confirm_runtime_id must match runtime_id exactly."
        )

    ts = round(float(time.time() if now is None else now), 3)
    lock_path, state_path = _colab_sessions_paths()

    with _sessions_flock(lock_path):
        state, err_msg = _load_and_validate_sessions_state(state_path)
        if state is None:
            raise ValueError(err_msg or "Corrupt session state")
        matches = [s for s in state["sessions"] if s.get("runtime_id") == rid]
        if not matches:
            raise ValueError(
                f"Refusing to delete unknown runtime '{rid}': not tracked in local registry."
            )
        if any(s.get("created_by_bridge") is not True for s in matches):
            raise ValueError(
                f"Refusing to delete shared/reused runtime '{rid}': "
                "at least one record has created_by_bridge=False."
            )

        if transport is not None:
            transport("delete_runtime", runtime_id=rid)

        for entry in matches:
            entry["state"] = "closed"
            entry["runtime_deleted"] = True
            entry["updated_at"] = ts
            if entry.get("closed_at") is None:
                entry["closed_at"] = ts
        _save_sessions_state(state_path, state)

    return {
        "status": "deleted",
        "runtime_id": rid,
        "runtime_deleted": True,
        "affected_sessions": [m["session_id"] for m in matches],
    }


def verify_pulled_artifact(
    path: Path,
    *,
    expected_sha256: str,
    max_bytes: int = MAX_ARTIFACT_VERIFY_BYTES,
) -> dict[str, Any]:
    """Stream-verify SHA-256 of a pulled artifact without buffering it into RAM."""
    exp = (expected_sha256 or "").strip().lower()
    if len(exp) != 64 or any(c not in "0123456789abcdef" for c in exp):
        raise ValueError("expected_sha256 must be a 64-character hex SHA-256 digest")
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes <= 0:
        raise ValueError("max_bytes must be a positive integer")

    target = Path(path).expanduser()
    try:
        st = os.lstat(target)
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"Artifact not found: {target}") from exc
    if stat.S_ISLNK(st.st_mode):
        raise ValueError(f"Refusing to verify symlink artifact: {target}")
    if not stat.S_ISREG(st.st_mode):
        raise ValueError(f"Artifact is not a regular file: {target}")
    if st.st_size > max_bytes:
        raise ValueError(
            f"Artifact size ({st.st_size} bytes) exceeds max_bytes limit ({max_bytes} bytes)"
        )

    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(str(target), flags)
    hasher = hashlib.sha256()
    total = 0
    try:
        fst = os.fstat(fd)
        if not stat.S_ISREG(fst.st_mode):
            raise ValueError(f"Artifact is not a regular file: {target}")
        with os.fdopen(fd, "rb") as fh:
            fd = -1
            while True:
                chunk = fh.read(ARTIFACT_HASH_CHUNK_BYTES)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError(
                        f"Artifact exceeded max_bytes limit ({max_bytes} bytes) while reading"
                    )
                hasher.update(chunk)
    finally:
        if fd >= 0:
            os.close(fd)

    digest = hasher.hexdigest()
    return {
        "valid": hmac.compare_digest(digest, exp),
        "sha256": digest,
        "expected_sha256": exp,
        "size_bytes": total,
        "path": str(target),
    }


def cmd_colab_hosted(args) -> int:
    """CLI handler for ``agy-bridge colab hosted``."""
    action = (getattr(args, "action", None) or "sessions").strip().lower()
    json_out = bool(getattr(args, "json_out", False))
    offline = bool(getattr(args, "offline", False))
    session_id = getattr(args, "session_id", None)
    execution_id = getattr(args, "execution_id", None)
    runtime_id = getattr(args, "runtime_id", None)
    confirm_runtime_id = getattr(args, "confirm_runtime_id", None)

    try:
        if action == "discover":
            res = discover_colab_accelerators(offline=offline)
        elif action == "sessions":
            res = list_owned_sessions(read_only=True)
        elif action == "recover":
            if not session_id or not execution_id:
                raise ValueError("--session-id and --execution-id are required for --action recover")
            res = recover_colab_execution(session_id, execution_id)
        elif action == "close":
            if not session_id:
                raise ValueError("--session-id is required for --action close")
            res = close_owned_session(session_id)
        elif action == "delete-runtime":
            if not runtime_id or not confirm_runtime_id:
                raise ValueError(
                    "--runtime-id and --confirm-runtime-id are required for --action delete-runtime"
                )
            res = delete_owned_runtime(runtime_id, confirm_runtime_id=confirm_runtime_id)
        else:
            raise ValueError(
                f"Unsupported hosted Colab action {action!r} "
                "(expected discover, sessions, recover, close, delete-runtime)"
            )
    except (ValueError, OSError, RuntimeError) as exc:
        msg = _redact_note(str(exc))
        if json_out:
            print(json.dumps({"status": "error", "error": msg}))
        else:
            print(f"error: {msg}", file=sys.stderr)
        return 2

    if json_out:
        print(json.dumps(res, indent=2))
        return 0 if res.get("status") != "corrupt" else 1

    if action == "discover":
        print(f"Hosted Colab Accelerators (source={res['source']}, trust=external, tee=false)")
        for acc in res["accelerators"]:
            mem = f"{acc['memory_gb']:g} GB" if acc.get("memory_gb") is not None else "?"
            cu = f"~{acc['compute_units_per_hour']:.2f} CU/h" if acc.get("compute_units_per_hour") is not None else "unknown"
            print(f"  - {acc['tier']:<5}  {mem:<8}  {cu:<13}  {acc['recommended_for']}")
    elif action == "sessions":
        print(
            f"Hosted Colab Owned Sessions: status={res['status']} "
            f"open={res['open_count']} stale={res['stale_count']}"
        )
        for s in res["sessions"]:
            print(
                f"  - {s['session_id']}  runtime={s['runtime_id']}  "
                f"bridge_owned={s['created_by_bridge']}  state={s.get('state')}"
            )
    elif action == "recover":
        print(
            f"Recovery check: session={res['session_id']} execution={res['execution_id']} "
            f"status={res['status']} retried={res['retried']}"
        )
        if res.get("note"):
            print(f"  {res['note']}")
    elif action == "close":
        print(res["note"])
    elif action == "delete-runtime":
        print(f"Deleted Bridge-owned runtime '{res['runtime_id']}' (runtime_deleted=True).")
    return 0 if res.get("status") != "corrupt" else 1
