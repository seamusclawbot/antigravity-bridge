"""Unified cross-peer usage, spend, and local-savings ledger."""
from __future__ import annotations

import json
import math
import os
import re
import stat
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import fcntl as _fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    _fcntl = None

from agy_bridge.attestation.evidence import redact_secrets
from agy_bridge.core.catalog import load_catalog
from agy_bridge.core.config import (
    LEDGER_PATH,
    _append_private_line,
    bold,
    dim,
    err,
    green,
    load_config,
)
from agy_bridge.core.providers import known_peers

_LEDGER_WARN_LOCK = threading.Lock()
_LEDGER_IO_LOCK = threading.Lock()
_WORKTREE_LOCK = threading.Lock()
_WORKTREE_CACHE: dict[str, tuple[str | None, str | None]] = {}
_LEDGER_DROPPED_RECORDS = 0
_LAST_LEDGER_WARN_AT = 0.0

KNOWN_PEERS = known_peers()

# Conservative cloud workhorse baseline ($0.10/M prompt, $0.30/M completion) used to
# estimate savings when requests run zero-cost on local/LAN peers (e.g. lobster, Ollama).
DEFAULT_LOCAL_SAVINGS_PROMPT_PRICE = 0.10 / 1_000_000.0
DEFAULT_LOCAL_SAVINGS_COMPLETION_PRICE = 0.30 / 1_000_000.0

_DURATION_RE = re.compile(r"^\s*(\d+)\s*([dhms])\s*$", re.IGNORECASE)


def _calc_task_cost(prompt_tokens: int, completion_tokens: int, model_meta: dict) -> float:
    try:
        p_price = float(model_meta.get("prompt_price") or 0.0)
        c_price = float(model_meta.get("completion_price") or 0.0)
        return (prompt_tokens * p_price) + (completion_tokens * c_price)
    except (ValueError, TypeError):
        return 0.0


def infer_peer(model: str = "", caller: str = "", peer: str | None = None) -> str:
    """Resolve a normalized peer name from an explicit value, caller, or model ID."""
    if peer and peer.strip():
        return peer.strip().lower()
    caller_low = (caller or "").strip().lower()
    model_low = (model or "").strip().lower()
    if "lobster" in caller_low or "ollama" in caller_low or "local" in caller_low or "llama-server" in caller_low:
        return "local"
    if "grok" in caller_low or model_low.startswith("grok-") or model_low.startswith("x-ai/"):
        if "nearai" not in caller_low and "pro exec" not in caller_low and "council" not in caller_low:
            return "grok"
        if model_low.startswith("grok-"):
            return "grok"
    if "openrouter" in caller_low:
        return "openrouter"
    if "openai" in caller_low and "nearai" not in caller_low:
        return "openai"
    if "anthropic" in caller_low and "nearai" not in caller_low:
        return "anthropic"
    if "gemini" in caller_low and "nearai" not in caller_low:
        return "gemini"
    if (caller_low == "nim" or caller_low.startswith("connect:nim") or "nvidia" in caller_low) and "nearai" not in caller_low:
        return "nim"
    return "nearai"


def estimate_local_savings(prompt_tokens: int, completion_tokens: int, model_meta: dict | None = None) -> float:
    """Estimate USD saved by running a request on a zero-cost local/LAN peer."""
    p_tok = max(0, int(prompt_tokens or 0))
    c_tok = max(0, int(completion_tokens or 0))
    if model_meta:
        catalog_cost = _calc_task_cost(p_tok, c_tok, model_meta)
        if catalog_cost > 0.0:
            return catalog_cost
    return (p_tok * DEFAULT_LOCAL_SAVINGS_PROMPT_PRICE) + (c_tok * DEFAULT_LOCAL_SAVINGS_COMPLETION_PRICE)


