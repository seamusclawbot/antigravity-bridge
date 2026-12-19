"""Unified sanctioned CLI quota telemetry, local endpoint checks, and snapshot diffing."""
from __future__ import annotations

import concurrent.futures
import json
import math
import os
import re
import selectors
import shutil
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agy_bridge.attestation.evidence import redact_secrets
from agy_bridge.core.config import (
    _NO_REDIRECT_OPENER,
    _read_http_bounded,
    _validate_gateway_url,
    bold,
    dim,
    err,
    green,
    load_config,
    yellow,
)
from agy_bridge.core.fs_safe import safe_atomic_write_text
from agy_bridge.core.ledger import (
    get_ledger_health,
    load_ledger_entries,
    summarize_ledger,
)

PROBE_STATUSES = (
    "ok",
    "unavailable",
    "unsupported",
    "unauthenticated",
    "timeout",
    "invalid_response",
    "error",
)

QUOTA_SCHEMA_VERSION = 1
DEFAULT_QUOTA_TIMEOUT = 8.0
MIN_QUOTA_TIMEOUT = 1.0
MAX_QUOTA_TIMEOUT = 30.0
DEFAULT_PROBE_MAX_BYTES = 262_144  # 256 KiB
MAX_ERROR_CHARS = 200
MAX_GROK_SUMMARY_CHARS = 240
LOCAL_PROBE_TIMEOUT = 2.0

_COLAB_BALANCE_RE = re.compile(
    r"Current balance:\s*([0-9]+(?:\.[0-9]+)?)\s*compute units", re.IGNORECASE
)
_COLAB_RATE_RE = re.compile(
    r"Usage rate:\s*([0-9]+(?:\.[0-9]+)?)\s*/\s*hr", re.IGNORECASE
)
_COLAB_ACTIVE_RE = re.compile(r"Active assignments:\s*(\d+)", re.IGNORECASE)
_GROK_PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")

_AUTH_MARKERS = (
    "not authenticated",
    "unauthenticated",
    "unauthorized",
    "not logged in",
    "not signed in",
    "sign in",
    "login required",
    "please login",
    "run `login`",
    "oauth",
    "credentials required",
    "no credentials",
    "authenticate",
    "http 401",
    "status 401",
    "401 ",
)

_GROK_UNSUPPORTED_MARKERS = (
    "can't show your plan's usage",
    "cannot show your plan's usage",
    "run /usage inside grok",
    "not supported",
    "unsupported",
)


def _is_real_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def _clean_text(text: str, max_len: int = MAX_ERROR_CHARS) -> str:
    collapsed = " ".join((text or "").split())
    if not collapsed:
        return ""
    redacted = str(redact_secrets(collapsed))
    if len(redacted) > max_len:
        return redacted[: max_len - 3].rstrip() + "..."
    return redacted


def _clean_error(text: str, max_len: int = MAX_ERROR_CHARS) -> str:
    cleaned = _clean_text(text, max_len=max_len)
    return cleaned or "probe failed"


def _looks_unauthenticated(text: str) -> bool:
    low = (text or "").lower()
    return any(marker in low for marker in _AUTH_MARKERS)


def _looks_grok_unsupported(text: str) -> bool:
    low = (text or "").lower()
    return any(marker in low for marker in _GROK_UNSUPPORTED_MARKERS)


def _sanitized_probe_env() -> dict[str, str]:
    env = dict(os.environ)
    env["NO_COLOR"] = "1"
    env["CI"] = "1"
    env["TERM"] = "dumb"
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def _kill_proc_tree(proc: subprocess.Popen[bytes]) -> None:
    """Forcibly terminate a probe subprocess (and POSIX process group) and reap it."""
    if proc.poll() is not None:
        return
    if os.name == "posix":
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            try:
                proc.kill()
            except OSError:
                pass
    else:
        try:
            proc.kill()
        except OSError:
            pass
    try:
        proc.wait(timeout=2.0)
    except (subprocess.TimeoutExpired, OSError):
        pass


