"""Sanitized model-hardware compatibility snapshots, integrity checks, and diffs.

Stdlib-only module supporting `agy-bridge compat {export,check,diff}` (`B-18`).
Snapshots contain strictly allowlisted compatibility metadata — never prompts,
source code, file paths, binary paths, gateway URLs, emails, or secrets.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
import subprocess
import sys
from datetime import datetime, timezone
from importlib.resources import files as resource_files
from pathlib import Path
from typing import Any

from agy_bridge.core.catalog import load_probe_cache, probe_verdict
from agy_bridge.core.config import VERSION
from agy_bridge.core.fs_safe import safe_atomic_write_text
from agy_bridge.core.privacy import scan_text_for_secrets

COMPAT_SCHEMA_VERSION = 1
MAX_COMPAT_SNAPSHOT_BYTES = 2 * 1024 * 1024  # 2 MiB
DEFAULT_COMPAT_MAX_AGE_DAYS = 30

_SEMVER_RE = re.compile(r"\b(\d+\.\d+\.\d+(?:-[A-Za-z0-9.]+)?)\b")
_LOCAL_HOME_PATH_RE = re.compile(
    r"(?:/Users/(?!you\b)[A-Za-z0-9._-]+|/home/(?!you\b|user\b)[A-Za-z0-9._-]+)"
)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

_PREFIX_PROVIDER_MAP = (
    ("openai/", "openai"),
    ("anthropic/", "anthropic"),
    ("google/", "google"),
    ("x-ai/", "xai"),
    ("grok/", "xai"),
    ("deepseek-ai/", "deepseek"),
    ("qwen/", "qwen"),
    ("z-ai/", "z-ai"),
    ("moonshotai/", "moonshotai"),
    ("gemini/", "google"),
    ("nvidia/", "nvidia"),
    ("ollama/", "local"),
    ("mlx/", "local"),
    ("litert/", "local"),
    ("local/", "local"),
)


def compute_snapshot_sha256(snapshot: dict[str, Any]) -> str:
    """Compute SHA-256 hex digest over canonical JSON excluding ``snapshot_sha256``."""
    payload = {k: v for k, v in snapshot.items() if k != "snapshot_sha256"}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def verify_compat_snapshot_integrity(snapshot: dict[str, Any]) -> bool:
    """Constant-time check of ``snapshot_sha256`` against canonical snapshot body."""
    if not isinstance(snapshot, dict):
        return False
    expected = snapshot.get("snapshot_sha256")
    if not isinstance(expected, str) or len(expected) != 64:
        return False
    actual = compute_snapshot_sha256(snapshot)
    return hmac.compare_digest(actual, expected.lower())


def _assert_sanitized_snapshot(payload_text: str) -> None:
    """Fail closed if a snapshot contains secrets, local home paths, or email addresses."""
    if scan_text_for_secrets(payload_text):
        raise ValueError("Compatibility snapshot rejected: secret-like material detected")
    if _LOCAL_HOME_PATH_RE.search(payload_text):
        raise ValueError("Compatibility snapshot rejected: local home path detected")
    if _EMAIL_RE.search(payload_text):
        raise ValueError("Compatibility snapshot rejected: email address detected")


def detect_agy_version() -> str:
    """Best-effort bounded read-only ``agy --version`` lookup returning semver or ``'unknown'``."""
    try:
        proc = subprocess.run(
            ["agy", "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    match = _SEMVER_RE.search(output)
    return match.group(1) if match else "unknown"


def sanitize_hardware_class(accel_info: dict[str, Any] | None = None) -> dict[str, Any]:
    """Convert accelerator inventory to coarse non-identifying metadata (no paths/hostnames)."""
    if accel_info is None:
        from agy_bridge.peers.local import detect_local_accelerators

        accel_info = detect_local_accelerators()

    plat = str(accel_info.get("platform") or "unknown").strip().lower()
    machine = str(accel_info.get("machine") or "unknown").strip().lower()
    detected = sorted(
        str(item.get("id") or "").strip().lower()
        for item in (accel_info.get("accelerators") or [])
        if isinstance(item, dict) and item.get("detected") and item.get("id")
    )
    recommended = sorted(
        {
            str(t).strip().lower()
            for t in (accel_info.get("recommended_targets") or [])
            if isinstance(t, str) and t.strip()
        }
    )

    if "apple-ane" in detected or (plat == "darwin" and machine in ("arm64", "aarch64")):
        hw_class = "apple-arm64"
    elif "nvidia-rtx-16" in detected:
        hw_class = "nvidia-rtx"
    elif "intel-npu" in detected and plat == "linux":
        hw_class = "linux-x86_64"
    elif plat != "unknown" and machine != "unknown":
        hw_class = f"{plat}-{machine}"
    else:
        hw_class = "generic"

    return {
        "platform": plat,
        "machine": machine,
        "hardware_class": hw_class,
        "detected_accelerators": detected,
        "recommended_targets": recommended,
    }


def _infer_provider(model_id: str, catalog_by_id: dict[str, dict[str, Any]]) -> str:
    low = model_id.strip().lower()
    meta = catalog_by_id.get(low)
    if isinstance(meta, dict):
        prov = str(meta.get("provider") or meta.get("owned_by") or "").strip().lower()
        if prov and "://" not in prov and "/" not in prov:
            return prov
    for prefix, provider in _PREFIX_PROVIDER_MAP:
        if low.startswith(prefix):
            return provider
    return "unknown"


def _format_utc_iso(ts: Any, fallback: str) -> str:
    if isinstance(ts, bool) or ts is None:
        return fallback
    try:
        num = float(ts)
    except (TypeError, ValueError):
        return fallback
    if not math.isfinite(num) or num <= 0:
        return fallback
    return datetime.fromtimestamp(num, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_utc_iso(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _normalize_optional_bool(entry: dict[str, Any], key: str) -> bool | None:
    if key not in entry or entry[key] is None:
        return None
    if isinstance(entry[key], bool):
        return entry[key]
    return None


def _normalize_tok_per_s(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num) or num <= 0:
        return None
    return round(num, 2)


def _normalize_http_code(val: Any) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        code = int(val)
    except (TypeError, ValueError):
        return None
    return code if 100 <= code <= 599 else None


def build_compat_snapshot(
    probe_cache: dict[str, Any],
    *,
    catalog: dict[str, Any] | None = None,
    agy_version: str = "unknown",
    include_silicon: bool = False,
    accel_info: dict[str, Any] | None = None,
    hardware_targets: dict[str, list[str]] | None = None,
    tok_per_s_map: dict[str, float] | None = None,
    captured_at_utc: str | None = None,
) -> dict[str, Any]:
    """Build a sanitized, SHA-256-hashed compatibility snapshot from probe cache entries."""
    stamp = captured_at_utc or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    clean_agy_ver = str(agy_version or "unknown").strip() or "unknown"

    catalog_by_id: dict[str, dict[str, Any]] = {}
    if isinstance(catalog, dict):
        raw_models = catalog.get("models")
        if isinstance(raw_models, list):
            for item in raw_models:
                if isinstance(item, dict) and isinstance(item.get("id"), str):
                    catalog_by_id[item["id"].strip().lower()] = item
        elif isinstance(raw_models, dict):
            for mid, item in raw_models.items():
                if isinstance(mid, str) and isinstance(item, dict):
                    catalog_by_id[mid.strip().lower()] = item

    hw_targets_norm = {
        str(k).strip().lower(): sorted({str(t).strip().lower() for t in v if isinstance(t, str) and t.strip()})
        for k, v in (hardware_targets or {}).items()
        if isinstance(k, str) and isinstance(v, list)
    }
    tok_map_norm = {
        str(k).strip().lower(): v
        for k, v in (tok_per_s_map or {}).items()
        if isinstance(k, str)
    }

    records: list[dict[str, Any]] = []
    for raw_mid in sorted((probe_cache or {}).keys()):
        if not isinstance(raw_mid, str):
            continue
        mid = raw_mid.strip()
        if not mid:
            continue
        entry = probe_cache.get(raw_mid)
        if not isinstance(entry, dict):
            continue
        low = mid.lower()
        records.append(
            {
                "model_id": mid,
                "provider": _infer_provider(mid, catalog_by_id),
                "verdict": probe_verdict(entry),
                "tool_call_ok": _normalize_optional_bool(entry, "tool_call_ok"),
                "streaming_ok": _normalize_optional_bool(entry, "streaming_ok"),
                "effort_shim": bool(entry.get("strip_effort") or entry.get("effort_shim")),
                "http_code": _normalize_http_code(entry.get("code")),
                "hardware_targets": hw_targets_norm.get(low, []),
                "tok_per_s": _normalize_tok_per_s(tok_map_norm.get(low)),
                "recorded_at_utc": _format_utc_iso(entry.get("at"), stamp),
            }
        )

    snapshot: dict[str, Any] = {
        "schema_version": COMPAT_SCHEMA_VERSION,
        "bridge_version": VERSION,
        "agy_version": clean_agy_ver,
        "captured_at_utc": stamp,
    }
    if include_silicon:
        snapshot["hardware"] = sanitize_hardware_class(accel_info)
    snapshot["models"] = records
    snapshot["snapshot_sha256"] = compute_snapshot_sha256(snapshot)

    serialized = json.dumps(snapshot, indent=2, sort_keys=True)
    _assert_sanitized_snapshot(serialized)
    return snapshot


def save_compat_snapshot(snapshot: dict[str, Any], path: Path) -> Path:
    """Validate sanitization and write compatibility snapshot atomically with ``0o600`` mode."""
    target = Path(path).expanduser()
    if target.is_symlink():
        raise ValueError(f"Refusing to overwrite symlinked compatibility snapshot: {target}")
    serialized = json.dumps(snapshot, indent=2, sort_keys=True) + "\n"
    _assert_sanitized_snapshot(serialized)
    return safe_atomic_write_text(target, serialized, mode=0o600)


def _validate_snapshot_schema(data: Any, source_label: str) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError(f"Invalid compatibility snapshot in {source_label}: expected JSON object")
    if data.get("schema_version") != COMPAT_SCHEMA_VERSION:
        raise ValueError(
            f"Unsupported compatibility snapshot schema_version in {source_label}: "
            f"{data.get('schema_version')!r} (expected {COMPAT_SCHEMA_VERSION})"
        )
    if not isinstance(data.get("models"), list):
        raise ValueError(f"Invalid compatibility snapshot in {source_label}: 'models' must be a list")
    return data


def load_compat_snapshot(path: Path | None = None) -> dict[str, Any]:
    """Load bundled or user-supplied compatibility snapshot, rejecting symlinks and oversized files."""
    if path is None:
        raw_bytes = resource_files("agy_bridge.data").joinpath("compat_snapshot.json").read_bytes()
        if len(raw_bytes) > MAX_COMPAT_SNAPSHOT_BYTES:
            raise ValueError("Bundled compatibility snapshot exceeds maximum size")
        data = json.loads(raw_bytes.decode("utf-8"))
        return _validate_snapshot_schema(data, "bundled:compat_snapshot.json")

    target = Path(path).expanduser()
    if target.is_symlink():
        raise ValueError(f"Refusing to read symlinked compatibility snapshot: {target}")
    if not target.is_file():
        raise FileNotFoundError(f"Compatibility snapshot not found: {target}")
    size = target.stat().st_size
    if size > MAX_COMPAT_SNAPSHOT_BYTES:
        raise ValueError(
            f"Compatibility snapshot exceeds {MAX_COMPAT_SNAPSHOT_BYTES} bytes: {target}"
        )
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise ValueError(f"Invalid compatibility snapshot JSON in {target}: {exc}") from exc
    return _validate_snapshot_schema(data, str(target))


def _load_probe_cache_file(path: Path) -> dict[str, Any]:
    target = Path(path).expanduser()
    if target.is_symlink():
        raise ValueError(f"Refusing to read symlinked probe cache: {target}")
    if not target.is_file():
        raise FileNotFoundError(f"Probe cache not found: {target}")
    if target.stat().st_size > MAX_COMPAT_SNAPSHOT_BYTES:
        raise ValueError(f"Probe cache exceeds {MAX_COMPAT_SNAPSHOT_BYTES} bytes: {target}")
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise ValueError(f"Invalid probe cache JSON in {target}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"Probe cache must contain a JSON object: {target}")
    return data


def check_compat_snapshot(
    snapshot: dict[str, Any],
    *,
    current_agy_version: str = "unknown",
    local_probe_cache: dict[str, Any] | None = None,
    provider_filter: str | None = None,
    model_filter: str | None = None,
    hardware_filter: str | None = None,
    tools_only: bool = False,
    max_age_days: int = DEFAULT_COMPAT_MAX_AGE_DAYS,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Validate snapshot integrity, freshness, filters, and cross-check against local probes."""
    integrity_ok = verify_compat_snapshot_integrity(snapshot)
    snap_agy_ver = str(snapshot.get("agy_version") or "unknown").strip() or "unknown"
    curr_agy_ver = str(current_agy_version or "unknown").strip() or "unknown"

    now_dt = now_utc or datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)
    captured_dt = _parse_utc_iso(snapshot.get("captured_at_utc"))
    age_days: float | None = None
    if captured_dt is not None:
        age_days = round(max(0.0, (now_dt - captured_dt).total_seconds() / 86400.0), 2)

    if snap_agy_ver == "unknown" or curr_agy_ver == "unknown" or snap_agy_ver != curr_agy_ver:
        freshness = "stale_version_mismatch"
        warning: str | None = "stale / unverified on current version"
    elif age_days is not None and age_days > float(max_age_days):
        freshness = "stale_expired"
        warning = f"stale / snapshot older than {int(max_age_days)} days"
    else:
        freshness = "current"
        warning = None

    snap_hw = snapshot.get("hardware") if isinstance(snapshot.get("hardware"), dict) else {}
    snap_hw_tokens = {
        str(t).strip().lower()
        for t in (
            list(snap_hw.get("detected_accelerators") or [])
            + list(snap_hw.get("recommended_targets") or [])
        )
        if isinstance(t, str) and t.strip()
    }
    if isinstance(snap_hw.get("hardware_class"), str) and snap_hw["hardware_class"].strip():
        snap_hw_tokens.add(snap_hw["hardware_class"].strip().lower())

    prov_q = (provider_filter or "").strip().lower()
    model_q = (model_filter or "").strip().lower()
    hw_q = (hardware_filter or "").strip().lower()

    local_map: dict[str, dict[str, Any]] = {}
    if isinstance(local_probe_cache, dict):
        for k, v in local_probe_cache.items():
            if isinstance(k, str) and isinstance(v, dict):
                local_map[k.strip().lower()] = v

    raw_models = snapshot.get("models") or []
    matched: list[dict[str, Any]] = []
    local_regressions: list[str] = []

    for entry in raw_models:
        if not isinstance(entry, dict):
            continue
        mid = str(entry.get("model_id") or "").strip()
        if not mid:
            continue
        prov = str(entry.get("provider") or "unknown").strip().lower()
        if prov_q and prov != prov_q:
            continue
        if model_q and model_q not in mid.lower():
            continue
        if tools_only and entry.get("tool_call_ok") is not True:
            continue
        if hw_q:
            entry_hw = {
                str(t).strip().lower()
                for t in (entry.get("hardware_targets") or [])
                if isinstance(t, str) and t.strip()
            }
            if hw_q not in entry_hw and hw_q not in snap_hw_tokens:
                continue

        snap_verdict = str(entry.get("verdict") or "unknown")
        local_entry = local_map.get(mid.lower())
        local_verdict: str | None = None
        if local_entry is not None:
            local_verdict = probe_verdict(local_entry)
            if snap_verdict == "ok" and local_verdict == "incompatible":
                verification_source = "local_regression"
                local_regressions.append(mid)
            elif snap_verdict == "incompatible" and local_verdict == "ok":
                verification_source = "local_improvement"
            else:
                verification_source = "locally_verified"
        else:
            verification_source = "community_snapshot_only"

        enriched = dict(entry)
        enriched["local_verdict"] = local_verdict
        enriched["verification_source"] = verification_source
        matched.append(enriched)

    return {
        "schema_version": COMPAT_SCHEMA_VERSION,
        "snapshot_agy_version": snap_agy_ver,
        "current_agy_version": curr_agy_ver,
        "integrity_ok": integrity_ok,
        "freshness": freshness,
        "age_days": age_days,
        "warning": warning,
        "total_models": len(raw_models),
        "matched_count": len(matched),
        "local_regressions": sorted(local_regressions),
        "models": matched,
    }


