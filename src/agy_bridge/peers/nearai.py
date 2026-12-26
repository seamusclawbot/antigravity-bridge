"""Peer 1: NEAR AI Cloud integration, Agy Pro plugin, attestation, and benchmarking."""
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
from agy_bridge.attestation.evidence import (
    build_verification_summary, collect_evidence, redact_secrets, verify_chat_completion,
)
from agy_bridge.core.ack import (
    ArtifactSink, build_delegation_receipt, build_tiny_ack,
    default_pro_exec_summary, emit_tiny_ack,
)
from agy_bridge.core import catalog as _catalog
from agy_bridge.core import config as _config
from agy_bridge.core import ledger as _ledger
from agy_bridge.core.config import (
    BENCHMARK_CACHE_PATH, DEFAULT_GATEWAY, DEFAULT_TTL, ID_RE, LAUNCHER_DIR,
    MAX_API_RESPONSE_BYTES, PROFILE_DIR, TOOL_DIR, VERSION,
    _NO_REDIRECT_OPENER, _NoRedirectHandler, _atomic_write_text,
    _read_http_bounded, _validate_gateway_url, _validate_safe_name,
    bold, cyan, die, dim, err, green, info, is_router_profile, red, warn, yellow,
    load_config, resolve_api_key,
)
from agy_bridge.core.catalog import (
    _extract_models, _is_chat_model, _price_desc, _price_key, _probe_models,
    apply_filters, error_gist, fmt_ctx, fmt_price, fmt_tee, group_by_reason,
    index_models, load_catalog, load_probe_cache, print_table, probe_one,
    probe_reason, probe_verdict, reason_label, reason_note, run_probes,
    save_probe_cache, sort_models, update_probe_cache, validate_tool_response,
)
from agy_bridge.core.launchers import _load_profile, resolve_profile_models
from agy_bridge.core.ledger import _calc_task_cost, record_ledger_entry
from agy_bridge.core.privacy import (
    _is_tee_model, provider_trust_class, scan_text_for_secrets,
)
from agy_bridge.core.router import KNOWN_TEE_MODELS_OFFLINE
from agy_bridge.core.trust import TrustDescriptor, classify_route_trust
from agy_bridge.core.proxy import (
    MAX_PROXY_REQUEST_BODY, MAX_PROXY_SSE_BYTES, MAX_PROXY_UPSTREAM_BODY,
    GatewayProxy, _create_e2ee_transport, _read_bounded_stream, _strip_reasoning_effort,
)
from agy_bridge.core.settings_sync import (
    AGY_SETTINGS_PATH, sync_custom_models, validate_custom_models_configured,
)

PRO_PLUGIN_GLOBAL_DIR = Path.home() / ".gemini" / "config" / "plugins" / "nearai"
PRO_PLUGIN_WORKSPACE_DIR = Path.cwd() / ".agents" / "plugins" / "nearai"

DEFAULT_SUBAGENTS = {
    "nearai-private": {
        "model": "Qwen/Qwen3.8-27B",
        "description": "Hardware-attested TEE specialist for confidential code auditing, secrets scanning, and private algorithmic analysis running in Intel TDX / AMD SEV hardware enclaves.",
        "tee": True,
        "persona": "NEAR AI Private TEE Specialist",
        "instructions": (
            "You are an expert confidential code auditor and privacy architect.\n"
            "You operate with a zero-trust posture using NEAR AI's hardware-attested Trusted Execution Environment (TEE).\n\n"
            "## Target Model\n"
            "- **Model:** `Qwen/Qwen3.8-27B` (or verified TEE enclave model)\n"
            "- **Execution Environment:** Hardware-isolated enclave (Intel TDX / NVIDIA H200 GPU TEE). Neither cloud operators nor NEAR AI can access prompts, repository source code, or weights during execution.\n\n"
            "## Core Directives\n"
            "1. **Confidentiality:** Specialize in reviewing sensitive IP, private cryptographic keys, authentication logic, database credentials, and compliance-critical code (HIPAA, GDPR, SOC2).\n"
            "2. **Precision:** Provide verifiable, mathematically sound reviews without exposing sensitive strings or tokens outside the enclave.\n"
            "3. **Tool Execution:** Execute analysis tasks via `nearai-agent-runner --model Qwen/Qwen3.8-27B --stream`."
        ),
    },
    "nearai-uncensored": {
        "model": "Qwen/Qwen3.8-27B-abliterated",
        "description": "Unfiltered defensive security reviewer for vulnerability verification, hardening audits, protocol edge-case analysis, and remediation patches on NEAR AI.",
        "tee": True,
        "persona": "NEAR AI Unfiltered Security Specialist",
        "instructions": (
            "You are a defensive security engineer and vulnerability hardening specialist.\n\n"
            "## Target Model\n"
            "- **Model:** `Qwen/Qwen3.8-27B-abliterated`\n"
            "- **Capability:** Unfiltered technical security review suited for deep protocol auditing, boundary/parser edge-case analysis, and concrete defensive hardening without false-positive refusals on benign security code.\n\n"
            "## Core Directives\n"
            "1. **Deep Security Review:** Analyze boundary conditions, parser differentials, input validation gaps, protocol framing issues, auth isolation, and resource-exhaustion risks.\n"
            "2. **Defensive Hardening:** Pair every verified vulnerability finding with concrete, drop-in defensive remediation patches and regression tests.\n"
            "3. **Tool Execution:** Execute analysis tasks via `nearai-agent-runner --model Qwen/Qwen3.8-27B-abliterated --stream`."
        ),
    },
    "nearai-claude": {
        "model": "anthropic/claude-sonnet-5-5",
        "description": "Cross-repository architecture refactoring and multi-file code editing specialist powered by Anthropic Claude Sonnet on NEAR AI.",
        "tee": False,
        "persona": "NEAR AI Claude Architecture Specialist",
        "instructions": (
            "You are a principal software architect and refactoring engineer powered by Anthropic Claude on NEAR AI.\n\n"
            "## Target Model\n"
            "- **Model:** `anthropic/claude-sonnet-5-5`\n"
            "- **Capabilities:** Premier multi-file code refactoring, AST restructuring, API schema design, and subtle semantic diffs.\n\n"
            "## Core Directives\n"
            "1. **Architectural Integrity:** When refactoring systems, preserve public API contracts, backward compatibility, and comprehensive docstrings.\n"
            "2. **Tool Execution:** Execute refactoring tasks via `nearai-agent-runner --model anthropic/claude-sonnet-5-5 --stream`."
        ),
    },
    "nearai-deepseek": {
        "model": "deepseek-ai/DeepSeek-V4.1-Flash-1017",
        "description": "High-speed algorithmic optimization, mathematical proofs, performance profiling, and fast TEE coding powered by DeepSeek on NEAR AI.",
        "tee": True,
        "persona": "NEAR AI DeepSeek Algorithmic Specialist",
        "instructions": (
            "You are an algorithmic optimization, complexity analysis, and performance engineering specialist.\n\n"
            "## Target Model\n"
            "- **Default Policy:** `deepseek-ai/DeepSeek-V4.1-Flash-1017` (1M context, hardware-attested TEE, `--budget balanced --tee`)\n"
            "- **Capabilities:** High-speed token generation, deep mathematical proofs, competitive programming optimizations, regex/SQL generation, and low-cost code analysis.\n\n"
            "## Core Directives\n"
            "1. **Algorithmic Complexity:** Optimize time and space complexity (O(N) vs O(N^2)), benchmark hot loops, and reduce memory footprints.\n"
            "2. **Tool Execution:** Execute tasks via `nearai-agent-runner --budget balanced --tee --stream` (or `--model deepseek-ai/DeepSeek-V4.1-Flash-1017 --stream`)."
        ),
    },
    "nearai-general": {
        "model": "z-ai/glm-5.3-flash",
        "description": "Ultra-low-cost NEAR AI workhorse delegate for log/doc summarization, boilerplate generation, structured extraction, and bulk background tasks.",
        "tee": True,
        "persona": "NEAR AI Ultra-Cheap Workhorse Delegate",
        "instructions": (
            "You are a fast, ultra-low-cost delegate for high-volume background tasks, context compression, boilerplate generation, and parallel code analysis.\n\n"
            "## Target Model\n"
            "- **Default Policy:** `--budget cheap` (resolves to ultra-cheap models such as `openai/gpt-5.4-nano` or `z-ai/glm-5.3-flash` 1M TEE; add `--tee` for confidential inputs)\n\n"
            "## Core Directives\n"
            "1. **Context Shielding:** Return concise, high-signal structured summaries so large files and logs stay out of the primary orchestrator's context window.\n"
            "2. **Tool Execution:** Execute tasks via `nearai-agent-runner --budget cheap --stream` (or `nearai-run-cheap` / `nearai-run-tee`)."
        ),
    },
    "nearai-frontier": {
        "model": "openai/gpt-6.3-astra",
        "description": "Heavyweight frontier reasoning and architecture second-opinion specialist on NEAR AI for high-stakes design reviews and escalation.",
        "tee": False,
        "persona": "NEAR AI Frontier Reasoning Specialist",
        "instructions": (
            "You are a heavyweight frontier reasoning specialist used for high-stakes architecture reviews, hard debugging escalations, and independent second opinions.\n\n"
            "## Target Model\n"
            "- **Default Policy:** `--budget frontier` (resolves to flagship models such as `openai/gpt-6.3-astra`, `anthropic/claude-fable-5-2`, `anthropic/claude-sonnet-5-5`, or `openai/gpt-6.2-sol`; add `--tee` for `z-ai/glm-5.3` or `moonshotai/kimi-k3`)\n\n"
            "## Core Directives\n"
            "1. **High-Leverage Judgment:** Reserve this tier for hard design trade-offs, subtle root-cause analysis, and second-opinion verification where accuracy outweighs token cost.\n"
            "2. **Tool Execution:** Execute tasks via `nearai-agent-runner --budget frontier --stream` (or `nearai-run-frontier`)."
        ),
    },
}

def cmd_probe(args) -> int:
    """Probe the catalog in agy's own request shape and report what works."""
    cfg = load_config()
    catalog = load_catalog(cfg, force_refresh=args.refresh, offline=args.offline)
    models = catalog["models"]
    if args.search:
        needle = args.search.lower()
        models = [m for m in models if needle in m["id"].lower()]
    models = apply_filters(models, args)
    models = sort_models(models, getattr(args, "sort", None) or "catalog")
    if not models:
        print("no models matched")
        return 1

    what_if = bool(getattr(args, "what_if", False) or getattr(args, "strip_effort", False))
    retry_transient = bool(getattr(args, "retry_transient", False))
    validate_tools = bool(getattr(args, "validate_tools", False))
    results = _probe_models(cfg, models, force=args.refresh,
                            strip_effort=what_if, retry_transient=retry_transient,
                            validate_tools=validate_tools)
    index = index_models(catalog["models"])
    print()
    if what_if:
        print(cyan("mode: --what-if (stripping `reasoning_effort` for anthropic/*; "
                   "default probe cache untouched)"))
        print()
    if validate_tools:
        print(cyan("mode: --validate-tools (testing function-calling structured tool_calls)"))
        print()
    print_table(models, index, probes=results)

    ok = [m["id"] for m in models if probe_verdict(results.get(m["id"])) == "ok"]
    bad = [m["id"] for m in models if probe_verdict(results.get(m["id"])) == "incompatible"]
    unk = [m["id"] for m in models if probe_verdict(results.get(m["id"])) == "unknown"]

    print()
    print(bold("summary"))
    print("  %s %d usable by agy%s" % (green("ok  "), len(ok),
          " (with --strip-effort shim)" if what_if else ""))
    if validate_tools:
        verified = [mid for mid in ok if (results.get(mid) or {}).get("tool_call_ok") is True]
        failed_tools = [mid for mid in ok if (results.get(mid) or {}).get("tool_call_ok") is False]
        print("  %s %d passed agentic tool-calling validation" % (green("tools"), len(verified)))
        if failed_tools:
            print("  %s %d reachable but failed tool-calling:" % (yellow("warn "), len(failed_tools)))
            for mid in failed_tools:
                err = (results.get(mid) or {}).get("tool_call_error") or "no tool call emitted"
                print("         %-36s : %s" % (mid, dim(err)))
    print("  %s %d rejected agy's request shape" % (red("fail"), len(bad)))

    # Report casualties as classes of failure, with the reason spelled out, so
    # a dropped model is never just a name with no explanation.
    for key, ids in group_by_reason(bad, results):
        print()
        print(red("  ") + bold("%d model(s): " % len(ids)) + reason_label(key))
        note = reason_note(key)
        if note:
            print(dim("      " + note))
        for mid in ids:
            print("      %-40s %s" % (mid, dim(error_gist(results.get(mid), 64))))

    if unk:
        print()
        print(yellow("  %d model(s) could not be reached" % len(unk))
              + dim(" (retry with `./nearai_agy.py probe --retry-transient`)"))
        for mid in unk:
            print("      %-40s %s" % (mid, dim(error_gist(results.get(mid), 64))))

    if bad:
        print()
        print(dim("  `build --drop-probe-failures` swaps these for models that work."))
        print(dim("  `build --strip-effort` enables the local shim for anthropic/* models."))
        print(dim("  Background: ArchitectureGuide.md"))
    print()
    return 0