def parse_since_cutoff(since: str | None, *, now: float | None = None) -> float | None:
    """Parse ``--since`` (e.g. ``30d``, ``24h``, ``7d``, ``YYYY-MM-DD``, or ``all``) into a Unix timestamp."""
    if not since or not since.strip():
        return None
    raw = since.strip()
    if raw.lower() in ("all", "ever", "0"):
        return None
    ref_now = time.time() if now is None else float(now)
    m = _DURATION_RE.match(raw)
    if m:
        qty = int(m.group(1))
        unit = m.group(2).lower()
        mult = {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]
        return ref_now - (qty * mult)
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError as exc:
        raise ValueError(
            f"Invalid --since value {since!r} (expected e.g. '30d', '24h', 'YYYY-MM-DD', or 'all')"
        ) from exc


@contextmanager
def _ledger_lock(path: Path):
    """Serialize ledger appends across threads and processes via a sidecar lock file."""
    lock_path = path.with_name(path.name + ".lock")
    lock_path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    with _LEDGER_IO_LOCK:
        fd = os.open(str(lock_path), flags, 0o600)
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise OSError(f"refusing to lock non-regular file: {lock_path}")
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


def _detect_process_worktree() -> tuple[str | None, str | None]:
    """Lazily detect and cache the process-local git worktree basename and branch."""
    cwd = os.getcwd()
    with _WORKTREE_LOCK:
        if cwd in _WORKTREE_CACHE:
            return _WORKTREE_CACHE[cwd]

    worktree: str | None = None
    branch: str | None = None
    try:
        top_proc = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if top_proc.returncode == 0:
            raw_top = (top_proc.stdout or "").strip()
            if raw_top:
                worktree = Path(raw_top).name or raw_top
        br_proc = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if br_proc.returncode == 0:
            raw_br = (br_proc.stdout or "").strip()
            if raw_br:
                branch = raw_br
    except (OSError, subprocess.SubprocessError):
        worktree = None
        branch = None

    result = (worktree, branch)
    with _WORKTREE_LOCK:
        _WORKTREE_CACHE[cwd] = result
    return result


def record_ledger_entry(
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    caller: str = "pro exec",
    *,
    peer: str | None = None,
    cost_usd: float | None = None,
    estimated_savings_usd: float | None = None,
    session_id: str | None = None,
    worktree: str | None = None,
    branch: str | None = None,
    attribution_source: str | None = None,
    virtual_model: str | None = None,
    ttft_ms: int | None = None,
) -> dict[str, Any]:
    """Record an invocation transaction in the usage ledger (best-effort, never blocks on network)."""
    try:
        cfg = load_config()
        try:
            catalog = load_catalog(cfg, offline=True)
        except (Exception, SystemExit):
            catalog = {"models": []}
        models_by_id = {m["id"]: m for m in catalog.get("models", [])}
        meta = models_by_id.get(model, {})
        resolved_peer = infer_peer(model=model, caller=caller, peer=peer)

        if cost_usd is not None:
            resolved_cost = float(cost_usd)
        elif resolved_peer == "local":
            resolved_cost = 0.0
        else:
            resolved_cost = _calc_task_cost(prompt_tokens, completion_tokens, meta)

        if estimated_savings_usd is not None:
            resolved_savings = float(estimated_savings_usd)
        elif resolved_peer == "local":
            resolved_savings = estimate_local_savings(prompt_tokens, completion_tokens, meta)
        else:
            resolved_savings = 0.0

        if worktree == "auto":
            wt_name, wt_branch = _detect_process_worktree()
            resolved_worktree = wt_name
            resolved_branch = branch if branch is not None else wt_branch
            resolved_source = attribution_source or ("process_local" if wt_name else "unknown")
        elif worktree is not None:
            resolved_worktree = str(worktree).strip() or None
            resolved_branch = branch
            resolved_source = attribution_source or ("explicit" if resolved_worktree else None)
        else:
            resolved_worktree = None
            resolved_branch = branch
            resolved_source = attribution_source

        entry: dict[str, Any] = {
            "timestamp": time.time(),
            "peer": resolved_peer,
            "model": model,
            "prompt_tokens": int(prompt_tokens or 0),
            "completion_tokens": int(completion_tokens or 0),
            "cost_usd": resolved_cost,
            "estimated_savings_usd": resolved_savings,
            "caller": caller,
        }
        if session_id is not None:
            entry["session_id"] = session_id
        if resolved_worktree is not None:
            entry["worktree"] = resolved_worktree
        if resolved_branch is not None:
            entry["branch"] = resolved_branch
        if resolved_source is not None:
            entry["attribution_source"] = resolved_source
        if virtual_model is not None:
            entry["virtual_model"] = virtual_model
        if ttft_ms is not None:
            entry["ttft_ms"] = max(0, int(ttft_ms))

        line = json.dumps(entry) + "\n"
        with _ledger_lock(LEDGER_PATH):
            _append_private_line(LEDGER_PATH, line)
        return entry
    except (OSError, ValueError, TypeError) as exc:
        global _LEDGER_DROPPED_RECORDS, _LAST_LEDGER_WARN_AT
        now_m = time.monotonic()
        with _LEDGER_WARN_LOCK:
            _LEDGER_DROPPED_RECORDS += 1
            should_warn = (now_m - _LAST_LEDGER_WARN_AT) >= 60.0
            if should_warn:
                _LAST_LEDGER_WARN_AT = now_m
        if should_warn:
            safe_msg = redact_secrets(str(exc))[:200]
            sys.stderr.write(f"warning: failed to record usage ledger entry: {safe_msg}\n")
        return {}