def diff_compat_snapshots(old_snap: dict[str, Any], new_snap: dict[str, Any]) -> dict[str, Any]:
    """Compare two compatibility snapshots for added/removed models, regressions, and improvements."""
    old_map = {
        str(m["model_id"]).strip().lower(): m
        for m in (old_snap.get("models") or [])
        if isinstance(m, dict) and isinstance(m.get("model_id"), str) and m["model_id"].strip()
    }
    new_map = {
        str(m["model_id"]).strip().lower(): m
        for m in (new_snap.get("models") or [])
        if isinstance(m, dict) and isinstance(m.get("model_id"), str) and m["model_id"].strip()
    }

    old_ids = set(old_map)
    new_ids = set(new_map)
    added = sorted(new_map[k]["model_id"] for k in (new_ids - old_ids))
    removed = sorted(old_map[k]["model_id"] for k in (old_ids - new_ids))

    regressions: list[dict[str, Any]] = []
    improvements: list[dict[str, Any]] = []
    unchanged_count = 0

    for key in sorted(old_ids & new_ids):
        o = old_map[key]
        n = new_map[key]
        mid = n["model_id"]
        changes_reg: list[dict[str, Any]] = []
        changes_imp: list[dict[str, Any]] = []

        o_verd = str(o.get("verdict") or "unknown")
        n_verd = str(n.get("verdict") or "unknown")
        if o_verd == "ok" and n_verd in ("incompatible", "unknown"):
            changes_reg.append({"field": "verdict", "old": o_verd, "new": n_verd})
        elif o_verd == "incompatible" and n_verd == "ok":
            changes_imp.append({"field": "verdict", "old": o_verd, "new": n_verd})

        for flag in ("tool_call_ok", "streaming_ok"):
            ov = o.get(flag)
            nv = n.get(flag)
            if ov is True and nv is False:
                changes_reg.append({"field": flag, "old": ov, "new": nv})
            elif ov is False and nv is True:
                changes_imp.append({"field": flag, "old": ov, "new": nv})

        if changes_reg:
            regressions.append({"model_id": mid, "changes": changes_reg})
        if changes_imp:
            improvements.append({"model_id": mid, "changes": changes_imp})
        if not changes_reg and not changes_imp:
            unchanged_count += 1

    return {
        "schema_version": COMPAT_SCHEMA_VERSION,
        "old_agy_version": str(old_snap.get("agy_version") or "unknown"),
        "new_agy_version": str(new_snap.get("agy_version") or "unknown"),
        "added": added,
        "removed": removed,
        "regressions": regressions,
        "improvements": improvements,
        "unchanged_count": unchanged_count,
        "has_regressions": bool(regressions),
    }