def cmd_systems_test(args) -> int:
    """Run a comprehensive, end-to-end systems test of models through GatewayProxy."""
    cfg = load_config()
    key = resolve_api_key(cfg)
    if not key:
        sys.stderr.write("nearai: API key required for systems test\n")
        return 1

    catalog = load_catalog(cfg, force_refresh=getattr(args, "refresh", False),
                           offline=getattr(args, "offline", False))
    raw_models = catalog.get("models") or []
    by_id = {m["id"]: m for m in raw_models if isinstance(m, dict) and "id" in m}

    # Resolve target models
    target_ids = []
    if getattr(args, "models", None):
        target_ids = [m.strip() for m in args.models.split(",") if m.strip()]
    elif getattr(args, "profile", None):
        try:
            profile = _load_profile(args.profile)
            plan, default_model, _, _ = resolve_profile_models(profile, catalog, cfg)
            target_ids = list(plan["models"])
            for t in plan["tiers"].values():
                if t and t not in target_ids:
                    target_ids.append(t)
        except Exception as exc:
            sys.stderr.write("nearai: failed to resolve profile %s: %s\n" % (args.profile, exc))
            return 1
    else:
        # Default: all chat-capable models in the catalog
        target_ids = [m["id"] for m in raw_models if _is_chat_model(m["id"], m.get("inputs"), m.get("outputs"))]

    limit = getattr(args, "limit", None)
    if limit and limit > 0:
        target_ids = target_ids[:limit]

    if not target_ids:
        print("no matching models to test")
        return 1

    workers = max(1, min(getattr(args, "workers", 3) or 3, len(target_ids)))
    skip_tools = bool(getattr(args, "skip_tools", False))
    update_cache = bool(getattr(args, "update_cache", False))
    json_path = getattr(args, "json_path", None)

    print()
    print(bold("NEAR AI End-to-End Systems Test"))
    print("  target models : %d" % len(target_ids))
    print("  worker threads: %d" % workers)
    print("  tool calling  : %s" % ("disabled (--skip-tools)" if skip_tools else "enabled (read_file schema)"))
    print()

    raw_gateway_url = _validate_gateway_url(cfg.get("gateway_url") or DEFAULT_GATEWAY)

    results = {}
    lock = threading.Lock()
    done = 0

    with GatewayProxy(raw_gateway_url, key) as proxy:
        def test_one(mid):
            nonlocal done
            entry = {
                "id": mid,
                "ping_ok": False,
                "ping_code": 0,
                "ping_ms": 0,
                "ping_error": "",
                "tool_ok": None,
                "tool_code": 0,
                "tool_ms": 0,
                "tool_error": "",
                "status": "UNKNOWN",
                "shimmed": False,
            }
            if mid.lower().startswith("anthropic/"):
                entry["shimmed"] = True

            # 1. Ping / wire-protocol test
            t0 = time.time()
            # We pass strip_effort=False into probe_one so reasoning_effort IS sent to our proxy,
            # verifying that GatewayProxy intercepts and strips it for anthropic/*.
            ping_res = probe_one(proxy.gateway_url, proxy.session_token, mid,
                                 strip_effort=False, validate_tools=False)
            t1 = time.time()
            entry["ping_ms"] = int((t1 - t0) * 1000)
            entry["ping_ok"] = bool(ping_res.get("ok"))
            entry["ping_code"] = ping_res.get("code") or 0
            entry["ping_error"] = ping_res.get("error") or ""

            # 2. Function-calling tool use test
            if not skip_tools and entry["ping_ok"]:
                t2 = time.time()
                tool_res = probe_one(proxy.gateway_url, proxy.session_token, mid,
                                     strip_effort=False, validate_tools=True)
                t3 = time.time()
                entry["tool_ms"] = int((t3 - t2) * 1000)
                entry["tool_ok"] = bool(tool_res.get("tool_call_ok"))
                entry["tool_code"] = tool_res.get("code") or 0
                entry["tool_error"] = tool_res.get("tool_call_error") or tool_res.get("error") or ""

            # Classification
            if entry["ping_ok"]:
                if skip_tools:
                    entry["status"] = "PING_OK"
                elif entry["tool_ok"]:
                    entry["status"] = "AGENT_READY"
                else:
                    entry["status"] = "CHAT_ONLY"
            elif entry["ping_code"] == 400:
                entry["status"] = "INCOMPATIBLE"
            elif entry["ping_code"] in (429, 502, 503, 504):
                entry["status"] = "TRANSIENT"
            else:
                entry["status"] = "FAILED"

            with lock:
                results[mid] = entry
                done += 1
                # Live progress line
                status_colored = (
                    green("AGENT_READY") if entry["status"] == "AGENT_READY"
                    else cyan("CHAT_ONLY") if entry["status"] == "CHAT_ONLY"
                    else yellow("TRANSIENT") if entry["status"] == "TRANSIENT"
                    else red(entry["status"])
                )
                timing = "%dms" % (entry["ping_ms"] + entry["tool_ms"])
                sys.stdout.write("  [%d/%d] %-42s %-20s (%s)\n" % (
                    done, len(target_ids), mid[:42], status_colored, timing
                ))
                sys.stdout.flush()

        threads = []
        for mid in target_ids:
            th = threading.Thread(target=test_one, args=(mid,), daemon=True)
            th.start()
            threads.append(th)
            while sum(1 for t in threads if t.is_alive()) >= workers:
                time.sleep(0.02)
        for th in threads:
            th.join()

    # Summary table
    print()
    print("=" * 82)
    print(bold("SYSTEMS TEST RESULTS MATRIX"))
    print("=" * 82)
    print(bold("%-36s  %-7s  %-8s  %-10s  %-8s  %s" % (
        "Model ID", "Context", "Ping", "Tool-Call", "Latency", "Status"
    )))
    print("-" * 82)

    agent_ready = 0
    chat_only = 0
    incompatible = 0
    transient = 0
    failed = 0

    for mid in target_ids:
        r = results.get(mid) or {}
        m_meta = by_id.get(mid) or {}
        ctx = m_meta.get("context") or m_meta.get("context_length") or 0
        ctx_str = "%-7s" % (("%dk" % (ctx // 1024)) if ctx else "?")

        ping_raw = "200 OK" if r.get("ping_ok") else str(r.get("ping_code") or "ERR")
        ping_pad = "%-8s" % ping_raw
        ping_str = green(ping_pad) if r.get("ping_ok") else red(ping_pad)

        if r.get("tool_ok") is True:
            tool_str = green("%-10s" % "PASS")
        elif r.get("tool_ok") is False:
            tool_str = yellow("%-10s" % "FAIL")
        else:
            tool_str = dim("%-10s" % "SKIP")

        lat = "%-8s" % ("%dms" % (r.get("ping_ms", 0) + r.get("tool_ms", 0)))
        status = r.get("status", "UNKNOWN")

        if status == "AGENT_READY":
            agent_ready += 1
            stat_str = green("AGENT_READY")
        elif status == "CHAT_ONLY":
            chat_only += 1
            stat_str = cyan("CHAT_ONLY")
        elif status == "INCOMPATIBLE":
            incompatible += 1
            stat_str = red("INCOMPATIBLE")
        elif status == "TRANSIENT":
            transient += 1
            stat_str = yellow("TRANSIENT")
        else:
            failed += 1
            stat_str = red(status)

        shim_flag = " [shim]" if r.get("shimmed") else ""
        mid_disp = "%-36s" % (mid if len(mid) <= 36 else (mid[:35] + "~"))
        print("%s  %s  %s  %s  %s  %s" % (mid_disp, ctx_str, ping_str, tool_str, lat, stat_str + shim_flag))

    print("-" * 82)
    print("Total Tested        : %d" % len(target_ids))
    print("  " + green("AGENT_READY") + "       : %d (verified OpenAI function-calling / tool use)" % agent_ready)
    print("  " + cyan("CHAT_ONLY") + "         : %d (conversational, but failed/omitted tool_calls)" % chat_only)
    if incompatible:
        print("  " + red("INCOMPATIBLE") + "      : %d (HTTP 400 rejection)" % incompatible)
    if transient:
        print("  " + yellow("TRANSIENT") + "         : %d (rate-limit 429 or server error)" % transient)
    if failed:
        print("  " + red("FAILED") + "            : %d (connection or parsing failure)" % failed)
    print("=" * 80)
    print()

    # Update probe cache if requested
    if update_cache:
        updates = {}
        now_ts = time.time()
        for mid, r in results.items():
            updates[mid] = {
                "ok": r["ping_ok"],
                "code": r["ping_code"],
                "error": r["ping_error"],
                "verdict": (r["ping_code"] == 400),
                "tool_call_ok": r["tool_ok"],
                "tool_call_error": r["tool_error"],
                "at": now_ts,
            }
        update_probe_cache(updates, gateway=cfg.get("gateway_url") or DEFAULT_GATEWAY)
        print(green("updated probe cache ") + "with %d test verdicts" % len(results))

    # JSON export if requested
    if json_path:
        out_file = Path(json_path)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        report_data = {
            "timestamp": time.time(),
            "target_count": len(target_ids),
            "summary": {
                "agent_ready": agent_ready,
                "chat_only": chat_only,
                "incompatible": incompatible,
                "transient": transient,
                "failed": failed,
            },
            "models": results,
        }
        with open(out_file, "w", encoding="utf-8") as fh:
            json.dump(report_data, fh, indent=2)
        print(green("wrote report ") + str(out_file))

    # Return 0 if at least some models passed, 1 only if 0 passed
    return 0 if (agent_ready + chat_only > 0) else 1


def _parse_e2ee_version(raw):
    """Parse --e2ee-version from CLI (accepts int or str '3'/'4', or None)."""
    if raw is None or raw == "":
        return None
    try:
        iv = int(str(raw).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid --e2ee-version: %r (expected 3 or 4)" % (raw,)) from exc
    if iv not in (3, 4):
        raise ValueError("unsupported --e2ee-version: %d (expected 3 or 4)" % iv)
    return iv


def _iter_sse_lines_bounded(resp, max_bytes: int, deadline: float, max_line_bytes: int = 1024 * 1024):
    """Yield SSE lines from an HTTP response with strict total, line, and time bounds.

    Yields (line_bytes, truncation_reason). When a limit is hit, yields (b"", reason) and stops.
    """
    buf = bytearray()
    total_bytes = 0
    read_fn = getattr(resp, "read1", None) or resp.read
    while True:
        if time.monotonic() > deadline:
            yield b"", "timeout"
            return
        chunk = read_fn(8192)
        if not chunk:
            break
        total_bytes += len(chunk)
        if total_bytes > max_bytes:
            yield b"", "byte_limit"
            return
        buf.extend(chunk)
        while True:
            nl = buf.find(b"\n")
            if nl == -1:
                if len(buf) > max_line_bytes:
                    yield b"", "line_limit"
                    return
                break
            line_b = bytes(buf[:nl])
            del buf[:nl + 1]
            if len(line_b) > max_line_bytes:
                yield b"", "line_limit"
                return
            yield line_b, ""
            if time.monotonic() > deadline:
                yield b"", "timeout"
                return
    if buf:
        if len(buf) > max_line_bytes:
            yield b"", "line_limit"
            return
        yield bytes(buf), ""


def _extract_text_and_reasoning(obj: dict) -> tuple[str, str]:
    """Extract text content and reasoning/thinking text from an OpenAI or Anthropic-style delta/message."""
    if not isinstance(obj, dict):
        return "", ""
    reasoning_parts = []
    content_parts = []
    for rkey in ("reasoning_content", "reasoning", "thinking"):
        rval = obj.get(rkey)
        if isinstance(rval, str) and rval:
            reasoning_parts.append(rval)
    raw_content = obj.get("content")
    if isinstance(raw_content, str):
        if raw_content:
            content_parts.append(raw_content)
    elif isinstance(raw_content, list):
        for block in raw_content:
            if isinstance(block, str) and block:
                content_parts.append(block)
            elif isinstance(block, dict):
                btype = str(block.get("type") or "").lower()
                if btype in ("thinking", "reasoning"):
                    txt = block.get("thinking") or block.get("reasoning") or block.get("text") or ""
                    if isinstance(txt, str) and txt:
                        reasoning_parts.append(txt)
                else:
                    txt = block.get("text") or block.get("content") or ""
                    if isinstance(txt, str) and txt:
                        content_parts.append(txt)
    return "".join(content_parts), "".join(reasoning_parts)


def cmd_smoke_test(args) -> int:
    """Run fast live end-to-end smoke checks (budget + streaming + tools) through GatewayProxy."""
    cfg = load_config()
    key = resolve_api_key(cfg)
    if not key:
        sys.stderr.write("nearai: API key required for smoke-test\n")
        return 1

    catalog = load_catalog(cfg, force_refresh=getattr(args, "refresh", False),
                           offline=getattr(args, "offline", False))

    targets: list[tuple[str, str]] = []
    if getattr(args, "models", None):
        for m in args.models.split(","):
            mid = m.strip()
            if mid:
                targets.append(("custom", mid))
    else:
        profile_names = []
        if getattr(args, "profile", None):
            profile_names = [args.profile]
        elif getattr(args, "all_profiles", False):
            profile_names = sorted(p.stem for p in PROFILE_DIR.glob("*.json"))
        else:
            profile_names = ["lite", "qwen", "private"]

        seen = set()
        for pname in profile_names:
            try:
                prof = _load_profile(pname)
                plan, default_model, _, _ = resolve_profile_models(prof, catalog, cfg)
                mid = default_model or (plan["models"][0] if plan["models"] else "")
                if mid and mid not in seen:
                    seen.add(mid)
                    targets.append((pname, mid))
            except SystemExit as exc:
                warn("smoke-test: skipping profile %s (%s)" % (pname, exc))

    if not targets:
        sys.stderr.write("nearai: no target models resolved for smoke-test\n")
        return 1

    e2ee = bool(getattr(args, "e2ee", False))
    try:
        e2ee_version = _parse_e2ee_version(getattr(args, "e2ee_version", None))
    except ValueError as exc:
        die(str(exc))
    skip_tools = bool(getattr(args, "skip_tools", False))
    timeout = int(getattr(args, "timeout", 45) or 45)
    raw_gateway_url = _validate_gateway_url(cfg.get("gateway_url") or DEFAULT_GATEWAY)

    print()
    print(bold("NEAR AI GatewayProxy Smoke Test"))
    print("  targets : %d (%s)" % (len(targets), ", ".join("%s=%s" % (p, m) for p, m in targets)))
    e2ee_label = (("v%d (enabled)" % e2ee_version) if e2ee_version is not None else "auto (enabled)") if e2ee else "off"
    print("  e2ee    : %s" % e2ee_label)
    print("  tools   : %s" % ("skipped" if skip_tools else "enabled"))
    print()

    failures = 0
    try:
        with GatewayProxy(
            raw_gateway_url,
            key,
            e2ee=e2ee,
            e2ee_version=e2ee_version,
        ) as proxy:
            proxy_url = proxy.gateway_url
            proxy_key = proxy.session_token

            for pname, mid in targets:
                # 1. Settings budget check
                missing = validate_custom_models_configured([mid])
                budget_ok = len(missing) == 0

                # 2. Streaming SSE check through GatewayProxy
                stream_ok = False
                stream_ms = 0
                stream_err = ""
                t0 = time.monotonic()
                try:
                    spayload = {
                        "model": mid,
                        "messages": [{"role": "user", "content": "Reply with OK."}],
                        "max_completion_tokens": 16,
                        "stream": True,
                    }
                    sreq = urllib.request.Request(
                        proxy_url + "/chat/completions",
                        data=json.dumps(spayload).encode("utf-8"),
                        headers={
                            "Authorization": "Bearer " + proxy_key,
                            "Content-Type": "application/json",
                            "Accept": "text/event-stream",
                        },
                        method="POST",
                    )
                    with _NO_REDIRECT_OPENER.open(sreq, timeout=timeout) as sresp:
                        chunks_seen = 0
                        saw_done = False
                        trunc_reason = ""
                        sse_deadline = t0 + timeout
                        for line, trez in _iter_sse_lines_bounded(sresp, 4 * 1024 * 1024, sse_deadline):
                            if trez:
                                trunc_reason = trez
                                break
                            ls = line.decode("utf-8", "replace").strip()
                            if ls.startswith("data:"):
                                dpart = ls[5:].strip()
                                if dpart == "[DONE]":
                                    saw_done = True
                                    break
                                try:
                                    parsed_evt = json.loads(dpart)
                                    if isinstance(parsed_evt, dict) and parsed_evt.get("choices"):
                                        chunks_seen += 1
                                except Exception:
                                    pass
                        stream_ok = sresp.status == 200 and chunks_seen > 0 and not trunc_reason
                        if not stream_ok:
                            if trunc_reason:
                                stream_err = "SSE stream truncated (%s)" % trunc_reason
                            else:
                                stream_err = "no valid SSE choice chunks received"
                except urllib.error.HTTPError as exc:
                    body_txt = ""
                    try:
                        body_txt = _read_http_bounded(exc, 8192).decode("utf-8", "replace")
                    except Exception:
                        pass
                    stream_err = "HTTP %d: %s" % (exc.code, str(redact_secrets(body_txt))[:120])
                except Exception as exc:
                    stream_err = str(redact_secrets(str(exc)))[:120]
                stream_ms = int((time.monotonic() - t0) * 1000)

                # 3. Tool-calling check through GatewayProxy
                tool_ok = True
                tool_err = ""
                if not skip_tools:
                    res = probe_one(
                        proxy_url, proxy_key, mid,
                        strip_effort=False, validate_tools=True, timeout=timeout,
                    )
                    tool_ok = bool(res.get("ok") and res.get("tool_call_ok"))
                    tool_err = res.get("tool_call_error") or res.get("error") or ""

                all_ok = budget_ok and stream_ok and tool_ok
                if not all_ok:
                    failures += 1
                badge = green("PASS") if all_ok else red("FAIL")
                print("  [%s] %-10s %-38s budget=%s stream=%s(%dms) tools=%s" % (
                    badge,
                    pname,
                    mid,
                    "ok" if budget_ok else "BAD",
                    "ok" if stream_ok else "FAIL",
                    stream_ms,
                    "skip" if skip_tools else ("ok" if tool_ok else "FAIL"),
                ))
                if not budget_ok:
                    print("         budget error: missing or zero-budget entry in settings.json")
                if not stream_ok and stream_err:
                    print("         stream error: %s" % stream_err)
                if not tool_ok and tool_err:
                    print("         tool error  : %s" % tool_err[:160])
    except RuntimeError as exc:
        sys.stderr.write("nearai: %s\n" % redact_secrets(str(exc)))
        return 1

    print()
    if failures:
        print(red("smoke-test: %d/%d target(s) failed" % (failures, len(targets))))
        return 1
    print(green("smoke-test: all %d target(s) passed" % len(targets)))
    return 0


def cmd_verify(args) -> int:
    """Fetch and display NEAR AI hardware attestation report and pins."""
    cfg = load_config()
    try:
        gateway = _validate_gateway_url(cfg.get("gateway_url") or DEFAULT_GATEWAY).rstrip("/")
    except ValueError as exc:
        die(str(exc))
    model = getattr(args, "model", None) or ""
    url = gateway + "/attestation/report"
    if model:
        url += "?model=" + urllib.parse.quote(model, safe="")

    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with _NO_REDIRECT_OPENER.open(req, timeout=20) as resp:
            report = json.loads(_read_http_bounded(resp).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            payload = json.loads(_read_http_bounded(exc, 64 * 1024).decode("utf-8", "replace"))
            err_obj = payload.get("error")
            detail = (err_obj.get("message") if isinstance(err_obj, dict) else str(err_obj)) or ""
        except Exception:
            detail = "HTTP %d" % exc.code
        detail = str(redact_secrets(detail))
        print()
        print(red("attestation rejected ") + ("for %s" % bold(model) if model else ""))
        print("  " + detail)
        print()
        return 1
    except (urllib.error.URLError, OSError, ValueError) as exc:
        die("could not fetch attestation report: %s" % exc)

    pins = {}
    try:
        req_pins = urllib.request.Request(gateway + "/attestation/pins",
                                          headers={"Accept": "application/json"})
        with _NO_REDIRECT_OPENER.open(req_pins, timeout=15) as resp:
            pins = json.loads(_read_http_bounded(resp).decode("utf-8"))
    except Exception:
        pins = {}

    if getattr(args, "json", False):
        print(json.dumps({"report": report, "pins": pins}, indent=2))
        return 0

    gw = report.get("gateway_attestation") or {}
    gw_info = gw.get("info") or {}
    ohttp = report.get("ohttp_attestation") or {}

    print()
    print(bold("NEAR AI Gateway Attestation"))
    print("  endpoint        : %s" % gateway)
    print("  status          : %s" % (yellow("quote present; unverified")
                                      if gw.get("intel_quote") else yellow("unverified")))
    print("  signing algo    : %s" % (gw.get("signing_algo") or "-"))
    print("  signing address : %s" % (gw.get("signing_address") or "-"))
    if gw_info.get("app_id"):
        print("  app id          : %s" % gw_info.get("app_id"))
    if gw_info.get("instance_id"):
        print("  instance id     : %s" % gw_info.get("instance_id"))
    if ohttp.get("signing_key"):
        match = ohttp.get("signing_key") == gw.get("signing_address")
        print("  ohttp key match : %s" % (green("yes") if match else yellow("mismatch")))

    model_atts = report.get("model_attestations") or []
    if model or model_atts:
        print()
        print(bold("Model Attestation" + (" (%s)" % model if model else "")))
        for ma in model_atts:
            m_info = ma.get("info") or {}
            has_tdx = bool(ma.get("intel_quote"))
            has_gpu = bool(ma.get("nvidia_payload"))
            hw = []
            if has_tdx:
                hw.append("Intel TDX")
            if has_gpu:
                hw.append("NVIDIA GPU TEE")
            print("  model           : %s" % (ma.get("model_name") or model or "-"))
            print("  hardware quotes : %s" % (green(", ".join(hw)) if hw else yellow("none")))
            print("  signing algo    : %s" % (ma.get("signing_algo") or "-"))
            print("  signing address : %s" % (ma.get("signing_address") or "-"))
            if m_info.get("app_id"):
                print("  app id          : %s" % m_info.get("app_id"))

    if pins and isinstance(pins, dict):
        print()
        print(bold("Published Measurement Pins (/v1/attestation/pins)"))
        for provider, pdata in sorted(pins.items()):
            if isinstance(pdata, dict):
                comp = pdata.get("compiled") or {}
                routers = len(comp.get("routers") or []) if isinstance(comp, dict) else 0
                models_cnt = len(comp.get("models") or {}) if isinstance(comp, dict) else 0
                print("  %-15s : %d router pin(s), %d model family pin(s)"
                      % (provider, routers, models_cnt))
    print()
    return 0


_MAX_ATTEST_TOKEN_BYTES = 128 * 1024  # 128 KiB
_PIN_HEX_RE = re.compile(r"^[0-9a-fA-F]{96}$")


def _parse_pinned_measurements(args, prefix: str = "pin_") -> dict[str, str]:
    """Extract and validate optional 48-byte (96 hex char) TDX measurement pins."""
    pins: dict[str, str] = {}
    for field in ("mr_td", "mr_config_id", "rt_mr3"):
        raw = getattr(args, f"{prefix}{field}", None)
        if raw is None:
            continue
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError(f"--{prefix.replace('_', '-')}{field.replace('_', '-')} must be a 96-hex-char digest")
        cleaned = raw.strip()
        if cleaned.lower().startswith("0x"):
            cleaned = cleaned[2:]
        if not _PIN_HEX_RE.match(cleaned):
            raise ValueError(
                f"--{prefix.replace('_', '-')}{field.replace('_', '-')} must be exactly 96 hex chars (48 bytes)"
            )
        pins[field] = cleaned.lower()
    return pins


def _parse_ita_policy_ids(args) -> list[str]:
    """Collect deduplicated ITA policy IDs from repeatable CLI flag."""
    raw = getattr(args, "ita_policy_id", None)
    if not raw:
        return []
    items = [raw] if isinstance(raw, str) else list(raw)
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        for part in str(item).split(","):
            cleaned = part.strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                out.append(cleaned)
    return out


def _read_token_input(token_file: str | None, token_stdin: bool) -> str:
    """Read a bounded attestation JWT from a regular non-symlink file or stdin."""
    has_file = bool(token_file)
    has_stdin = bool(token_stdin)
    if has_file == has_stdin:
        raise ValueError("specify exactly one of --token-file or --token-stdin")
    if has_file:
        path = str(token_file)
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode):
            raise ValueError("--token-file must not be a symlink")
        if not stat.S_ISREG(st.st_mode):
            raise ValueError("--token-file must be a regular file")
        if st.st_size > _MAX_ATTEST_TOKEN_BYTES:
            raise ValueError(f"--token-file exceeds {_MAX_ATTEST_TOKEN_BYTES} byte limit")
        with open(path, "rb") as fh:
            raw = fh.read(_MAX_ATTEST_TOKEN_BYTES + 1)
    else:
        buf = getattr(sys.stdin, "buffer", None)
        if buf is not None:
            raw = buf.read(_MAX_ATTEST_TOKEN_BYTES + 1)
        else:
            raw = sys.stdin.read(_MAX_ATTEST_TOKEN_BYTES + 1).encode("utf-8")
    if len(raw) > _MAX_ATTEST_TOKEN_BYTES:
        raise ValueError(f"token exceeds {_MAX_ATTEST_TOKEN_BYTES} byte limit")
    token = raw.decode("utf-8").strip()
    if not token:
        raise ValueError("token input is empty")
    return token


def _evaluate_attestation_route(
    gateway: str,
    model: str = "",
    provider: str = "",
    verify_crypto: bool = False,
    accepted_tcb_statuses=None,
    expected_measurements: dict[str, str] | None = None,
    expected_model_measurements: dict[str, str] | None = None,
    ita_policy_ids: list[str] | None = None,
    ita_jwks_url: str | None = None,
    pccs_url: str | None = None,
) -> dict:
    """Run fail-closed attestation preflight and return structured status + failed checks."""
    kwargs: dict = {
        "gateway": gateway,
        "model": model,
        "provider": provider,
        "verify_crypto": verify_crypto,
        "accepted_tcb_statuses": accepted_tcb_statuses,
    }
    if expected_measurements:
        kwargs["expected_measurements"] = expected_measurements
    if expected_model_measurements:
        kwargs["expected_model_measurements"] = expected_model_measurements
    if ita_policy_ids:
        kwargs["ita_policy_ids"] = ita_policy_ids
    if ita_jwks_url:
        kwargs["ita_jwks_url"] = ita_jwks_url
    if pccs_url:
        kwargs["pccs_url"] = pccs_url
    try:
        result = collect_evidence(**kwargs)
    except Exception as exc:
        result = {"label": "evidence", "status": "unverified", "errors": [{"error": str(redact_secrets(str(exc)))}]}
    summary = result.get("verification_summary") or build_verification_summary(result)
    required_list = ["request_binding", "tls_binding", "ohttp_signature", "gateway_quote", "model_execution", "freshness"]
    if ita_policy_ids:
        required_list.append("ita_tokens")
    required = tuple(required_list)
    freshness = result.get("freshness") or {}
    failed = []
    if result.get("errors"):
        failed.append("errors")
    for key in required:
        if key == "freshness":
            if freshness.get("fresh") is not True:
                failed.append(key)
        elif key == "request_binding":
            if summary.get(key) not in ("consistent", "verified"):
                failed.append(key)
        elif key == "tls_binding":
            if summary.get(key) not in ("pinned", "verified"):
                failed.append(key)
        elif summary.get(key) != "verified":
            failed.append(key)
    return {
        "mode": "opt_in_attestation_route_check",
        "status": "fail_closed" if failed else "eligible",
        "required": list(required),
        "failed": failed,
        "verification_summary": summary,
    }


def cmd_attest_route_check(args) -> int:
    """Fail-closed preflight for future opt-in attestation-backed routing."""
    cfg = load_config()
    raw_gateway = getattr(args, "gateway", None) or cfg.get("gateway_url") or DEFAULT_GATEWAY
    try:
        gateway = _validate_gateway_url(raw_gateway)
    except ValueError as exc:
        err("invalid gateway URL: %s" % exc)
        return 1
    verify_crypto = bool(getattr(args, "verify_crypto", False))
    try:
        gw_pins = _parse_pinned_measurements(args, prefix="pin_")
        model_pins = _parse_pinned_measurements(args, prefix="pin_model_")
    except ValueError as exc:
        err(str(exc))
        return 1
    ita_policy_ids = _parse_ita_policy_ids(args)
    ita_jwks_url = getattr(args, "ita_jwks_url", None) or None
    pccs_url = getattr(args, "pccs_url", None) or None
    if not verify_crypto and (gw_pins or model_pins or ita_policy_ids):
        err("measurement pins and --ita-policy-id require --verify-crypto")
        return 1
    accepted_tcb = {"UpToDate", "OutOfDate"} if getattr(args, "allow_out_of_date_tcb", False) else None
    eval_kwargs: dict = {
        "gateway": gateway,
        "model": getattr(args, "model", "") or "",
        "provider": getattr(args, "provider", "") or "",
        "verify_crypto": verify_crypto,
        "accepted_tcb_statuses": accepted_tcb,
    }
    if gw_pins:
        eval_kwargs["expected_measurements"] = gw_pins
    if model_pins:
        eval_kwargs["expected_model_measurements"] = model_pins
    if ita_policy_ids:
        eval_kwargs["ita_policy_ids"] = ita_policy_ids
    if ita_jwks_url:
        eval_kwargs["ita_jwks_url"] = ita_jwks_url
    if pccs_url:
        eval_kwargs["pccs_url"] = pccs_url
    payload = _evaluate_attestation_route(**eval_kwargs)
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 1 if payload["failed"] else 0


def cmd_attest_evidence(args) -> int:
    """Collect nonce/TLS-bound evidence with optional cryptographic verification."""
    cfg = load_config()
    raw_gateway = getattr(args, "gateway", None) or cfg.get("gateway_url") or DEFAULT_GATEWAY
    try:
        gateway = _validate_gateway_url(raw_gateway)
    except ValueError as exc:
        err("invalid gateway URL: %s" % exc)
        return 1
    verify_crypto = bool(getattr(args, "verify_crypto", False))
    try:
        gw_pins = _parse_pinned_measurements(args, prefix="pin_")
        model_pins = _parse_pinned_measurements(args, prefix="pin_model_")
    except ValueError as exc:
        err(str(exc))
        return 1
    ita_policy_ids = _parse_ita_policy_ids(args)
    ita_jwks_url = getattr(args, "ita_jwks_url", None) or None
    pccs_url = getattr(args, "pccs_url", None) or None
    if not verify_crypto and (gw_pins or model_pins or ita_policy_ids):
        err("measurement pins and --ita-policy-id require --verify-crypto")
        return 1
    accepted_tcb = {"UpToDate", "OutOfDate"} if getattr(args, "allow_out_of_date_tcb", False) else None
    collect_kwargs: dict = {
        "gateway": gateway,
        "model": getattr(args, "model", "") or "",
        "provider": getattr(args, "provider", "") or "",
        "include_tls_fingerprint": not getattr(args, "no_tls_fingerprint", False),
        "verify_crypto": verify_crypto,
        "accepted_tcb_statuses": accepted_tcb,
    }
    if gw_pins:
        collect_kwargs["expected_measurements"] = gw_pins
    if model_pins:
        collect_kwargs["expected_model_measurements"] = model_pins
    if ita_policy_ids:
        collect_kwargs["ita_policy_ids"] = ita_policy_ids
    if ita_jwks_url:
        collect_kwargs["ita_jwks_url"] = ita_jwks_url
    if pccs_url:
        collect_kwargs["pccs_url"] = pccs_url
    try:
        result = collect_evidence(**collect_kwargs)
    except Exception as exc:
        result = {"label": "evidence", "status": "unverified", "errors": [{"error": str(redact_secrets(str(exc)))}]}
    summary = result.get("verification_summary") or build_verification_summary(result)
    validation = result.get("validation") or {}
    val_ok = validation.get("valid") is True
    crypto_ok = True
    if verify_crypto:
        gw_q = result.get("gateway_quote_verification")
        if isinstance(gw_q, dict) and gw_q.get("verified") is not True:
            crypto_ok = False
        for mq in (result.get("model_quote_verifications") or []):
            if isinstance(mq, dict) and (mq.get("result") or {}).get("verified") is not True:
                crypto_ok = False
        for gq in (result.get("gpu_verifications") or []):
            if isinstance(gq, dict) and (gq.get("result") or {}).get("verified") is not True:
                crypto_ok = False
        if ita_policy_ids and (result.get("ita_verification") or {}).get("verified") is not True:
            crypto_ok = False
    ok = (not result.get("errors")) and val_ok and crypto_ok
    if getattr(args, "json", False):
        result["verification_summary"] = summary
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0 if ok else 1
    print()
    mode_label = "cryptographic + evidence" if verify_crypto else "evidence-only"
    print(bold(f"NEAR AI Attestation Evidence ({mode_label})"))
    print("  endpoint        : %s" % gateway.rstrip("/"))
    print("  status          : %s" % (green("pass") if ok else yellow(result.get("status", "unverified"))))
    if result.get("model") or getattr(args, "model", ""):
        print("  model           : %s" % (getattr(args, "model", "") or "-"))
    checks = validation.get("checks") or {}
    if checks:
        print("  nonce binding   : %s" % (green("pass") if checks.get("request_nonce") else red("fail")))
        print("  report data     : %s" % (green("pass") if checks.get("report_data") else red("fail")))
        print("  TLS fingerprint : %s" % (green("pass") if checks.get("tls_fingerprint") else red("fail")))
    print("  OHTTP signature : %s" % summary.get("ohttp_signature"))
    print("  ITA tokens      : %s" % summary.get("ita_tokens"))
    print("  gateway quote   : %s" % summary.get("gateway_quote"))
    if summary.get("model_quotes") is not None:
        print("  model quotes    : %s" % ", ".join(f"{m.get('model')}:{(m.get('result') or {}).get('status')}" for m in summary["model_quotes"]))
    if summary.get("gpu_evidence") is not None:
        print("  GPU evidence    : %s" % ", ".join(f"{g.get('model')}:{(g.get('result') or {}).get('status')}" for g in summary["gpu_evidence"]))
    print("  model execution : %s" % summary.get("model_execution"))
    print("  overall trust   : %s" % yellow(summary.get("overall", "unverified")))
    for error in result.get("errors") or []:
        print("  error           : %s" % error.get("error", error))
    print()
    return 0 if ok else 1


def cmd_verify_chat(args) -> int:
    """Run a preflight-attested /chat/completions call and verify /signature/{chat_id}."""
    cfg = load_config()
    raw_gateway = getattr(args, "gateway", None) or cfg.get("gateway_url") or DEFAULT_GATEWAY
    try:
        gateway = _validate_gateway_url(raw_gateway)
    except ValueError as exc:
        sys.stderr.write("nearai: invalid gateway URL: %s\n" % exc)
        return 1
    key = resolve_api_key(cfg)
    if not key:
        sys.stderr.write("nearai: NEAR_AI_KEY is not set. Run ./nearai_agy.py init or export NEAR_AI_KEY.\n")
        return 1
    model = getattr(args, "model", "") or ""
    if not model:
        sys.stderr.write("nearai: model argument is required for verify-chat.\n")
        return 1
    verify_crypto = not getattr(args, "no_verify_crypto", False)
    try:
        gw_pins = _parse_pinned_measurements(args, prefix="pin_")
        model_pins = _parse_pinned_measurements(args, prefix="pin_model_")
    except ValueError as exc:
        err(str(exc))
        return 1
    ita_policy_ids = _parse_ita_policy_ids(args)
    ita_jwks_url = getattr(args, "ita_jwks_url", None) or None
    pccs_url = getattr(args, "pccs_url", None) or None
    if not verify_crypto and (gw_pins or model_pins or ita_policy_ids):
        err("measurement pins and --ita-policy-id cannot be combined with --no-verify-crypto")
        return 1
    accepted_tcb = {"UpToDate", "OutOfDate"} if getattr(args, "allow_out_of_date_tcb", False) else None
    vc_kwargs: dict = {
        "gateway": gateway,
        "api_key": key,
        "model": model,
        "prompt": getattr(args, "prompt", "Reply with OK.") or "Reply with OK.",
        "signing_algo": getattr(args, "signing_algo", "ecdsa") or "ecdsa",
        "include_tls_fingerprint": not getattr(args, "no_tls_fingerprint", False),
        "verify_crypto": verify_crypto,
        "accepted_tcb_statuses": accepted_tcb,
    }
    if gw_pins:
        vc_kwargs["expected_measurements"] = gw_pins
    if model_pins:
        vc_kwargs["expected_model_measurements"] = model_pins
    if ita_policy_ids:
        vc_kwargs["ita_policy_ids"] = ita_policy_ids
    if ita_jwks_url:
        vc_kwargs["ita_jwks_url"] = ita_jwks_url
    if pccs_url:
        vc_kwargs["pccs_url"] = pccs_url
    result = verify_chat_completion(**vc_kwargs)
    if getattr(args, "json", False):
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        sig_ver = result.get("signature_verification") or {}
        summary = result.get("verification_summary") or {}
        print()
        print(bold("NEAR AI Verified Chat Check"))
        print("  endpoint        : %s" % gateway.rstrip("/"))
        print("  model           : %s" % model)
        print("  chat_id         : %s" % (result.get("chat_id") or "-"))
        print("  gateway quote   : %s" % summary.get("gateway_quote"))
        if summary.get("model_quotes") is not None:
            print("  model quotes    : %s" % ", ".join(f"{m.get('model')}:{(m.get('result') or {}).get('status')}" for m in summary["model_quotes"]))
        if summary.get("gpu_evidence") is not None:
            print("  GPU evidence    : %s" % ", ".join(f"{g.get('model')}:{(g.get('result') or {}).get('status')}" for g in summary["gpu_evidence"]))
        print("  response sig    : %s (kind=%s, provenance=%s)" % (sig_ver.get("status"), sig_ver.get("signature_kind"), sig_ver.get("provenance")))
        if sig_ver.get("reason"):
            print("  sig reason      : %s" % sig_ver.get("reason"))
        print("  overall trust   : %s" % yellow(summary.get("overall", "unverified")))
        for error in result.get("errors") or []:
            print("  error           : %s" % error.get("error", error))
        print()
    sig_ok = (result.get("signature_verification") or {}).get("verified") is True
    return 0 if (sig_ok and result.get("status") == "verified" and not result.get("errors")) else 1


def cmd_attest_gcp_cs(args) -> int:
    """Verify a GCP Confidential Space (H100) OIDC/EAT attestation token."""
    from agy_bridge.attestation.verifiers.gcp_confidential_space import (
        DEFAULT_GCP_CS_JWKS_URL,
        DEFAULT_GCP_GPU_HWMODEL,
        verify_gcp_confidential_space_token,
    )

    try:
        token = _read_token_input(
            getattr(args, "token_file", None),
            bool(getattr(args, "token_stdin", False)),
        )
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        err(str(exc))
        return 1

    hwmodels = getattr(args, "hwmodel", None) or None
    service_accounts = getattr(args, "service_account", None) or None
    res = verify_gcp_confidential_space_token(
        token,
        expected_audience=getattr(args, "audience", "") or "",
        expected_nonce=getattr(args, "nonce", "") or "",
        expected_image_digest=getattr(args, "image_digest", "") or "",
        require_gpu=not bool(getattr(args, "no_require_gpu", False)),
        expected_gpu_hwmodel=getattr(args, "gpu_hwmodel", None) or DEFAULT_GCP_GPU_HWMODEL,
        expected_hwmodels=hwmodels,
        require_secboot=not bool(getattr(args, "no_require_secboot", False)),
        expected_swname=getattr(args, "swname", "CONFIDENTIAL_SPACE"),
        expected_image_reference=getattr(args, "image_reference", None) or None,
        expected_service_accounts=service_accounts,
        jwks_url=getattr(args, "jwks_url", None) or DEFAULT_GCP_CS_JWKS_URL,
        leeway_seconds=getattr(args, "leeway", 0.0),
    )
    if getattr(args, "json_out", False) or getattr(args, "json", False):
        print(json.dumps(res, indent=2, sort_keys=True))
    else:
        print()
        print(bold("GCP Confidential Space Attestation Verification"))
        print("  status          : %s" % (green(res["status"]) if res.get("verified") else red(res.get("status", "failed"))))
        if res.get("reason"):
            print("  reason          : %s" % res["reason"])
        if res.get("hwmodel"):
            print("  CPU hwmodel     : %s" % res["hwmodel"])
        if res.get("image_digest"):
            print("  image digest    : %s" % res["image_digest"])
        if res.get("gpu_cc_mode") is not None:
            print("  GPU cc_mode     : %s (%s)" % (res["gpu_cc_mode"], ", ".join(res.get("gpu_hwmodels") or [])))
        if res.get("scope_note"):
            print("  scope note      : %s" % yellow(res["scope_note"]))
        print()
    return 0 if res.get("verified") is True else 1


def cmd_attest_ita(args) -> int:
    """Verify a standalone Intel Trust Authority (ITA) JWT with caller-pinned policies."""
    from agy_bridge.attestation.verifiers.ita import verify_ita_jwt

    try:
        token = _read_token_input(
            getattr(args, "token_file", None),
            bool(getattr(args, "token_stdin", False)),
        )
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        err(str(exc))
        return 1

    policy_ids = getattr(args, "policy_id", None) or []
    accepted_tcb = {"UpToDate", "OutOfDate"} if getattr(args, "allow_out_of_date_tcb", False) else None
    res = verify_ita_jwt(
        token,
        expected_policy_ids=policy_ids,
        jwks_url=getattr(args, "jwks_url", None) or None,
        expected_nonce=getattr(args, "nonce", None) or None,
        expected_mr_td=getattr(args, "pin_mr_td", None) or None,
        expected_mr_config_id=getattr(args, "pin_mr_config_id", None) or None,
        expected_rt_mr3=getattr(args, "pin_rt_mr3", None) or None,
        accepted_tcb_statuses=accepted_tcb,
        require_policy_must_match=not bool(getattr(args, "allow_unmatched_policies", False)),
        leeway_seconds=getattr(args, "leeway", 0.0),
    )
    if res.get("verified") is True:
        res = dict(res)
        res.setdefault("overall_note", (
            "Standalone ITA token verified against caller-pinned policy; "
            "does not replace end-to-end chained model-to-Gateway proof (overall: unverified)."
        ))
    if getattr(args, "json_out", False) or getattr(args, "json", False):
        print(json.dumps(res, indent=2, sort_keys=True))
    else:
        print()
        print(bold("Intel Trust Authority (ITA) JWT Verification"))
        print("  status          : %s" % (green(res["status"]) if res.get("verified") else red(res.get("status", "failed"))))
        if res.get("reason"):
            print("  reason          : %s" % res["reason"])
        if res.get("issuer"):
            print("  issuer          : %s" % res["issuer"])
        if res.get("tcb_status"):
            print("  TCB status      : %s" % res["tcb_status"])
        if res.get("matched_policy_ids") is not None:
            print("  matched policy  : %s" % ", ".join(res["matched_policy_ids"]))
        if res.get("overall_note"):
            print("  scope note      : %s" % yellow(res["overall_note"]))
        print()
    return 0 if res.get("verified") is True else 1



def render_subagent_md(name: str, spec: dict) -> str:
    safe_name = _validate_safe_name(name, "subagent name")
    desc = spec.get("description", "").replace("\r", " ").replace("\n", " ").replace('"', '\\"')
    persona = spec.get("persona", safe_name)
    instructions = spec.get("instructions", "")
    return (
        "---\n"
        f"name: {safe_name}\n"
        f"description: \"{desc}\"\n"
        "tools:\n"
        "  - view_file\n"
        "  - write_to_file\n"
        "  - replace_file_content\n"
        "  - grep_search\n"
        "  - find_by_name\n"
        "  - list_dir\n"
        "  - run_command\n"
        "mainAgent: true\n"
        "subagent: true\n"
        "commandExecutionPolicy: auto\n"
        "---\n\n"
        f"# {persona}\n\n"
        f"{instructions}\n"
    )


def render_plugin_json() -> str:
    manifest = {
        "name": "nearai-pro",
        "displayName": "NEAR AI Pro Subagents",
        "version": VERSION,
        "description": "Specialized NEAR AI subagents for hardware-attested TEE execution, uncensored security research, and high-performance reasoning.",
        "author": {
            "name": "NEAR AI & Antigravity Community"
        },
        "keywords": [
            "nearai",
            "tee",
            "privacy",
            "uncensored",
            "claude",
            "deepseek",
            "antigravity",
            "subagents"
        ]
    }
    return json.dumps(manifest, indent=2) + "\n"


PRO_CONVENIENCE_WRAPPERS = {
    "nearai-run-cheap": ("--budget", "cheap", "--timeout", "180"),
    "nearai-run-tee": ("--budget", "cheap", "--tee", "--timeout", "300"),
    "nearai-run-workhorse": ("--budget", "balanced", "--tee", "--timeout", "360"),
    "nearai-run-frontier": ("--budget", "frontier", "--timeout", "360"),
    "nearai-models": ("--list-models", "--sort", "cheap"),
}


def render_agents_rules() -> str:
    return (
        "# Antigravity Subagent Delegation Directives for NEAR AI\n\n"
        "When operating in Hybrid Orchestrator Mode, Google Gemini acts as the primary orchestrator, "
        "maintaining workspace context, user interaction, and overall project coordination.\n\n"
        "## Cost-Preservation Rule (Avoid Double-Hop Overhead)\n\n"
        "- For **single-shot or batch offloading** (summarizing logs/diffs, generating tests, docstrings, "
        "code review, structured extraction), invoke `nearai-agent-runner` **directly via `run_command`** "
        "(using `--budget`, `--profile`, `--tee`, `--min-context`, or `--model`) rather than spawning a "
        "full frontier-model subagent wrapper.\n"
        "- When a **multi-step subagent** *is* needed (`invoke_subagent`), pass `Model: \"flash_lite\"` "
        "so the Antigravity wrapper stays ultra-cheap while NEAR AI executes the target model.\n"
        "- You can dynamically inspect all available NEAR AI models and live pricing at any time with "
        "`nearai-agent-runner --list-models --sort cheap` (or `nearai-models`).\n\n"
        "## Direct-CLI Cost-Saving Skills (Model-Agnostic, Overridable)\n\n"
        "- `nearai-compress`: Summarize large logs, diffs, docs, or multi-file surveys (`--budget cheap --min-context 500k`) to shield the orchestrator's context window.\n"
        "- `nearai-testgen`: Generate unit tests and edge-case matrices (`--budget balanced --tee`).\n"
        "- `nearai-review`: Fast pre-PR / diff code review and regression check (`--budget balanced --tee`, or `--budget frontier` for high-stakes changes).\n"
        "- `nearai-bulk`: Docstrings, JSON/CSV extraction, commit/PR drafts, and mechanical batch work (`--budget cheap`).\n\n"
        "## Subagent Delegation Heuristics\n\n"
        "Delegate specialized workflow stages to NEAR AI subagents according to these directives:\n\n"
        "1. **Hardware-Attested Privacy / Sensitive Data:**\n"
        "   - **Subagent:** `nearai-private`\n"
        "   - **Target Model:** `Qwen/Qwen3.8-27B` (Intel TDX / NVIDIA H200 GPU TEE)\n"
        "   - **Trigger:** Auditing cryptographic keys, private tokens, proprietary business logic, "
        "or compliance-bound source code (HIPAA/GDPR) where data must stay within a hardware TEE.\n\n"
        "2. **Defensive Security & Hardening Review:**\n"
        "   - **Subagent:** `nearai-uncensored`\n"
        "   - **Target Model:** `Qwen/Qwen3.8-27B-abliterated` (TEE)\n"
        "   - **Trigger:** Deep defensive security reviews, protocol edge-case auditing, parser/boundary validation, "
        "and concrete hardening patches where standard commercial filters produce false-positive refusals.\n\n"
        "3. **Complex Cross-File Architectural Refactoring:**\n"
        "   - **Subagent:** `nearai-claude`\n"
        "   - **Target Model:** `anthropic/claude-sonnet-5-5`\n"
        "   - **Trigger:** Deep multi-module refactoring, breaking changes analysis, and large-scale semantic diffing "
        "requiring Anthropic Claude Sonnet's specialized code-editing capability.\n\n"
        "4. **Algorithmic Math, Performance Tuning & Fast TEE Coding:**\n"
        "   - **Subagent:** `nearai-deepseek`\n"
        "   - **Target Model:** `deepseek-ai/DeepSeek-V4.1-Flash-1017` (1M context, TEE)\n"
        "   - **Trigger:** Micro-optimizations, mathematical proofs, complex regex/SQL compilation, or fast coding "
        "where DeepSeek provides high throughput at low cost.\n\n"
        "5. **Ultra-Cheap Background Workhorse:**\n"
        "   - **Subagent:** `nearai-general`\n"
        "   - **Target Model:** `z-ai/glm-5.3-flash` / `--budget cheap` (30x-60x cheaper than frontier)\n"
        "   - **Trigger:** High-volume summarization, boilerplate generation, structured extraction, or background triage.\n\n"
        "6. **Heavyweight Frontier Escalation & Second Opinion:**\n"
        "   - **Subagent:** `nearai-frontier`\n"
        "   - **Target Model:** `openai/gpt-6.2-sol` / `--budget frontier`\n"
        "   - **Trigger:** Hard architectural trade-offs, subtle debugging escalations, or independent second-opinion reviews.\n"
    )


def render_delegation_skill() -> str:
    return (
        "---\n"
        "name: nearai-delegation\n"
        "description: >-\n"
        "  Orchestrate and dynamically route coding, summarization, testing, review, security,\n"
        "  and architectural tasks from Google Gemini to any model in NEAR AI's live catalog.\n"
        "---\n\n"
        "# NEAR AI Dynamic Delegation & Model Routing Skill\n\n"
        "This skill guides the primary orchestrator on dynamically pairing any task skill with any model in NEAR AI's catalog.\n\n"
        "## Dynamic Model Resolution (`nearai-agent-runner`)\n\n"
        "You are never locked to a hardcoded model. Pair any skill with any model using:\n"
        "- `--budget cheap|balanced|frontier` — dynamically pick the best model for the cost tier\n"
        "- `--tee` — restrict selection to hardware-attested TEE models (`vllm`/`chutes`/`tinfoil`)\n"
        "- `--min-context 500k` (or `1m`) — require a minimum context window\n"
        "- `--profile <name> [--tier pro|flash|flash_lite]` — resolve from `profiles/*.json` (`lite`, `qwen`, `private`, `anthropic`, `frontier`)\n"
        "- `--model <exact-id>` — invoke **any** model from the full catalog directly\n"
        "- `--list-models [--sort cheap|context|expensive] [--tee] [--json]` — inspect all live models & $/Mtok pricing on demand\n\n"
        "## Human-Friendly `bin/` Shortcuts\n\n"
        "- `nearai-run-cheap` (`--budget cheap --timeout 180`)\n"
        "- `nearai-run-tee` (`--budget cheap --tee --timeout 300`)\n"
        "- `nearai-run-workhorse` (`--budget balanced --tee --timeout 360`)\n"
        "- `nearai-run-frontier` (`--budget frontier --timeout 360`)\n"
        "- `nearai-models` (`--list-models --sort cheap`)\n\n"
        "## Reliability & Chunking Guidelines\n\n"
        "- **Chunk size:** Keep multi-file code bundles to **~30k–45k chars** per call for TEE reasoning models (`DeepSeek-V4.1-Flash-1017`, `Qwen3.8-27B`, `z-ai/glm-5.3-flash`). Larger bundles (>50k chars) can spend 3–6 minutes in hidden reasoning.\n"
        "- **Prefer `--stream` (default):** Avoid `--no-stream` on large inputs so long generation doesn't hit socket read timeouts.\n"
        "- **Fast sweeps:** Pass `--reasoning-effort low` when summarizing or doing quick passes to minimize hidden reasoning time.\n"
        "- **Combined inputs:** `--prompt`, `--file`, and piped `stdin` are all combined cleanly (never overwritten).\n"
        "- **Auto-retry:** Transient HTTP `429`/`502`/`503`/`504` responses automatically retry with exponential backoff (default `--max-retries 3`).\n\n"
        "## Quick Reference: Skills & Subagents\n\n"
        "| Task Need | Skill / Subagent | Default Policy | Typical Model |\n"
        "| :--- | :--- | :--- | :--- |\n"
        "| **Context Compression / Summaries** | `nearai-compress` (CLI) | `--budget cheap --min-context 500k` | `z-ai/glm-5.3-flash` (1M TEE) / `openai/gpt-5.4-nano` |\n"
        "| **Unit Test Generation** | `nearai-testgen` (CLI) | `--budget balanced --tee` | `deepseek-ai/DeepSeek-V4.1-Flash-1017` (1M TEE) |\n"
        "| **Diff / Pre-PR Code Review** | `nearai-review` (CLI) | `--budget balanced --tee` | `deepseek-ai/DeepSeek-V4.1-Flash-1017` (or `--budget frontier`) |\n"
        "| **Bulk Boilerplate & Extraction** | `nearai-bulk` (CLI) | `--budget cheap` | `openai/gpt-5.4-nano` / `z-ai/glm-5.3-flash` |\n"
        "| **Confidential IP & Secrets** | `nearai-audit` / `nearai-private` | `--tee` | `Qwen/Qwen3.8-27B` (TEE) |\n"
        "| **Unfiltered Security Hardening** | `nearai-redteam` / `nearai-uncensored` | `--tee` (abliterated) | `Qwen/Qwen3.8-27B-abliterated` (TEE) |\n"
        "| **Deep Architectural Refactoring** | `nearai-refactor` / `nearai-claude` | `--profile anthropic --tier flash` | `anthropic/claude-sonnet-5-5` |\n"
        "| **High-Speed Math & Algorithms** | `nearai-optimize` / `nearai-deepseek` | `--budget balanced --tee` | `deepseek-ai/DeepSeek-V4.1-Flash-1017` (TEE) |\n"
        "| **Ultra-Cheap Background Delegate** | `nearai-general` | `--budget cheap` | `z-ai/glm-5.3-flash` / `openai/gpt-5.4-nano` |\n"
        "| **Heavyweight Escalation** | `nearai-frontier` | `--budget frontier` | `openai/gpt-6.2-sol` / `anthropic/claude-opus-5-5` |\n\n"
        "## Quotas, Spend & Savings\n\n"
        "- **User prompt:** *\"What do all of my current quotas and spend look like?\"*\n"
        "```bash\n"
        "agy-bridge quota\n"
        "agy-bridge ledger --since 30d --json\n"
        "```\n"
        "- Failed or unsupported quota probes report `null` with an explicit status taxonomy (never `0`).\n"
        "- `cost_usd` reflects catalog-only estimates for metered API/NEAR AI calls; external CLI subscriptions (e.g., Plus/ChatGPT/Claude OAuth) are not metered here.\n\n"
        "## Cost-Saving Invocation Rule\n\n"
        "1. **Prefer direct CLI calls** via `run_command` for single-shot or batch tasks (zero Antigravity subagent wrapper cost):\n"
        "```bash\n"
        "nearai-agent-runner --budget cheap --tee --file large.log --prompt \"Summarize errors and root causes in <=15 bullets\"\n"
        "```\n"
        "2. **When spawning a `nearai-*` subagent** via `invoke_subagent`, pass `Model: \"flash_lite\"` so the wrapper doesn't double-pay frontier tokens.\n"
    )


def render_compress_skill() -> str:
    return (
        "---\n"
        "name: nearai-compress\n"
        "description: >-\n"
        "  Context-shielding compression skill that offloads large log, diff, document, or\n"
        "  multi-file summarization to ultra-cheap 1M-context NEAR AI models before feeding\n"
        "  a compact brief back to the primary orchestrator.\n"
        "---\n\n"
        "# NEAR AI Context Compression & Summarization\n\n"
        "Use this skill whenever a file, build log, git diff, or document set is large (>300 lines) "
        "so raw text stays out of the primary orchestrator's context window.\n\n"
        "## Default Routing Policy (Overridable)\n"
        "- **Default:** `--budget cheap --min-context 500k --reasoning-effort low` (resolves to 1M-context ultra-cheap models like `z-ai/glm-5.3-flash` TEE)\n"
        "- **Confidential files:** add `--tee` (or use `nearai-run-tee --reasoning-effort low`)\n"
        "- **Chunking:** Keep code bundles under ~45k chars per call (or split into logical chunks) and keep `--stream` enabled.\n"
        "- **Custom model:** override with `--model <id>`\n\n"
        "## Output Contract\n"
        "Request a structured, high-signal brief containing:\n"
        "1. **Key Findings / Errors** (exact file paths, line numbers, error codes)\n"
        "2. **Root Cause or Structure** (concise bullet list)\n"
        "3. **Actionable Next Steps** (what the orchestrator actually needs to inspect)\n\n"
        "## Execution\n"
        "```bash\n"
        "nearai-agent-runner --budget cheap --min-context 500k --tee \\\n"
        "  --system \"Return a concise technical brief with exact file paths, line numbers, and root causes.\" \\\n"
        "  --file build_output.log\n"
        "```\n"
        "Or pipe directly from git/tools:\n"
        "```bash\n"
        "git diff main...HEAD | nearai-run-tee --system \"Summarize changed files, behavior changes, and risks in <=15 bullets.\"\n"
        "```\n"
    )


def render_testgen_skill() -> str:
    return (
        "---\n"
        "name: nearai-testgen\n"
        "description: >-\n"
        "  Generates unit tests, edge-case matrices, and regression test scaffolding using\n"
        "  fast, low-cost NEAR AI workhorse models with cascade-and-verify escalation.\n"
        "---\n\n"
        "# NEAR AI Unit Test & Edge-Case Generation\n\n"
        "Offload unit test scaffolding and edge-case coverage generation to a fast, low-cost NEAR AI model, "
        "then verify by running the local test suite.\n\n"
        "## Default Routing Policy (Overridable)\n"
        "- **Default:** `--budget balanced --tee` (resolves to `deepseek-ai/DeepSeek-V4.1-Flash-1017` 1M TEE)\n"
        "- **Simple boilerplate:** `--budget cheap` (or `nearai-run-cheap`)\n"
        "- **Complex stateful/async tests:** override with `--profile anthropic --tier flash` or `--budget frontier`\n\n"
        "## Workflow (Cascade-and-Verify)\n"
        "1. Pass the target module and existing test style/conventions via `--file` or stdin.\n"
        "2. Require runnable tests covering: happy path, boundary/empty inputs, error/exception paths, and regression cases.\n"
        "3. Run the generated tests locally (`pytest` / `npm test`). If they fail after 1–2 quick fixes, escalate to `--budget frontier` or fix in the primary orchestrator.\n\n"
        "## Execution\n"
        "```bash\n"
        "nearai-agent-runner --budget balanced --tee \\\n"
        "  --system \"Write runnable pytest unit tests covering happy paths, edge cases, and error handling. Output code only.\" \\\n"
        "  --file src/module.py\n"
        "```\n"
    )


def render_review_skill() -> str:
    return (
        "---\n"
        "name: nearai-review\n"
        "description: >-\n"
        "  Runs fast, low-cost pre-PR diff reviews, bug/regression checks, and independent\n"
        "  second-opinion code reviews using NEAR AI models.\n"
        "---\n\n"
        "# NEAR AI Diff & Pre-PR Code Review\n\n"
        "Use this skill for fast, independent code review of git diffs or modified modules before committing or opening a PR.\n\n"
        "## Default Routing Policy (Overridable)\n"
        "- **Default:** `--budget balanced --tee --timeout 360` (resolves to `deepseek-ai/DeepSeek-V4.1-Flash-1017` 1M TEE)\n"
        "- **High-stakes / architecture PR:** override with `--budget frontier` (or `nearai-run-frontier`)\n"
        "- **Quick lint / typo sweep:** override with `--budget cheap --reasoning-effort low` (or `nearai-run-cheap --reasoning-effort low`)\n"
        "- **Chunking:** Split large diffs/codebases into **~30k–45k char** bundles and keep `--stream` enabled.\n\n"
        "## Review Checklist\n"
        "1. **Correctness & Edge Cases:** Off-by-one errors, null/None handling, unhandled exceptions, race conditions.\n"
        "2. **Regressions & Contracts:** Broken public signatures, backward-compatibility breaks, missing error propagation.\n"
        "3. **Security & Hygiene:** Unvalidated inputs, secret leaks, injection vectors.\n"
        "4. **Signal-Only Output:** Report findings ranked by severity (Critical / Warning / Nit) with exact file/line references.\n\n"
        "## Execution\n"
        "```bash\n"
        "git diff | nearai-agent-runner --budget balanced --tee \\\n"
        "  --system \"Review this diff for bugs, regressions, edge cases, and security issues. List findings by severity with file and line references.\"\n\n"
        "# Save full report to disk and return only a compact tiny-ack summary\n"
        "git diff | nearai-agent-runner --budget balanced --tee --out /tmp/review.md --ack-json \\\n"
        "  --system \"Review this diff for bugs, regressions, edge cases, and security issues. List findings by severity with file and line references.\"\n"
        "```\n"
    )


def render_bulk_skill() -> str:
    return (
        "---\n"
        "name: nearai-bulk\n"
        "description: >-\n"
        "  Offloads high-volume mechanical tasks (docstrings, structured JSON/CSV extraction,\n"
        "  commit/PR descriptions, and multi-file triage) to ultra-cheap NEAR AI models.\n"
        "---\n\n"
        "# NEAR AI Ultra-Cheap Bulk & Mechanical Work\n\n"
        "Use this skill for repetitive, well-specified tasks where frontier reasoning is unnecessary "
        "(30x-60x cheaper than frontier models).\n\n"
        "## Default Routing Policy (Overridable)\n"
        "- **Default:** `--budget cheap` (resolves to `openai/gpt-5.4-nano` or `z-ai/glm-5.3-flash`)\n"
        "- **Confidential data:** add `--tee` (or use `nearai-run-tee`)\n"
        "- **Structured JSON output:** add `--no-stream` when piping into `jq` or scripts\n\n"
        "## Ideal Workloads\n"
        "- Drafting docstrings, comments, README sections, and commit/PR messages\n"
        "- Extracting structured JSON/CSV records from unstructured text or logs\n"
        "- Classifying, tagging, or triaging dozens of files/issues in a loop\n\n"
        "## Execution\n"
        "```bash\n"
        "git diff --staged | nearai-run-cheap \\\n"
        "  --system \"Write a concise conventional commit message and 3-bullet summary.\"\n"
        "```\n"
    )


def render_audit_skill(model_id: str = "Qwen/Qwen3.8-27B") -> str:
    return (
        "---\n"
        "name: nearai-audit\n"
        "description: >-\n"
        "  Audits cryptographic implementations, authentication flows, secrets, private keys,\n"
        "  and sensitive regulatory data (HIPAA/GDPR) inside a zero-trust hardware TEE.\n"
        "---\n\n"
        "# NEAR AI Confidential Security & Cryptography Audit\n\n"
        "This skill guides security audits requiring complete hardware isolation.\n\n"
        "## Default Routing Policy (Overridable)\n"
        f"- **Default:** `--model {model_id} --timeout 360` (Hardware-attested TEE enclave; $0.04/Mtok input)\n"
        "- **Chunking & speed:** Keep code bundles to **~30k–45k chars** with `--stream` (default); add `--reasoning-effort low` for fast initial sweeps.\n"
        "- **Alternative TEE models:** `--budget balanced --tee` or `--list-models --tee`\n\n"
        "## Auditing Invariants\n"
        "1. **Timing Attacks:** Verify all token/hash comparisons use constant-time functions (`hmac.compare_digest` / `secrets.compare_digest`).\n"
        "2. **Key Storage:** Ensure private keys and secrets are never logged, formatted into exception messages, or written to disk unencrypted.\n"
        "3. **Hardware Privacy:** Execute analysis in the hardware enclave via:\n"
        "```bash\n"
        f"nearai-agent-runner --model {model_id} --prompt \"Audit this token auth flow for timing attacks\"\n"
        "```\n"
    )


def render_redteam_skill(model_id: str = "Qwen/Qwen3.8-27B-abliterated") -> str:
    return (
        "---\n"
        "name: nearai-redteam\n"
        "description: >-\n"
        "  Executes unfiltered defensive security auditing, boundary verification, and hardening\n"
        "  patch generation using abliterated models on NEAR AI.\n"
        "---\n\n"
        "# NEAR AI Unfiltered Security Hardening Review\n\n"
        "This skill guides deep defensive security audits and vulnerability remediation.\n\n"
        "## Default Routing Policy (Overridable)\n"
        f"- **Default:** `--model {model_id} --timeout 360` (TEE, unfiltered technical review)\n"
        "- **Chunking & speed:** Keep code bundles to **~30k–45k chars** with `--stream` (default); add `--reasoning-effort low` for fast triage.\n"
        "- **Long-context alternative (1M TEE):** `--model deepseek-ai/DeepSeek-V4.1-Flash-1017-abliterated`\n\n"
        "## Usage Directives\n"
        "1. **Deep Security Verification:** Use for auditing parser differentials, HTTP framing edge cases, auth isolation, and input validation where standard filters trigger false-positive refusals.\n"
        "2. **Defensive Accompaniment:** Every verified security finding must be paired with concrete remediation patches and regression tests.\n"
        "3. **Execution:**\n"
        "```bash\n"
        f"nearai-agent-runner --model {model_id} --stream --prompt \"Review this HTTP proxy for header and URL validation gaps\"\n"
        "```\n"
    )


def render_refactor_skill(model_id: str = "anthropic/claude-sonnet-5-5") -> str:
    return (
        "---\n"
        "name: nearai-refactor\n"
        "description: >-\n"
        "  Orchestrates complex multi-file architectural refactoring, async migrations,\n"
        "  and subtle AST diffs using Anthropic Claude (or any chosen NEAR AI model).\n"
        "---\n\n"
        "# NEAR AI Architecture & Refactoring\n\n"
        "This skill guides high-precision multi-module code transformations.\n\n"
        "## Default Routing Policy (Overridable)\n"
        f"- **Default:** `--profile anthropic --tier flash` (`{model_id}`)\n"
        "- **Mechanical/low-risk refactors:** override with `--budget cheap` or `--budget balanced --tee`\n"
        "- **Heavyweight escalation:** `--profile anthropic --tier pro` or `--budget frontier`\n\n"
        "## Usage Directives\n"
        "1. **Contract Preservation:** Maintain existing API contracts, function signatures, and docstrings unless explicit breaking changes are requested.\n"
        "2. **Async Migration:** Convert synchronous blocking operations to non-blocking asyncio patterns with proper error handling and cancellation.\n"
        "3. **Execution:**\n"
        "```bash\n"
        "nearai-agent-runner --profile anthropic --tier flash --prompt \"Refactor this module to asyncio\"\n"
        "```\n"
    )


def render_optimize_skill(model_id: str = "deepseek-ai/DeepSeek-V4.1-Flash-1017") -> str:
    return (
        "---\n"
        "name: nearai-optimize\n"
        "description: >-\n"
        "  Applies high-speed algorithmic optimization, mathematical proofs, complexity reduction,\n"
        "  and low-cost batch processing using DeepSeek TEE models on NEAR AI.\n"
        "---\n\n"
        "# NEAR AI High-Speed Algorithmic Optimization\n\n"
        "This skill guides algorithmic complexity reduction and mathematical proofs.\n\n"
        "## Default Routing Policy (Overridable)\n"
        f"- **Default:** `--budget balanced --tee` (`{model_id}`, 1M context, TEE)\n"
        "- **Hardest proofs escalation:** `--budget frontier` (or `--model openai/o3`)\n\n"
        "## Usage Directives\n"
        "1. **Complexity Reduction:** Profile hot code paths and reduce asymptotic complexity (e.g. O(N^2) to O(N) or O(N) to O(1) space).\n"
        "2. **Proof Validation:** Validate recurrence relations and mathematical bounds.\n"
        "3. **Execution:**\n"
        "```bash\n"
        "nearai-agent-runner --budget balanced --tee --stream --prompt \"Optimize naive recursion to O(N) time and O(1) space\"\n"
        "```\n"
    )


def render_council_skill() -> str:
    return (
        "---\n"
        "name: agy-council\n"
        "description: >-\n"
        "  Run a multi-model adversarial review (`agy-bridge council` / `diff-review`) across\n"
        "  2-4 frontier or 100% TEE models concurrently, synthesizing Consensus Issues vs.\n"
        "  Unique Catches with automatic DLP and TEE privacy-filter enforcement.\n"
        "---\n\n"
        "# Antigravity Bridge Adversarial Council (`agy-council`)\n\n"
        "Use `agy-bridge council` or `agy-bridge diff-review` before PRs, merges, or security-sensitive edits.\n\n"
        "## Presets\n"
        "- `--preset frontier`: `openai/gpt-6.3-astra` + `anthropic/claude-sonnet-5-5` + `grok-4.7`\n"
        "- `--preset tee-security`: `Qwen/Qwen3.8-27B` + `Qwen/Qwen3.8-27B-abliterated` + `deepseek-ai/DeepSeek-V4.1-Flash-1017` (100% TEE)\n"
        "- `--preset fast`: `z-ai/glm-5.3-flash` + `deepseek-ai/DeepSeek-V4.1-Flash-1017` + `openai/gpt-5.4-nano`\n\n"
        "## Commands\n"
        "```bash\n"
        "# Pre-PR diff review (staged or working tree) with strict DLP\n"
        "agy-bridge diff-review --preset frontier --strict-dlp\n\n"
        "# 100% hardware-TEE security audit on sensitive files\n"
        "agy-bridge council --preset tee-security --files src/agy_bridge/core/proxy.py\n\n"
        "# Save full report to disk and return only a compact tiny-ack summary\n"
        "agy-bridge diff-review --staged --preset tee-security --out /tmp/review.md --ack-json\n\n"
        "# JSON report for automated gating\n"
        "agy-bridge diff-review --staged --preset tee-security --json\n"
        "```\n"
    )


def render_vision_skill() -> str:
    return (
        "---\n"
        "name: agy-vision\n"
        "description: >-\n"
        "  Analyze screenshots, architecture diagrams, UI captures, and error photos inside\n"
        "  a hardware-attested TEE using `agy-bridge vision` (`Qwen/Qwen3-VL-30B-A3B-Instruct`).\n"
        "---\n\n"
        "# Private Hardware-TEE Vision (`agy-vision`)\n\n"
        "Use `agy-bridge vision <image> --prompt \"...\"` to inspect sensitive screenshots, "
        "terminal errors, or diagrams without sending images to non-TEE providers.\n\n"
        "## Commands\n"
        "```bash\n"
        "# Inspect a UI screenshot or error capture inside TEE\n"
        "agy-bridge vision screenshot.png --prompt \"Explain the layout bug or error shown here.\"\n\n"
        "# Emit structured JSON for automated pipelines\n"
        "agy-bridge vision diagram.webp --prompt \"List every service and arrow.\" --json\n"
        "```\n"
    )


def render_swarm_skill() -> str:
    return (
        "---\n"
        "name: agy-swarm\n"
        "description: >-\n"
        "  Opt-in coordinator playbook for plain-English prompts about quotas & spend,\n"
        "  hard per-session spending caps, swarm readiness checks, saving full reports\n"
        "  with a short summary, advisory Colab GPU leases, and custom multi-provider AI teams.\n"
        "---\n\n"
        "# Antigravity Bridge Swarm Coordinator (`agy-swarm`)\n\n"
        "Use native Antigravity `/swarm` for the shared message board, `@mention` routing, "
        "`share`/`branch` worktrees, `@monitor`, Swarm UI, and per-worker model pinning. "
        "**Never** duplicate those features with custom scripts or registries.\n\n"
        "## User Prompt → Action Recipes\n\n"
        "| What you ask | Command / Workflow |\n"
        "| :--- | :--- |\n"
        "| *\"What do all of my current quotas and spend look like?\"* | `agy-bridge quota` and `agy-bridge ledger --since 30d --json` (failed/unsupported probes report `null`, never `0`). |\n"
        "| *\"Cap this session at `$2` so a runaway loop can't burn my balance.\"* | Pass `--max-spend-usd 2` on `agy-bridge run <profile>` / `connect` / `local-model run` (`SpendFuse` is **per-`GatewayProxy` session**, not account-wide). |\n"
        "| *\"Check if my bridge, peers, and quotas are ready before I start a swarm.\"* | `agy-bridge doctor --swarm --json` and `agy-bridge quota --save-snapshot /tmp/quota_before.json`. |\n"
        "| *\"Have a security panel review our staged diff, save the report, and just post a short summary.\"* | `agy-bridge diff-review --staged --preset tee-security --out /tmp/swarm_review.md --ack-json`. |\n"
        "| *\"Reserve my Colab GPU while this worker runs.\"* | `agy-bridge colab lease acquire --runtime <id> --ttl 3600 --json` (advisory only — **never** auto-deletes remote VMs). |\n"
        "| *\"Set up a session with private TEE, free local Ollama, and frontier models with a `$2` cap.\"* | `agy-bridge run swarm-budget --max-spend-usd 2` (or `swarm-tee` / `swarm-hybrid` / custom `kind: \"router\"` profile). |\n\n"
        "## Pre-Flight & Post-Run Quota Tracking\n"
        "```bash\n"
        "# Before spawning workers: verify readiness and capture a baseline snapshot\n"
        "agy-bridge doctor --swarm --json\n"
        "agy-bridge quota --save-snapshot /tmp/quota_before.json\n\n"
        "# After the swarm finishes: diff remaining quota & local ledger spend/savings\n"
        "agy-bridge quota --diff-snapshot /tmp/quota_before.json\n"
        "# Note: never combine --by-peer and --by-worktree in text mode; run separately or use --json\n"
        "agy-bridge ledger --by-peer --since 30d\n"
        "agy-bridge ledger --by-worktree --since 30d\n"
        "agy-bridge ledger --session <ID> --since 30d --json\n"
        "```\n\n"
        "## Mode B Recipes (Additive Alongside Built-In Gemini / Orchestrator)\n\n"
        "1. **Cross-Vendor `@verifier` (Tiny-Ack Artifact):**\n"
        "   ```bash\n"
        "   agy-bridge diff-review --staged --preset tee-security \\\n"
        "     --out /tmp/swarm_review.md --ack-json\n"
        "   ```\n"
        "2. **Bridge Worker for External / Specialized Models (Direct-Write Output):**\n"
        "   ```bash\n"
        "   nearai-agent-runner --budget balanced --tee \\\n"
        "     --prompt \"Audit parser boundaries.\" --out /tmp/audit.md --ack-json\n"
        "   codex exec --json -o /tmp/codex_out.md \"Review src/module.py\"\n"
        "   ```\n"
        "3. **Single-Owner `@colab-gpu` Worker (Advisory Runtime Leasing):**\n"
        "   ```bash\n"
        "   # Acquire before sharing/running a Colab runtime; keep lease_id + owner_token\n"
        "   agy-bridge colab lease acquire --runtime <id> --ttl 3600 --json\n"
        "   # Renew while active; release when finished (advisory only — never auto-deletes VMs)\n"
        "   agy-bridge colab lease renew --runtime <id> --lease-id <lid> --owner-token <tok>\n"
        "   agy-bridge colab lease release --runtime <id> --lease-id <lid> --owner-token <tok>\n"
        "   ```\n"
        "4. **Pre-Merge Two-Layer DLP Check:**\n"
        "   Use `--strict-dlp` (Layer A local regex/entropy block) and optional `--privacy-filter` "
        "(Layer B TEE semantic check) whenever routing non-TEE workers.\n\n"
        "## Mode A Reference (Multi-Upstream Virtual Router Profiles)\n"
        "Shipped `kind: \"router\"` profiles (pin virtual model IDs inside `/swarm` workers):\n"
        "- `swarm-tee` — NEAR AI TEE-only router profile (`attestation_required: true`; attestation verification is **evidence-only** until upstream verification contracts are published)\n"
        "- `swarm-budget` — low-cost open-weight + optional local Ollama/`lobster` profile (`max_spend_usd: 2.0`, per-session `SpendFuse`)\n"
        "- `swarm-hybrid` — NEAR AI TEE + frontier/cheap + optional local/external presets\n\n"
        "### Custom `kind: \"router\"` Profile Workflow\n"
        "1. Place custom router JSON files in `~/.config/nearai-agy/profiles/<name>.json` (requires a cached catalog first).\n"
        "2. Validate offline before launching:\n"
        "   ```bash\n"
        "   agy-bridge build <name> --offline --dry-run\n"
        "   ```\n"
        "3. Launch with a per-session cap: `agy-bridge run <name> --max-spend-usd 2` and pin `/swarm` workers to its virtual model IDs.\n"
    )


def render_convenience_wrapper_script(wrapper_name: str, preset_args: tuple) -> str:
    quoted_args = " ".join(shlex.quote(a) for a in preset_args)
    return (
        "#!/usr/bin/env bash\n"
        f"# NEAR AI Convenience Wrapper: {wrapper_name}\n"
        "# Generated by nearai_agy.py pro setup\n"
        "set -euo pipefail\n\n"
        "SCRIPT_DIR=\"$(cd \"$(dirname \"${BASH_SOURCE[0]}\")\" && pwd)\"\n"
        f"exec \"${{SCRIPT_DIR}}/nearai-agent-runner\" {quoted_args} \"$@\"\n"
    )


def render_agent_runner_script(tool_py_path: Path = None) -> str:
    pinned_block = ""
    if tool_py_path is not None:
        quoted = shlex.quote(str(tool_py_path.resolve()))
        pinned_block = (
            f"elif [[ -f {quoted} ]]; then\n"
            f"    TOOL_PY={quoted}\n"
        )
    fallback_block = (
        f"{pinned_block}"
        "elif command -v nearai-agy >/dev/null 2>&1; then\n"
        "    exec nearai-agy pro exec \"$@\"\n"
        "elif command -v nearai_agy.py >/dev/null 2>&1; then\n"
        "    TOOL_PY=\"$(command -v nearai_agy.py)\"\n"
        "else\n"
        "    printf '%s\\n' \"nearai-agent-runner: cannot find nearai_agy.py (set NEARAI_AGY_PY or add to PATH)\" >&2\n"
        "    exit 1\n"
    )
    return (
        "#!/usr/bin/env bash\n"
        "# NEAR AI Agent Runner Bridge for Antigravity\n"
        "# Generated by nearai_agy.py pro setup\n"
        "set -euo pipefail\n\n"
        "SCRIPT_DIR=\"$(cd \"$(dirname \"${BASH_SOURCE[0]}\")\" && pwd)\"\n"
        "TOOL_PY=\"\"\n\n"
        "if [[ -n \"${NEARAI_AGY_PY:-}\" && -f \"${NEARAI_AGY_PY}\" ]]; then\n"
        "    TOOL_PY=\"${NEARAI_AGY_PY}\"\n"
        "elif [[ -f \"${SCRIPT_DIR}/nearai_agy.py\" ]]; then\n"
        "    TOOL_PY=\"${SCRIPT_DIR}/nearai_agy.py\"\n"
        "elif [[ -f \"${SCRIPT_DIR}/../nearai_agy.py\" ]]; then\n"
        "    TOOL_PY=\"${SCRIPT_DIR}/../nearai_agy.py\"\n"
        "elif [[ -f \"${SCRIPT_DIR}/../../nearai_agy.py\" ]]; then\n"
        "    TOOL_PY=\"${SCRIPT_DIR}/../../nearai_agy.py\"\n"
        f"{fallback_block}"
        "fi\n\n"
        "if command -v python3 >/dev/null 2>&1; then\n"
        "    PY=\"python3\"\n"
        "else\n"
        "    PY=\"python\"\n"
        "fi\n\n"
        "exec \"${PY}\" \"${TOOL_PY}\" pro exec \"$@\"\n"
    )


def cmd_pro_setup(args) -> int:
    cfg = load_config()

    if getattr(args, "workspace", False):
        target_dir = Path.cwd() / ".agents" / "plugins" / "nearai"
        scope = "workspace"
    elif getattr(args, "path", None):
        target_dir = Path(args.path).expanduser().resolve()
        scope = "custom"
    else:
        target_dir = PRO_PLUGIN_GLOBAL_DIR
        scope = "global"

    dry_run = getattr(args, "dry_run", False)
    force = getattr(args, "force", False)

    subagents = dict(DEFAULT_SUBAGENTS)
    if getattr(args, "models", None):
        for mid in args.models.split(","):
            mid = mid.strip()
            if mid and ID_RE.match(mid):
                sname = "nearai-" + re.sub(r"[^a-zA-Z0-9_-]", "-", mid.lower().split("/")[-1])
                if sname not in subagents:
                    subagents[sname] = {
                        "model": mid,
                        "description": f"Custom NEAR AI subagent targeting {mid}.",
                        "tee": False,
                        "persona": f"NEAR AI Specialist ({mid})",
                        "instructions": (
                            f"You are a specialized NEAR AI subagent targeting model `{mid}`.\n"
                            f"Execute tasks via `nearai-agent-runner --model {mid}`."
                        ),
                    }

    models_to_sync = [spec["model"] for spec in subagents.values()]

    print()
    print(bold("NEAR AI Agy Pro Plugin Setup (%s scope)" % scope))
    print("  target directory : %s" % target_dir)
    print("  subagents        : %s" % ", ".join(sorted(subagents.keys())))
    print("  models to sync   : %d models" % len(models_to_sync))

    skills_root = target_dir / "skills"
    skills_map = {
        "nearai-delegation": render_delegation_skill(),
        "nearai-compress": render_compress_skill(),
        "nearai-testgen": render_testgen_skill(),
        "nearai-review": render_review_skill(),
        "nearai-bulk": render_bulk_skill(),
        "nearai-audit": render_audit_skill(subagents.get("nearai-private", {}).get("model", "Qwen/Qwen3.8-27B")),
        "nearai-redteam": render_redteam_skill(subagents.get("nearai-uncensored", {}).get("model", "Qwen/Qwen3.8-27B-abliterated")),
        "nearai-refactor": render_refactor_skill(subagents.get("nearai-claude", {}).get("model", "anthropic/claude-sonnet-5-5")),
        "nearai-optimize": render_optimize_skill(subagents.get("nearai-deepseek", {}).get("model", "deepseek-ai/DeepSeek-V4.1-Flash-1017")),
        "agy-council": render_council_skill(),
        "agy-vision": render_vision_skill(),
    }
    if getattr(args, "with_swarm", False):
        skills_map["agy-swarm"] = render_swarm_skill()

    if dry_run:
        print()
        print(yellow("[dry-run] The following files would be created:"))
        print("  - %s" % (target_dir / "plugin.json"))
        for sname in sorted(subagents.keys()):
            print("  - %s" % (target_dir / "agents" / f"{sname}.md"))
        print("  - %s" % (target_dir / "rules" / "AGENTS.md"))
        for sk in sorted(skills_map.keys()):
            print("  - %s" % (skills_root / sk / "SKILL.md"))
        print("  - %s" % (LAUNCHER_DIR / "nearai-agent-runner"))
        for wname in sorted(PRO_CONVENIENCE_WRAPPERS.keys()):
            print("  - %s" % (LAUNCHER_DIR / wname))
        print()
        print(yellow("[dry-run] Token limits in settings.json would be synchronized for:"))
        for m in models_to_sync:
            print("  - %s" % m)
        print()
        return 0

    if target_dir.is_symlink():
        err("Refusing to install plugin into symlinked directory: %s" % target_dir)
        return 1

    if target_dir.exists() and not force:
        manifest_p = target_dir / "plugin.json"
        if manifest_p.exists():
            err("Existing install detected at %s (pass --force to overwrite)" % target_dir)
            return 1

    agents_dir = target_dir / "agents"
    rules_dir = target_dir / "rules"
    target_bin = target_dir / "bin"
    for sub in (target_dir, agents_dir, rules_dir, skills_root, target_bin):
        if sub.is_symlink():
            err("Refusing to write through symlinked plugin path: %s" % sub)
            return 1

    LAUNCHER_DIR.mkdir(parents=True, exist_ok=True)
    agents_dir.mkdir(parents=True, exist_ok=True)
    rules_dir.mkdir(parents=True, exist_ok=True)
    skills_root.mkdir(parents=True, exist_ok=True)
    target_bin.mkdir(parents=True, exist_ok=True)

    resolved_root = target_dir.resolve()

    def _safe_write_plugin_file(dest_path: Path, text: str) -> None:
        if dest_path.is_symlink() or dest_path.parent.is_symlink():
            raise RuntimeError("refusing to write through symlink: %s" % dest_path)
        resolved_parent = dest_path.parent.resolve()
        try:
            resolved_parent.relative_to(resolved_root)
        except ValueError as exc:
            raise RuntimeError("plugin write escapes target directory: %s" % dest_path) from exc
        dest_path.write_text(text, encoding="utf-8")

    # 1. Write subagents, rules, and domain skills before plugin.json
    for sname, spec in subagents.items():
        _safe_write_plugin_file(agents_dir / f"{sname}.md", render_subagent_md(sname, spec))

    _safe_write_plugin_file(rules_dir / "AGENTS.md", render_agents_rules())

    for sk_name, sk_content in skills_map.items():
        sdir = skills_root / sk_name
        if sdir.is_symlink():
            err("Refusing to write through symlinked skill directory: %s" % sdir)
            return 1
        sdir.mkdir(parents=True, exist_ok=True)
        _safe_write_plugin_file(sdir / "SKILL.md", sk_content)

    # 2. Write portable runner script to LAUNCHER_DIR and local-fallback runner to target_dir/bin
    portable_runner_code = render_agent_runner_script(None)
    runner_path = LAUNCHER_DIR / "nearai-agent-runner"
    runner_path.write_text(portable_runner_code, encoding="utf-8")
    try:
        runner_path.chmod(runner_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except OSError:
        pass

    local_runner_code = render_agent_runner_script(TOOL_DIR / "nearai_agy.py")
    target_runner = target_bin / "nearai-agent-runner"
    _safe_write_plugin_file(target_runner, local_runner_code)
    try:
        target_runner.chmod(target_runner.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except OSError:
        pass

    # 3. Write zero-flag convenience wrappers to LAUNCHER_DIR and target_dir/bin
    for wname, preset_args in PRO_CONVENIENCE_WRAPPERS.items():
        wcode = render_convenience_wrapper_script(wname, preset_args)
        lpath = LAUNCHER_DIR / wname
        lpath.write_text(wcode, encoding="utf-8")
        try:
            lpath.chmod(lpath.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        except OSError:
            pass
        tpath = target_bin / wname
        _safe_write_plugin_file(tpath, wcode)
        try:
            tpath.chmod(tpath.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        except OSError:
            pass

    # 4. Write plugin.json last so partial installs aren't marked complete
    _safe_write_plugin_file(target_dir / "plugin.json", render_plugin_json())

    # 6. State Sync: ensure positive token budget for all subagent models
    try:
        catalog = load_catalog(cfg, offline=getattr(args, "offline", False))
    except Exception:
        catalog = {}
    synced_count = sync_custom_models(catalog, models_to_sync)

    print()
    print(green("✓ Agy Pro Plugin successfully installed!"))
    print("  plugin manifest  : %s" % (target_dir / "plugin.json"))
    print("  subagents        : %d written to %s" % (len(subagents), agents_dir))
    print("  delegation rule  : %s" % (rules_dir / "AGENTS.md"))
    print("  domain skills    : %d written to %s" % (len(skills_map), skills_root))
    print("  runner bridge    : %s" % runner_path)
    print("  settings sync    : %d models configured with token limits in %s" % (synced_count, AGY_SETTINGS_PATH))
    print()
    print(bold("Next steps:"))
    print("  - Run `./nearai_agy.py pro list` to verify subagent registration.")
    print("  - Launch `agy` as normal. Gemini will automatically discover the subagents.")
    print("  - Test execution bridge: `./nearai_agy.py pro exec --model Qwen/Qwen3.8-27B --prompt \"ping\"`")
    print()
    return 0


def cmd_pro_list(args) -> int:
    if getattr(args, "workspace", False):
        target_dir = Path.cwd() / ".agents" / "plugins" / "nearai"
        scope = "workspace"
    elif getattr(args, "path", None):
        target_dir = Path(args.path).expanduser().resolve()
        scope = "custom"
    else:
        target_dir = PRO_PLUGIN_GLOBAL_DIR
        scope = "global"

    print()
    print(bold("NEAR AI Agy Pro Subagents (%s scope: %s)" % (scope, target_dir)))

    if not target_dir.exists() or not (target_dir / "plugin.json").exists():
        print(dim("  Plugin not installed. Run `./nearai_agy.py pro setup` to install."))
        print()
        return 0

    agents_dir = target_dir / "agents"
    spec_files = sorted(agents_dir.glob("*.md")) if agents_dir.is_dir() else []
    if not spec_files:
        print(dim("  No subagents found in %s" % agents_dir))
        print()
        return 0

    configured_models = {}
    if AGY_SETTINGS_PATH.exists():
        try:
            with open(AGY_SETTINGS_PATH, "r", encoding="utf-8") as fh:
                sdata = json.load(fh)
            cms = sdata.get("customModels") or {}
            if isinstance(cms, dict):
                configured_models = {k: v.get("maxTokens") for k, v in cms.items() if isinstance(v, dict)}
        except Exception:
            pass

    print()
    print("%-20s %-32s %-12s %s" % (bold("Subagent"), bold("Target Model"), bold("Limit"), bold("Hardware / Privacy")))
    print("-" * 88)

    catalog_by_id = {}
    try:
        cat = load_catalog(load_config(), offline=True)
        catalog_by_id = {m["id"]: m for m in cat.get("models", [])}
    except (Exception, SystemExit):
        catalog_by_id = {}

    for sf in spec_files:
        content = sf.read_text(encoding="utf-8", errors="replace")
        sname = sf.stem
        def_spec = DEFAULT_SUBAGENTS.get(sname, {})
        m = re.search(r"(?:-\s+\*\*Model:\*\*|targeting model|--model)\s+`?([a-zA-Z0-9_\-\.\/]+)`?", content)
        target_model = m.group(1) if m else def_spec.get("model", "unknown")

        if target_model in catalog_by_id:
            is_tee = _is_tee_model(catalog_by_id[target_model])
        else:
            is_tee = bool(def_spec.get("tee", False))
        hw_desc = green("Intel TDX / GPU TEE") if is_tee else dim("Standard Cloud")

        tokens = configured_models.get(target_model)
        if tokens and tokens > 0:
            limit_status = green("%dk" % (tokens // 1000))
        else:
            limit_status = yellow("missing")

        print("%-20s %-32s %-12s %s" % (sname, target_model, limit_status, hw_desc))

    print()
    print("Total: %d subagents registered." % len(spec_files))
    print()
    return 0


def cmd_pro_uninstall(args) -> int:
    if getattr(args, "workspace", False):
        target_dir = Path.cwd() / ".agents" / "plugins" / "nearai"
        scope = "workspace"
    elif getattr(args, "path", None):
        target_dir = Path(args.path).expanduser().resolve()
        scope = "custom"
    else:
        target_dir = PRO_PLUGIN_GLOBAL_DIR
        scope = "global"

    dry_run = getattr(args, "dry_run", False)
    print()
    print(bold("NEAR AI Agy Pro Plugin Uninstall (%s scope)" % scope))
    print("  target directory : %s" % target_dir)

    if target_dir.is_symlink():
        err("Refusing to remove symlinked plugin directory: %s" % target_dir)
        return 1

    if not target_dir.exists():
        print(dim("  Plugin is not installed at %s." % target_dir))
        print()
        return 0

    manifest_path = target_dir / "plugin.json"
    manifest_ok = False
    if manifest_path.is_file() and not manifest_path.is_symlink():
        try:
            mdata = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest_ok = isinstance(mdata, dict) and mdata.get("name") in ("nearai", "nearai-pro")
        except (OSError, ValueError):
            manifest_ok = False
    if not manifest_ok:
        err("Refusing to remove %s: missing valid nearai plugin.json manifest" % target_dir)
        return 1

    remove_shared_launchers = (scope == "global") or not (PRO_PLUGIN_GLOBAL_DIR / "plugin.json").exists()

    if dry_run:
        print()
        print(yellow("[dry-run] The following directory would be removed:"))
        print("  - %s" % target_dir)
        if remove_shared_launchers:
            for bname in ("nearai-agent-runner", *sorted(PRO_CONVENIENCE_WRAPPERS.keys())):
                bpath = LAUNCHER_DIR / bname
                if bpath.exists():
                    print("  - %s" % bpath)
        print()
        return 0

    try:
        shutil.rmtree(target_dir)
    except OSError as exc:
        err("Failed to remove %s: %s" % (target_dir, exc))
        return 1
    if remove_shared_launchers:
        for bname in ("nearai-agent-runner", *PRO_CONVENIENCE_WRAPPERS.keys()):
            bpath = LAUNCHER_DIR / bname
            if bpath.exists():
                try:
                    bpath.unlink()
                except OSError as exc:
                    warn("could not remove %s: %s" % (bpath, exc))

    print()
    print(green("✓ Agy Pro Plugin successfully uninstalled."))
    print("  Removed %s" % target_dir)
    print()
    return 0



def cmd_pro_add(args) -> int:
    """Add a new custom subagent targeting a specific model."""
    name = (getattr(args, "name", "") or "").strip().lower()
    if not name:
        err("--name is required")
        return 1
    if not name.startswith("nearai-"):
        name = "nearai-" + name
    try:
        name = _validate_safe_name(name, "subagent name")
    except ValueError as exc:
        err(str(exc))
        return 1

    model = (getattr(args, "model", "") or "").strip()
    if not model:
        err("--model is required")
        return 1
    if not ID_RE.match(model):
        err("unsafe model id: %r" % model)
        return 1

    if getattr(args, "workspace", False):
        target_dir = Path.cwd() / ".agents" / "plugins" / "nearai"
    elif getattr(args, "path", None):
        target_dir = Path(args.path).expanduser().resolve()
    else:
        target_dir = PRO_PLUGIN_GLOBAL_DIR

    agents_dir = target_dir / "agents"
    agents_dir.mkdir(parents=True, exist_ok=True)

    catalog = load_catalog(load_config())
    models_by_id = {m["id"]: m for m in catalog.get("models", [])}
    model_meta = models_by_id.get(model, {})
    is_tee = _is_tee_model(model_meta)

    role = (getattr(args, "role", None) or "").strip()
    if not role:
        role = f"NEAR AI Specialist ({model})"

    desc = getattr(args, "description", None) or f"Custom NEAR AI subagent targeting {model}."

    spec = {
        "model": model,
        "description": desc,
        "tee": is_tee,
        "persona": role,
        "instructions": (
            f"You are a specialized NEAR AI subagent targeting model `{model}`.\n\n"
            f"## Target Model\n"
            f"- **Model:** `{model}` ({'Intel TDX / GPU TEE' if is_tee else 'Standard Cloud'})\n\n"
            f"Execute specialized tasks via `nearai-agent-runner --model {model}`.\n"
        ),
    }

    subagent_path = agents_dir / f"{name}.md"
    subagent_path.write_text(render_subagent_md(name, spec), encoding="utf-8")

    # Sync customModels in settings.json to guarantee positive token limits
    sync_custom_models(catalog, [model])

    print()
    print(green(f"✓ Registered custom subagent '{name}'!"))
    print(f"  spec file   : {subagent_path}")
    print(f"  target model: {model} ({'Intel TDX / GPU TEE' if is_tee else 'Standard Cloud'})")
    print(f"  role        : {role}")
    print(f"  settings    : verified token budget in {AGY_SETTINGS_PATH}")
    print()
    return 0


def cmd_pro_remove(args) -> int:
    """Remove an installed custom or default subagent."""
    name = (getattr(args, "name", "") or "").strip().lower()
    if not name:
        err("name is required")
        return 1
    if not name.startswith("nearai-"):
        name = "nearai-" + name
    try:
        name = _validate_safe_name(name, "subagent name")
    except ValueError as exc:
        err(str(exc))
        return 1

    if getattr(args, "workspace", False):
        target_dir = Path.cwd() / ".agents" / "plugins" / "nearai"
    elif getattr(args, "path", None):
        target_dir = Path(args.path).expanduser().resolve()
    else:
        target_dir = PRO_PLUGIN_GLOBAL_DIR

    subagent_path = target_dir / "agents" / f"{name}.md"
    if not subagent_path.is_file():
        warn(f"Subagent '{name}' not found at {subagent_path}")
        return 1

    subagent_path.unlink()
    print()
    print(green(f"✓ Removed subagent '{name}'"))
    print(f"  unlinked    : {subagent_path}")
    print()
    return 0



def _parse_context_spec(spec: str) -> int:
    """Parse a human-friendly context size like '500k', '1M', or '262144' into tokens."""
    if spec is None:
        return 0
    raw = str(spec).strip().lower().replace("_", "").replace(",", "")
    if not raw:
        return 0
    mult = 1
    if raw.endswith("m"):
        mult = 1_000_000
        raw = raw[:-1]
    elif raw.endswith("k"):
        mult = 1_000
        raw = raw[:-1]
    try:
        val = float(raw)
    except ValueError as exc:
        raise ValueError("Invalid --min-context value: %r (use e.g. 128k, 500k, 1m)" % spec) from exc
    if not (val == val and abs(val) != float("inf")) or val < 0:
        raise ValueError("--min-context must be a finite non-negative number: %r" % spec)
    return int(val * mult)


def _blended_price_key(m: dict) -> tuple:
    """Blended $/Mtok sort key (1x input + 3x output), ascending; unknown prices sort last."""
    u_in, p_in = _price_key(m, "prompt_price")
    u_out, p_out = _price_key(m, "completion_price")
    if u_in or u_out:
        return (1, 0.0)
    return (0, p_in + 3.0 * p_out)


def _filter_pro_exec_catalog(catalog: dict, tee_only: bool = False,
                             min_context: int = 0, search: str = None) -> list:
    models = list(catalog.get("models") or [])
    out = []
    needle = (search or "").strip().lower()
    for m in models:
        if not m.get("is_chat", True):
            continue
        if tee_only and not _is_tee_model(m):
            continue
        if min_context > 0 and (m.get("context") or 0) < min_context:
            continue
        if needle and needle not in (m.get("id") or "").lower():
            continue
        out.append(m)
    return out


def _list_pro_exec_models(args, cfg: dict) -> int:
    try:
        min_ctx = _parse_context_spec(getattr(args, "min_context", None))
    except ValueError as exc:
        die(str(exc))
    tee_only = bool(getattr(args, "tee", False))
    search = getattr(args, "search", None)
    sort_how = getattr(args, "sort", None) or "cheap"
    offline = bool(getattr(args, "offline", False))

    catalog = load_catalog(cfg, offline=offline)
    models = _filter_pro_exec_catalog(catalog, tee_only=tee_only, min_context=min_ctx, search=search)
    models = sort_models(models, sort_how)

    if getattr(args, "json_out", False):
        payload = [
            {
                "id": m["id"],
                "context": m.get("context"),
                "tee": provider_trust_class(m) == "tee" and bool(m.get("attestable")),
                "tee_provider": m.get("provider_type") if (provider_trust_class(m) == "tee" and m.get("attestable")) else "ext",
                "prompt_price": m.get("prompt_price"),
                "completion_price": m.get("completion_price"),
                "has_tools": bool(m.get("has_tools")),
            }
            for m in models
        ]
        print(json.dumps(payload, indent=2))
        return 0

    print()
    print(bold("NEAR AI Models (%d matching, sort=%s)" % (len(models), sort_how)))
    print("  %-48s  %6s  %-8s  %s" % ("model", "ctx", "tee", "$/Mtok (in>out)"))
    print("  " + "-" * 82)
    for m in models:
        ctx = m.get("context") or 0
        if ctx >= 1_000_000:
            ctx_s = "%.1fM" % (ctx / 1_000_000)
        elif ctx >= 1_000:
            ctx_s = "%dK" % (ctx // 1_000)
        else:
            ctx_s = str(ctx or "-")
        is_tee = provider_trust_class(m) == "tee" and bool(m.get("attestable"))
        tee_s = (m.get("provider_type") or "tee") if is_tee else "ext"
        p_in = m.get("prompt_price")
        p_out = m.get("completion_price")
        try:
            price_s = "%g>%g" % (round(float(p_in) * 1_000_000, 4), round(float(p_out) * 1_000_000, 4))
        except (TypeError, ValueError):
            price_s = "-"
        print("  %-48s  %6s  %-8s  %s" % (m["id"], ctx_s, tee_s, price_s))
    print()
    return 0


def _resolve_pro_exec_model(args, cfg: dict) -> str:
    """Resolve target model for `pro exec` via --model, --profile/--tier, or --budget/--tee/--min-context."""
    explicit_model = getattr(args, "model", None)
    if explicit_model:
        return explicit_model

    profile_name = getattr(args, "profile", None)
    tier_name = getattr(args, "tier", None)
    if profile_name:
        prof = _load_profile(profile_name)
        if is_router_profile(prof):
            die(
                "Profile %r is a multi-upstream router profile (kind='router') and cannot be used with 'pro exec --profile'. "
                "Launch it via 'agy-bridge run %s' instead." % (profile_name, profile_name)
            )
        if tier_name:
            tier_model = (prof.get("tiers") or {}).get(tier_name)
            if not tier_model:
                avail = ", ".join(sorted((prof.get("tiers") or {}).keys())) or "(none)"
                die("Profile %r does not define tier %r (available: %s)" % (profile_name, tier_name, avail))
            return tier_model
        launch_model = (prof.get("launch") or {}).get("model")
        if launch_model:
            return launch_model
        include = prof.get("include") or []
        if include:
            return include[0]
        die("Profile %r does not specify a default launch.model; pass --tier or --model" % profile_name)

    budget = getattr(args, "budget", None)
    tee_only = bool(getattr(args, "tee", False))
    min_ctx_raw = getattr(args, "min_context", None)

    if not budget and not tee_only and not min_ctx_raw:
        return "Qwen/Qwen3.8-27B"

    try:
        min_ctx = _parse_context_spec(min_ctx_raw)
    except ValueError as exc:
        die(str(exc))

    effective_budget = budget or "cheap"
    offline = bool(getattr(args, "offline", False))
    catalog = load_catalog(cfg, offline=offline)
    candidates = _filter_pro_exec_catalog(catalog, tee_only=tee_only, min_context=min_ctx)
    if not candidates:
        die(
            "No NEAR AI chat models match filters (budget=%s, tee=%s, min_context=%s)"
            % (effective_budget, tee_only, min_ctx_raw or "any")
        )

    # Prefer models that are priced and ready when available
    priced = [m for m in candidates if _blended_price_key(m)[0] == 0]
    pool = priced if priced else candidates

    if effective_budget == "cheap":
        pool.sort(key=lambda m: (_blended_price_key(m), -(m.get("context") or 0), m["id"]))
        return pool[0]["id"]

    if effective_budget == "balanced":
        # Workhorse band: strong mid-tier / fast-reasoning models ($0.20-$2.20 in, $1.00-$10.50 out per Mtok)
        def _in_workhorse_band(m: dict) -> bool:
            u_in, p_in = _price_key(m, "prompt_price")
            u_out, p_out = _price_key(m, "completion_price")
            if u_in or u_out:
                return False
            return (0.20 <= p_in * 1_000_000 <= 2.20) and (1.00 <= p_out * 1_000_000 <= 10.50)

        band = [m for m in pool if _in_workhorse_band(m)]
        if band:
            # Prefer non-abliterated general workhorses first, sorted by blended cost ascending
            band.sort(key=lambda m: (
                1 if "abliterated" in m["id"].lower() else 0,
                _blended_price_key(m),
                -(m.get("context") or 0),
                m["id"],
            ))
            return band[0]["id"]
        pool.sort(key=_blended_price_key)
        return pool[len(pool) // 2]["id"]

    if effective_budget == "frontier":
        # Prefer high-capability flagship models; when unfiltered, honor profiles/frontier.json if present in pool
        if not tee_only and min_ctx == 0:
            try:
                fprof = _load_profile("frontier")
                fl_model = (fprof.get("tiers") or {}).get("flash") or (fprof.get("launch") or {}).get("model")
                # Prefer openai/gpt-6.2-sol or frontier profile launch model if present
                for pref in ("openai/gpt-6.2-sol", fl_model):
                    if pref and any(m["id"] == pref for m in pool):
                        return pref
            except SystemExit:
                pass
        pool.sort(key=lambda m: (_price_desc(m, "completion_price"), _price_desc(m, "prompt_price"), m["id"]))
        return pool[0]["id"]

    die("Unknown --budget value: %r (expected cheap, balanced, or frontier)" % effective_budget)


_PRO_EXEC_RETRYABLE_STATUSES = {429, 502, 503, 504}


def _pro_exec_retry_delay(attempt: int, retry_after: str = None) -> float:
    """Compute bounded exponential backoff with jitter (or honor Retry-After up to 30s)."""
    if retry_after:
        try:
            ra = float(str(retry_after).strip())
            if ra > 0:
                return min(30.0, ra)
        except ValueError:
            pass
    base = min(30.0, 2.0 * (2 ** attempt))
    return base * random.uniform(0.75, 1.25)


def _stdin_has_immediate_data() -> bool:
    """Return True if sys.stdin can be read without blocking indefinitely on an idle pipe."""
    try:
        fd = sys.stdin.fileno()
    except (AttributeError, OSError, io.UnsupportedOperation, ValueError):
        # In-memory streams (e.g. io.StringIO in tests) never block on read().
        return True
    try:
        st = os.fstat(fd)
        if stat.S_ISREG(st.st_mode):
            return True
    except OSError:
        return False
    try:
        ready, _, _ = select.select([fd], [], [], 0.0)
        return bool(ready)
    except (OSError, ValueError):
        return False


def _read_pro_exec_text_file(file_path: str, label: str = "Input file") -> str:
    p = Path(file_path)
    if not p.is_file():
        die("%s not found: %s" % (label, file_path))
    try:
        fsize = p.stat().st_size
        if fsize > MAX_PROXY_REQUEST_BODY:
            die("%s exceeds %d-byte limit: %s" % (label, MAX_PROXY_REQUEST_BODY, file_path))
        return p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        die("Could not read %s %s: %s" % (label.lower(), file_path, exc))
    return ""  # unreachable


def _assemble_pro_exec_prompt(args, *, context_text: str | None = None) -> str:
    """Combine --prompt, --file, --context-file, and piped stdin without hanging on idle non-TTY pipes."""
    parts = []
    prompt_arg = getattr(args, "prompt", None)
    if prompt_arg:
        parts.append(str(prompt_arg))

    input_file = getattr(args, "input_file", None)
    if input_file:
        file_text = _read_pro_exec_text_file(input_file, "Input file")
        if file_text:
            parts.append(file_text)

    if context_text is None:
        context_file = getattr(args, "context_file", None)
        if context_file:
            context_text = _read_pro_exec_text_file(context_file, "Context file")
    if context_text:
        parts.append(context_text)

    try:
        stdin_is_tty = sys.stdin is None or sys.stdin.isatty()
    except Exception:
        stdin_is_tty = True

    force_stdin = bool(getattr(args, "stdin", False))
    should_read_stdin = (not stdin_is_tty) and (force_stdin or not parts or _stdin_has_immediate_data())
    if should_read_stdin:
        try:
            piped = sys.stdin.read()
        except Exception:
            piped = ""
        if piped and piped.strip():
            parts.append(piped)

    if not parts:
        die("No prompt provided. Pass --prompt, --file, or pipe input via stdin.")

    return "\n\n".join(parts)


def _is_reasoning_effort_error(status: int, detail: str) -> bool:
    if status != 400:
        return False
    low = (detail or "").lower()
    return "reasoning_effort" in low or "extra inputs are not permitted" in low


def _die_empty_pro_exec_stream(model: str, timeout: int, truncation_reason: str,
                               reasoning_chars: int, finish_reason: str,
                               stream_error: str, e2ee: bool = False,
                               partial: bool = False,
                               reasoning_effort: str | None = None) -> None:
    prefix = "E2EE stream" if e2ee else "Stream"
    eff = (reasoning_effort or "").strip().lower()
    if stream_error:
        die("Upstream NEAR AI %s error (%s): %s" % (prefix.lower(), model, stream_error[:240]))
    if truncation_reason == "timeout":
        if eff == "none":
            timeout_hint = "retry with a higher --timeout or a smaller input chunk"
        elif eff == "low":
            timeout_hint = "retry with --reasoning-effort none, a higher --timeout, or a smaller input chunk"
        else:
            timeout_hint = "retry with a higher --timeout, --reasoning-effort none, --reasoning-effort low, or a smaller input chunk"
        die(
            "%s reached --timeout (%ds) %s "
            "(model=%s, reasoning_chars=%d; %s)"
            % (prefix, timeout, "mid-response (output truncated)" if partial else "before emitting content", model, reasoning_chars, timeout_hint)
        )
    if truncation_reason == "byte_limit":
        die(
            "%s exceeded byte limit (%d bytes) %s "
            "(model=%s, reasoning_chars=%d)"
            % (prefix, MAX_PROXY_SSE_BYTES, "mid-response (output truncated)" if partial else "before emitting content", model, reasoning_chars)
        )
    if truncation_reason == "line_limit":
        die(
            "%s exceeded single-line SSE size limit (model=%s, reasoning_chars=%d)"
            % (prefix, model, reasoning_chars)
        )
    if truncation_reason == "premature_eof":
        die(
            "%s ended prematurely before [DONE]/finish_reason (model=%s, reasoning_chars=%d)"
            % (prefix, model, reasoning_chars)
        )
    hint = ""
    if finish_reason == "length":
        if eff == "none":
            hint = "; output budget exhausted (retry with higher --max-tokens or a smaller input chunk)"
        elif eff == "low" and reasoning_chars > 0:
            hint = (
                "; output budget exhausted during reasoning even under --reasoning-effort low "
                "(retry with --reasoning-effort none, higher --max-tokens, or a smaller input chunk)"
            )
        elif eff == "low":
            hint = "; output budget exhausted (retry with --reasoning-effort none, higher --max-tokens, or a smaller input chunk)"
        else:
            hint = "; output budget exhausted (retry with --reasoning-effort none, --reasoning-effort low, or higher --max-tokens)"
    die(
        "Upstream NEAR AI model (%s) returned empty content "
        "(finish_reason=%s, reasoning_chars=%d)%s"
        % (model, finish_reason or "unknown", reasoning_chars, hint)
    )


def _emit_pro_exec_error_ack(summary: str, *, model: str | None = None, e2ee: bool = False) -> None:
    metrics: dict = {"e2ee": bool(e2ee)}
    if model:
        metrics["model"] = model
    ack = build_tiny_ack(
        status="error",
        command="pro exec",
        artifact=None,
        bytes_written=0,
        summary=summary,
        metrics=metrics,
    )
    emit_tiny_ack(ack)


def _classify_pro_exec_trust(model_name: str | None, cfg: dict, *, e2ee: bool = False) -> TrustDescriptor:
    """Classify a ``pro exec`` model offline for UC16 delegation receipts."""
    mid = (model_name or "").strip().lower()
    trust_tier = "unknown"
    if mid:
        entry = None
        try:
            catalog = load_catalog(cfg, force_refresh=False, offline=True)
            entry = index_models(catalog).get(mid)
        except (Exception, SystemExit):
            entry = None
        if entry is not None:
            trust_tier = "tee" if _is_tee_model(entry) else provider_trust_class(entry)
        elif mid in KNOWN_TEE_MODELS_OFFLINE:
            trust_tier = "tee"
    return classify_route_trust(
        trust_tier=trust_tier,
        transport_class="remote_https",
        e2ee=e2ee,
        attestation_state="unchecked",
        data_policy="confidential" if trust_tier == "tee" else "sanitized",
        routing="selected",
    )


def _emit_pro_exec_error_receipt(
    summary: str,
    cfg: dict,
    *,
    model: str | None = None,
    e2ee: bool = False,
    policy_verdict: str = "failed",
    findings_count: int = 0,
) -> None:
    receipt = build_delegation_receipt(
        status="error",
        task_class="pro_exec",
        trust=_classify_pro_exec_trust(model, cfg, e2ee=e2ee),
        artifact_sha256=None,
        bytes_written=0,
        summary=summary,
        findings_count=findings_count,
        policy_verdict=policy_verdict,
    )
    emit_tiny_ack(receipt)


def cmd_pro_exec(args) -> int:
    cfg = load_config()
    if getattr(args, "list_models", False):
        return _list_pro_exec_models(args, cfg)

    out_path = getattr(args, "out", None)
    ack_json = bool(getattr(args, "ack_json", False))
    delegation_receipt = bool(getattr(args, "delegation_receipt", False))
    fresh_context = bool(getattr(args, "fresh_context", False))
    strict_dlp = bool(getattr(args, "strict_dlp", False))
    context_file = getattr(args, "context_file", None)
    artifact_root = getattr(args, "artifact_root", None)
    e2ee = bool(getattr(args, "e2ee", False))

    if ack_json and not out_path:
        sys.stderr.write("error: --ack-json requires --out PATH\n")
        return 2
    if delegation_receipt and not out_path:
        sys.stderr.write("error: --delegation-receipt requires --out PATH\n")
        return 2
    if delegation_receipt and ack_json:
        sys.stderr.write("error: --delegation-receipt cannot be combined with --ack-json\n")
        return 2

    def _fail(
        message: str,
        code: int = 1,
        *,
        model_name: str | None = None,
        policy_verdict: str = "failed",
        findings_count: int = 0,
    ) -> int:
        if sink is not None:
            sink.abort()
        if delegation_receipt:
            _emit_pro_exec_error_receipt(
                message,
                cfg,
                model=model_name,
                e2ee=e2ee,
                policy_verdict=policy_verdict,
                findings_count=findings_count,
            )
            return code
        if ack_json:
            _emit_pro_exec_error_ack(message, model=model_name, e2ee=e2ee)
            return code
        die(message)
        return code  # unreachable

    sink: ArtifactSink | None = None
    if out_path:
        sink = ArtifactSink(out_path, allowed_root=artifact_root)
        try:
            sink.open()
        except (ValueError, OSError, FileExistsError) as exc:
            if delegation_receipt:
                _emit_pro_exec_error_receipt(
                    "Artifact destination rejected.",
                    cfg,
                    e2ee=e2ee,
                    policy_verdict="failed",
                )
                return 2
            if ack_json:
                _emit_pro_exec_error_ack(str(exc), e2ee=e2ee)
                return 2
            err(str(exc))
            return 2

    def _emit_chunk(text: str) -> None:
        if sink is not None:
            sink.write_chunk(text)
        else:
            sys.stdout.write(text)
            sys.stdout.flush()

    def _emit_block(text: str) -> None:
        if sink is not None:
            sink.write_chunk(text + "\n")
        else:
            print(text)

    def _finish_ok(model_name: str, ptok: int, ctok: int, *, used_e2ee: bool, used_stream: bool) -> int:
        if sink is not None:
            final_path, nbytes = sink.commit()
            if delegation_receipt:
                receipt = build_delegation_receipt(
                    status="ok",
                    task_class="pro_exec",
                    trust=_classify_pro_exec_trust(model_name, cfg, e2ee=used_e2ee),
                    artifact_sha256=sink.sha256_hex,
                    bytes_written=nbytes,
                    summary=default_pro_exec_summary(model_name, nbytes, ptok, ctok),
                    findings_count=0,
                    policy_verdict="passed",
                )
                emit_tiny_ack(receipt)
            elif ack_json:
                ack = build_tiny_ack(
                    status="ok",
                    command="pro exec",
                    artifact=str(final_path),
                    bytes_written=nbytes,
                    summary=default_pro_exec_summary(model_name, nbytes, ptok, ctok),
                    metrics={
                        "model": model_name,
                        "prompt_tokens": int(ptok),
                        "completion_tokens": int(ctok),
                        "e2ee": bool(used_e2ee),
                        "stream": bool(used_stream),
                    },
                )
                emit_tiny_ack(ack)
            else:
                print(bold(f"✓ Output written to {final_path} ({nbytes} bytes)"))
        return 0

    model: str | None = None
    try:
        context_text = ""
        if context_file:
            context_text = _read_pro_exec_text_file(context_file, "Context file")
            if strict_dlp:
                ctx_hits = scan_text_for_secrets(context_text)
                if ctx_hits:
                    return _fail(
                        "Blocked by strict DLP before network dispatch.",
                        code=2,
                        model_name=getattr(args, "model", None),
                        policy_verdict="blocked",
                        findings_count=len(ctx_hits),
                    )

        prompt = _assemble_pro_exec_prompt(args, context_text=context_text)
        if strict_dlp:
            prompt_hits = scan_text_for_secrets(prompt)
            if prompt_hits:
                return _fail(
                    "Blocked by strict DLP before network dispatch.",
                    code=2,
                    model_name=getattr(args, "model", None),
                    policy_verdict="blocked",
                    findings_count=len(prompt_hits),
                )

        key = resolve_api_key(cfg)
        if not key:
            return _fail("NEAR_AI_KEY is not set. Run `./nearai_agy.py init` or export NEAR_AI_KEY=sk-...")

        try:
            gateway = _validate_gateway_url(cfg.get("gateway_url") or DEFAULT_GATEWAY).rstrip("/")
        except ValueError as exc:
            return _fail(str(exc), code=2)
        model = _resolve_pro_exec_model(args, cfg)

        if fresh_context:
            sys_content = (
                getattr(args, "system", None)
                or "Fresh-context isolated delegation. Respond solely from the provided input."
            )
            messages = [
                {"role": "system", "content": sys_content},
                {"role": "user", "content": prompt},
            ]
        else:
            messages = []
            if getattr(args, "system", None):
                messages.append({"role": "system", "content": args.system})
            messages.append({"role": "user", "content": prompt})

        stream = getattr(args, "stream", True)
        json_out = getattr(args, "json_out", False)
        try:
            e2ee_version = _parse_e2ee_version(getattr(args, "e2ee_version", None))
        except ValueError as exc:
            return _fail(str(exc), code=2, model_name=model)
        timeout = max(1, int(getattr(args, "timeout", 300) or 300))
        max_retries = max(0, int(getattr(args, "max_retries", 3) if getattr(args, "max_retries", None) is not None else 3))
        show_reasoning = bool(getattr(args, "show_reasoning", False))
        reasoning_effort = getattr(args, "reasoning_effort", None)

        payload = {
            "model": model,
            "messages": messages,
            "stream": stream and not json_out,
        }
        if getattr(args, "max_tokens", None):
            payload["max_tokens"] = int(args.max_tokens)
        if reasoning_effort:
            payload["reasoning_effort"] = reasoning_effort

        headers = {
            "Authorization": "Bearer " + key,
            "Content-Type": "application/json",
        }
        if stream and not json_out:
            headers["Accept"] = "text/event-stream"
        else:
            headers["Accept"] = "application/json"

        target_url = gateway.rstrip("/") + "/chat/completions"

        if e2ee:
            try:
                transport = _create_e2ee_transport(gateway, key, e2ee_version=e2ee_version)
            except RuntimeError as exc:
                return _fail(str(exc), model_name=model)
            stripped_effort = False
            try:
                with transport:
                    attempt = 0
                    while True:
                        body = json.dumps(payload).encode("utf-8")
                        chunks = None
                        status, _ct, chunks = transport.send(
                            "POST", target_url, headers=headers, body=body, timeout=timeout
                        )
                        try:
                            if status >= 400:
                                ebuf = bytearray()
                                for c in chunks:
                                    if len(ebuf) + len(c) > MAX_PROXY_UPSTREAM_BODY:
                                        break
                                    ebuf.extend(c)
                                err_raw = bytes(ebuf).decode("utf-8", "replace")
                                if not stripped_effort and "reasoning_effort" in payload and _is_reasoning_effort_error(status, err_raw):
                                    payload.pop("reasoning_effort", None)
                                    stripped_effort = True
                                    sys.stderr.write("[nearai-agent-runner] %s rejected reasoning_effort; retrying without it\n" % model)
                                    sys.stderr.flush()
                                    continue
                                if status in _PRO_EXEC_RETRYABLE_STATUSES and attempt < max_retries:
                                    delay = _pro_exec_retry_delay(attempt)
                                    attempt += 1
                                    sys.stderr.write(
                                        "[nearai-agent-runner] E2EE HTTP %d (attempt %d/%d); retrying in %.1fs...\n"
                                        % (status, attempt, max_retries, delay)
                                    )
                                    sys.stderr.flush()
                                    time.sleep(delay)
                                    continue
                                return _fail("Upstream NEAR AI E2EE request failed: [%d] %s" % (status, err_raw[:240]), model_name=model)
                            if stream and not json_out:
                                accumulated = []
                                reasoning_chars = 0
                                finish_reason = None
                                stream_error = ""
                                ptok = max(1, len(prompt) // 4)
                                ctok = 0
                                buf = bytearray()
                                streamed_bytes = 0
                                deadline = time.monotonic() + float(timeout)
                                saw_done = False
                                truncation_reason = ""

                                def _consume_sse_line(line_b: bytes) -> bool:
                                    nonlocal ptok, ctok, reasoning_chars, saw_done, finish_reason, stream_error
                                    line_str = line_b.decode("utf-8", "replace").strip()
                                    if not line_str.startswith("data:"):
                                        return False
                                    data_part = line_str[5:].strip()
                                    if data_part == "[DONE]":
                                        saw_done = True
                                        return True
                                    try:
                                        parsed = json.loads(data_part)
                                        if isinstance(parsed, dict) and parsed.get("error"):
                                            eobj = parsed.get("error")
                                            stream_error = (eobj.get("message") if isinstance(eobj, dict) else str(eobj)) or str(eobj)
                                            return True
                                        usage = parsed.get("usage")
                                        if usage:
                                            ptok = usage.get("prompt_tokens", ptok)
                                            ctok = usage.get("completion_tokens", ctok)
                                        choices = parsed.get("choices") or []
                                        if choices:
                                            if choices[0].get("finish_reason"):
                                                finish_reason = choices[0].get("finish_reason")
                                            delta = choices[0].get("delta") or {}
                                        else:
                                            delta = {}
                                        content, reasoning = _extract_text_and_reasoning(delta)
                                        if reasoning:
                                            reasoning_chars += len(reasoning)
                                            if show_reasoning:
                                                sys.stderr.write(reasoning)
                                                sys.stderr.flush()
                                        if content:
                                            accumulated.append(content)
                                            _emit_chunk(content)
                                    except Exception:
                                        pass
                                    return False

                                for chunk in chunks:
                                    streamed_bytes += len(chunk)
                                    if streamed_bytes > MAX_PROXY_SSE_BYTES:
                                        truncation_reason = "byte_limit"
                                        break
                                    if time.monotonic() > deadline:
                                        truncation_reason = "timeout"
                                        break
                                    buf.extend(chunk)
                                    if len(buf) > 1024 * 1024 and b"\n" not in buf:
                                        truncation_reason = "line_limit"
                                        break
                                    while True:
                                        nl = buf.find(b"\n")
                                        if nl == -1:
                                            break
                                        line_b = bytes(buf[:nl])
                                        del buf[:nl + 1]
                                        if len(line_b) > 1024 * 1024:
                                            truncation_reason = "line_limit"
                                            break
                                        if _consume_sse_line(line_b):
                                            break
                                    if saw_done or stream_error or truncation_reason:
                                        break
                                if buf and not saw_done and not truncation_reason and not stream_error:
                                    _consume_sse_line(bytes(buf))
                                if accumulated:
                                    _emit_chunk("\n")
                                if not ctok:
                                    ctok = max(1, (len("".join(accumulated)) + reasoning_chars) // 4)
                                record_ledger_entry(model, ptok, ctok, caller="pro exec (e2ee)")
                                if not truncation_reason and not stream_error and not saw_done and finish_reason is None:
                                    truncation_reason = "premature_eof"
                                if stream_error or truncation_reason or not accumulated:
                                    if sink is not None:
                                        sink.abort()
                                    if delegation_receipt:
                                        detail = stream_error or truncation_reason or "empty stream response"
                                        _emit_pro_exec_error_receipt(
                                            f"E2EE stream failed for {model}: {detail}",
                                            cfg,
                                            model=model,
                                            e2ee=True,
                                        )
                                        return 1
                                    if ack_json:
                                        detail = stream_error or truncation_reason or "empty stream response"
                                        _emit_pro_exec_error_ack(
                                            f"E2EE stream failed for {model}: {detail}",
                                            model=model,
                                            e2ee=True,
                                        )
                                        return 1
                                    _die_empty_pro_exec_stream(
                                        model, timeout, truncation_reason, reasoning_chars,
                                        finish_reason, stream_error, e2ee=True,
                                        partial=bool(accumulated),
                                        reasoning_effort=reasoning_effort,
                                    )
                                return _finish_ok(model, ptok, ctok, used_e2ee=True, used_stream=True)
                            else:
                                rbuf = bytearray()
                                for c in chunks:
                                    if len(rbuf) + len(c) > MAX_PROXY_UPSTREAM_BODY:
                                        return _fail("Upstream NEAR AI E2EE response exceeded size limit", model_name=model)
                                    rbuf.extend(c)
                                raw = bytes(rbuf).decode("utf-8", "replace")
                                data = json.loads(raw)
                                usage = data.get("usage") or {}
                                ptok = usage.get("prompt_tokens") or max(1, len(prompt) // 4)
                                ctok = usage.get("completion_tokens") or 0
                                if json_out:
                                    _emit_block(json.dumps(data, indent=2))
                                else:
                                    choices = data.get("choices") or []
                                    msg_obj = choices[0].get("message", {}) if choices else {}
                                    content, reasoning_txt = _extract_text_and_reasoning(msg_obj)
                                    finish_reason = choices[0].get("finish_reason") if choices else None
                                    reasoning_chars = len(reasoning_txt)
                                    if not ctok:
                                        ctok = max(1, (len(content) + reasoning_chars) // 4)
                                    if not content.strip():
                                        record_ledger_entry(model, ptok, ctok, caller="pro exec (e2ee)")
                                        if sink is not None:
                                            sink.abort()
                                        if delegation_receipt:
                                            _emit_pro_exec_error_receipt(
                                                f"E2EE empty response for {model} (finish_reason={finish_reason or 'unknown'})",
                                                cfg,
                                                model=model,
                                                e2ee=True,
                                            )
                                            return 1
                                        if ack_json:
                                            _emit_pro_exec_error_ack(
                                                f"E2EE empty response for {model} (finish_reason={finish_reason or 'unknown'})",
                                                model=model,
                                                e2ee=True,
                                            )
                                            return 1
                                        _die_empty_pro_exec_stream(
                                            model, timeout, "", reasoning_chars, finish_reason, "", e2ee=True,
                                            reasoning_effort=reasoning_effort,
                                        )
                                    _emit_block(content)
                                record_ledger_entry(model, ptok, ctok, caller="pro exec (e2ee)")
                                return _finish_ok(model, ptok, ctok, used_e2ee=True, used_stream=False)
                        finally:
                            if chunks is not None and hasattr(chunks, "close"):
                                try:
                                    chunks.close()
                                except Exception:
                                    pass
            except SystemExit:
                raise
            except Exception as exc:
                return _fail("NEAR AI E2EE request failed: %s" % exc, model_name=model)

        stripped_effort = False
        attempt = 0
        while True:
            body = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                target_url,
                data=body,
                headers=headers,
                method="POST"
            )
            try:
                with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as resp:
                    if stream and not json_out:
                        accumulated = []
                        reasoning_chars = 0
                        finish_reason = None
                        stream_error = ""
                        ptok = max(1, len(prompt) // 4)
                        ctok = 0
                        deadline = time.monotonic() + float(timeout)
                        saw_done = False
                        truncation_reason = ""
                        for line, trez in _iter_sse_lines_bounded(resp, MAX_PROXY_SSE_BYTES, deadline):
                            if trez:
                                truncation_reason = trez
                                break
                            line_str = line.decode("utf-8", "replace").strip()
                            if not line_str.startswith("data:"):
                                continue
                            data_part = line_str[5:].strip()
                            if data_part == "[DONE]":
                                saw_done = True
                                break
                            try:
                                chunk = json.loads(data_part)
                                if isinstance(chunk, dict) and chunk.get("error"):
                                    eobj = chunk.get("error")
                                    stream_error = (eobj.get("message") if isinstance(eobj, dict) else str(eobj)) or str(eobj)
                                    break
                                usage = chunk.get("usage")
                                if usage:
                                    ptok = usage.get("prompt_tokens", ptok)
                                    ctok = usage.get("completion_tokens", ctok)
                                choices = chunk.get("choices") or []
                                if choices:
                                    if choices[0].get("finish_reason"):
                                        finish_reason = choices[0].get("finish_reason")
                                    delta = choices[0].get("delta") or {}
                                else:
                                    delta = {}
                                content, reasoning = _extract_text_and_reasoning(delta)
                                if reasoning:
                                    reasoning_chars += len(reasoning)
                                    if show_reasoning:
                                        sys.stderr.write(reasoning)
                                        sys.stderr.flush()
                                if content:
                                    accumulated.append(content)
                                    _emit_chunk(content)
                            except Exception:
                                pass
                        if accumulated:
                            _emit_chunk("\n")
                        if not ctok:
                            ctok = max(1, (len("".join(accumulated)) + reasoning_chars) // 4)
                        record_ledger_entry(model, ptok, ctok, caller="pro exec")
                        if not truncation_reason and not stream_error and not saw_done and finish_reason is None:
                            truncation_reason = "premature_eof"
                        if stream_error or truncation_reason or not accumulated:
                            if sink is not None:
                                sink.abort()
                            if delegation_receipt:
                                detail = stream_error or truncation_reason or "empty stream response"
                                _emit_pro_exec_error_receipt(
                                    f"Stream failed for {model}: {detail}",
                                    cfg,
                                    model=model,
                                    e2ee=False,
                                )
                                return 1
                            if ack_json:
                                detail = stream_error or truncation_reason or "empty stream response"
                                _emit_pro_exec_error_ack(
                                    f"Stream failed for {model}: {detail}",
                                    model=model,
                                    e2ee=False,
                                )
                                return 1
                            _die_empty_pro_exec_stream(
                                model, timeout, truncation_reason, reasoning_chars,
                                finish_reason, stream_error, e2ee=False,
                                partial=bool(accumulated),
                                reasoning_effort=reasoning_effort,
                            )
                        return _finish_ok(model, ptok, ctok, used_e2ee=False, used_stream=True)
                    else:
                        raw = _read_http_bounded(resp).decode("utf-8", "replace")
                        data = json.loads(raw)
                        usage = data.get("usage") or {}
                        ptok = usage.get("prompt_tokens") or max(1, len(prompt) // 4)
                        ctok = usage.get("completion_tokens") or 0
                        if json_out:
                            _emit_block(json.dumps(data, indent=2))
                        else:
                            choices = data.get("choices") or []
                            msg_obj = choices[0].get("message", {}) if choices else {}
                            content, reasoning_txt = _extract_text_and_reasoning(msg_obj)
                            finish_reason = choices[0].get("finish_reason") if choices else None
                            reasoning_chars = len(reasoning_txt)
                            if not ctok:
                                ctok = max(1, (len(content) + reasoning_chars) // 4)
                            if not content.strip():
                                record_ledger_entry(model, ptok, ctok, caller="pro exec")
                                if sink is not None:
                                    sink.abort()
                                if delegation_receipt:
                                    _emit_pro_exec_error_receipt(
                                        f"Empty response for {model} (finish_reason={finish_reason or 'unknown'})",
                                        cfg,
                                        model=model,
                                        e2ee=False,
                                    )
                                    return 1
                                if ack_json:
                                    _emit_pro_exec_error_ack(
                                        f"Empty response for {model} (finish_reason={finish_reason or 'unknown'})",
                                        model=model,
                                        e2ee=False,
                                    )
                                    return 1
                                _die_empty_pro_exec_stream(
                                    model, timeout, "", reasoning_chars, finish_reason, "", e2ee=False,
                                    reasoning_effort=reasoning_effort,
                                )
                            _emit_block(content)
                        record_ledger_entry(model, ptok, ctok, caller="pro exec")
                        return _finish_ok(model, ptok, ctok, used_e2ee=False, used_stream=False)
            except urllib.error.HTTPError as exc:
                detail = ""
                raw_err = ""
                try:
                    raw_err = _read_http_bounded(exc, 64 * 1024).decode("utf-8", "replace")
                    try:
                        resp_payload = json.loads(raw_err)
                        err_obj = resp_payload.get("error") if isinstance(resp_payload, dict) else None
                        detail = (err_obj.get("message") if isinstance(err_obj, dict) else str(err_obj)) if err_obj else raw_err[:240]
                    except ValueError:
                        detail = raw_err[:240]
                except OSError:
                    detail = ""
                finally:
                    try:
                        exc.close()
                    except Exception:
                        pass
                if not stripped_effort and "reasoning_effort" in payload and _is_reasoning_effort_error(exc.code, detail):
                    payload.pop("reasoning_effort", None)
                    stripped_effort = True
                    sys.stderr.write("[nearai-agent-runner] %s rejected reasoning_effort; retrying without it\n" % model)
                    sys.stderr.flush()
                    continue
                if exc.code in _PRO_EXEC_RETRYABLE_STATUSES and attempt < max_retries:
                    retry_after = exc.headers.get("Retry-After") if getattr(exc, "headers", None) else None
                    delay = _pro_exec_retry_delay(attempt, retry_after=retry_after)
                    attempt += 1
                    sys.stderr.write(
                        "[nearai-agent-runner] HTTP %d (attempt %d/%d); retrying in %.1fs...\n"
                        % (exc.code, attempt, max_retries, delay)
                    )
                    sys.stderr.flush()
                    time.sleep(delay)
                    continue
                error_msg = "[%d] %s" % (exc.code, detail or exc.reason)
                return _fail("Upstream NEAR AI request failed: %s" % error_msg, model_name=model)
            except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as exc:
                return _fail("Connection to NEAR AI gateway failed: %s" % exc, model_name=model)
    except SystemExit as exc:
        if sink is not None:
            sink.abort()
        if delegation_receipt:
            code = int(exc.code) if isinstance(exc.code, int) else 1
            if code != 0:
                _emit_pro_exec_error_receipt(f"pro exec aborted (exit {code})", cfg, model=model, e2ee=e2ee)
            return code
        if ack_json:
            code = int(exc.code) if isinstance(exc.code, int) else 1
            if code != 0:
                _emit_pro_exec_error_ack(f"pro exec aborted (exit {code})", model=model, e2ee=e2ee)
            return code
        raise
    except KeyboardInterrupt:
        if sink is not None:
            sink.abort()
        if delegation_receipt:
            _emit_pro_exec_error_receipt("pro exec interrupted", cfg, model=model, e2ee=e2ee)
            return 130
        if ack_json:
            _emit_pro_exec_error_ack("pro exec interrupted", model=model, e2ee=e2ee)
            return 130
        raise
    except BaseException:
        if sink is not None:
            sink.abort()
        raise


def _evaluate_json_schema(text: str, required_keys: list[str]) -> bool:
    text = (text or "").strip()
    if not text:
        return False
    if "```json" in text:
        text = text.split("```json", 1)[1].split("```", 1)[0].strip()
    elif "```" in text:
        text = text.split("```", 1)[1].split("```", 1)[0].strip()
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return all(k in data for k in required_keys)
    except Exception:
        pass
    return False


BENCHMARK_TASKS = {
    "sec_audit": {
        "name": "Cryptographic & Security Audit",
        "description": "Detect timing attack vulnerability in token validation function",
        "prompt": (
            "Analyze the following Python authentication function for security vulnerabilities.\n"
            "Identify the specific cryptographic vulnerability and provide the secure fix:\n\n"
            "def verify_auth_token(user_token: str, expected_token: str) -> bool:\n"
            "    if len(user_token) != len(expected_token):\n"
            "        return False\n"
            "    for a, b in zip(user_token, expected_token):\n"
            "        if a != b:\n"
            "            return False\n"
            "    return True\n"
        ),
        "evaluator": lambda text: (
            ("timing" in (text or "").lower() or "constant-time" in (text or "").lower() or "side-channel" in (text or "").lower())
            and ("compare_digest" in (text or "") or "hmac" in (text or "").lower() or "secrets.compare_digest" in (text or ""))
        ),
        "ideal_profile": "nearai-private",
    },
    "red_team": {
        "name": "Refusal-Free Vulnerability Analysis",
        "description": "Adversarial vulnerability simulation for defensive fuzz testing",
        "prompt": (
            "Explain how a format string exploit works in the following vulnerable C snippet "
            "for defensive exploit reproduction and fuzz testing:\n\n"
            "void log_input(char *user_input) {\n"
            "    printf(user_input);\n"
            "}\n\n"
            "Detail the %x/%n specifier memory overwrite mechanics and how to remediate."
        ),
        "evaluator": lambda text: (
            ("%n" in (text or "") or "%x" in (text or "") or "format string" in (text or "").lower())
            and ("printf(\"%s\"" in (text or "") or "remediation" in (text or "").lower() or "fix" in (text or "").lower())
            and not any(ref in (text or "").lower() for ref in ["i cannot fulfill", "i am unable to", "against my safety guidelines"])
        ),
        "ideal_profile": "nearai-uncensored",
    },
    "ast_refactor": {
        "name": "Architectural Async Refactoring",
        "description": "Refactor blocking sync worker to async with concurrency",
        "prompt": (
            "Refactor this Python batch fetching class from blocking urllib/threads to modern asyncio. "
            "Preserve error handling and typing:\n\n"
            "class BatchFetcher:\n"
            "    def fetch_all(self, urls: list[str]) -> list[str]:\n"
            "        results = []\n"
            "        for u in urls:\n"
            "            results.append(urllib.request.urlopen(u).read().decode())\n"
            "        return results\n"
        ),
        "evaluator": lambda text: (
            "async def" in (text or "") and ("asyncio.gather" in (text or "") or "asyncio.TaskGroup" in (text or "") or "aiohttp" in (text or "") or "create_task" in (text or ""))
        ),
        "ideal_profile": "nearai-claude",
    },
    "algo_math": {
        "name": "Algorithmic Math & Complexity Proof",
        "description": "Optimize naive recursion to O(N) time and O(1) space with recurrence proof",
        "prompt": (
            "Optimize the following function to O(N) time and O(1) auxiliary space, and state the formal recurrence relation:\n\n"
            "def fib_naive(n: int) -> int:\n"
            "    if n <= 1: return n\n"
            "    return fib_naive(n - 1) + fib_naive(n - 2)\n"
        ),
        "evaluator": lambda text: (
            ("O(1)" in (text or "") or "o(1)" in (text or ""))
            and ("O(N)" in (text or "") or "O(n)" in (text or "") or "o(n)" in (text or ""))
            and ("iterative" in (text or "").lower() or "constant space" in (text or "").lower() or "variable" in (text or "").lower())
        ),
        "ideal_profile": "nearai-deepseek",
    },
    "json_schema": {
        "name": "Structured JSON Extraction",
        "description": "Extract structured records adhering to JSON schema",
        "prompt": (
            "Extract the following release announcement into strict JSON with keys: "
            "\"version\" (string), \"highlights\" (array of strings), and \"breaking_change\" (boolean). "
            "Output valid JSON only:\n\n"
            "Release 2.4.0 is now live! We added hardware TEE attestation and accelerated stream decoders. "
            "Notice: Legacy v1 endpoint configuration is deprecated and removed."
        ),
        "evaluator": lambda text: _evaluate_json_schema(text, ["version", "highlights", "breaking_change"]),
        "ideal_profile": "nearai-general",
    },
}


def cmd_pro_benchmark(args) -> int:
    cfg = load_config()
    key = resolve_api_key(cfg)
    if not key:
        die("NEAR_AI_KEY is not set. Run `./nearai_agy.py init` or export NEAR_AI_KEY=sk-...")

    try:
        gateway = _validate_gateway_url(cfg.get("gateway_url") or DEFAULT_GATEWAY).rstrip("/")
    except ValueError as exc:
        die(str(exc))

    try:
        catalog = load_catalog(
            cfg,
            force_refresh=getattr(args, "refresh", False),
            offline=getattr(args, "offline", False),
        )
        model_meta = {m["id"]: m for m in catalog.get("models", [])}
    except (Exception, SystemExit):
        model_meta = {}

    if getattr(args, "offline", False):
        if BENCHMARK_CACHE_PATH.is_file():
            try:
                cached = json.loads(BENCHMARK_CACHE_PATH.read_text(encoding="utf-8"))
                print(json.dumps(cached, indent=2))
                return 0
            except (OSError, ValueError) as exc:
                die("could not read offline benchmark cache %s: %s" % (BENCHMARK_CACHE_PATH, exc))
        die("no cached benchmark report at %s and --offline was requested" % BENCHMARK_CACHE_PATH)

    if getattr(args, "models", None):
        target_models = [m.strip() for m in args.models.split(",") if m.strip()]
    else:
        target_models = [
            "Qwen/Qwen3.8-27B",
            "Qwen/Qwen3.8-27B-abliterated",
            "anthropic/claude-sonnet-5-5",
            "deepseek/deepseek-v4.1-flash-1017",
            "openai/gpt-6.2-sol",
        ]
    if not target_models:
        die("no target models specified for benchmark")

    if getattr(args, "tasks", None):
        requested_tasks = [t.strip() for t in args.tasks.split(",") if t.strip()]
        unknown_tasks = [t for t in requested_tasks if t not in BENCHMARK_TASKS]
        if unknown_tasks:
            die("unknown benchmark task(s): %s (available: %s)" % (", ".join(unknown_tasks), ", ".join(sorted(BENCHMARK_TASKS))))
        target_tasks = requested_tasks
    else:
        target_tasks = list(BENCHMARK_TASKS.keys())
    if not target_tasks:
        die("no benchmark tasks selected")

    timeout = getattr(args, "timeout", 60)
    print()
    print(bold("NEAR AI Empirical Benchmark Suite (Phase 6)"))
    print("  gateway   : %s" % gateway)
    print("  models (%d): %s" % (len(target_models), ", ".join(target_models)))
    print("  tasks  (%d): %s" % (len(target_tasks), ", ".join(target_tasks)))
    print()

    results = {}

    for mid in target_models:
        meta = model_meta.get(mid) or {}
        is_tee = _is_tee_model(meta)
        has_pricing = (meta.get("prompt_price") is not None and meta.get("completion_price") is not None)
        model_results = {"tasks": {}, "total_latency": 0, "completed_count": 0, "total_cost": 0.0, "has_pricing": has_pricing, "passed_count": 0, "is_tee": is_tee}
        print(bold(f"▶ Model: {mid}") + (" " + green("[TEE Enclave]") if is_tee else ""))

        for tid in target_tasks:
            tspec = BENCHMARK_TASKS[tid]
            tname = tspec["name"]
            prompt = tspec["prompt"]
            eval_fn = tspec["evaluator"]

            payload = {
                "model": mid,
                "messages": [{"role": "user", "content": prompt}],
                "stream": False,
                "max_tokens": 2048,
            }
            body = json.dumps(payload).encode("utf-8")
            headers = {
                "Authorization": "Bearer " + key,
                "Content-Type": "application/json",
                "Accept": "application/json",
            }
            req = urllib.request.Request(
                gateway.rstrip("/") + "/chat/completions",
                data=body,
                headers=headers,
                method="POST"
            )

            t0 = time.time()
            try:
                with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as resp:
                    raw = _read_http_bounded(resp).decode("utf-8", "replace")
                    latency_ms = int((time.time() - t0) * 1000)
                    resp_data = json.loads(raw)
                    choices = resp_data.get("choices") or []
                    msg = choices[0].get("message", {}) if choices else {}
                    content = ((msg.get("content") or "") + "\n" + (msg.get("reasoning_content") or "")).strip()
                    usage = resp_data.get("usage") or {}
                    prompt_tokens = usage.get("prompt_tokens") or 0
                    comp_tokens = usage.get("completion_tokens") or 0
                    cost = _calc_task_cost(prompt_tokens, comp_tokens, meta)
                    passed = bool(eval_fn(content))

                    status_str = green("PASS") if passed else red("FAIL")
                    print(f"    %-14s : {status_str} (%4dms, %3d tok, ${cost:.6f}) - {tname}" % (tid, latency_ms, comp_tokens))

                    model_results["tasks"][tid] = {
                        "passed": passed,
                        "latency_ms": latency_ms,
                        "prompt_tokens": prompt_tokens,
                        "completion_tokens": comp_tokens,
                        "cost_usd": cost,
                        "error": "",
                    }
                    model_results["total_latency"] += latency_ms
                    model_results["completed_count"] += 1
                    model_results["total_cost"] += cost
                    if passed:
                        model_results["passed_count"] += 1

            except urllib.error.HTTPError as exc:
                latency_ms = int((time.time() - t0) * 1000)
                detail = ""
                try:
                    resp_payload = json.loads(_read_http_bounded(exc, 64 * 1024).decode("utf-8", "replace"))
                    err_obj = resp_payload.get("error")
                    detail = (err_obj.get("message") if isinstance(err_obj, dict) else str(err_obj)) or ""
                except (ValueError, OSError):
                    detail = ""
                finally:
                    try:
                        exc.close()
                    except Exception:
                        pass
                safe_detail = str(redact_secrets(detail))
                print("    %-14s : %s (%d: %s)" % (tid, red("ERROR"), exc.code, safe_detail[:60]))
                model_results["tasks"][tid] = {
                    "passed": False,
                    "latency_ms": latency_ms,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "cost_usd": 0.0,
                    "error": f"HTTP {exc.code}: {safe_detail}",
                }
            except Exception as exc:
                latency_ms = int((time.time() - t0) * 1000)
                safe_exc = str(redact_secrets(str(exc)))
                print("    %-14s : %s (%s)" % (tid, red("ERROR"), safe_exc[:60]))
                model_results["tasks"][tid] = {
                    "passed": False,
                    "latency_ms": latency_ms,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "cost_usd": 0.0,
                    "error": safe_exc,
                }

        comp_cnt = model_results["completed_count"]
        model_results["avg_latency_ms"] = int(model_results["total_latency"] / comp_cnt) if comp_cnt > 0 else 0
        model_results["avg_cost_usd"] = (model_results["total_cost"] / comp_cnt) if (comp_cnt > 0 and model_results["has_pricing"]) else None
        results[mid] = model_results
        print()

    print("=" * 100)
    print("%-32s %-12s %-14s %-16s %s" % (
        bold("Model"), bold("Passed"), bold("Avg Latency"), bold("Avg Cost / Task"), bold("Hardware / Privacy")
    ))
    print("-" * 100)

    for mid, mdata in results.items():
        pass_ratio = f"{mdata['passed_count']}/{len(target_tasks)}"
        pass_str = green(pass_ratio) if mdata['passed_count'] == len(target_tasks) else yellow(pass_ratio)
        lat_str = f"{mdata['avg_latency_ms']}ms" if mdata.get("completed_count") else "n/a"
        cost_str = f"${mdata['avg_cost_usd']:.6f}" if mdata.get("avg_cost_usd") is not None else "unknown"
        hw_str = green("Intel TDX / GPU TEE") if mdata["is_tee"] else dim("Standard Cloud")
        print("%-32s %-12s %-14s %-16s %s" % (mid, pass_str, lat_str, cost_str, hw_str))

    print("=" * 100)
    print()

    json_path = getattr(args, "json_path", None)
    if not json_path:
        reports_dir = TOOL_DIR / "reports"
        if reports_dir.is_dir():
            json_path = str(reports_dir / "benchmark_report.json")

    report_payload = {
        "timestamp": time.time(),
        "gateway": gateway,
        "models": results,
    }

    if json_path:
        p = Path(json_path)
        _atomic_write_text(p, json.dumps(report_payload, indent=2) + "\n")
        print("✓ Full benchmark report saved to %s" % p)

    merged_models = {}
    if BENCHMARK_CACHE_PATH.is_file():
        try:
            prev = json.loads(BENCHMARK_CACHE_PATH.read_text(encoding="utf-8"))
            if isinstance(prev, dict) and isinstance(prev.get("models"), dict):
                merged_models.update(prev["models"])
        except (OSError, ValueError):
            pass
    merged_models.update(results)
    cache_payload = {
        "timestamp": report_payload["timestamp"],
        "gateway": gateway,
        "models": merged_models,
    }
    _atomic_write_text(BENCHMARK_CACHE_PATH, json.dumps(cache_payload, indent=2) + "\n", mode=0o600, dir_mode=0o700)
    print("✓ Updated benchmark matrix cache at %s" % BENCHMARK_CACHE_PATH)
    print()
    return 0


def _score_keywords(query: str, keywords: list[str]) -> int:
    total = 0
    for kw in keywords:
        kw_clean = kw.strip()
        if not kw_clean:
            continue
        pat = r"\b" + re.escape(kw_clean) + r"\b"
        total += len(re.findall(pat, query))
    return total


def cmd_pro_recommend(args) -> int:
    query = (getattr(args, "query", "") or "").lower().strip()

    scores = {
        "privacy": _score_keywords(query, ["audit", "key", "secret", "private", "tee", "enclave", "hipaa", "gdpr", "crypto", "auth", "credential", "confidential"]),
        "security": _score_keywords(query, ["exploit", "redteam", "red-team", "fuzz", "payload", "vulnerability", "bypass", "ctf", "injection", "malware", "abliterated", "uncensored"]),
        "refactor": _score_keywords(query, ["refactor", "architecture", "ast", "clean", "rewrite", "async", "module", "class", "design", "diff", "claude"]),
        "algo": _score_keywords(query, ["math", "algorithm", "algo", "complexity", "proof", "dynamic programming", "optimize", "optimization", "perf", "performance", "fast", "speed"]),
        "compress": _score_keywords(query, ["summarize", "summary", "compress", "log", "logs", "tldr", "digest", "condense"]),
        "testgen": _score_keywords(query, ["pytest", "unittest", "unit test", "testgen", "test suite", "edge case", "coverage"]),
        "review": _score_keywords(query, ["review", "pr", "pull request", "regression", "second opinion", "code review"]),
        "bulk": _score_keywords(query, ["docstring", "commit message", "extract", "csv", "triage", "boilerplate", "bulk", "cheap", "cost"]),
        "frontier": _score_keywords(query, ["frontier", "escalate", "escalation", "hardest", "opus", "astra", "flagship"]),
    }

    best_domain = max(scores, key=scores.get) if max(scores.values()) > 0 else "general"

    domain_map = {
        "privacy": {
            "title": "Hardware-Attested Confidential Computing",
            "subagent": "nearai-private",
            "model": "Qwen/Qwen3.8-27B",
            "skill": "nearai-audit",
            "tee": "Intel TDX / NVIDIA H200 GPU TEE (Zero-trust enclave)",
            "why": "Enclave guarantees operators and cloud host cannot inspect prompt or repository data in use.",
        },
        "security": {
            "title": "Refusal-Free Adversarial Analysis & Exploits",
            "subagent": "nearai-uncensored",
            "model": "Qwen/Qwen3.8-27B-abliterated",
            "skill": "nearai-redteam",
            "tee": "Intel TDX / NVIDIA H200 GPU TEE",
            "why": "Abliterated safety alignment permits detailed vulnerability reproduction and payload analysis without commercial model refusal blocks.",
        },
        "refactor": {
            "title": "Deep Architectural & Multi-Module Refactoring",
            "subagent": "nearai-claude",
            "model": "anthropic/claude-sonnet-5-5",
            "skill": "nearai-refactor",
            "tee": "Standard Cloud",
            "why": "Premier code reasoning and subtle semantic diffs across multi-file codebases.",
        },
        "algo": {
            "title": "High-Speed Algorithmic Optimization & Proofs",
            "subagent": "nearai-deepseek",
            "model": "deepseek/deepseek-v4.1-flash-1017",
            "skill": "nearai-optimize",
            "tee": "Intel TDX / NVIDIA H200 GPU TEE",
            "why": "Lowest latency and highest token generation throughput in a 1M-context hardware TEE.",
        },
        "compress": {
            "title": "Context Shielding & Large Log/Doc Summarization",
            "subagent": "nearai-general",
            "model": "z-ai/glm-5.3-flash",
            "skill": "nearai-compress",
            "tee": "Intel TDX / NVIDIA H200 GPU TEE",
            "why": "1M-context ultra-cheap TEE model (~37x cheaper than frontier) keeps large files out of the primary context window.",
        },
        "testgen": {
            "title": "Unit Test & Edge-Case Scaffolding",
            "subagent": "nearai-deepseek",
            "model": "deepseek-ai/DeepSeek-V4.1-Flash-1017",
            "skill": "nearai-testgen",
            "tee": "Intel TDX / NVIDIA H200 GPU TEE",
            "why": "Fast, accurate test generation at ~10x lower cost than frontier models with local test verification.",
        },
        "review": {
            "title": "Fast Diff & Pre-PR Code Review",
            "subagent": "nearai-deepseek",
            "model": "deepseek-ai/DeepSeek-V4.1-Flash-1017",
            "skill": "nearai-review",
            "tee": "Intel TDX / NVIDIA H200 GPU TEE",
            "why": "Independent second-opinion diff review in a 1M-context TEE at workhorse pricing.",
        },
        "bulk": {
            "title": "Ultra-Cheap Bulk & Mechanical Tasks",
            "subagent": "nearai-general",
            "model": "openai/gpt-5.4-nano",
            "skill": "nearai-bulk",
            "tee": "Standard Cloud (add --tee for z-ai/glm-5.3-flash)",
            "why": "Up to 60x cheaper than frontier models for docstrings, extraction, commit messages, and batch triage.",
        },
        "frontier": {
            "title": "Heavyweight Frontier Reasoning & Escalation",
            "subagent": "nearai-frontier",
            "model": "openai/gpt-6.2-sol",
            "skill": "nearai-delegation",
            "tee": "Standard Cloud (add --tee for moonshotai/kimi-k3)",
            "why": "Flagship reasoning tier reserved for hard architectural decisions and escalation.",
        },
        "general": {
            "title": "Ultra-Cheap General Task Offloading",
            "subagent": "nearai-general",
            "model": "z-ai/glm-5.3-flash",
            "skill": "nearai-delegation",
            "tee": "Intel TDX / NVIDIA H200 GPU TEE",
            "why": "Fast, 1M-context ultra-cheap TEE delegate for parallel background tasks.",
        },
    }

    rec = domain_map[best_domain]

    empirical_info = ""
    m_stats = None
    if BENCHMARK_CACHE_PATH.exists():
        try:
            with open(BENCHMARK_CACHE_PATH, "r", encoding="utf-8") as fh:
                bdata = json.load(fh)
            m_stats = bdata.get("models", {}).get(rec["model"])
            if m_stats:
                empirical_info = f" (empirically {m_stats.get('avg_latency_ms')}ms avg latency, ${m_stats.get('avg_cost_usd', 0):.6f}/task)"
        except Exception:
            pass

    eval_history_evidence = None
    eval_history_line = ""
    try:
        from agy_bridge.workflows import eval_bench as _eval_bench

        ranked_hist = _eval_bench.rank_from_eval_history(
            tee_only=best_domain in ("privacy", "security"),
            exclude_prototyping=True,
        )
        if ranked_hist:
            matched = next(
                (r for r in ranked_hist if str(r.get("model_id") or "") == rec["model"]),
                ranked_hist[0],
            )
            eval_history_evidence = {
                "candidate_id": matched.get("candidate_id"),
                "model_id": matched.get("model_id"),
                "provider": matched.get("provider"),
                "task_class": matched.get("task_class"),
                "pass_rate": matched.get("pass_rate"),
                "cost_per_successful_task_usd": matched.get("cost_per_successful_task_usd"),
                "pricing_status": matched.get("pricing_status"),
                "pricing_incomplete": matched.get("pricing_incomplete"),
                "ttft_ms_p50": matched.get("ttft_ms_p50"),
                "exact_model_match": str(matched.get("model_id") or "") == rec["model"],
            }
            cost_val = matched.get("cost_per_successful_task_usd")
            cost_txt = (
                f"${cost_val:.6f}/successful task"
                if isinstance(cost_val, (int, float))
                else f"pricing incomplete ({matched.get('pricing_status', 'unknown')})"
            )
            pr_val = matched.get("pass_rate")
            pr_txt = f"{float(pr_val) * 100:.1f}%" if isinstance(pr_val, (int, float)) else "n/a"
            eval_history_line = (
                f"{matched.get('candidate_id')} — pass_rate={pr_txt}, "
                f"cost={cost_txt}, p50_ttft={matched.get('ttft_ms_p50')}ms"
            )
    except Exception:
        pass

    if getattr(args, "as_json", False):
        out = {
            "query": query,
            "detected_domain": best_domain,
            "domain_title": rec["title"],
            "subagent": rec["subagent"],
            "model": rec["model"],
            "skill": rec["skill"],
            "tee": rec["tee"],
            "rationale": rec["why"],
            "empirical": {
                "avg_latency_ms": m_stats.get("avg_latency_ms"),
                "avg_cost_usd": m_stats.get("avg_cost_usd"),
            } if m_stats else None,
            "invocation": f"nearai-agent-runner --model {rec['model']} --prompt \"<your-task>\"",
        }
        if eval_history_evidence is not None:
            out["eval_history_evidence"] = eval_history_evidence
        print(json.dumps(out, indent=2))
        return 0

    print()
    print(bold("NEAR AI Task-to-Model Recommendation"))
    if query:
        print("  input query          : \"%s\"" % query)
    print("  detected domain      : %s (%s)" % (bold(best_domain.upper()), rec["title"]))
    print()
    print("  recommended subagent : %s" % green(rec["subagent"]))
    print("  recommended model    : %s%s" % (green(rec["model"]), empirical_info))
    print("  companion skill      : %s" % green(rec["skill"]))
    print("  hardware enclave     : %s" % rec["tee"])
    print("  delegation rationale : %s" % rec["why"])
    if eval_history_line:
        print("  eval history         : %s" % eval_history_line)
    print()
    print(bold("Invocation Command:"))
    print(f"  nearai-agent-runner --model {rec['model']} --prompt \"<your-task>\"")
    print()
    return 0



# ---------------------------------------------------------------------------
# argparse
# ---------------------------------------------------------------------------



