"""Unified usage and cost ledger."""
from __future__ import annotations

import argparse
import getpass
import hmac
import http.client
import http.server
import io
import ipaddress
import json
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
from pathlib import Path
from agy_bridge.core import catalog as _catalog
from agy_bridge.core import config as _config
from agy_bridge.core.catalog import load_catalog
from agy_bridge.core.config import LEDGER_PATH, _append_private_line, bold, dim, err, green, load_config


def _calc_task_cost(prompt_tokens: int, completion_tokens: int, model_meta: dict) -> float:
    try:
        p_price = float(model_meta.get("prompt_price") or 0.0)
        c_price = float(model_meta.get("completion_price") or 0.0)
        return (prompt_tokens * p_price) + (completion_tokens * c_price)
    except (ValueError, TypeError):
        return 0.0

def record_ledger_entry(model: str, prompt_tokens: int, completion_tokens: int, caller: str = "pro exec") -> dict:
    """Record an invocation transaction in the usage ledger (best-effort, never blocks on network)."""
    try:
        cfg = load_config()
        try:
            catalog = load_catalog(cfg, offline=True)
        except (Exception, SystemExit):
            catalog = {"models": []}
        models_by_id = {m["id"]: m for m in catalog.get("models", [])}
        meta = models_by_id.get(model, {})
        cost = _calc_task_cost(prompt_tokens, completion_tokens, meta)
        entry = {
            "timestamp": time.time(),
            "model": model,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "cost_usd": cost,
            "caller": caller,
        }
        _append_private_line(LEDGER_PATH, json.dumps(entry) + "\n")
        return entry
    except (Exception, SystemExit):
        return {}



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

    entries = []
    try:
        with open(LEDGER_PATH, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    entries.append(json.loads(line))
    except Exception as exc:
        err(f"Failed to read ledger: {exc}")
        return 1

    if getattr(args, "json_out", False):
        print(json.dumps(entries, indent=2))
        return 0

    print()
    print(bold("NEAR AI Subagent Usage Ledger (%s)" % LEDGER_PATH))
    print("  total transactions : %d" % len(entries))

    model_stats = {}
    total_cost = 0.0
    total_prompt_tok = 0
    total_comp_tok = 0

    for e in entries:
        m = e.get("model", "unknown")
        if m not in model_stats:
            model_stats[m] = {"count": 0, "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0}
        model_stats[m]["count"] += 1
        model_stats[m]["prompt_tokens"] += (e.get("prompt_tokens") or 0)
        model_stats[m]["completion_tokens"] += (e.get("completion_tokens") or 0)
        model_stats[m]["cost_usd"] += (e.get("cost_usd") or 0.0)

        total_cost += (e.get("cost_usd") or 0.0)
        total_prompt_tok += (e.get("prompt_tokens") or 0)
        total_comp_tok += (e.get("completion_tokens") or 0)

    print()
    print("%-36s %-8s %-12s %-12s %s" % (
        bold("Model"), bold("Calls"), bold("Prompt Tok"), bold("Comp Tok"), bold("Total Spend")
    ))
    print("-" * 84)

    for mid, s in sorted(model_stats.items(), key=lambda x: x[1]["cost_usd"], reverse=True):
        print("%-36s %-8d %-12d %-12d $%0.6f" % (
            mid, s["count"], s["prompt_tokens"], s["completion_tokens"], s["cost_usd"]
        ))
    print("-" * 84)
    print("%-36s %-8d %-12d %-12d %s" % (
        bold("Grand Total"), len(entries), total_prompt_tok, total_comp_tok, green(f"${total_cost:.6f}")
    ))
    print()
    return 0