def cmd_compat(args) -> int:
    """CLI handler for ``agy-bridge compat {export,check,diff}``."""
    subcmd = getattr(args, "compat_command", None) or "check"
    json_out = bool(getattr(args, "json_out", False))

    try:
        if subcmd == "export":
            probe_path = getattr(args, "probe_cache", None)
            probe_cache = _load_probe_cache_file(Path(probe_path)) if probe_path else load_probe_cache()
            agy_ver = getattr(args, "agy_version", None)
            if not agy_ver:
                agy_ver = detect_agy_version()
            snapshot = build_compat_snapshot(
                probe_cache,
                agy_version=agy_ver,
                include_silicon=bool(getattr(args, "include_silicon", False)),
            )
            out_path = getattr(args, "out", None)
            if out_path:
                written = save_compat_snapshot(snapshot, Path(out_path))
                result = {
                    "written": str(written),
                    "model_count": len(snapshot["models"]),
                    "agy_version": snapshot["agy_version"],
                    "snapshot_sha256": snapshot["snapshot_sha256"],
                }
                if json_out:
                    print(json.dumps(result, indent=2))
                else:
                    print(
                        f"compat export: wrote {len(snapshot['models'])} model(s) "
                        f"for agy {snapshot['agy_version']} -> {written}"
                    )
                return 0
            print(json.dumps(snapshot, indent=2, sort_keys=True))
            return 0

        if subcmd == "check":
            snap_path = getattr(args, "snapshot", None)
            snapshot = load_compat_snapshot(Path(snap_path) if snap_path else None)
            curr_agy_ver = getattr(args, "agy_version", None) or detect_agy_version()
            no_local = bool(getattr(args, "no_local_probe", False))
            local_cache = None if no_local else load_probe_cache()
            report = check_compat_snapshot(
                snapshot,
                current_agy_version=curr_agy_ver,
                local_probe_cache=local_cache,
                provider_filter=getattr(args, "provider", None),
                model_filter=getattr(args, "model", None),
                hardware_filter=getattr(args, "hardware", None),
                tools_only=bool(getattr(args, "tools_only", False)),
                max_age_days=int(getattr(args, "max_age_days", DEFAULT_COMPAT_MAX_AGE_DAYS)),
            )
            if json_out:
                print(json.dumps(report, indent=2))
            else:
                print(
                    f"compat check: snapshot agy={report['snapshot_agy_version']} "
                    f"current agy={report['current_agy_version']} "
                    f"integrity_ok={report['integrity_ok']} freshness={report['freshness']}"
                )
                if report["warning"]:
                    print(f"  warning: {report['warning']}")
                print(f"  matched: {report['matched_count']}/{report['total_models']} model(s)")
                for m in report["models"]:
                    print(
                        f"    - {m['model_id']} [{m['provider']}] "
                        f"verdict={m['verdict']} tools={m['tool_call_ok']} "
                        f"source={m['verification_source']}"
                    )
            if bool(getattr(args, "strict", False)) and (
                not report["integrity_ok"] or report["local_regressions"]
            ):
                return 2
            return 0

        if subcmd == "diff":
            old_snap = load_compat_snapshot(Path(args.old))
            new_snap = load_compat_snapshot(Path(args.new))
            diff = diff_compat_snapshots(old_snap, new_snap)
            if json_out:
                print(json.dumps(diff, indent=2))
            else:
                print(
                    f"compat diff: {diff['old_agy_version']} -> {diff['new_agy_version']} | "
                    f"+{len(diff['added'])} -{len(diff['removed'])} "
                    f"regressions={len(diff['regressions'])} "
                    f"improvements={len(diff['improvements'])} "
                    f"unchanged={diff['unchanged_count']}"
                )
                for reg in diff["regressions"]:
                    print(f"  REGRESSION: {reg['model_id']} -> {reg['changes']}")
                for imp in diff["improvements"]:
                    print(f"  IMPROVEMENT: {imp['model_id']} -> {imp['changes']}")
            if bool(getattr(args, "fail_on_regression", False)) and diff["has_regressions"]:
                return 2
            return 0
    except (OSError, ValueError, FileNotFoundError) as exc:
        msg = str(exc)
        if json_out:
            print(json.dumps({"error": msg}))
        else:
            sys.stderr.write(f"agy-bridge compat: {msg}\n")
        return 2

    sys.stderr.write(f"agy-bridge compat: unknown subcommand {subcmd!r}\n")
    return 2