class _ProbeTracker:
    """Tracks live subprocesses for a single snapshot so timeouts kill them synchronously."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cancelled = False
        self._procs: set[subprocess.Popen[bytes]] = set()

    def register(self, proc: subprocess.Popen[bytes]) -> None:
        kill_now = False
        with self._lock:
            if self._cancelled:
                kill_now = True
            else:
                self._procs.add(proc)
        if kill_now:
            _kill_proc_tree(proc)

    def unregister(self, proc: subprocess.Popen[bytes]) -> None:
        with self._lock:
            self._procs.discard(proc)

    def cancel_all(self) -> None:
        with self._lock:
            self._cancelled = True
            procs = list(self._procs)
        for proc in procs:
            _kill_proc_tree(proc)


def _run_bounded_probe(
    cmd: list[str],
    *,
    deadline: float,
    max_bytes: int = DEFAULT_PROBE_MAX_BYTES,
    _tracker: _ProbeTracker | None = None,
) -> dict[str, Any]:
    """Run a sanctioned CLI probe with bounded output, monotonic deadline, and clean kill."""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return {
            "returncode": None,
            "stdout": b"",
            "stderr": b"",
            "timed_out": True,
            "truncated": False,
            "error": "deadline exceeded before starting probe",
        }

    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=_sanitized_probe_env(),
            start_new_session=(os.name == "posix"),
        )
    except FileNotFoundError:
        return {
            "returncode": None,
            "stdout": b"",
            "stderr": b"",
            "timed_out": False,
            "truncated": False,
            "error": f"binary not found: {cmd[0]}",
        }
    except OSError as exc:
        return {
            "returncode": None,
            "stdout": b"",
            "stderr": b"",
            "timed_out": False,
            "truncated": False,
            "error": _clean_error(str(exc)),
        }

    if _tracker is not None:
        _tracker.register(proc)

    stdout_chunks: list[bytes] = []
    stderr_chunks: list[bytes] = []
    total_bytes = 0
    timed_out = False
    truncated = False
    selector = selectors.DefaultSelector()

    try:
        if proc.stdout is not None:
            selector.register(proc.stdout, selectors.EVENT_READ, data="stdout")
        if proc.stderr is not None:
            selector.register(proc.stderr, selectors.EVENT_READ, data="stderr")

        while selector.get_map():
            rem = deadline - time.monotonic()
            if rem <= 0:
                timed_out = True
                _kill_proc_tree(proc)
                break
            events = selector.select(timeout=min(rem, 0.25))
            for key, _ in events:
                stream_name = key.data
                fd = key.fileobj.fileno()
                try:
                    chunk = os.read(fd, 8192)
                except OSError:
                    chunk = b""
                if not chunk:
                    try:
                        selector.unregister(key.fileobj)
                    except (KeyError, ValueError):
                        pass
                    continue
                remaining_budget = max_bytes - total_bytes
                if remaining_budget <= 0:
                    truncated = True
                    _kill_proc_tree(proc)
                    break
                if len(chunk) > remaining_budget:
                    chunk = chunk[:remaining_budget]
                    truncated = True
                total_bytes += len(chunk)
                if stream_name == "stdout":
                    stdout_chunks.append(chunk)
                else:
                    stderr_chunks.append(chunk)
                if truncated:
                    _kill_proc_tree(proc)
                    break
            if truncated or timed_out:
                break

        if not timed_out and not truncated:
            rem = max(0.05, deadline - time.monotonic())
            try:
                proc.wait(timeout=rem)
            except subprocess.TimeoutExpired:
                timed_out = True
                _kill_proc_tree(proc)
    finally:
        selector.close()
        for pipe in (proc.stdout, proc.stderr):
            if pipe is not None:
                try:
                    pipe.close()
                except OSError:
                    pass
        if proc.poll() is None:
            _kill_proc_tree(proc)
        if _tracker is not None:
            _tracker.unregister(proc)

    return {
        "returncode": proc.returncode,
        "stdout": b"".join(stdout_chunks),
        "stderr": b"".join(stderr_chunks),
        "timed_out": timed_out,
        "truncated": truncated,
        "error": None,
    }


def probe_agy_usage(deadline: float, *, _tracker: _ProbeTracker | None = None) -> dict[str, Any]:
    """Probe sanctioned ``agy usage --json`` CLI."""
    binary = shutil.which("agy")
    if not binary:
        return {"status": "unavailable", "groups": [], "error": "agy binary not found"}

    res = _run_bounded_probe([binary, "usage", "--json"], deadline=deadline, _tracker=_tracker)
    if res["error"]:
        return {"status": "error", "groups": [], "error": _clean_error(res["error"])}
    if res["timed_out"]:
        return {"status": "timeout", "groups": [], "error": "agy usage timed out"}

    stdout_text = res["stdout"].decode("utf-8", errors="replace")
    stderr_text = res["stderr"].decode("utf-8", errors="replace")
    combined = f"{stderr_text}\n{stdout_text}".strip()

    if res["returncode"] != 0:
        if _looks_unauthenticated(combined):
            return {"status": "unauthenticated", "groups": [], "error": _clean_error(combined)}
        return {"status": "error", "groups": [], "error": _clean_error(stderr_text or stdout_text)}

    if res["truncated"]:
        return {"status": "invalid_response", "groups": [], "error": "agy usage output exceeded byte limit"}

    try:
        payload = json.loads(stdout_text)
    except ValueError:
        if _looks_unauthenticated(combined):
            return {"status": "unauthenticated", "groups": [], "error": _clean_error(combined)}
        return {"status": "invalid_response", "groups": [], "error": "agy usage returned invalid JSON"}

    if not isinstance(payload, dict):
        return {"status": "invalid_response", "groups": [], "error": "agy usage JSON root must be an object"}

    cmd_obj = payload.get("command")
    raw_groups = None
    if isinstance(cmd_obj, dict) and isinstance(cmd_obj.get("data"), dict):
        raw_groups = cmd_obj["data"].get("groups")
    elif "groups" in payload:
        raw_groups = payload.get("groups")

    if not isinstance(raw_groups, list):
        return {"status": "invalid_response", "groups": [], "error": "agy usage response missing groups list"}

    groups: list[dict[str, Any]] = []
    for raw_g in raw_groups:
        if not isinstance(raw_g, dict):
            continue
        g_name = str(raw_g.get("name") or "").strip()
        if not g_name:
            continue
        raw_buckets = raw_g.get("buckets")
        if not isinstance(raw_buckets, list):
            raw_buckets = []
        buckets: list[dict[str, Any]] = []
        for raw_b in raw_buckets:
            if not isinstance(raw_b, dict):
                continue
            b_id = str(raw_b.get("id") or "").strip()
            if not b_id:
                continue
            rem_frac = raw_b.get("remaining_fraction")
            norm_frac = float(rem_frac) if _is_real_number(rem_frac) else None
            raw_reset = raw_b.get("reset_time")
            reset_time = raw_reset.strip() if isinstance(raw_reset, str) and raw_reset.strip() else None
            buckets.append({
                "id": b_id,
                "window": str(raw_b.get("window") or "").strip() or None,
                "remaining_fraction": norm_frac,
                "reset_time": reset_time,
            })
        groups.append({"name": g_name, "buckets": buckets})

    return {"status": "ok", "groups": groups, "error": None}


def probe_colab_usage(deadline: float, *, _tracker: _ProbeTracker | None = None) -> dict[str, Any]:
    """Probe sanctioned ``colab usage`` CLI."""
    def _fail(status: str, message: str) -> dict[str, Any]:
        return {
            "status": status,
            "balance_cu": None,
            "usage_rate_cu_hr": None,
            "active_assignments": None,
            "error": _clean_error(message),
        }

    binary = shutil.which("colab")
    if not binary:
        return _fail("unavailable", "colab binary not found")

    res = _run_bounded_probe([binary, "usage"], deadline=deadline, _tracker=_tracker)
    if res["error"]:
        return _fail("error", res["error"])
    if res["timed_out"]:
        return _fail("timeout", "colab usage timed out")

    stdout_text = res["stdout"].decode("utf-8", errors="replace")
    stderr_text = res["stderr"].decode("utf-8", errors="replace")
    combined = f"{stdout_text}\n{stderr_text}".strip()

    if _looks_unauthenticated(combined):
        return _fail("unauthenticated", stderr_text or stdout_text)
    if res["returncode"] != 0:
        return _fail("error", stderr_text or stdout_text)

    bal_m = _COLAB_BALANCE_RE.search(combined)
    if not bal_m:
        return _fail("invalid_response", "could not parse Colab compute unit balance")
    rate_m = _COLAB_RATE_RE.search(combined)
    act_m = _COLAB_ACTIVE_RE.search(combined)

    balance_cu = float(bal_m.group(1))
    usage_rate = float(rate_m.group(1)) if rate_m else None
    active_assignments = int(act_m.group(1)) if act_m else None

    if not math.isfinite(balance_cu) or (usage_rate is not None and not math.isfinite(usage_rate)):
        return _fail("invalid_response", "non-finite numeric value in colab usage output")

    return {
        "status": "ok",
        "balance_cu": balance_cu,
        "usage_rate_cu_hr": usage_rate,
        "active_assignments": active_assignments,
        "error": None,
    }


def probe_grok_usage(deadline: float, *, _tracker: _ProbeTracker | None = None) -> dict[str, Any]:
    """Probe sanctioned ``grok usage`` CLI."""
    binary = shutil.which("grok")
    if not binary:
        return {"status": "unavailable", "summary": None, "error": "grok binary not found"}

    res = _run_bounded_probe([binary, "usage"], deadline=deadline, _tracker=_tracker)
    if res["error"]:
        return {"status": "error", "summary": None, "error": _clean_error(res["error"])}
    if res["timed_out"]:
        return {"status": "timeout", "summary": None, "error": "grok usage timed out"}

    stdout_text = res["stdout"].decode("utf-8", errors="replace")
    stderr_text = res["stderr"].decode("utf-8", errors="replace")
    combined = f"{stderr_text}\n{stdout_text}".strip()

    if _looks_grok_unsupported(combined):
        return {"status": "unsupported", "summary": None, "error": _clean_error(stderr_text or stdout_text)}
    if _looks_unauthenticated(combined):
        return {"status": "unauthenticated", "summary": None, "error": _clean_error(stderr_text or stdout_text)}
    if res["returncode"] != 0:
        return {"status": "error", "summary": None, "error": _clean_error(stderr_text or stdout_text)}

    summary = _clean_text(stdout_text, max_len=MAX_GROK_SUMMARY_CHARS) or None
    out: dict[str, Any] = {"status": "ok", "summary": summary, "error": None}
    if summary:
        pcts = [float(m.group(1)) for m in _GROK_PCT_RE.finditer(summary) if math.isfinite(float(m.group(1)))]
        if pcts:
            out["metrics"] = {"percentages": pcts}
    return out


def collect_ledger_summary(since: str = "24h") -> dict[str, Any]:
    """Summarize the local usage ledger offline without any network call."""
    entries = load_ledger_entries(since=since)
    summary = summarize_ledger(entries)
    health = get_ledger_health()
    return {
        "since": since,
        "calls": summary["total_calls"],
        "total_cost_usd": round(summary["total_cost_usd"], 8),
        "total_local_savings_usd": round(summary["total_estimated_savings_usd"], 8),
        "by_peer": summary["by_peer"],
        "corrupt_lines": health["corrupt_lines"],
    }


def _candidate_local_endpoints() -> list[tuple[str, str, bool]]:
    """Collect configured local/LAN OpenAI-compatible endpoints to probe."""
    targets: list[tuple[str, str, bool]] = []
    seen: set[str] = set()

    ollama_raw = (os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434").strip().rstrip("/")
    if not ollama_raw.startswith(("http://", "https://")):
        ollama_raw = "http://" + ollama_raw
    if not ollama_raw.endswith("/v1"):
        ollama_url = ollama_raw + "/v1"
    else:
        ollama_url = ollama_raw
    targets.append(("ollama", ollama_url, False))
    seen.add(ollama_url)

    try:
        cfg = load_config()
    except (Exception, SystemExit):
        cfg = {}

    raw_local = cfg.get("local_endpoints")
    if isinstance(raw_local, list):
        for idx, item in enumerate(raw_local):
            if isinstance(item, str) and item.strip():
                u = item.strip().rstrip("/")
                if u not in seen:
                    targets.append((f"local-{idx + 1}", u, False))
                    seen.add(u)
            elif isinstance(item, dict) and isinstance(item.get("url"), str):
                u = item["url"].strip().rstrip("/")
                name = str(item.get("name") or f"local-{idx + 1}").strip()
                allow_lan = bool(item.get("allow_lan", False))
                if u and u not in seen:
                    targets.append((name, u, allow_lan))
                    seen.add(u)

    raw_upstreams = cfg.get("upstreams")
    if isinstance(raw_upstreams, dict):
        for name, item in raw_upstreams.items():
            if not isinstance(item, dict) or not isinstance(item.get("url"), str):
                continue
            u = item["url"].strip().rstrip("/")
            allow_lan = bool(item.get("allow_lan", False))
            if u and u not in seen:
                targets.append((str(name), u, allow_lan))
                seen.add(u)

    return targets


def probe_local_endpoints(deadline: float) -> list[dict[str, Any]]:
    """Probe configured local/LAN OpenAI-compatible endpoints via GET <url>/models."""
    results: list[dict[str, Any]] = []
    for name, raw_url, allow_lan in _candidate_local_endpoints():
        rem = deadline - time.monotonic()
        if rem <= 0:
            results.append({
                "name": name,
                "url": raw_url,
                "status": "timeout",
                "models_count": None,
                "error": "deadline exceeded",
            })
            continue
        try:
            valid_url = _validate_gateway_url(raw_url, allow_lan=allow_lan)
        except ValueError as exc:
            results.append({
                "name": name,
                "url": raw_url,
                "status": "error",
                "models_count": None,
                "error": _clean_error(str(exc)),
            })
            continue

        models_url = valid_url.rstrip("/") + "/models"
        req = urllib.request.Request(
            models_url,
            headers={"Accept": "application/json", "Accept-Encoding": "identity"},
            method="GET",
        )
        per_timeout = max(0.1, min(LOCAL_PROBE_TIMEOUT, rem))
        try:
            with _NO_REDIRECT_OPENER.open(req, timeout=per_timeout) as resp:
                raw_body = _read_http_bounded(resp, DEFAULT_PROBE_MAX_BYTES)
            payload = json.loads(raw_body.decode("utf-8", errors="replace"))
            data = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(data, list):
                results.append({
                    "name": name,
                    "url": valid_url,
                    "status": "invalid_response",
                    "models_count": None,
                    "error": "response missing data list",
                })
                continue
            results.append({
                "name": name,
                "url": valid_url,
                "status": "ok",
                "models_count": len(data),
                "error": None,
            })
        except urllib.error.HTTPError as exc:
            status = "unauthenticated" if exc.code in (401, 403) else "error"
            results.append({
                "name": name,
                "url": valid_url,
                "status": status,
                "models_count": None,
                "error": f"HTTP {exc.code}",
            })
        except TimeoutError:
            results.append({
                "name": name,
                "url": valid_url,
                "status": "timeout",
                "models_count": None,
                "error": "connection timed out",
            })
        except (urllib.error.URLError, OSError):
            results.append({
                "name": name,
                "url": valid_url,
                "status": "unavailable",
                "models_count": None,
                "error": "endpoint unreachable",
            })
        except ValueError as exc:
            results.append({
                "name": name,
                "url": valid_url,
                "status": "invalid_response",
                "models_count": None,
                "error": _clean_error(str(exc)),
            })
    return results


def collect_quota_snapshot(
    *,
    include_local: bool = False,
    offline: bool = False,
    timeout: float = DEFAULT_QUOTA_TIMEOUT,
) -> dict[str, Any]:
    """Collect a versioned quota snapshot across sanctioned CLIs and the local ledger."""
    if isinstance(timeout, bool) or not _is_real_number(timeout):
        timeout_s = DEFAULT_QUOTA_TIMEOUT
    else:
        timeout_s = max(MIN_QUOTA_TIMEOUT, min(MAX_QUOTA_TIMEOUT, float(timeout)))

    now_epoch = time.time()
    captured_at_utc = datetime.fromtimestamp(now_epoch, tz=timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    ledger_24h = collect_ledger_summary("24h")
    ledger_30d = collect_ledger_summary("30d")

    if offline:
        return {
            "schema_version": QUOTA_SCHEMA_VERSION,
            "captured_at_utc": captured_at_utc,
            "captured_at_epoch": now_epoch,
            "antigravity": {"status": "skipped_offline", "groups": [], "error": None},
            "colab": {
                "status": "skipped_offline",
                "balance_cu": None,
                "usage_rate_cu_hr": None,
                "active_assignments": None,
                "error": None,
            },
            "grok": {"status": "skipped_offline", "summary": None, "error": None},
            "ledger_24h": ledger_24h,
            "ledger_30d": ledger_30d,
            "local_endpoints": [],
        }

    deadline = time.monotonic() + timeout_s
    antigravity: dict[str, Any] = {"status": "timeout", "groups": [], "error": "probe timed out"}
    colab: dict[str, Any] = {
        "status": "timeout",
        "balance_cu": None,
        "usage_rate_cu_hr": None,
        "active_assignments": None,
        "error": "probe timed out",
    }
    grok: dict[str, Any] = {"status": "timeout", "summary": None, "error": "probe timed out"}
    local_endpoints: list[dict[str, Any]] = []

    tracker = _ProbeTracker()
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=4)
    try:
        future_map: dict[concurrent.futures.Future[Any], str] = {
            executor.submit(probe_agy_usage, deadline, _tracker=tracker): "antigravity",
            executor.submit(probe_colab_usage, deadline, _tracker=tracker): "colab",
            executor.submit(probe_grok_usage, deadline, _tracker=tracker): "grok",
        }
        if include_local:
            future_map[executor.submit(probe_local_endpoints, deadline)] = "local_endpoints"

        wait_budget = max(0.05, deadline - time.monotonic())
        done, _ = concurrent.futures.wait(
            future_map.keys(),
            timeout=wait_budget,
            return_when=concurrent.futures.ALL_COMPLETED,
        )
        for fut in done:
            key = future_map[fut]
            try:
                val = fut.result(timeout=0)
            except Exception as exc:
                msg = _clean_error(str(exc))
                if key == "antigravity":
                    antigravity = {"status": "error", "groups": [], "error": msg}
                elif key == "colab":
                    colab = {
                        "status": "error",
                        "balance_cu": None,
                        "usage_rate_cu_hr": None,
                        "active_assignments": None,
                        "error": msg,
                    }
                elif key == "grok":
                    grok = {"status": "error", "summary": None, "error": msg}
                else:
                    local_endpoints = []
                continue

            if key == "antigravity":
                antigravity = val
            elif key == "colab":
                colab = val
            elif key == "grok":
                grok = val
            elif key == "local_endpoints":
                local_endpoints = val
    finally:
        # Synchronously kill any still-running probe subprocesses before returning,
        # and never block past the shared deadline waiting on stalled worker threads.
        tracker.cancel_all()
        executor.shutdown(wait=False, cancel_futures=True)

    return {
        "schema_version": QUOTA_SCHEMA_VERSION,
        "captured_at_utc": captured_at_utc,
        "captured_at_epoch": now_epoch,
        "antigravity": antigravity,
        "colab": colab,
        "grok": grok,
        "ledger_24h": ledger_24h,
        "ledger_30d": ledger_30d,
        "local_endpoints": local_endpoints,
    }


def _index_agy_buckets(section: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    indexed: dict[tuple[str, str], dict[str, Any]] = {}
    groups = section.get("groups") if isinstance(section, dict) else None
    if not isinstance(groups, list):
        return indexed
    for grp in groups:
        if not isinstance(grp, dict):
            continue
        g_name = str(grp.get("name") or "")
        buckets = grp.get("buckets")
        if not isinstance(buckets, list):
            continue
        for b in buckets:
            if not isinstance(b, dict):
                continue
            b_id = str(b.get("id") or "")
            if g_name and b_id:
                indexed[(g_name, b_id)] = b
    return indexed


def diff_quota_snapshots(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """Compute reset-aware deltas between two quota snapshots (keeping units separate)."""
    t0 = before.get("captured_at_epoch")
    t1 = after.get("captured_at_epoch")
    elapsed: float | None = None
    if _is_real_number(t0) and _is_real_number(t1):
        elapsed = round(float(t1) - float(t0), 3)

    # Antigravity (% remaining buckets, reset-aware)
    agy_before = before.get("antigravity") if isinstance(before.get("antigravity"), dict) else {}
    agy_after = after.get("antigravity") if isinstance(after.get("antigravity"), dict) else {}
    agy_b_status = str(agy_before.get("status") or "unavailable")
    agy_a_status = str(agy_after.get("status") or "unavailable")
    agy_buckets_diff: list[dict[str, Any]] = []
    if agy_b_status == "ok" and agy_a_status == "ok":
        idx_before = _index_agy_buckets(agy_before)
        idx_after = _index_agy_buckets(agy_after)
        for key in sorted(set(idx_before.keys()) & set(idx_after.keys())):
            g_name, b_id = key
            b0 = idx_before[key]
            b1 = idx_after[key]
            f0 = b0.get("remaining_fraction")
            f1 = b1.get("remaining_fraction")
            if not (_is_real_number(f0) and _is_real_number(f1)):
                continue
            r0 = b0.get("reset_time")
            r1 = b1.get("reset_time")
            reset_detected = (r0 != r1) or (float(f1) > float(f0) + 0.01)
            delta_frac: float | None = None if reset_detected else round(float(f1) - float(f0), 6)
            agy_buckets_diff.append({
                "group": g_name,
                "id": b_id,
                "window": b1.get("window") or b0.get("window"),
                "before_remaining_fraction": float(f0),
                "after_remaining_fraction": float(f1),
                "delta_fraction": delta_frac,
                "reset_detected": reset_detected,
                "before_reset_time": r0,
                "after_reset_time": r1,
            })
        agy_diff: dict[str, Any] = {
            "comparable": True,
            "before_status": agy_b_status,
            "after_status": agy_a_status,
            "buckets": agy_buckets_diff,
        }
    else:
        agy_diff = {
            "comparable": False,
            "before_status": agy_b_status,
            "after_status": agy_a_status,
            "buckets": [],
        }

    # Colab (compute units)
    colab_before = before.get("colab") if isinstance(before.get("colab"), dict) else {}
    colab_after = after.get("colab") if isinstance(after.get("colab"), dict) else {}
    c_b_status = str(colab_before.get("status") or "unavailable")
    c_a_status = str(colab_after.get("status") or "unavailable")
    bal0 = colab_before.get("balance_cu")
    bal1 = colab_after.get("balance_cu")
    if c_b_status == "ok" and c_a_status == "ok" and _is_real_number(bal0) and _is_real_number(bal1):
        colab_diff: dict[str, Any] = {
            "comparable": True,
            "before_status": c_b_status,
            "after_status": c_a_status,
            "before_cu": float(bal0),
            "after_cu": float(bal1),
            "delta_cu": round(float(bal1) - float(bal0), 4),
        }
    else:
        colab_diff = {
            "comparable": False,
            "before_status": c_b_status,
            "after_status": c_a_status,
            "delta_cu": None,
        }

    # Ledger (USD spend & estimated local savings over 30d window)
    led0 = before.get("ledger_30d") if isinstance(before.get("ledger_30d"), dict) else {}
    led1 = after.get("ledger_30d") if isinstance(after.get("ledger_30d"), dict) else {}
    calls0 = int(led0.get("calls") or 0)
    calls1 = int(led1.get("calls") or 0)
    cost0 = float(led0.get("total_cost_usd") or 0.0)
    cost1 = float(led1.get("total_cost_usd") or 0.0)
    sav0 = float(led0.get("total_local_savings_usd") or 0.0)
    sav1 = float(led1.get("total_local_savings_usd") or 0.0)

    peers0 = led0.get("by_peer") if isinstance(led0.get("by_peer"), dict) else {}
    peers1 = led1.get("by_peer") if isinstance(led1.get("by_peer"), dict) else {}
    by_peer_delta: dict[str, dict[str, Any]] = {}
    for peer_name in sorted(set(peers0.keys()) | set(peers1.keys())):
        p0 = peers0.get(peer_name) if isinstance(peers0.get(peer_name), dict) else {}
        p1 = peers1.get(peer_name) if isinstance(peers1.get(peer_name), dict) else {}
        by_peer_delta[peer_name] = {
            "delta_calls": int(p1.get("count") or 0) - int(p0.get("count") or 0),
            "delta_cost_usd": round(float(p1.get("cost_usd") or 0.0) - float(p0.get("cost_usd") or 0.0), 8),
            "delta_local_savings_usd": round(
                float(p1.get("estimated_savings_usd") or 0.0)
                - float(p0.get("estimated_savings_usd") or 0.0),
                8,
            ),
        }

    return {
        "elapsed_seconds": elapsed,
        "antigravity": agy_diff,
        "colab": colab_diff,
        "ledger_30d": {
            "delta_calls": calls1 - calls0,
            "delta_cost_usd": round(cost1 - cost0, 8),
            "delta_local_savings_usd": round(sav1 - sav0, 8),
            "by_peer": by_peer_delta,
        },
    }


def _status_badge(status: str) -> str:
    if status == "ok":
        return green(status)
    if status in ("skipped_offline", "unsupported"):
        return dim(status)
    return yellow(status)


def _print_quota_human(snapshot: dict[str, Any], diff: dict[str, Any] | None = None) -> None:
    print()
    print(bold(f"Antigravity Bridge Quota & Ledger Snapshot ({snapshot['captured_at_utc']})"))

    # Antigravity subscription buckets (%)
    agy = snapshot["antigravity"]
    print()
    print(bold("  Antigravity Quota (%)") + f"  [{_status_badge(agy['status'])}]")
    if agy["status"] == "ok":
        for grp in agy.get("groups", []):
            print(f"    {grp['name']}")
            for b in grp.get("buckets", []):
                frac = b.get("remaining_fraction")
                pct_str = f"{frac * 100:.1f}%" if _is_real_number(frac) else "unknown"
                reset = b.get("reset_time") or "none"
                print(f"      {b['id']:<18} {pct_str:>7} remaining  (reset: {reset})")
    elif agy.get("error"):
        print(dim(f"    {agy['error']}"))

    # Colab compute units
    colab = snapshot["colab"]
    print()
    print(bold("  Google Colab Compute Units") + f"  [{_status_badge(colab['status'])}]")
    if colab["status"] == "ok":
        bal = colab.get("balance_cu")
        rate = colab.get("usage_rate_cu_hr")
        active = colab.get("active_assignments")
        rate_str = f"{rate:.2f}/hr" if _is_real_number(rate) else "unknown"
        act_str = str(active) if isinstance(active, int) else "unknown"
        print(f"    balance: {bal:.2f} CU  |  rate: {rate_str}  |  active: {act_str}")
    elif colab.get("error"):
        print(dim(f"    {colab['error']}"))

    # Grok CLI usage
    grok = snapshot["grok"]
    print()
    print(bold("  Grok (xAI) Usage") + f"  [{_status_badge(grok['status'])}]")
    if grok["status"] == "ok" and grok.get("summary"):
        print(f"    {grok['summary']}")
    elif grok.get("error"):
        print(dim(f"    {grok['error']}"))

    # Local usage ledger (USD)
    print()
    print(bold("  Local Usage Ledger (USD, catalog-priced estimates)"))
    for label in ("ledger_24h", "ledger_30d"):
        led = snapshot[label]
        print(
            f"    {led['since']:<4} calls: {led['calls']:<5d} "
            f"spend: ${led['total_cost_usd']:.6f}  "
            f"est. local savings: ${led['total_local_savings_usd']:.6f}"
        )
        if led.get("corrupt_lines"):
            print(yellow(f"         warning: {led['corrupt_lines']} corrupt ledger line(s)"))

    # Optional local endpoints
    locals_list = snapshot.get("local_endpoints") or []
    if locals_list:
        print()
        print(bold("  Local / LAN Endpoints"))
        for ep in locals_list:
            cnt = ep.get("models_count")
            extra = f"models: {cnt}" if isinstance(cnt, int) else (ep.get("error") or "")
            print(f"    {ep['name']:<14} [{_status_badge(ep['status'])}]  {ep['url']}  {dim(extra)}")

    # Optional diff section
    if diff is not None:
        print()
        elapsed = diff.get("elapsed_seconds")
        elapsed_str = f"{elapsed:.1f}s" if _is_real_number(elapsed) else "unknown"
        print(bold(f"  Snapshot Diff (elapsed: {elapsed_str})"))
        ad = diff["antigravity"]
        if ad.get("comparable"):
            for b in ad.get("buckets", []):
                if b.get("reset_detected"):
                    print(f"    agy {b['id']:<18} reset detected (delta: n/a)")
                else:
                    df = b.get("delta_fraction")
                    d_str = f"{df * 100:+.2f}%" if _is_real_number(df) else "n/a"
                    print(f"    agy {b['id']:<18} {d_str}")
        else:
            print(dim(f"    agy not comparable ({ad['before_status']} -> {ad['after_status']})"))
        cd = diff["colab"]
        if cd.get("comparable"):
            print(f"    colab CU delta: {cd['delta_cu']:+.4f} CU")
        else:
            print(dim(f"    colab not comparable ({cd['before_status']} -> {cd['after_status']})"))
        ld = diff["ledger_30d"]
        print(
            f"    ledger_30d delta: {ld['delta_calls']:+d} calls  "
            f"spend: ${ld['delta_cost_usd']:+.6f}  "
            f"savings: ${ld['delta_local_savings_usd']:+.6f}"
        )
    print()


def cmd_quota(args) -> int:
    """CLI handler for ``agy-bridge quota``."""
    raw_timeout = getattr(args, "timeout", DEFAULT_QUOTA_TIMEOUT)
    if isinstance(raw_timeout, bool) or not _is_real_number(raw_timeout) or float(raw_timeout) <= 0:
        err("--timeout must be a finite positive number")
        return 2

    snapshot = collect_quota_snapshot(
        include_local=bool(getattr(args, "check_local", False)),
        offline=bool(getattr(args, "offline", False)),
        timeout=float(raw_timeout),
    )

    save_path = getattr(args, "save_snapshot", None)
    if save_path:
        try:
            safe_atomic_write_text(
                Path(save_path),
                json.dumps(snapshot, indent=2) + "\n",
                mode=0o600,
            )
        except (OSError, ValueError) as exc:
            err(f"Failed to save quota snapshot: {exc}")
            return 1

    diff: dict[str, Any] | None = None
    diff_path = getattr(args, "diff_snapshot", None)
    if diff_path:
        try:
            raw_before = Path(diff_path).expanduser().read_text(encoding="utf-8")
            before = json.loads(raw_before)
            if not isinstance(before, dict):
                raise ValueError("baseline snapshot root must be a JSON object")
            diff = diff_quota_snapshots(before, snapshot)
        except (OSError, ValueError) as exc:
            err(f"Failed to read/diff baseline snapshot: {exc}")
            return 1

    if getattr(args, "json_out", False):
        if diff is not None:
            print(json.dumps({"snapshot": snapshot, "diff": diff}, indent=2))
        else:
            print(json.dumps(snapshot, indent=2))
        return 0

    _print_quota_human(snapshot, diff=diff)
    return 0