def get_ledger_health() -> dict[str, Any]:
    """Inspect ledger file readability, corrupt lines, and in-process dropped writes."""
    valid_entries = 0
    corrupt_lines = 0
    exists = LEDGER_PATH.exists()
    if exists:
        try:
            with open(LEDGER_PATH, "r", encoding="utf-8", errors="replace") as fh:
                for raw_line in fh:
                    line = raw_line.strip()
                    if not line:
                        continue
                    try:
                        item = json.loads(line)
                    except ValueError:
                        corrupt_lines += 1
                        continue
                    if not isinstance(item, dict):
                        corrupt_lines += 1
                        continue
                    valid_entries += 1
        except OSError:
            corrupt_lines += 1
    with _LEDGER_WARN_LOCK:
        dropped = _LEDGER_DROPPED_RECORDS
    return {
        "path": str(LEDGER_PATH),
        "exists": exists,
        "valid_entries": valid_entries,
        "corrupt_lines": corrupt_lines,
        "dropped_records": dropped,
    }


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        return int(val or 0)
    except (TypeError, ValueError):
        return default


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        return float(val or 0.0)
    except (TypeError, ValueError):
        return default


def _normalize_ttft(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        ms = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return int(ms) if math.isfinite(ms) and ms >= 0 else None


def load_ledger_entries(
    since: str | None = None,
    *,
    now: float | None = None,
    session_id: str | None = None,
) -> list[dict[str, Any]]:
    """Read and normalize v1/v2 entries from ``LEDGER_PATH``, optionally filtered by ``since``/``session_id``."""
    if not LEDGER_PATH.exists():
        return []
    cutoff = parse_since_cutoff(since, now=now)
    entries: list[dict[str, Any]] = []
    with open(LEDGER_PATH, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if not isinstance(item, dict):
                continue
            ts = _safe_float(item.get("timestamp"), 0.0)
            if cutoff is not None and ts < cutoff:
                continue
            if session_id is not None and str(item.get("session_id") or "") != session_id:
                continue
            norm = dict(item)
            norm["peer"] = infer_peer(
                model=str(item.get("model") or ""),
                caller=str(item.get("caller") or ""),
                peer=item.get("peer"),
            )
            norm["prompt_tokens"] = _safe_int(item.get("prompt_tokens"), 0)
            norm["completion_tokens"] = _safe_int(item.get("completion_tokens"), 0)
            norm["cost_usd"] = _safe_float(item.get("cost_usd"), 0.0)
            norm["estimated_savings_usd"] = _safe_float(item.get("estimated_savings_usd"), 0.0)
            ttft = _normalize_ttft(norm.pop("ttft_ms", None))
            if ttft is not None:
                norm["ttft_ms"] = ttft
            entries.append(norm)
    return entries


def _summarize_ttft(samples: list[int]) -> dict[str, Any]:
    """Return nearest-rank percentiles for measured time to first token."""
    ordered = sorted(samples)
    n = len(ordered)
    return {
        "ttft_samples": n,
        "ttft_ms_mean": round(sum(samples) / n, 1) if n else None,
        "ttft_ms_p50": ordered[math.ceil(n * 0.50) - 1] if n else None,
        "ttft_ms_p95": ordered[math.ceil(n * 0.95) - 1] if n else None,
    }


def summarize_ledger(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate ledger entries by model, peer, and worktree."""
    by_model: dict[str, dict[str, Any]] = {}
    by_peer: dict[str, dict[str, Any]] = {}
    by_worktree: dict[str, dict[str, Any]] = {}
    total_cost = 0.0
    total_savings = 0.0
    total_prompt = 0
    total_comp = 0

    samples: list[int] = []
    for e in entries:
        model = str(e.get("model") or "unknown")
        peer = infer_peer(model=model, caller=str(e.get("caller") or ""), peer=e.get("peer"))
        wt = str(e.get("worktree") or "unattributed")
        p_tok = int(e.get("prompt_tokens") or 0)
        c_tok = int(e.get("completion_tokens") or 0)
        cost = float(e.get("cost_usd") or 0.0)
        savings = float(e.get("estimated_savings_usd") or 0.0)

        m_bucket = by_model.setdefault(
            model,
            {"peer": peer, "count": 0, "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0, "estimated_savings_usd": 0.0},
        )
        m_bucket["count"] += 1
        m_bucket["prompt_tokens"] += p_tok
        m_bucket["completion_tokens"] += c_tok
        m_bucket["cost_usd"] += cost
        m_bucket["estimated_savings_usd"] += savings

        p_bucket = by_peer.setdefault(
            peer,
            {"count": 0, "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0, "estimated_savings_usd": 0.0},
        )
        p_bucket["count"] += 1
        p_bucket["prompt_tokens"] += p_tok
        p_bucket["completion_tokens"] += c_tok
        p_bucket["cost_usd"] += cost
        p_bucket["estimated_savings_usd"] += savings

        w_bucket = by_worktree.setdefault(
            wt,
            {"count": 0, "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0, "estimated_savings_usd": 0.0},
        )
        w_bucket["count"] += 1
        w_bucket["prompt_tokens"] += p_tok
        w_bucket["completion_tokens"] += c_tok
        w_bucket["cost_usd"] += cost
        w_bucket["estimated_savings_usd"] += savings

        ttft = _normalize_ttft(e.get("ttft_ms"))
        if ttft is not None:
            samples.append(ttft)
            for bucket in (m_bucket, p_bucket, w_bucket):
                bucket.setdefault("_ttft", []).append(ttft)

        total_cost += cost
        total_savings += savings
        total_prompt += p_tok
        total_comp += c_tok

    for groups in (by_model, by_peer, by_worktree):
        for bucket in groups.values():
            bucket.update(_summarize_ttft(bucket.pop("_ttft", [])))

    return {
        **_summarize_ttft(samples),
        "total_calls": len(entries),
        "total_prompt_tokens": total_prompt,
        "total_completion_tokens": total_comp,
        "total_cost_usd": total_cost,
        "total_estimated_savings_usd": total_savings,
        "by_model": by_model,
        "by_peer": by_peer,
        "by_worktree": by_worktree,
    }


def cmd_ledger(args) -> int:
    """Display unified cross-peer token usage, spend, and estimated local savings."""
    if getattr(args, "clear", False):
        if LEDGER_PATH.exists():
            LEDGER_PATH.unlink()
            print("✓ Usage ledger cleared.")
        else:
            print("Usage ledger is already empty.")
        return 0

    since = getattr(args, "since", None)
    session = getattr(args, "session", None)
    by_peer_mode = bool(getattr(args, "by_peer", False))
    by_worktree_mode = bool(getattr(args, "by_worktree", False))

    try:
        entries = load_ledger_entries(since=since, session_id=session)
    except Exception as exc:
        err(f"Failed to read ledger: {exc}")
        return 1

    summary = summarize_ledger(entries)

    if getattr(args, "json_out", False):
        payload = dict(summary)
        payload["since"] = since or "all"
        if session is not None:
            payload["session"] = session
        payload["entries"] = entries
        print(json.dumps(payload, indent=2))
        return 0

    if not entries:
        print()
        print(bold("Antigravity Bridge Cross-Peer Usage Ledger"))
        if session is not None:
            print(dim(f"  No usage records found for session {session}."))
        elif since:
            print(dim(f"  No usage records found since {since}."))
        else:
            print(dim("  No usage records found. Run `pro exec`, `council`, or local/peer calls to start tracking."))
        print()
        return 0

    print()
    title = f"Antigravity Bridge Usage Ledger ({LEDGER_PATH})"
    if since:
        title += f" [since {since}]"
    if session is not None:
        title += f" [session {session}]"
    print(bold(title))
    print("  total transactions : %d" % summary["total_calls"])

    if summary["ttft_samples"]:
        print(
            f"  latency (TTFT)     : p50={summary['ttft_ms_p50']}ms  p95={summary['ttft_ms_p95']}ms  "
            f"mean={summary['ttft_ms_mean']}ms (n={summary['ttft_samples']})"
        )

    if by_worktree_mode:
        label, width, groups = "Worktree", 24, summary["by_worktree"]
    elif by_peer_mode:
        label, width, groups = "Peer", 16, summary["by_peer"]
    else:
        label, width, groups = "Model", 34, summary["by_model"]
    model_view = label == "Model"
    headers = [label, "Peer"] if model_view else [label]
    widths = [width, 11] if model_view else [width]
    headers.extend(["Calls", "Prompt Tok", "Comp Tok", "p50 TTFT", "Total Spend"])
    widths.extend([8, 12, 12, 10, 14])
    if not model_view:
        headers.append("Est. Savings")
        widths.append(14)

    def print_row(name: str, stats: dict[str, Any], *, total: bool = False) -> None:
        cells = [name[:width]]
        if model_view:
            cells.append(stats.get("peer", "")[:11])
        p50 = stats["ttft_ms_p50"]
        cells.extend([
            str(stats["total_calls" if total else "count"]),
            str(stats["total_prompt_tokens" if total else "prompt_tokens"]),
            str(stats["total_completion_tokens" if total else "completion_tokens"]),
            f"{p50}ms" if p50 is not None else "-",
        ])
        money_start = len(cells)
        prefix = "total_" if total else ""
        cells.append(f"${stats[prefix + 'cost_usd']:.6f}")
        if not model_view:
            cells.append(f"${stats[prefix + 'estimated_savings_usd']:.6f}")
        padded = [cell.ljust(size) for cell, size in zip(cells, widths)]
        if total:
            padded[0] = bold(padded[0])
            padded[money_start:] = [green(cell) for cell in padded[money_start:]]
        print(" ".join(padded))

    print()
    print(" ".join(bold(name.ljust(size)) for name, size in zip(headers, widths)))
    rule = "-" * (sum(widths) + len(widths) - 1)
    print(rule)
    for name, stats in sorted(
        groups.items(),
        key=lambda pair: (pair[1]["cost_usd"], 0 if model_view else pair[1]["estimated_savings_usd"]),
        reverse=True,
    ):
        print_row(name, stats)
    print(rule)
    print_row("Grand Total", summary, total=True)
    if model_view:
        if summary["total_estimated_savings_usd"] > 0:
            print(dim("  Estimated local/LAN savings: $%0.6f" % summary["total_estimated_savings_usd"]))
    print()
    return 0


def cmd_pro_ledger(args) -> int:
    """Display accumulated token usage and spending across subagent invocations."""
    if getattr(args, "clear", False):
        if LEDGER_PATH.exists():
            LEDGER_PATH.unlink()
            print("✓ Usage ledger cleared.")
        else:
            print("Usage ledger is already empty.")
        return 0

    if not LEDGER_PATH.exists():
        print()
        print(bold("NEAR AI Subagent Usage Ledger"))
        print(dim("  No usage records found. Invoke subagents via `pro exec` to start tracking."))
        print()
        return 0

    try:
        entries = load_ledger_entries(
            since=getattr(args, "since", None),
            session_id=getattr(args, "session", None),
        )
    except Exception as exc:
        err(f"Failed to read ledger: {exc}")
        return 1

    if getattr(args, "json_out", False):
        print(json.dumps(entries, indent=2))
        return 0

    return cmd_ledger(args)
