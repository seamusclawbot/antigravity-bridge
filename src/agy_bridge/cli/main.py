"""Main CLI entrypoint for agy-bridge."""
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
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from agy_bridge.attestation.evidence import redact_secrets
from agy_bridge.peers import claude as claude_peer
from agy_bridge.peers import codex as codex_peer
from agy_bridge.peers import colab as colab_hf
from agy_bridge.peers import colab_hosted
from agy_bridge.peers import grok as grok_peer
from agy_bridge.peers import kaggle as kaggle_peer
from agy_bridge.peers import local as local_peer
from agy_bridge.core import catalog as _catalog
from agy_bridge.core import config as _config
from agy_bridge.core import launchers as _launchers
from agy_bridge.core import ledger as _ledger
from agy_bridge.core import settings_sync as _settings_sync
from agy_bridge.core.config import (
    BENCHMARK_CACHE_PATH, CACHE_DIR, CACHE_PATH, CAP_FALLBACK, CONFIG_PATH,
    DEFAULT_GATEWAY, DEFAULT_TTL, LAUNCHER_DIR, LEDGER_PATH, PROFILE_DIR,
    TOOL_DIR, VERSION, _atomic_write_text, _validate_api_key,
    _validate_gateway_url, bold, cyan, die, dim, err, green, info,
    is_router_profile, load_config, red, resolve_api_key, save_config,
    seed_default_profiles, warn, yellow,
)
from agy_bridge.core.catalog import (
    SORT_KEYS, _extract_models, _probe_models, apply_filters, cmd_refresh_frontiers,
    group_by_reason, index_models, load_catalog, load_probe_cache, plan_slots,
    print_table, probe_verdict, reason_label, report_drops, sort_models,
)
from agy_bridge.core.launchers import (
    LAUNCH_TARGETS, SAMPLE_PROFILES, TARGET_DISPLAY_NAMES,
    _build, _load_profile, _namespace_for_profile, _read_macos_app_version,
    build_target_command, detect_cap, is_gui_target_running, launcher_filename,
    pick_curses, pick_numbered, resolve_profile_models,
    resolve_target_executable, verify_launcher,
)
from agy_bridge.core.ledger import cmd_ledger, cmd_pro_ledger, get_ledger_health
from agy_bridge.core.quota import DEFAULT_QUOTA_TIMEOUT, cmd_quota
from agy_bridge.workflows.council import (
    COUNCIL_PRESETS,
    COUNCIL_TEMPLATES,
    EVIDENCE_KINDS,
    cmd_council,
    cmd_diff_review,
)
from agy_bridge.workflows import eval_bench as eval_bench_wf
from agy_bridge.workflows import graduate as graduate_wf
from agy_bridge.workflows.mcp_server import cmd_mcp_serve
from agy_bridge.workflows.search import (
    DEFAULT_EMBED_MODEL,
    DEFAULT_LOCAL_EMBED_MODEL,
    DEFAULT_RERANK_MODEL,
    VALID_SEARCH_BACKENDS,
    cmd_search,
)
from agy_bridge.workflows.transcribe import DEFAULT_TRANSCRIBE_MODEL, cmd_transcribe
from agy_bridge.workflows.vision import DEFAULT_VISION_MODEL, DEFAULT_VISION_PROMPT, cmd_vision
from agy_bridge.core.privacy import (
    DEFAULT_DLP_MODE, DLP_MODES, _is_tee_model, build_model_trust_map,
    normalize_dlp_mode, provider_trust_class,
)
from agy_bridge.core.proxy import GatewayProxy
from agy_bridge.core.router import (
    SpendFuse, _require_finite_decimal, compile_router_profile,
    load_router_profile_file,
)
from agy_bridge.core.settings_sync import (
    AGY_SETTINGS_PATH, AGY_STATE_PATH, sync_custom_models,
    validate_custom_models_configured,
)
from agy_bridge.peers.local import (
    CONNECT_PRESET_NAMES,
    cmd_connect,
    cmd_local_model_run,
    cmd_local_model_silicon,
)
from agy_bridge.peers.nearai import (
    PRO_PLUGIN_GLOBAL_DIR, _evaluate_attestation_route, cmd_attest_evidence,
    cmd_attest_gcp_cs, cmd_attest_ita,
    cmd_attest_route_check, cmd_pro_add, cmd_pro_benchmark, cmd_pro_exec,
    cmd_pro_list, cmd_pro_recommend, cmd_pro_remove, cmd_pro_setup,
    cmd_pro_uninstall, cmd_probe, cmd_smoke_test, cmd_systems_test, cmd_verify,
    cmd_verify_chat,
)

def cmd_list(args) -> int:
    cfg = load_config()
    catalog = load_catalog(cfg, force_refresh=args.refresh, offline=args.offline)
    models = catalog["models"]
    total = len(models)

    if args.search:
        needle = args.search.lower()
        models = [m for m in models if needle in m["id"].lower()]
    models = apply_filters(models, args)
    models = sort_models(models, getattr(args, "sort", None) or "catalog")

    index = index_models(catalog["models"])

    probes = None
    if getattr(args, "probe", False):
        probes = _probe_models(cfg, models, force=getattr(args, "refresh", False))
        if getattr(args, "agy_only", False):
            models = [m for m in models
                      if probe_verdict(probes.get(m["id"])) == "ok"]
    elif not getattr(args, "no_probe_cache", False):
        cached = load_probe_cache()
        if cached:
            # Show what we already know, without spending a request.
            probes = cached

    print()
    if (args.search or args.provider or args.family or args.tools_only
            or args.ready_only or getattr(args, "tee_only", False)):
        print(bold("%d of %d models" % (len(models), total)))
    else:
        print(bold("%d models" % total))
    if catalog["source"] != "api":
        age = (time.time() - catalog["fetched_at"]) / 60.0
        print(dim("catalog source: %s (%.0f min old)" % (catalog["source"], age)))
    print()
    print_table(models, index, probes=probes)
    return 0



def cmd_pick(args) -> int:
    cfg = load_config()
    catalog = load_catalog(cfg, force_refresh=args.refresh, offline=args.offline)
    models = apply_filters(catalog["models"], args)
    if not models:
        print("no models matched those filters")
        return 1

    probes = load_probe_cache() or None
    tiers = {"pro": args.tier_pro or "", "flash": args.tier_flash or "",
             "flash_lite": args.tier_flash_lite or ""}
    reserved = len([t for t in tiers.values() if t])
    cap = int(cfg.get("model_cap") or CAP_FALLBACK)

    preselected = [m["id"] for m in models[: min(len(models), max(0, cap - reserved))]] \
        if args.preselect_all else []

    if sys.stdout.isatty() and sys.stdin.isatty():
        chosen = pick_curses(models, preselected, cap, reserved, probes=probes)
    else:
        chosen = pick_numbered(models, preselected, cap, reserved, probes=probes)

    if not chosen:
        print("cancelled")
        return 1

    if not getattr(args, "strip_effort", False) and any(m.lower().startswith("anthropic/") for m in chosen):
        info("selection includes anthropic/*; enabling local reasoning_effort stripper shim")
        args.strip_effort = True

    name = args.name or "custom"
    return _build(args, cfg, chosen, tiers, name, catalog=catalog)



def _extract_max_spend_usd(agy_args: list[str], initial_val=None):
    """Extract --max-spend-usd / --max-spend-usd= before the first literal '--' separator.

    Returns (decimal_or_none, remaining_agy_args, error_msg_or_none).
    """
    raw_val = initial_val
    out: list[str] = []
    i = 0
    saw_sep = False
    while i < len(agy_args):
        tok = agy_args[i]
        if saw_sep:
            out.append(tok)
            i += 1
            continue
        if tok == "--":
            saw_sep = True
            out.append(tok)
            i += 1
            continue
        if tok == "--max-spend-usd":
            if i + 1 >= len(agy_args):
                return None, out, "--max-spend-usd requires a positive numeric value"
            raw_val = agy_args[i + 1]
            i += 2
            continue
        if tok.startswith("--max-spend-usd="):
            raw_val = tok.split("=", 1)[1]
            i += 1
            continue
        out.append(tok)
        i += 1
    if raw_val is None:
        return None, out, None
    try:
        dec = _require_finite_decimal(raw_val, "max_spend_usd", allow_zero=False, strictly_positive=True)
    except ValueError as exc:
        return None, out, str(exc)
    return dec, out, None


def _build_model_pricing_map(models: list[dict]) -> dict[str, tuple[Decimal, Decimal, int, int]]:
    """Map lowercase model IDs to (prompt_price, completion_price, context_len, max_out).

    Models with missing, non-numeric, or invalid pricing are omitted so SpendFuse
    fails closed with HTTP 503 instead of coercing unknown pricing to $0.00.
    """
    pricing_map: dict[str, tuple[Decimal, Decimal, int, int]] = {}
    for m in models:
        if not isinstance(m, dict):
            continue
        mid = str(m.get("id") or "").strip().lower()
        if not mid:
            continue
        raw_p = m.get("prompt_price")
        raw_c = m.get("completion_price")
        if raw_p is None or raw_c is None:
            continue
        if isinstance(raw_p, bool) or isinstance(raw_c, bool):
            continue
        try:
            pp = _require_finite_decimal(raw_p, "prompt_price", allow_zero=True)
            cp = _require_finite_decimal(raw_c, "completion_price", allow_zero=True)
        except ValueError:
            continue
        ctx_val = m.get("context") or 128000
        out_val = m.get("max_output") or 8192
        try:
            ctx_len = max(1, int(ctx_val))
        except (TypeError, ValueError):
            ctx_len = 128000
        try:
            max_out = max(1, int(out_val))
        except (TypeError, ValueError):
            max_out = 8192
        pricing_map[mid] = (pp, cp, ctx_len, max_out)
    return pricing_map


def _profile_has_nearai_upstream(profile: dict) -> bool:
    """Return True if a router profile declares any upstream using preset 'nearai'."""
    ups = profile.get("upstreams")
    if not isinstance(ups, dict):
        return False
    return any(
        isinstance(spec, dict) and str(spec.get("preset") or "").strip().lower() == "nearai"
        for spec in ups.values()
    )


@contextmanager
def _session_fuse(env, effective_max_spend, session_id):
    """Expose the session balance only for the lifetime of the proxy."""
    if effective_max_spend is None:
        yield None
        return
    spend_state_path = CACHE_DIR / "sessions" / f"spend_{session_id}.json"
    try:
        spend_state_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError:
        # Snapshot publication is best effort. Accounting stays in memory.
        pass
    spend_fuse = SpendFuse(effective_max_spend, state_file=spend_state_path)
    env["AGY_BRIDGE_SPEND_FILE"] = str(spend_state_path)
    env["AGY_BRIDGE_SPEND_CAP_USD"] = str(effective_max_spend)
    try:
        yield spend_fuse
    finally:
        try:
            spend_state_path.unlink()
        except OSError:
            pass


def _run_router_profile(
    args,
    cfg: dict,
    profile_name: str,
    profile_path: Path,
    *,
    target: str,
    isolated: bool,
    agy_args: list[str],
    direct: bool,
    allow_unverified: bool,
    allow_lan: bool,
    cli_max_spend,
    debug_proxy: bool,
    proxy_log: str,
    dlp_arg,
    strict_dlp: bool,
    privacy_filter: bool,
) -> int:
    """Compile and launch a schema_version=1, kind='router' profile."""
    if direct:
        sys.stderr.write("agy-bridge: --direct/--no-proxy is not supported for router profiles\n")
        return 1

    try:
        profile = load_router_profile_file(profile_path)
    except Exception as exc:
        sys.stderr.write("agy-bridge: invalid router profile %s: %s\n" % (profile_path, exc))
        return 1

    offline = bool(getattr(args, "offline", False))
    catalog = None
    if _profile_has_nearai_upstream(profile):
        try:
            catalog = load_catalog(cfg, force_refresh=getattr(args, "refresh", False), offline=offline)
        except Exception as exc:
            warn("could not load NEAR AI catalog for router profile: %s" % redact_secrets(str(exc)))
            catalog = None

    try:
        compiled = compile_router_profile(
            profile,
            cfg=cfg,
            catalog=catalog,
            allow_lan=allow_lan,
            runtime_check=not offline,
            offline=offline,
            cap=int(cfg.get("model_cap") or CAP_FALLBACK),
        )
    except ValueError as exc:
        sys.stderr.write("agy-bridge: router profile error: %s\n" % redact_secrets(str(exc)))
        return 1

    for wmsg in compiled.warnings:
        warn(wmsg)

    # Only require NEAR_AI_KEY when a non-skipped upstream uses preset 'nearai'.
    if compiled.has_nearai_upstream:
        near_key = resolve_api_key(cfg)
        if not near_key:
            sys.stderr.write(
                "nearai: NEAR_AI_KEY is not set (required by router profile '%s').\n"
                "  export NEAR_AI_KEY=sk-...   (or run: ./nearai_agy.py init)\n" % profile_name
            )
            return 1

    if compiled.attestation_required:
        if allow_unverified:
            sys.stderr.write(
                "agy-bridge: --allow-unverified is forbidden on attestation_required router profile '%s'\n"
                % profile_name
            )
            return 1
        for vid, route in compiled.route_table.active_routes.items():
            t_target = compiled.route_table.targets[route.upstream_name]
            gate = _evaluate_attestation_route(
                gateway=t_target.base_url,
                model=route.physical_model_id,
            )
            if gate["failed"]:
                sys.stderr.write(
                    "agy-bridge: refusing to launch attestation_required router profile '%s': "
                    "route %r (%s -> %s) failed attestation preflight: %s\n"
                    % (profile_name, vid, t_target.base_url, route.physical_model_id, ", ".join(gate["failed"]))
                )
                return 1

    if compiled.has_e2ee_route:
        try:
            from agy_bridge.attestation.verifiers.e2ee import is_e2ee_available
            e2ee_ok = is_e2ee_available()
        except Exception:
            e2ee_ok = False
        if not e2ee_ok:
            sys.stderr.write(
                "agy-bridge: router profile '%s' includes E2EE route(s), but nearai-inference-sdk is not installed.\n"
                "  Install with: pip install 'agy-bridge[e2ee]'\n" % profile_name
            )
            return 1

    executable, is_cli_wrapper = resolve_target_executable(target)
    if not executable:
        if target == "cli":
            sys.stderr.write("nearai: agy not found on PATH\n")
        elif target == "ide":
            sys.stderr.write("nearai: Antigravity IDE not found (set AGY_IDE_BIN or AGY_IDE_APP).\n")
        else:
            sys.stderr.write("nearai: Antigravity Desktop App not found (set AGY_DESKTOP_BIN or AGY_DESKTOP_APP).\n")
        return 127

    has_explicit_udd = any(
        a == "--user-data-dir" or a.startswith("--user-data-dir=") for a in agy_args
    )
    if target in ("ide", "app") and not isolated and not has_explicit_udd:
        if is_gui_target_running(target, executable):
            display = TARGET_DISPLAY_NAMES[target]
            sys.stderr.write(
                "nearai: %s is already running.\n"
                "  Either quit %s first, or launch side-by-side with --isolated.\n" % (display, display)
            )
            return 1

    models_to_sync = list(compiled.plan["models"])
    for t in compiled.plan["tiers"].values():
        if t and t not in models_to_sync:
            models_to_sync.append(t)
    try:
        sync_custom_models({"models": compiled.synthetic_catalog}, models_to_sync)
    except Exception as exc:
        warn("could not sync router customModels to settings.json: %s" % exc)

    effective_max_spend = cli_max_spend if cli_max_spend is not None else compiled.max_spend_usd
    session_id = secrets.token_hex(8)

    cmd = build_target_command(
        target=target,
        executable=executable,
        is_cli_wrapper=is_cli_wrapper,
        passthrough_args=agy_args,
        default_model=compiled.default_model,
        isolated=isolated,
        profile_name=profile_name,
    )

    env = dict(os.environ)
    env["AGY_LLM_GATEWAY_WIRE_PROTOCOL"] = "openai"
    env["AGY_LLM_GATEWAY_MODELS"] = ",".join(compiled.plan["models"])
    for var, key_name in (
        ("AGY_LLM_GATEWAY_TIER_PRO", "pro"),
        ("AGY_LLM_GATEWAY_TIER_FLASH", "flash"),
        ("AGY_LLM_GATEWAY_TIER_FLASH_LITE", "flash_lite"),
    ):
        val = compiled.plan["tiers"].get(key_name)
        if val:
            env[var] = val
        else:
            env.pop(var, None)

    debug_log_path = None
    if proxy_log:
        debug_log_path = Path(proxy_log).expanduser()
    elif os.environ.get("NEARAI_PROXY_LOG", "").strip():
        debug_log_path = Path(os.environ["NEARAI_PROXY_LOG"].strip()).expanduser()
    elif debug_proxy or os.environ.get("NEARAI_PROXY_DEBUG", "").strip().lower() in ("1", "true", "yes"):
        debug_log_path = CACHE_DIR / "proxy_debug.log"

    try:
        dlp_mode = normalize_dlp_mode(
            dlp_arg or cfg.get("dlp_mode") or DEFAULT_DLP_MODE,
            strict=strict_dlp,
        )
    except ValueError as exc:
        sys.stderr.write("nearai: %s\n" % exc)
        return 1

    default_route = compiled.route_table.get_route(compiled.default_model)
    default_target = compiled.route_table.targets[default_route.upstream_name]

    try:
        with _session_fuse(env, effective_max_spend, session_id) as spend_fuse, GatewayProxy(
            default_target.base_url,
            default_target.api_key,
            debug_log_path=debug_log_path,
            allow_lan=allow_lan,
            dlp_mode=dlp_mode,
            privacy_filter=privacy_filter,
            route_table=compiled.route_table,
            spend_fuse=spend_fuse,
            upstream_timeout=default_target.upstream_timeout,
            session_id=session_id,
        ) as proxy:
            env["AGY_LLM_GATEWAY_URL"] = proxy.gateway_url
            env["AGY_LLM_GATEWAY_API_KEY"] = proxy.session_token
            for scrub_var in set(compiled.scrub_env_vars) | {"NEAR_AI_KEY"}:
                env.pop(scrub_var, None)
            try:
                return subprocess.call(cmd, env=env)
            except KeyboardInterrupt:
                return 130
    except (RuntimeError, ValueError) as exc:
        sys.stderr.write("agy-bridge: %s\n" % redact_secrets(str(exc)))
        return 1


def cmd_run(args) -> int:
    """Execute Antigravity CLI, IDE, or Desktop App using a profile with transparent loopback proxying."""
    cfg = load_config()
    profile_name = args.profile
    target = getattr(args, "target", "cli") or "cli"
    isolated = bool(getattr(args, "isolated", False))
    agy_args = list(getattr(args, "agy_args", []) or [])

    direct = getattr(args, "direct", False)
    allow_unverified = bool(getattr(args, "allow_unverified", False))
    allow_lan = bool(getattr(args, "allow_lan", False))
    debug_proxy = bool(getattr(args, "debug_proxy", False))
    proxy_log = getattr(args, "proxy_log", None) or ""
    e2ee = bool(getattr(args, "e2ee", False))
    e2ee_version_arg = getattr(args, "e2ee_version", None)
    e2ee_version = int(e2ee_version_arg) if e2ee_version_arg in (3, 4) else None
    dlp_arg = getattr(args, "dlp", None)
    strict_dlp = bool(getattr(args, "strict_dlp", False))
    privacy_filter = bool(getattr(args, "privacy_filter", False))

    # Split at the first literal '--' separator so bridge flags are extracted
    # ONLY before '--' and everything after '--' is forwarded untouched to agy.
    if "--" in agy_args:
        sep_idx = agy_args.index("--")
        bridge_slice = list(agy_args[:sep_idx])
        passthrough_tail = list(agy_args[sep_idx + 1:])
    else:
        bridge_slice = list(agy_args)
        passthrough_tail = []

    cli_max_spend, bridge_slice, spend_err = _extract_max_spend_usd(
        bridge_slice, initial_val=getattr(args, "max_spend_usd", None)
    )
    if spend_err:
        sys.stderr.write("agy-bridge: invalid --max-spend-usd: %s\n" % spend_err)
        return 2

    if "--direct" in bridge_slice:
        direct = True
        bridge_slice.remove("--direct")
    if "--no-proxy" in bridge_slice:
        direct = True
        bridge_slice.remove("--no-proxy")
    if "--allow-lan" in bridge_slice:
        allow_lan = True
        bridge_slice.remove("--allow-lan")
    if "--isolated" in bridge_slice:
        isolated = True
        bridge_slice.remove("--isolated")
    if "--allow-unverified" in bridge_slice:
        allow_unverified = True
        bridge_slice.remove("--allow-unverified")
    if "--e2ee" in bridge_slice:
        e2ee = True
        bridge_slice.remove("--e2ee")
    if "--e2ee-version" in bridge_slice:
        eidx = bridge_slice.index("--e2ee-version")
        if eidx + 1 < len(bridge_slice) and bridge_slice[eidx + 1] in ("3", "4"):
            e2ee_version = int(bridge_slice[eidx + 1])
            del bridge_slice[eidx:eidx + 2]
    for a in list(bridge_slice):
        if a.startswith("--e2ee-version="):
            ev = a.split("=", 1)[1]
            if ev in ("3", "4"):
                e2ee_version = int(ev)
                bridge_slice.remove(a)
                break
    if "--debug-proxy" in bridge_slice:
        debug_proxy = True
        bridge_slice.remove("--debug-proxy")
    if "--proxy-log" in bridge_slice:
        pidx = bridge_slice.index("--proxy-log")
        if pidx + 1 < len(bridge_slice):
            proxy_log = bridge_slice[pidx + 1]
            del bridge_slice[pidx:pidx + 2]
    for a in list(bridge_slice):
        if a.startswith("--proxy-log="):
            proxy_log = a.split("=", 1)[1]
            bridge_slice.remove(a)
            break
    if "--privacy-filter" in bridge_slice:
        privacy_filter = True
        bridge_slice.remove("--privacy-filter")
    if "--strict-dlp" in bridge_slice:
        strict_dlp = True
        bridge_slice.remove("--strict-dlp")
    if "--dlp" in bridge_slice:
        didx = bridge_slice.index("--dlp")
        if didx + 1 < len(bridge_slice):
            dlp_arg = bridge_slice[didx + 1]
            del bridge_slice[didx:didx + 2]
    for a in list(bridge_slice):
        if a.startswith("--dlp="):
            dlp_arg = a.split("=", 1)[1]
            bridge_slice.remove(a)
            break
    if "--target" in bridge_slice:
        tidx = bridge_slice.index("--target")
        if tidx + 1 < len(bridge_slice) and bridge_slice[tidx + 1] in LAUNCH_TARGETS:
            target = bridge_slice[tidx + 1]
            del bridge_slice[tidx:tidx + 2]
    for a in list(bridge_slice):
        if a.startswith("--target="):
            tval = a.split("=", 1)[1]
            if tval in LAUNCH_TARGETS:
                target = tval
                bridge_slice.remove(a)
                break

    agy_args = bridge_slice + passthrough_tail

    if target not in LAUNCH_TARGETS:
        sys.stderr.write("nearai: unsupported target: %s (expected cli, ide, or app)\n" % target)
        return 1

    if direct and cli_max_spend is not None:
        sys.stderr.write("agy-bridge: --max-spend-usd cannot be combined with --direct/--no-proxy\n")
        return 2

    # Resolve and inspect profile JSON BEFORE resolve_api_key(cfg) so local-only
    # router profiles work with zero NEAR credentials.
    profile_path = PROFILE_DIR / (profile_name + ".json")
    if not profile_path.is_file():
        candidate = Path(profile_name).expanduser()
        if candidate.is_file():
            profile_path = candidate
        else:
            sys.stderr.write("nearai: no such profile: %s\n" % profile_name)
            return 1

    try:
        with open(profile_path, "r", encoding="utf-8") as fh:
            profile = json.load(fh)
    except Exception as exc:
        sys.stderr.write("nearai: failed to load profile %s: %s\n" % (profile_path, exc))
        return 1

    if is_router_profile(profile):
        return _run_router_profile(
            args,
            cfg,
            profile_name,
            profile_path,
            target=target,
            isolated=isolated,
            agy_args=agy_args,
            direct=direct,
            allow_unverified=allow_unverified,
            allow_lan=allow_lan,
            cli_max_spend=cli_max_spend,
            debug_proxy=debug_proxy,
            proxy_log=proxy_log,
            dlp_arg=dlp_arg,
            strict_dlp=strict_dlp,
            privacy_filter=privacy_filter,
        )

    key = resolve_api_key(cfg)
    if not key:
        sys.stderr.write(
            "nearai: NEAR_AI_KEY is not set.\n"
            "  export NEAR_AI_KEY=sk-...   (or run: ./nearai_agy.py init)\n"
        )
        return 1

    executable, is_cli_wrapper = resolve_target_executable(target)
    if not executable:
        if target == "cli":
            sys.stderr.write("nearai: agy not found on PATH\n")
        elif target == "ide":
            sys.stderr.write(
                "nearai: Antigravity IDE not found.\n"
                "  Checked /Applications/Antigravity IDE.app, ~/Applications/Antigravity IDE.app, and `antigravity-ide` on PATH.\n"
                "  Set AGY_IDE_BIN or AGY_IDE_APP to point to a custom installation.\n"
            )
        else:
            sys.stderr.write(
                "nearai: Antigravity Desktop App not found.\n"
                "  Checked /Applications/Antigravity.app, ~/Applications/Antigravity.app, and `antigravity` on PATH.\n"
                "  Set AGY_DESKTOP_BIN or AGY_DESKTOP_APP to point to a custom installation.\n"
            )
        return 127

    has_explicit_udd = any(
        a == "--user-data-dir" or a.startswith("--user-data-dir=") for a in agy_args
    )
    if target in ("ide", "app") and not isolated and not has_explicit_udd:
        if is_gui_target_running(target, executable):
            display = TARGET_DISPLAY_NAMES[target]
            launcher_hint = "./bin/%s --isolated" % launcher_filename(Path(profile_name).stem, target)
            sys.stderr.write(
                "nearai: %s is already running.\n"
                "  Electron reuses the existing instance and will ignore new NEAR AI gateway settings.\n"
                "  Either quit %s first, or launch side-by-side with:\n"
                "    ./nearai_agy.py run %s --target %s --isolated\n"
                "    %s\n" % (display, display, profile_name, target, launcher_hint)
            )
            return 1

    try:
        catalog = load_catalog(cfg, force_refresh=getattr(args, "refresh", False),
                               offline=getattr(args, "offline", False))
    except Exception as exc:
        sys.stderr.write("nearai: failed to load catalog: %s\n" % exc)
        return 1

    plan, default_model, strip_effort, _ = resolve_profile_models(profile, catalog, cfg, overrides=None)

    if not plan["models"]:
        sys.stderr.write("nearai: no usable models left after validation; refusing to launch\n")
        return 1

    raw_gateway_url = _validate_gateway_url(cfg.get("gateway_url") or DEFAULT_GATEWAY)

    if profile.get("attestation_required"):
        if allow_unverified:
            warn(
                "profile '%s' sets attestation_required=true; launching with --allow-unverified "
                "(TEE provider filtering remains active; run ./bin/nearai-private-check to inspect cryptographic evidence)"
                % profile_name
            )
        else:
            gate = _evaluate_attestation_route(
                gateway=raw_gateway_url,
                model=default_model or plan["models"][0],
            )
            if gate["failed"]:
                launcher_cmd = "./bin/%s" % launcher_filename(Path(profile_name).stem, target)
                sys.stderr.write(
                    "nearai: refusing to launch attestation_required profile '%s' (fail-closed preflight).\n"
                    "  unverified checks: %s\n"
                    "  To inspect live cryptographic TDX/GPU/signature evidence, run:\n"
                    "    ./bin/nearai-private-check %s\n"
                    "  To launch with TEE-only provider filtering while upstream verification contracts remain open:\n"
                    "    %s --allow-unverified\n"
                    % (profile_name, ", ".join(gate["failed"]), default_model or plan["models"][0], launcher_cmd)
                )
                return 1

    # Ensure settings.json and jetski_state.pbtxt are validated; only sync if active token limits missing
    models_to_sync = list(plan["models"])
    for t in plan["tiers"].values():
        if t and t not in models_to_sync:
            models_to_sync.append(t)
    missing = validate_custom_models_configured(models_to_sync)
    if missing:
        try:
            sync_custom_models(catalog, missing)
        except Exception as exc:
            warn("could not sync customModels to settings.json: %s" % exc)

    cmd = build_target_command(
        target=target,
        executable=executable,
        is_cli_wrapper=is_cli_wrapper,
        passthrough_args=agy_args,
        default_model=default_model,
        isolated=isolated,
        profile_name=profile_name,
    )

    env = dict(os.environ)
    env["AGY_LLM_GATEWAY_WIRE_PROTOCOL"] = "openai"
    env["AGY_LLM_GATEWAY_MODELS"] = ",".join(plan["models"])
    for var, key_name in (
        ("AGY_LLM_GATEWAY_TIER_PRO", "pro"),
        ("AGY_LLM_GATEWAY_TIER_FLASH", "flash"),
        ("AGY_LLM_GATEWAY_TIER_FLASH_LITE", "flash_lite"),
    ):
        val = plan["tiers"].get(key_name)
        if val:
            env[var] = val
        else:
            env.pop(var, None)

    if target in ("ide", "app"):
        mode_note = "isolated" if (isolated or has_explicit_udd) else "attached"
        info(
            "launching %s (%s, profile=%s, %d models); keep this terminal open until you quit %s"
            % (TARGET_DISPLAY_NAMES[target], mode_note, profile_name, len(plan["models"]), TARGET_DISPLAY_NAMES[target])
        )

    e2ee = e2ee or bool(profile.get("e2ee"))
    if e2ee_version is None:
        prof_ev = profile.get("e2ee_version")
        e2ee_version = int(prof_ev) if prof_ev in (3, 4) else 4
    if e2ee and direct:
        sys.stderr.write("nearai: --e2ee cannot be combined with --direct/--no-proxy (E2EE terminates in GatewayProxy)\n")
        return 1

    effective_max_spend = cli_max_spend
    if effective_max_spend is None and profile.get("max_spend_usd") is not None:
        try:
            effective_max_spend = _require_finite_decimal(
                profile.get("max_spend_usd"), "max_spend_usd",
                allow_zero=False, strictly_positive=True,
            )
        except ValueError as exc:
            sys.stderr.write("agy-bridge: invalid profile max_spend_usd: %s\n" % exc)
            return 2

    if direct:
        if effective_max_spend is not None:
            sys.stderr.write("agy-bridge: --max-spend-usd cannot be combined with --direct/--no-proxy\n")
            return 2
        warn("--direct/--no-proxy passes the real NEAR AI API key directly in the child environment")
        env["AGY_LLM_GATEWAY_URL"] = raw_gateway_url
        env["AGY_LLM_GATEWAY_API_KEY"] = key
        env.pop("NEAR_AI_KEY", None)
        try:
            return subprocess.call(cmd, env=env)
        except KeyboardInterrupt:
            return 130

    debug_log_path = None
    if proxy_log:
        debug_log_path = Path(proxy_log).expanduser()
    elif os.environ.get("NEARAI_PROXY_LOG", "").strip():
        debug_log_path = Path(os.environ["NEARAI_PROXY_LOG"].strip()).expanduser()
    elif debug_proxy or os.environ.get("NEARAI_PROXY_DEBUG", "").strip().lower() in ("1", "true", "yes"):
        debug_log_path = CACHE_DIR / "proxy_debug.log"

    if debug_log_path:
        info("proxy debug logging enabled -> %s" % debug_log_path)
    if e2ee:
        info("E2EE v%d enabled (transparent enclave encryption via GatewayProxy)" % e2ee_version)

    try:
        dlp_mode = normalize_dlp_mode(
            dlp_arg or cfg.get("dlp_mode") or DEFAULT_DLP_MODE,
            strict=strict_dlp,
        )
    except ValueError as exc:
        sys.stderr.write("nearai: %s\n" % exc)
        return 1
    model_trust_map = build_model_trust_map(catalog["models"])
    model_pricing_map = _build_model_pricing_map(catalog["models"])
    session_id = secrets.token_hex(8)

    try:
        with _session_fuse(env, effective_max_spend, session_id) as spend_fuse, GatewayProxy(
            raw_gateway_url,
            key,
            debug_log_path=debug_log_path,
            e2ee=e2ee,
            e2ee_version=e2ee_version,
            force_strip_effort=strip_effort,
            model_trust_map=model_trust_map,
            default_fallbacks=list(plan["models"]),
            dlp_mode=dlp_mode,
            privacy_filter=privacy_filter,
            spend_fuse=spend_fuse,
            model_pricing_map=model_pricing_map,
            session_id=session_id,
        ) as proxy:
            env["AGY_LLM_GATEWAY_URL"] = proxy.gateway_url
            env["AGY_LLM_GATEWAY_API_KEY"] = proxy.session_token
            env.pop("NEAR_AI_KEY", None)
            try:
                return subprocess.call(cmd, env=env)
            except KeyboardInterrupt:
                return 130
    except RuntimeError as exc:
        sys.stderr.write("nearai: %s\n" % redact_secrets(str(exc)))
        return 1


def cmd_build(args) -> int:
    cfg = load_config()

    if getattr(args, "all_targets", False):
        rc = 0
        for t in LAUNCH_TARGETS:
            sub_t = argparse.Namespace(**vars(args))
            sub_t.target = t
            sub_t.all_targets = False
            rc = cmd_build(sub_t) or rc
        return rc

    if args.all_profiles:
        names = sorted(p.stem for p in PROFILE_DIR.glob("*.json"))
        if not names:
            print("no profiles found in %s" % PROFILE_DIR)
            return 1
        rc = 0
        for name in names:
            rc = cmd_build(_namespace_for_profile(args, name)) or rc
        return rc

    profile = {}
    if args.profile_or_name and (PROFILE_DIR / (args.profile_or_name + ".json")).is_file():
        profile = _load_profile(args.profile_or_name)
        build_name = args.name or args.profile_or_name
        profile_ref = args.profile_or_name
    else:
        build_name = args.name or args.profile_or_name or "custom"
        profile_ref = args.profile_or_name or build_name

    if is_router_profile(profile):
        router_path = PROFILE_DIR / (profile_ref + ".json")
        try:
            strict_profile = load_router_profile_file(router_path)
        except Exception as exc:
            sys.stderr.write("agy-bridge: invalid router profile %s: %s\n" % (router_path, exc))
            return 1
        catalog = None
        if _profile_has_nearai_upstream(strict_profile):
            try:
                catalog = load_catalog(cfg, force_refresh=args.refresh, offline=args.offline)
            except Exception as exc:
                warn("could not load NEAR AI catalog for router build: %s" % redact_secrets(str(exc)))
                catalog = None
        try:
            compiled = compile_router_profile(
                strict_profile,
                cfg=cfg,
                catalog=catalog,
                allow_lan=bool(getattr(args, "allow_lan", False)),
                runtime_check=False,
                offline=bool(getattr(args, "offline", False)),
                cap=int(cfg.get("model_cap") or CAP_FALLBACK),
            )
        except ValueError as exc:
            sys.stderr.write("agy-bridge: router profile error: %s\n" % redact_secrets(str(exc)))
            return 1
        sub = argparse.Namespace(**vars(args))
        sub.model = compiled.default_model
        sub.profile_name = profile_ref
        sub.strip_effort = False
        sub.dropped_ids = []
        return _build(
            sub,
            cfg,
            compiled.plan["models"],
            compiled.plan["tiers"],
            build_name,
            catalog={"models": compiled.synthetic_catalog},
            compiled_router=compiled,
        )

    catalog = load_catalog(cfg, force_refresh=args.refresh, offline=args.offline)
    plan, default_model, strip_effort, dropped = resolve_profile_models(profile, catalog, cfg, overrides=args)
    if profile.get("attestation_required"):
        print(yellow("attestation_required: model selection guarded; run attest-route-check before private launch"))

    if not plan["models"]:
        print("no models matched that profile/filters")
        return 1

    drop_probes = getattr(args, "drop_probe_failures", False) or \
        bool((profile.get("probe") or {}).get("drop_failures"))

    by_id = {m["id"]: m for m in catalog["models"]}
    if getattr(args, "probe", False) and not drop_probes:
        results = _probe_models(cfg, [by_id[i] for i in plan["models"] if i in by_id],
                                force=args.refresh, quiet=not sys.stderr.isatty(),
                                strip_effort=strip_effort)
        bad = [mid for mid in plan["models"]
               if probe_verdict(results.get(mid)) == "incompatible"]
        for key, group in group_by_reason(bad, results):
            sys.stderr.write(yellow("  warning: ") + "%d selected model(s) %s\n"
                             % (len(group), reason_label(key)))
            for mid in group:
                sys.stderr.write("           %s\n" % mid)
        if bad:
            info("build with --drop-probe-failures to swap these for working models")

    sub = argparse.Namespace(**vars(args))
    sub.model = default_model
    sub.profile_name = profile_ref
    sub.strip_effort = strip_effort
    sub.dropped_ids = dropped
    return _build(sub, cfg, plan["models"], plan["tiers"], build_name, catalog=catalog)



def _run_doctor_swarm(args) -> int:
    """Read-only pre-flight checks for Antigravity `/swarm` sessions."""
    from agy_bridge.core.readiness import collect_swarm_readiness

    json_out = bool(getattr(args, "json_out", False))
    report = collect_swarm_readiness(
        offline=bool(getattr(args, "offline", False)),
        profile_name=getattr(args, "profile", None),
        launcher_dir=LAUNCHER_DIR, cfg=load_config(),
    )
    ready = report["ready"]
    blocking = report["blocking_issues"]
    checks = report["checks"]
    missing_custom = checks["custom_models_sync"]["missing_models"]
    peers = checks["peers"]
    colab_leases = checks["colab_leases"]
    profile_check = checks["profile_check"]
    if json_out:
        print(json.dumps(report, indent=2))
        return 0 if ready else 1

    print()
    print(bold("agy-bridge doctor --swarm"))
    print("  ready       : %s" % (green("yes") if ready else red("no")))
    print("  custom sync : %s (%d checked, %d missing)" % (
        green("ok") if not missing_custom else red("missing_limits"),
        checks["custom_models_sync"]["checked_count"], len(missing_custom),
    ))
    print("  peers       : %s" % ", ".join(
        f"{name}={info['status']}" for name, info in peers.items()
    ))
    print("  colab leases: %s (active=%s, expired_unverified=%d, no_active_local_leases=%s)" % (
        colab_leases.get("status"),
        colab_leases.get("active_lease_count"),
        len(colab_leases.get("expired_unverified") or []),
        colab_leases.get("no_active_local_leases"),
    ))
    if profile_check is not None:
        print("  profile     : %s (%s)" % (profile_check["profile"], profile_check["status"]))
    if blocking:
        print("  blocking    :")
        for issue in blocking:
            print("    - " + red(issue))
    print()
    return 0 if ready else 1


def cmd_doctor(args) -> int:
    if getattr(args, "swarm", False):
        return _run_doctor_swarm(args)
    cfg = load_config()
    print()
    print(bold("agy-bridge %s" % VERSION))
    print("  python      : %s" % sys.version.split()[0])
    print("  tool dir    : %s" % TOOL_DIR)

    agy = shutil.which("agy")
    if agy:
        try:
            ver = subprocess.run(["agy", "--version"], capture_output=True,
                                 text=True, timeout=20).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            ver = "?"
        print("  agy (cli)   : %s (%s)" % (ver or "?", agy))
    else:
        print("  agy (cli)   : " + red("NOT FOUND on PATH"))

    ide_hub_bin = Path.home() / ".gemini" / "bin" / "agy"
    if ide_hub_bin.is_file():
        hub_ver = ""
        hub_ver_file = ide_hub_bin.parent / "agy.version.json"
        if hub_ver_file.is_file():
            try:
                hub_ver = json.loads(hub_ver_file.read_text(encoding="utf-8")).get("version", "")
            except Exception:
                hub_ver = ""
        print("  agy (hub)   : %s (%s)" % (hub_ver or "present", ide_hub_bin))

    for tkey, label in (("ide", "ide app"), ("app", "desktop app")):
        texe, is_wrap = resolve_target_executable(tkey)
        if texe:
            tver = _read_macos_app_version(texe)
            ver_part = "%s " % tver if tver else ""
            wrap_part = " [cli wrapper]" if is_wrap else ""
            print("  %-12s: %s(%s)%s" % (label, ver_part, texe, wrap_part))
        else:
            print("  %-12s: %s" % (label, dim("not detected")))

    key = resolve_api_key(cfg)
    print("  api key     : %s" % (green("present") if key else red("missing")))
    print("  gateway     : %s" % (cfg.get("gateway_url") or DEFAULT_GATEWAY))
    print("  config      : %s" % (CONFIG_PATH if CONFIG_PATH.exists() else "(none yet)"))
    print("  cache       : %s" % (CACHE_PATH if CACHE_PATH.exists() else "(none yet)"))

    settings_file = AGY_SETTINGS_PATH
    if settings_file.exists():
        try:
            with open(settings_file, "r", encoding="utf-8") as fh:
                sdata = json.load(fh)
            cms = sdata.get("customModels")
            if not isinstance(cms, dict):
                cms = {}
            valid_cms = [k for k, v in cms.items() if isinstance(v, dict) and (v.get("maxTokens") or 0) > 0]
            print("  settings    : %s (%d custom models, %d with token limits)" % (
                settings_file, len(cms), len(valid_cms)
            ))
        except Exception:
            print("  settings    : " + yellow("%s (unreadable)" % settings_file))
    else:
        print("  settings    : %s (none yet - run `./nearai_agy.py sync-settings`)" % settings_file)

    state_file = AGY_STATE_PATH
    if state_file.exists():
        try:
            with open(state_file, "r", encoding="utf-8") as fh:
                pbtxt = fh.read()
            pbtxt_models = re.findall(r'custom_models:\s*\{\s*key:\s*"([^"]+)"', pbtxt)
            print("  jetski state: %s (%d custom models configured)" % (state_file, len(pbtxt_models)))
        except Exception:
            print("  jetski state: " + yellow("%s (unreadable)" % state_file))
    else:
        print("  jetski state: %s (none yet)" % state_file)

    pro_dir = PRO_PLUGIN_GLOBAL_DIR
    if pro_dir.exists() and (pro_dir / "plugin.json").exists():
        sub_count = len(list((pro_dir / "agents").glob("*.md"))) if (pro_dir / "agents").is_dir() else 0
        print("  pro plugin  : %s (%d subagents installed)" % (pro_dir, sub_count))
    else:
        print("  pro plugin  : none (run `./nearai_agy.py pro setup` to enable Method 2)")

    runner_bin = LAUNCHER_DIR / "nearai-agent-runner"
    if runner_bin.exists():
        print("  agent runner: %s (ok)" % runner_bin)

    colab_hf.print_colab_doctor_section()
    grok_peer.print_grok_doctor_section()
    local_peer.print_doctor_section()
    codex_peer.print_doctor_section()
    claude_peer.print_doctor_section()

    try:
        from agy_bridge.attestation.verifiers.e2ee import e2ee_sdk_version, is_e2ee_available
        if is_e2ee_available():
            print("  e2ee sdk    : %s" % green("nearai-inference-sdk %s (E2EE v4 ready)" % (e2ee_sdk_version() or "installed")))
        else:
            print("  e2ee sdk    : %s" % dim("not installed (optional: pip install 'agy-bridge[e2ee]')"))
    except Exception:
        print("  e2ee sdk    : %s" % dim("unavailable"))

    if BENCHMARK_CACHE_PATH.exists():
        try:
            with open(BENCHMARK_CACHE_PATH, "r", encoding="utf-8") as fh:
                bdata = json.load(fh)
            mcount = len(bdata.get("models", {}))
            print("  benchmark   : %s (%d models profiled)" % (BENCHMARK_CACHE_PATH, mcount))
        except Exception:
            print("  benchmark   : " + yellow("cache unreadable"))
    else:
        print("  benchmark   : none yet (run `./nearai_agy.py pro benchmark` to generate matrix)")

    if LEDGER_PATH.exists():
        try:
            l_count = 0
            l_cost = 0.0
            with open(LEDGER_PATH, "r", encoding="utf-8") as fh:
                for line in fh:
                    if line.strip():
                        l_count += 1
                        l_cost += (json.loads(line).get("cost_usd") or 0.0)
            print("  usage ledger: %s (%d calls, $%0.6f spend)" % (LEDGER_PATH, l_count, l_cost))
        except Exception:
            print("  usage ledger: " + yellow("unreadable"))

    if CACHE_PATH.exists():
        try:
            with open(CACHE_PATH, "r", encoding="utf-8") as fh:
                cached = json.load(fh)
            age = (time.time() - cached.get("fetched_at", 0)) / 60.0
            print("  catalog     : %d models, %.0f min old" % (len(cached.get("models", [])), age))
        except (OSError, ValueError):
            print("  catalog     : " + yellow("cache unreadable"))

    if agy:
        detected = detect_cap()
        stored = int(cfg.get("model_cap") or CAP_FALLBACK)
        line = "  model cap   : %d" % detected
        if detected != stored:
            line += yellow("  (config says %d - run `doctor --save-cap`)" % stored)
        print(line)
        if args.save_cap and detected != stored:
            cfg["model_cap"] = detected
            save_config(cfg)
            info("saved cap=%d to %s" % (detected, CONFIG_PATH))

    print()
    print(bold("launchers in %s" % LAUNCHER_DIR))
    launchers = [p for p in sorted(LAUNCHER_DIR.glob("nearai-*")) if p.name != "nearai-agent-runner"] if LAUNCHER_DIR.is_dir() else []
    if not launchers:
        print(dim("  (none yet - run `./nearai_agy.py build <profile>`)"))
    else:
        live = {}
        catalog_obj = {}
        if key:
            try:
                catalog_obj = load_catalog(cfg, offline=args.offline)
                live = {m["id"]: m for m in catalog_obj["models"]}
            except SystemExit:
                catalog_obj = {}
                live = {}
        for path in launchers:
            text = path.read_text(encoding="utf-8", errors="replace")
            built = "?"
            for line in text.splitlines():
                if ("-- generated by nearai_agy.py" in line or "-- forwarder generated by nearai_agy.py" in line) and " on " in line:
                    built = line.split(" on ", 1)[1].strip()
                    break
            ids = _extract_models(text)
            profile_name = path.name
            for prefix in ("nearai-ide-", "nearai-app-", "nearai-"):
                if profile_name.startswith(prefix):
                    profile_name = profile_name[len(prefix):]
                    break
            profile_path = PROFILE_DIR / ("%s.json" % profile_name)
            router_profile = None
            if profile_path.is_file():
                try:
                    loaded_prof = json.loads(profile_path.read_text(encoding="utf-8"))
                    if is_router_profile(loaded_prof):
                        router_profile = loaded_prof
                except Exception:
                    router_profile = None

            dead = []
            if router_profile is not None:
                try:
                    compiled = compile_router_profile(
                        router_profile,
                        catalog=catalog_obj,
                        env=os.environ,
                        allow_lan=False,
                        cfg=cfg,
                    )
                    valid_ids = set(compiled.route_table.active_routes.keys())
                    dead = [m for m in ids if m not in valid_ids]
                    status = green("ok (router)") if not dead else yellow("%d stale (router)" % len(dead))
                except Exception as exc:
                    dead = []
                    status = yellow("router error: %s" % exc)
            elif not live:
                status = dim("unchecked (no catalog)")
            else:
                dead = [m for m in ids if m not in live]
                status = green("ok") if not dead else yellow("%d stale" % len(dead))
            print("  %-28s %2d models  built %s  %s"
                  % (path.name, len(ids), built, status))
            if dead:
                for mid in dead[:5]:
                    print(dim("      - %s" % mid))
        all_launcher_models = []
        for path in launchers:
            text = path.read_text(encoding="utf-8", errors="replace")
            all_launcher_models.extend(_extract_models(text))
        missing_custom = validate_custom_models_configured(all_launcher_models)
        if missing_custom:
            print(yellow("  warning     : %d launcher model(s) missing token limits in settings.json / jetski_state.pbtxt (run `./nearai_agy.py sync-settings`)" % len(missing_custom)))
    ledger_health = get_ledger_health()
    if ledger_health["corrupt_lines"] or ledger_health["dropped_records"]:
        print(
            yellow(
                "  ledger      : %d valid, %d corrupt line(s), %d dropped write(s) (%s)"
                % (
                    ledger_health["valid_entries"],
                    ledger_health["corrupt_lines"],
                    ledger_health["dropped_records"],
                    ledger_health["path"],
                )
            )
        )
    print()
    return 0



def cmd_sync_settings(args) -> int:
    cfg = load_config()
    catalog = load_catalog(cfg, force_refresh=args.refresh, offline=args.offline)

    target_ids = []
    extra_router_models = []
    if getattr(args, "models", None):
        target_ids = [m.strip() for m in args.models.split(",") if m.strip()]
    elif getattr(args, "all_catalog", False):
        target_ids = [m["id"] for m in catalog["models"] if m.get("is_chat", True)]
    else:
        seen = set()
        profile_files = sorted(PROFILE_DIR.glob("*.json")) if PROFILE_DIR.is_dir() else []
        for pf in profile_files:
            try:
                pdata = json.loads(pf.read_text(encoding="utf-8"))
            except Exception:
                continue
            if is_router_profile(pdata):
                for rspec in (pdata.get("routes") or []):
                    if isinstance(rspec, dict):
                        vid = rspec.get("virtual_model_id")
                        if vid and vid not in seen:
                            seen.add(vid)
                            target_ids.append(vid)
                            extra_router_models.append({
                                "id": vid,
                                "context_length": rspec.get("context_length"),
                                "max_output_length": rspec.get("max_output_tokens"),
                                "prompt_price": rspec.get("prompt_price"),
                                "completion_price": rspec.get("completion_price"),
                            })
                for mid in (pdata.get("tiers") or {}).values():
                    if mid and mid not in seen:
                        seen.add(mid)
                        target_ids.append(mid)
                continue
            sel_inc = (pdata.get("select") or {}).get("include") if isinstance(pdata.get("select"), dict) else []
            for mid in list(pdata.get("include") or []) + list(sel_inc or []):
                if mid and mid not in seen:
                    seen.add(mid)
                    target_ids.append(mid)
            for mid in (pdata.get("tiers") or {}).values():
                if mid and mid not in seen:
                    seen.add(mid)
                    target_ids.append(mid)
        if LAUNCHER_DIR.is_dir():
            for lf in LAUNCHER_DIR.glob("nearai-*"):
                try:
                    text = lf.read_text(encoding="utf-8", errors="replace")
                    for mid in _extract_models(text):
                        if mid and mid not in seen:
                            seen.add(mid)
                            target_ids.append(mid)
                except Exception:
                    pass
        if not target_ids:
            target_ids = [m["id"] for m in catalog["models"] if m.get("is_chat", True)]

    if getattr(args, "check", False):
        missing = validate_custom_models_configured(target_ids)
        if missing:
            sys.stderr.write(yellow("check failed: ") + "%d target model(s) missing token limits in settings.json / jetski_state.pbtxt\n" % len(missing))
            for mid in missing:
                sys.stderr.write("  missing: %s\n" % mid)
            return 1
        print(green("check passed: ") + "all %d target model(s) are configured with positive token limits" % len(target_ids))
        return 0

    sync_catalog = catalog
    if extra_router_models:
        sync_catalog = dict(catalog)
        sync_catalog["models"] = list(catalog.get("models") or []) + extra_router_models

    if getattr(args, "dry_run", False):
        missing = validate_custom_models_configured(target_ids)
        print("[dry-run] target models : %d" % len(target_ids))
        print("[dry-run] already valid : %d" % (len(target_ids) - len(missing)))
        print("[dry-run] to be synced  : %d" % len(missing))
        if missing:
            print("[dry-run] models that would be added/updated:")
            by_id = {m["id"]: m for m in sync_catalog.get("models", []) if isinstance(m, dict) and "id" in m}
            for mid in missing:
                m = by_id.get(mid) or {}
                ctx = m.get("context") or m.get("context_length") or 131072
                out_tok = m.get("max_output") or m.get("max_output_length") or 8192
                print("  + %s (maxTokens: %d, maxOutputTokens: %d)" % (mid, ctx, out_tok))
        return 0

    count = sync_custom_models(sync_catalog, target_ids)
    print(green("synced ") + "%d model(s) into %s and %s" % (count, AGY_SETTINGS_PATH, AGY_STATE_PATH))
    return 0


def cmd_init(args) -> int:
    cfg = load_config()
    save_key = bool(getattr(args, "save_key", False))
    print()
    print(bold("nearai_agy init"))
    if not cfg.get("api_key") and not os.environ.get("NEAR_AI_KEY"):
        if sys.stdin.isatty():
            key = resolve_api_key(cfg, prompt=True, save=True if save_key else None)
            if not key:
                warn("no key entered; you can set NEAR_AI_KEY later")
        else:
            warn("not a TTY and NEAR_AI_KEY is unset; skipping key entry")
    else:
        print(green("  api key already available"))

    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    LAUNCHER_DIR.mkdir(parents=True, exist_ok=True)

    # Only persist an env-provided NEAR_AI_KEY to disk when explicitly requested via --save-key.
    env_key_raw = os.environ.get("NEAR_AI_KEY", "")
    if save_key and not cfg.get("api_key") and env_key_raw.strip():
        try:
            cfg["api_key"] = _validate_api_key(env_key_raw)
        except ValueError as exc:
            die(str(exc))
        save_config(cfg)
        print("  wrote %s (mode 600)" % CONFIG_PATH)
    elif not CONFIG_PATH.exists():
        save_config(cfg)
        print("  wrote %s (mode 600)" % CONFIG_PATH)
        if env_key_raw.strip() and not cfg.get("api_key"):
            info("NEAR_AI_KEY from environment was kept ephemeral (pass --save-key to persist in config.json)")
    elif env_key_raw.strip() and not cfg.get("api_key"):
        info("NEAR_AI_KEY from environment is kept ephemeral (pass --save-key to persist in config.json)")
    if not cfg.get("api_key"):
        warn("config has no api_key; launchers will need NEAR_AI_KEY in the environment")

    seeded = seed_default_profiles(PROFILE_DIR, overwrite=False)
    for path in seeded:
        print("  wrote %s" % path)

    print()
    print("  config : %s" % CONFIG_PATH)
    print("  profiles: %s" % PROFILE_DIR)
    print("  launchers: %s" % LAUNCHER_DIR)
    print()
    print("  next: ./nearai_agy.py list")
    print("        ./nearai_agy.py build lite")
    print()
    return 0


def cmd_list_profiles(args) -> int:
    if not PROFILE_DIR.is_dir():
        print("no profile directory at %s" % PROFILE_DIR)
        return 1
    names = sorted(PROFILE_DIR.glob("*.json"))
    if not names:
        print("no profiles in %s" % PROFILE_DIR)
        return 1
    print()
    for path in names:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            print("  %-12s " % path.stem + red("invalid JSON"))
            continue
        desc = data.get("description", "")
        if is_router_profile(data):
            print("  %-12s %s %s" % (bold(path.stem), cyan("[router]"), desc))
            n_up = len(data.get("upstreams") or {})
            n_rt = len(data.get("routes") or [])
            bits = ["upstreams=%d" % n_up, "routes=%d" % n_rt]
            if data.get("attestation_required"):
                bits.append("attestation-required")
            if data.get("max_spend_usd") is not None:
                bits.append("max-spend=$%s" % data["max_spend_usd"])
            print(dim("               " + " ".join(bits)))
            continue
        print("  %-12s %s" % (bold(path.stem), desc))
        sel = data.get("select") or {}
        bits = []
        if sel.get("family"):
            bits.append("family=" + ",".join(sel["family"]))
        if sel.get("provider"):
            bits.append("provider=" + ",".join(sel["provider"]))
        if sel.get("tools_only"):
            bits.append("tools-only")
        if sel.get("tee_only") or sel.get("private_only"):
            bits.append("tee-only")
        if data.get("count"):
            bits.append("count=%d" % data["count"])
        take = data.get("take") or {}
        if take.get("first"):
            bits.append("first=%d" % take["first"])
        if take.get("last"):
            bits.append("last=%d" % take["last"])
        if bits:
            print(dim("               " + " ".join(bits)))
    print()
    return 0



def add_filter_args(p, chat_default=True) -> None:
    p.add_argument("--provider", action="append", metavar="NAME",
                   help="only models from this provider (repeatable)")
    p.add_argument("--family", action="append", metavar="NAME",
                   help="only models whose id prefix matches (repeatable)")
    p.add_argument("--exclude", action="append", metavar="ID",
                   help="drop this exact model id (repeatable)")
    p.add_argument("--tools-only", action="store_true",
                   help="only models advertising tool support")
    p.add_argument("--tools-verified", action="store_true",
                   help="only models verified by live probe to execute tool calls")
    p.add_argument("--tee-only", "--private-only", dest="tee_only", action="store_true",
                   help="only hardware-attested TEE models (vllm / chutes / tinfoil)")
    p.add_argument("--ready-only", action="store_true",
                   help="only models the catalog marks is_ready (advisory only)")
    p.add_argument("--chat-only", dest="chat_only", action="store_true", default=chat_default,
                   help="only models that speak /chat/completions (default)")
    p.add_argument("--include-all-kinds", dest="chat_only", action="store_false",
                   help="include image/embedding/rerank/systemone models too")


class BridgeParser(argparse.ArgumentParser):
    groups = (
        ("Get started", "doctor init connect run"),
        ("Specialists, reviews & UI", "pro diff-review council ui"),
        ("GPUs, evaluation & local hardware", "colab local-model eval graduate"),
        ("Privacy, spend & status", "privacy ledger quota statusline"),
    )

    def format_help(self):
        return self._grouped_help(False)

    def format_help_all(self):
        return self._grouped_help(True)

    def _grouped_help(self, expanded):
        groups = list(self.groups)
        if expanded:
            aliases = "attestation-evidence sync_settings profiles test-systems"
            groups.extend([
                ("Profiles and diagnostics", "list list-profiles pick build refresh-frontiers "
                 "probe verify sync-settings smoke-test systems-test"),
                ("Attestation and utilities", "attest attest-route-check attest-evidence "
                 "verify-chat vision search transcribe"),
                ("Providers and integrations", "codex claude grok gateway mcp-serve a2a "
                 "adapter sidecar marketplace"),
            ])
            listed = set(aliases.split())
            for _, names in groups:
                listed.update(names.split())
            groups.extend([
                ("Compute and monitoring", " ".join(sorted(self.commands.choices.keys() - listed))),
                ("Compatibility aliases", aliases),
            ])
        descriptions = {a.dest: a.help.replace("%%", "%")
                        for a in self.commands._get_subactions()}
        formatter = self._get_formatter()
        formatter.add_usage(self.usage, self._actions, [])
        formatter.add_text(self.description)
        formatter.start_section("options")
        formatter.add_arguments(self._optionals._group_actions)
        formatter.end_section()
        lines = [formatter.format_help().rstrip()]
        for title, names in groups:
            lines.append(f"\n{title}:")
            for name in names.split():
                canonical = self.commands.choices[name].prog.split()[-1]
                description = descriptions.get(name, f"alias for {canonical}")
                lines.append(f"  {name:<21} {description}")
        lines.append("\nRun 'agy-bridge <command> --help' for command flags, "
                     "or 'agy-bridge --help-all' for all 48 commands.")
        return "\n".join(lines) + "\n"


def build_parser() -> BridgeParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--refresh", action="store_true", help="bypass the cache")
    common.add_argument("--offline", action="store_true", help="never touch the network")

    parser = BridgeParser(
        prog="agy-bridge",
        description="Extend Google Antigravity (CLI, IDE, and Desktop App) with additional models, specialist agents, multi-provider teams, and GPU compute.",
    )
    parser.add_argument("--version", action="version", version="agy-bridge " + VERSION)
    parser.add_argument("--help-all", action="store_true",
                        help="show all commands including advanced workflows and compatibility aliases")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND", parser_class=argparse.ArgumentParser)
    parser.commands = sub

    p_run = sub.add_parser("run", parents=[common], help="run Antigravity CLI, IDE, or Desktop App with a profile")
    p_run.add_argument("profile", help="profile name or path (e.g. qwen, anthropic)")
    p_run.add_argument("--target", choices=LAUNCH_TARGETS, default="cli",
                       help="Antigravity surface to launch: cli (default), ide, or app")
    p_run.add_argument("--isolated", action="store_true",
                       help="launch IDE/App with an isolated --user-data-dir so it runs side-by-side with an existing instance")
    p_run.add_argument("--direct", action="store_true",
                       help="bypass local parameter-stripping loopback proxy")
    p_run.add_argument("--allow-unverified", action="store_true",
                       help="explicitly bypass fail-closed attestation preflight on attestation_required profiles (keeps tee_only model filtering)")
    p_run.add_argument("--e2ee", action="store_true",
                       help="enable opt-in E2EE v4 enclave encryption via GatewayProxy (requires nearai-inference-sdk>=0.5.0)")
    p_run.add_argument("--e2ee-version", type=int, choices=[3, 4], default=None,
                       help="E2EE protocol version when --e2ee is active (default: profile or 4)")
    p_run.add_argument("--debug-proxy", action="store_true",
                       help="log redacted proxy request/error diagnostics to ~/.cache/nearai-agy/proxy_debug.log")
    p_run.add_argument("--proxy-log", metavar="FILE",
                       help="write redacted proxy request/error diagnostics (JSONL) to FILE")
    p_run.add_argument("--dlp", choices=DLP_MODES, default=None,
                       help="local outbound secret scanner mode on non-TEE routes (default: warn)")
    p_run.add_argument("--strict-dlp", action="store_true",
                       help="shorthand for --dlp block (rejects outbound non-TEE requests containing secrets)")
    p_run.add_argument("--privacy-filter", action="store_true",
                       help="enable Layer B TEE semantic check via openai/privacy-filter before non-TEE peers")
    p_run.add_argument("--allow-lan", dest="allow_lan", action="store_true",
                       help="authorize private RFC1918/.local LAN HTTP upstreams for router profiles")
    p_run.add_argument("--max-spend-usd", dest="max_spend_usd", default=None,
                       help="per-session hard USD SpendFuse limit (overrides profile max_spend_usd; incompatible with --direct)")
    p_run.add_argument("agy_args", nargs=argparse.REMAINDER,
                       help="arguments passed through to agy / Antigravity IDE / Desktop App")
    p_run.set_defaults(func=cmd_run)

    p_refresh = sub.add_parser(
        "refresh-frontiers",
        parents=[common],
        help="refresh catalog, probe frontier models with tool validation, and resolve latest:* selectors",
    )
    p_refresh.add_argument("--force", action="store_true", help="re-probe even if cached verdicts are fresh")
    p_refresh.add_argument("--no-probe", action="store_true", help="refresh catalog and resolve selectors without probing")
    p_refresh.add_argument("--no-validate-tools", dest="validate_tools", action="store_false", default=True,
                           help="skip tool-calling validation during frontier probes")
    p_refresh.add_argument("--json", action="store_true", help="emit JSON summary")
    p_refresh.set_defaults(func=cmd_refresh_frontiers)

    p_list = sub.add_parser("list", parents=[common], help="show the live catalog")
    add_filter_args(p_list)
    p_list.add_argument("--search", metavar="TEXT", help="substring match on model id")
    p_list.add_argument("--sort", choices=sorted(SORT_KEYS), default=None,
                        help="reorder the table (default: catalog order)")
    p_list.add_argument("--probe", action="store_true",
                        help="make a real request per model and show agy usability")
    p_list.add_argument("--agy-only", action="store_true",
                        help="with --probe: hide models agy cannot use")
    p_list.add_argument("--no-probe-cache", action="store_true",
                        help="ignore cached probe results and show catalog is_ready")
    p_list.set_defaults(func=cmd_list)

    p_probe = sub.add_parser("probe", parents=[common],
                             help="test which models actually work through agy")
    add_filter_args(p_probe)
    p_probe.add_argument("--search", metavar="TEXT", help="substring match on model id")
    p_probe.add_argument("--sort", choices=sorted(SORT_KEYS), default=None)
    p_probe.add_argument("--validate-tools", "--tools", dest="validate_tools", action="store_true",
                         help="send realistic function schema and verify structured tool_calls")
    p_probe.add_argument("--what-if", "--strip-effort", dest="what_if", action="store_true",
                         help="test with `reasoning_effort` stripped for anthropic/* "
                              "(does not overwrite default probe cache)")
    p_probe.add_argument("--retry-transient", action="store_true",
                         help="re-probe only models in the unknown/transient bucket")
    p_probe.set_defaults(func=cmd_probe)

    p_pick = sub.add_parser("pick", parents=[common], help="interactively select and build")
    add_filter_args(p_pick)
    p_pick.add_argument("--name", help="name of the launcher to write")
    p_pick.add_argument("--preselect-all", action="store_true",
                        help="start with every visible model selected")
    p_pick.add_argument("--tier-pro")
    p_pick.add_argument("--tier-flash")
    p_pick.add_argument("--tier-flash-lite")
    p_pick.add_argument("--model", help="default --model for the launcher")
    p_pick.add_argument("--strip-effort", action="store_true",
                        help="embed local reasoning_effort stripper shim for anthropic/*")
    p_pick.add_argument("--output-dir")
    p_pick.add_argument("--dry-run", action="store_true")
    p_pick.add_argument("--verify", action="store_true")
    p_pick.set_defaults(func=cmd_pick)

    p_build = sub.add_parser("build", parents=[common],
                             help="build a launcher from a profile or filters")
    p_build.add_argument("profile_or_name", nargs="?", help="profile name (without .json)")
    p_build.add_argument("--name", help="launcher name (defaults to the profile name)")
    p_build.add_argument("--target", choices=LAUNCH_TARGETS, default="cli",
                         help="target surface for the generated launcher: cli (default), ide, or app")
    p_build.add_argument("--all-targets", action="store_true",
                         help="build launchers for all targets (cli, ide, and app)")
    p_build.add_argument("--all-profiles", action="store_true",
                         help="rebuild every profile in profiles/")
    add_filter_args(p_build, chat_default=None)
    p_build.add_argument("--first", type=int, metavar="N", help="take the first N models")
    p_build.add_argument("--last", type=int, metavar="N", help="take the last N models")
    p_build.add_argument("--sort", choices=sorted(SORT_KEYS), default=None,
                         help="order before slicing (default: catalog order)")
    p_build.add_argument("--tier-pro")
    p_build.add_argument("--tier-flash")
    p_build.add_argument("--tier-flash-lite")
    p_build.add_argument("--model", help="default --model for the launcher")
    p_build.add_argument("--output-dir")
    p_build.add_argument("--dry-run", action="store_true", help="print the script only")
    p_build.add_argument("--verify", action="store_true",
                         help="run `agy models` afterwards and diff")
    p_build.add_argument("--strict", action="store_true",
                         help="exit non-zero if the selection overflows the cap")
    p_build.add_argument("--probe", action="store_true",
                         help="warn about models that agy cannot actually use")
    p_build.add_argument("--drop-probe-failures", action="store_true",
                         help="drop models that fail a live probe, replacing them")
    p_build.add_argument("--strip-effort", action="store_true",
                         help="embed local reasoning_effort stripper shim to unlock anthropic/*")
    p_build.set_defaults(func=cmd_build)

    p_smoke = sub.add_parser("smoke-test", parents=[common],
                             help="run live end-to-end smoke checks (budget, SSE stream, tools) through GatewayProxy")
    p_smoke.add_argument("--profile", help="test the default model of a specific profile (e.g. lite, qwen, private)")
    p_smoke.add_argument("--all-profiles", action="store_true",
                         help="test the default model of every profile in profiles/")
    p_smoke.add_argument("--models", help="comma-separated list of model IDs to smoke-test")
    p_smoke.add_argument("--e2ee", action="store_true",
                         help="enable opt-in E2EE v4 encryption during smoke-test")
    p_smoke.add_argument("--e2ee-version", type=int, choices=[3, 4], default=4,
                         help="E2EE protocol version when --e2ee is active (default: 4)")
    p_smoke.add_argument("--skip-tools", action="store_true",
                         help="skip tool-calling check (budget + SSE stream only)")
    p_smoke.add_argument("--timeout", type=int, default=45,
                         help="per-request timeout in seconds (default: 45)")
    p_smoke.set_defaults(func=cmd_smoke_test)

    p_verify = sub.add_parser("verify", parents=[common],
                              help="verify NEAR AI gateway & model TEE attestation")
    p_verify.add_argument("model", nargs="?", help="optional model id to attest")
    p_verify.add_argument("--json", action="store_true", help="print raw JSON report and pins")
    p_verify.set_defaults(func=cmd_verify)

    def _add_measurement_pin_flags(subp):
        subp.add_argument("--pin-mr-td", dest="pin_mr_td", default=None,
                          help="caller-pinned gateway TDX MRTD (96 hex chars; requires crypto verification)")
        subp.add_argument("--pin-mr-config-id", dest="pin_mr_config_id", default=None,
                          help="caller-pinned gateway TDX MRCONFIGID (96 hex chars; requires crypto verification)")
        subp.add_argument("--pin-rt-mr3", dest="pin_rt_mr3", default=None,
                          help="caller-pinned gateway TDX RTMR3 (96 hex chars; requires crypto verification)")
        subp.add_argument("--pin-model-mr-td", dest="pin_model_mr_td", default=None,
                          help="caller-pinned model TDX MRTD (96 hex chars; requires crypto verification)")
        subp.add_argument("--pin-model-mr-config-id", dest="pin_model_mr_config_id", default=None,
                          help="caller-pinned model TDX MRCONFIGID (96 hex chars; requires crypto verification)")
        subp.add_argument("--pin-model-rt-mr3", dest="pin_model_rt_mr3", default=None,
                          help="caller-pinned model TDX RTMR3 (96 hex chars; requires crypto verification)")
        subp.add_argument("--ita-policy-id", dest="ita_policy_id", action="append", default=None,
                          help="caller-pinned Intel Trust Authority policy UUID (repeatable; requires crypto verification)")
        subp.add_argument("--ita-jwks-url", dest="ita_jwks_url", default=None,
                          help="allowlisted Intel Trust Authority JWKS URL (portal[.eu].trustauthority.intel.com/certs)")
        subp.add_argument("--pccs-url", dest="pccs_url", default=None,
                          help="optional HTTPS (or loopback HTTP) PCCS/PCS URL for TDX collateral")

    p_route = sub.add_parser("attest-route-check", parents=[common],
                             help="fail-closed preflight for opt-in attestation routing")
    p_route.add_argument("model", nargs="?", help="optional model id")
    p_route.add_argument("--provider", default="", help="optional attestation provider")
    p_route.add_argument("--verify-crypto", action="store_true",
                         help="run cryptographic TDX/GPU verifiers (requires optional verifier deps)")
    p_route.add_argument("--allow-out-of-date-tcb", action="store_true",
                         help="accept OutOfDate TDX TCB status in addition to UpToDate")
    _add_measurement_pin_flags(p_route)
    p_route.set_defaults(func=cmd_attest_route_check)

    p_evidence = sub.add_parser("attest-evidence", aliases=["attestation-evidence"], parents=[common],
                                help="collect nonce/TLS-bound attestation evidence")
    p_evidence.add_argument("model", nargs="?", help="optional model id")
    p_evidence.add_argument("--provider", default="", help="optional attestation provider")
    p_evidence.add_argument("--no-tls-fingerprint", action="store_true",
                            help="do not request or require TLS fingerprint binding")
    p_evidence.add_argument("--verify-crypto", action="store_true",
                            help="run cryptographic TDX/GPU verifiers (requires optional verifier deps)")
    p_evidence.add_argument("--allow-out-of-date-tcb", action="store_true",
                            help="accept OutOfDate TDX TCB status in addition to UpToDate")
    _add_measurement_pin_flags(p_evidence)
    p_evidence.add_argument("--json", action="store_true", help="print raw JSON evidence")
    p_evidence.set_defaults(func=cmd_attest_evidence)

    p_verify_chat = sub.add_parser("verify-chat", parents=[common],
                                   help="run an attested /chat/completions call and verify /signature/{chat_id}")
    p_verify_chat.add_argument("model", help="canonical model id (e.g. Qwen/Qwen3.8-27B)")
    p_verify_chat.add_argument("--prompt", default="Reply with OK.", help="test prompt to send")
    p_verify_chat.add_argument("--signing-algo", choices=["ecdsa", "ed25519"], default="ecdsa",
                               help="signature algorithm to request (default: ecdsa)")
    p_verify_chat.add_argument("--no-verify-crypto", action="store_true",
                               help="skip TDX/GPU preflight quote verification")
    p_verify_chat.add_argument("--allow-out-of-date-tcb", action="store_true",
                               help="accept OutOfDate TDX TCB status in addition to UpToDate")
    p_verify_chat.add_argument("--no-tls-fingerprint", action="store_true",
                               help="do not request or require TLS fingerprint binding")
    _add_measurement_pin_flags(p_verify_chat)
    p_verify_chat.add_argument("--json", action="store_true", help="print raw JSON result")
    p_verify_chat.set_defaults(func=cmd_verify_chat)

    p_attest = sub.add_parser(
        "attest",
        parents=[common],
        help="verify standalone hardware-attested tokens (gcp-cs, ita)",
    )
    attest_sub = p_attest.add_subparsers(dest="attest_command")

    p_att_gcp = attest_sub.add_parser(
        "gcp-cs",
        parents=[common],
        help="verify a GCP Confidential Space (H100) OIDC/EAT token against pinned policy",
    )
    p_att_gcp.add_argument("--token-file", dest="token_file", default=None,
                           help="path to a regular non-symlink file containing the JWT (<= 128 KiB)")
    p_att_gcp.add_argument("--token-stdin", dest="token_stdin", action="store_true",
                           help="read the JWT from stdin (<= 128 KiB)")
    p_att_gcp.add_argument("--audience", required=True, help="expected aud claim")
    p_att_gcp.add_argument("--nonce", required=True, help="expected eat_nonce value")
    p_att_gcp.add_argument("--image-digest", dest="image_digest", required=True,
                           help="pinned container image digest (sha256:<64 hex chars>)")
    p_att_gcp.add_argument("--hwmodel", action="append", default=None,
                           help="allowed CPU hwmodel (repeatable; default TDX/SEV/SEV-SNP)")
    p_att_gcp.add_argument("--gpu-hwmodel", dest="gpu_hwmodel", default="GCP_NVIDIA_H100",
                           help="expected GPU hwmodel (default: GCP_NVIDIA_H100)")
    p_att_gcp.add_argument("--no-require-gpu", dest="no_require_gpu", action="store_true",
                           help="opt out of submods.nvidia_gpu verification")
    p_att_gcp.add_argument("--no-require-secboot", dest="no_require_secboot", action="store_true",
                           help="opt out of requiring secboot == true")
    p_att_gcp.add_argument("--swname", default="CONFIDENTIAL_SPACE",
                           help="expected swname claim (default: CONFIDENTIAL_SPACE)")
    p_att_gcp.add_argument("--image-reference", dest="image_reference", default=None,
                           help="optional expected submods.container.image_reference")
    p_att_gcp.add_argument("--service-account", dest="service_account", action="append", default=None,
                           help="expected google_service_accounts entry (repeatable)")
    p_att_gcp.add_argument("--jwks-url", dest="jwks_url", default=None,
                           help="override allowlisted GCP Confidential Space JWKS URL")
    p_att_gcp.add_argument("--leeway", type=float, default=0.0,
                           help="allowed clock-skew leeway in seconds [0, 60]")
    p_att_gcp.add_argument("--json", dest="json_out", action="store_true", help="emit JSON result")
    p_att_gcp.set_defaults(func=cmd_attest_gcp_cs)

    p_att_ita = attest_sub.add_parser(
        "ita",
        parents=[common],
        help="verify a standalone Intel Trust Authority (ITA) JWT with caller-pinned policies",
    )
    p_att_ita.add_argument("--token-file", dest="token_file", default=None,
                           help="path to a regular non-symlink file containing the JWT (<= 128 KiB)")
    p_att_ita.add_argument("--token-stdin", dest="token_stdin", action="store_true",
                           help="read the JWT from stdin (<= 128 KiB)")
    p_att_ita.add_argument("--policy-id", dest="policy_id", action="append", required=True,
                           help="caller-pinned ITA policy UUID (repeatable, max 10)")
    p_att_ita.add_argument("--jwks-url", dest="jwks_url", default=None,
                           help="allowlisted ITA JWKS URL (portal[.eu].trustauthority.intel.com/certs)")
    p_att_ita.add_argument("--nonce", default=None, help="optional expected nonce (eat_nonce or verifier_nonce.val)")
    p_att_ita.add_argument("--pin-mr-td", dest="pin_mr_td", default=None,
                           help="caller-pinned TDX MRTD (96 hex chars)")
    p_att_ita.add_argument("--pin-mr-config-id", dest="pin_mr_config_id", default=None,
                           help="caller-pinned TDX MRCONFIGID (96 hex chars)")
    p_att_ita.add_argument("--pin-rt-mr3", dest="pin_rt_mr3", default=None,
                           help="caller-pinned TDX RTMR3 (96 hex chars)")
    p_att_ita.add_argument("--allow-out-of-date-tcb", dest="allow_out_of_date_tcb", action="store_true",
                           help="accept OutOfDate TCB status in addition to UpToDate")
    p_att_ita.add_argument("--allow-unmatched-policies", dest="allow_unmatched_policies", action="store_true",
                           help="allow non-empty policy_ids_unmatched when pinned policies matched")
    p_att_ita.add_argument("--leeway", type=float, default=0.0,
                           help="allowed clock-skew leeway in seconds [0, 60]")
    p_att_ita.add_argument("--json", dest="json_out", action="store_true", help="emit JSON result")
    p_att_ita.set_defaults(func=cmd_attest_ita)

    p_doctor = sub.add_parser("doctor", parents=[common], help="health check")
    p_doctor.add_argument("--save-cap", action="store_true",
                          help="store the detected model cap in the config")
    p_doctor.add_argument("--swarm", action="store_true",
                          help="run read-only pre-flight checks for /swarm sessions")
    p_doctor.add_argument("--profile", default=None,
                          help="with --swarm: validate a specific profile and attestation preflight")
    p_doctor.add_argument("--json", dest="json_out", action="store_true",
                          help="with --swarm: emit structured JSON report")
    p_doctor.set_defaults(func=cmd_doctor)

    p_init = sub.add_parser("init", parents=[common], help="store the API key, seed profiles")
    p_init.add_argument("--save-key", action="store_true",
                        help="persist NEAR_AI_KEY (from environment or prompt) into config.json (mode 0600)")
    p_init.set_defaults(func=cmd_init)

    p_sync = sub.add_parser("sync-settings", parents=[common],
                            help="sync model token limits into agy settings.json")
    for p in [p_sync, sub.add_parser("sync_settings", parents=[common],
                                     help="alias for sync-settings")]:
        p.add_argument("--models", help="comma-separated list of model IDs to sync")
        p.add_argument("--all-catalog", action="store_true",
                       help="sync all chat models from the live catalog")
        p.add_argument("--check", action="store_true",
                       help="read-only audit reporting whether target models are configured")
        p.add_argument("--dry-run", action="store_true",
                       help="show models that would be added/updated without modifying files")
        p.set_defaults(func=cmd_sync_settings)

    p_prof = sub.add_parser("list-profiles", parents=[common], help="show available profiles")
    p_prof.set_defaults(func=cmd_list_profiles)
    sub.add_parser("profiles", parents=[common], help="alias for list-profiles").set_defaults(
        func=cmd_list_profiles)

    p_systest = sub.add_parser("systems-test", parents=[common],
                               help="run full end-to-end systems test against NEAR AI gateway")
    for p in [p_systest, sub.add_parser("test-systems", parents=[common],
                                        help="alias for systems-test")]:
        p.add_argument("--profile", help="test models from a specific profile (e.g. qwen, frontier)")
        p.add_argument("--models", help="comma-separated list of model IDs to test")
        p.add_argument("--all-catalog", action="store_true",
                       help="test all chat models in the live catalog (default)")
        p.add_argument("--skip-tools", action="store_true",
                       help="skip function-calling / tool validation (ping only)")
        p.add_argument("--workers", type=int, default=3,
                       help="number of concurrent worker threads (default: 3)")
        p.add_argument("--json", dest="json_path", metavar="FILE",
                       help="save full JSON report to specified file")
        p.add_argument("--update-cache", action="store_true",
                       help="update probe cache with test results")
        p.add_argument("--limit", type=int, default=None,
                       help="limit number of models tested (useful for quick smoke runs)")
        p.set_defaults(func=cmd_systems_test)

    p_pro = sub.add_parser("pro", parents=[common], help="manage Agy Pro plugin and external subagents")
    pro_sub = p_pro.add_subparsers(dest="pro_command")

    p_pro_setup = pro_sub.add_parser("setup", parents=[common], help="install Agy Pro plugin and subagents")
    p_pro_setup.add_argument("--workspace", action="store_true",
                             help="install to workspace (.agents/plugins/nearai) instead of global (~/.gemini/config/plugins/nearai)")
    p_pro_setup.add_argument("--path", help="custom target plugin directory")
    p_pro_setup.add_argument("--force", action="store_true", help="overwrite existing files")
    p_pro_setup.add_argument("--dry-run", action="store_true", help="show actions without modifying files")
    p_pro_setup.add_argument("--models", help="additional comma-separated model IDs to register")
    p_pro_setup.add_argument("--with-swarm", dest="with_swarm", action="store_true",
                             help="opt-in: install the agy-swarm Coordinator skill")
    p_pro_setup.set_defaults(func=cmd_pro_setup)

    p_pro_list = pro_sub.add_parser("list", parents=[common], help="list installed NEAR AI subagents and status")
    p_pro_list.add_argument("--workspace", action="store_true", help="check workspace (.agents/plugins/nearai)")
    p_pro_list.add_argument("--path", help="custom plugin directory to inspect")
    p_pro_list.set_defaults(func=cmd_pro_list)

    p_pro_exec = pro_sub.add_parser("exec", parents=[common], help="execute non-MCP subagent bridge request")
    p_pro_exec.add_argument("--model", default=None, help="exact target model ID (overrides --profile/--budget)")
    p_pro_exec.add_argument("--profile", help="resolve model from profiles/<name>.json (e.g. lite, qwen, private, anthropic, frontier)")
    p_pro_exec.add_argument("--tier", choices=["pro", "flash", "flash_lite"], help="select a tier from --profile (pro, flash, flash_lite)")
    p_pro_exec.add_argument("--budget", choices=["cheap", "balanced", "frontier"], help="dynamically pick model by cost/capability tier from catalog")
    p_pro_exec.add_argument("--tee", action="store_true", help="restrict dynamic selection or --list-models to hardware-attested TEE models")
    p_pro_exec.add_argument("--min-context", dest="min_context", help="minimum context window for dynamic selection or --list-models (e.g. 256k, 500k, 1m)")
    p_pro_exec.add_argument("--list-models", action="store_true", help="list available NEAR AI models with pricing/TEE status and exit")
    p_pro_exec.add_argument("--sort", choices=["catalog", "cheap", "context", "expensive", "name", "price_completion", "price_prompt"], default="cheap", help="sort order for --list-models (default: cheap)")
    p_pro_exec.add_argument("--search", help="substring filter on model ID for --list-models")
    p_pro_exec.add_argument("--prompt", help="prompt text")
    p_pro_exec.add_argument("--file", "-f", dest="input_file", help="read prompt or data from file")
    p_pro_exec.add_argument("--system", help="system instructions for subagent")
    p_pro_exec.add_argument("--json", dest="json_out", action="store_true", help="emit output as JSON")
    p_pro_exec.add_argument("--out", metavar="PATH", default=None, help="stream output directly to PATH atomically (mode 0600)")
    p_pro_exec.add_argument("--ack-json", dest="ack_json", action="store_true", help="emit a single bounded JSON ack (<=2 KiB) to stdout (requires --out)")
    p_pro_exec.add_argument("--delegation-receipt", dest="delegation_receipt", action="store_true", help="emit a minimal allowlisted UC16 delegation receipt JSON line to stdout (requires --out)")
    p_pro_exec.add_argument("--fresh-context", dest="fresh_context", action="store_true", help="build a single-turn zero-history message list with zero ambient context")
    p_pro_exec.add_argument("--context-file", dest="context_file", metavar="PATH", default=None, help="read context from file (scanned before dispatch when --strict-dlp is enabled)")
    p_pro_exec.add_argument("--strict-dlp", dest="strict_dlp", action="store_true", help="fail closed (exit 2) if Layer A detects secrets before network dispatch")
    p_pro_exec.add_argument("--artifact-root", dest="artifact_root", metavar="DIR", default=None, help="restrict --out destination to DIR")
    p_pro_exec.add_argument("--stream", action="store_true", default=True, help="stream SSE output (default: True)")
    p_pro_exec.add_argument("--no-stream", dest="stream", action="store_false", help="buffer response and print all at once")
    p_pro_exec.add_argument("--e2ee", action="store_true", help="enable opt-in E2EE v4 enclave encryption (requires nearai-inference-sdk>=0.5.0)")
    p_pro_exec.add_argument("--e2ee-version", type=int, choices=[3, 4], default=4, help="E2EE protocol version (default: 4)")
    p_pro_exec.add_argument("--show-reasoning", action="store_true", help="stream reasoning_content deltas to stderr")
    p_pro_exec.add_argument("--reasoning-effort", dest="reasoning_effort", choices=["none", "low", "medium", "high"], default=None, help="optional reasoning effort hint (auto-stripped if rejected by model)")
    p_pro_exec.add_argument("--max-tokens", dest="max_tokens", type=int, default=None, help="optional max completion tokens")
    p_pro_exec.add_argument("--max-retries", dest="max_retries", type=int, default=3, help="max retries with exponential backoff on HTTP 429/502/503/504 (default: 3, 0 to disable)")
    p_pro_exec.add_argument("--timeout", type=int, default=300, help="request timeout in seconds (default: 300)")
    p_pro_exec.set_defaults(func=cmd_pro_exec)

    p_pro_uninst = pro_sub.add_parser("uninstall", parents=[common], help="uninstall Agy Pro plugin")
    p_pro_uninst.add_argument("--workspace", action="store_true", help="uninstall from workspace")
    p_pro_uninst.add_argument("--path", help="custom plugin directory to remove")
    p_pro_uninst.add_argument("--dry-run", action="store_true", help="show actions without removing files")
    p_pro_uninst.set_defaults(func=cmd_pro_uninstall)

    p_pro_bench = pro_sub.add_parser("benchmark", parents=[common],
                                     help="run empirical benchmark across task domains")
    p_pro_bench.add_argument("--models", help="comma-separated model IDs to benchmark")
    p_pro_bench.add_argument("--tasks", help="comma-separated task IDs to run")
    p_pro_bench.add_argument("--json", dest="json_path", help="save benchmark JSON report to file")
    p_pro_bench.add_argument("--timeout", type=int, default=60, help="request timeout in seconds (default: 60)")
    p_pro_bench.set_defaults(func=cmd_pro_benchmark)

    p_pro_recom = pro_sub.add_parser("recommend", parents=[common],
                                     help="recommend optimal model and skill for task")
    p_pro_recom.add_argument("query", nargs="?", default="", help="task description, keyword, or domain category")
    p_pro_recom.add_argument("--json", dest="as_json", action="store_true", help="output recommendation in JSON format")
    p_pro_recom.set_defaults(func=cmd_pro_recommend)

    p_pro_add = pro_sub.add_parser("add", parents=[common], help="register a new custom subagent targeting a model")
    p_pro_add.add_argument("--name", required=True, help="subagent name (e.g. nearai-kimi or kimi)")
    p_pro_add.add_argument("--model", required=True, help="target model ID (e.g. moonshotai/kimi-k3)")
    p_pro_add.add_argument("--role", help="short 2-5 word role description")
    p_pro_add.add_argument("--description", help="detailed task description for subagent")
    p_pro_add.add_argument("--workspace", action="store_true", help="install to workspace instead of global")
    p_pro_add.add_argument("--path", help="custom plugin directory")
    p_pro_add.set_defaults(func=cmd_pro_add)

    p_pro_rm = pro_sub.add_parser("remove", parents=[common], help="remove an installed subagent")
    p_pro_rm.add_argument("name", help="subagent name to remove")
    p_pro_rm.add_argument("--workspace", action="store_true", help="remove from workspace instead of global")
    p_pro_rm.add_argument("--path", help="custom plugin directory")
    p_pro_rm.set_defaults(func=cmd_pro_remove)

    p_pro_led = pro_sub.add_parser("ledger", parents=[common], help="display subagent token usage and spending ledger")
    p_pro_led.add_argument("--by-peer", action="store_true", help="aggregate spend and estimated savings by peer")
    p_pro_led.add_argument("--by-worktree", action="store_true", help="aggregate spend and estimated savings by worktree")
    p_pro_led.add_argument("--session", metavar="ID", help="filter entries by session_id")
    p_pro_led.add_argument("--since", metavar="WINDOW", help="filter entries (e.g. 30d, 24h, YYYY-MM-DD, all)")
    p_pro_led.add_argument("--json", dest="json_out", action="store_true", help="dump ledger records as JSON")
    p_pro_led.add_argument("--clear", action="store_true", help="reset/clear the usage ledger")
    p_pro_led.set_defaults(func=cmd_pro_ledger)

    p_ledger = sub.add_parser("ledger", parents=[common], help="display unified cross-peer token usage, spend, and local savings")
    p_ledger.add_argument("--by-peer", action="store_true", help="aggregate spend and estimated local savings by peer")
    p_ledger.add_argument("--by-worktree", action="store_true", help="aggregate spend and estimated local savings by worktree")
    p_ledger.add_argument("--session", metavar="ID", help="filter entries by session_id")
    p_ledger.add_argument("--since", "--window", dest="since", metavar="WINDOW", help="filter entries (e.g. 30d, 24h, YYYY-MM-DD, all)")
    p_ledger.add_argument("--json", dest="json_out", action="store_true", help="emit structured JSON summary and entries")
    p_ledger.add_argument("--clear", action="store_true", help="reset/clear the usage ledger")
    p_ledger.set_defaults(func=cmd_ledger)

    p_quota = sub.add_parser("quota", parents=[common], help="inspect live sanctioned quotas and local usage/savings ledger")
    p_quota.add_argument("--json", dest="json_out", action="store_true", help="emit quota snapshot as JSON")
    p_quota.add_argument("--check-local", dest="check_local", action="store_true", help="probe configured local/LAN OpenAI-compatible endpoints")
    p_quota.add_argument("--timeout", type=float, default=DEFAULT_QUOTA_TIMEOUT, help=f"total probe timeout in seconds (default: {DEFAULT_QUOTA_TIMEOUT:g})")
    p_quota.add_argument("--save-snapshot", dest="save_snapshot", metavar="PATH", help="atomically save quota snapshot JSON (mode 0600)")
    p_quota.add_argument("--diff-snapshot", dest="diff_snapshot", metavar="PATH", help="diff current snapshot against a saved baseline JSON")
    p_quota.set_defaults(func=cmd_quota)

    def _add_council_flags(p):
        p.add_argument("--preset", choices=sorted(COUNCIL_PRESETS), default="frontier",
                       help="built-in review panel preset (default: frontier)")
        p.add_argument("--template", choices=COUNCIL_TEMPLATES, default="review",
                       help="review template: review (default) or debug-hypotheses")
        p.add_argument("--models", metavar="M1,M2,...", help="comma-separated override of 2-4 model IDs")
        p.add_argument("--tee-only", action="store_true", help="enforce 100%% hardware-TEE panel membership")
        p.add_argument("--files", nargs="+", metavar="PATH", help="include file contents in the review input")
        p.add_argument("--diff", action="store_true", help="include working tree git diff")
        p.add_argument("--staged", action="store_true", help="include staged git diff (--staged)")
        p.add_argument("--range", dest="range_spec", metavar="REV_RANGE", help="include git diff for a commit range")
        p.add_argument("--diff-file", metavar="PATH", help="read diff from a file instead of running git diff")
        p.add_argument(
            "--evidence",
            action="append",
            default=None,
            metavar="[KIND:]PATH",
            help=(
                "attach sanitized runtime evidence file (repeatable; "
                f"optional kind prefix: {', '.join(EVIDENCE_KINDS)})"
            ),
        )
        p.add_argument("--local-url", metavar="URL", help="OpenAI-compatible base URL for local:<model> entries")
        p.add_argument("--allow-lan", action="store_true", help="allow RFC1918/mDNS LAN URLs for --local-url")
        p.add_argument("--timeout", type=float, default=90.0, help="per-model request timeout in seconds (default: 90)")
        p.add_argument("--dlp", choices=DLP_MODES, default=None,
                       help="local outbound secret scanner mode on non-TEE panels (default: warn)")
        p.add_argument("--strict-dlp", action="store_true",
                       help="shorthand for --dlp block (rejects non-TEE council requests containing secrets)")
        p.add_argument("--privacy-filter", action="store_true",
                       help="enable Layer B TEE semantic check via openai/privacy-filter before non-TEE panels")
        p.add_argument("--json", dest="json_out", action="store_true", help="emit structured JSON report")
        p.add_argument("-o", "--output", "--out", dest="output", metavar="PATH", help="write Markdown or JSON report to file atomically (mode 0600)")
        p.add_argument("--ack-json", dest="ack_json", action="store_true", help="emit a single bounded JSON ack (<=2 KiB) to stdout (requires --out/-o)")
        p.add_argument("--artifact-root", dest="artifact_root", metavar="DIR", default=None, help="restrict --out/-o destination to DIR")

    p_council = sub.add_parser(
        "council",
        parents=[common],
        help="run multi-model adversarial review across 2-4 models with consensus synthesis",
    )
    p_council.add_argument("prompt", nargs="*", help="review prompt / focus question")
    _add_council_flags(p_council)
    p_council.set_defaults(func=cmd_council)

    p_diff_rev = sub.add_parser(
        "diff-review",
        parents=[common],
        help="run multi-model adversarial review on git diff (staged/unstaged/commit range)",
    )
    p_diff_rev.add_argument("--prompt", dest="prompt", help="optional review focus question alongside the diff")
    _add_council_flags(p_diff_rev)
    p_diff_rev.set_defaults(func=cmd_diff_review)

    p_mcp = sub.add_parser(
        "mcp-serve",
        parents=[common],
        help="run stdio MCP server exposing TEE attestation preflight, privacy_filter, and council_review",
    )
    p_mcp.add_argument("--gateway", help="override default NEAR AI gateway URL")
    p_mcp.add_argument("--local-url", dest="local_url", help="local OpenAI-compatible URL for local:* council models")
    p_mcp.add_argument("--allow-lan", dest="allow_lan", action="store_true", help="allow private/LAN IP URLs for --local-url")
    p_mcp.add_argument("--enable-swarm-tools", dest="enable_swarm_tools", action="store_true", help="opt-in: expose quota_status and root-jailed semantic_search tools")
    p_mcp.add_argument("--search-root", dest="search_root", help="root directory jail for semantic_search when --enable-swarm-tools is set")
    p_mcp.add_argument("--print-config", dest="print_config", action="store_true", help="print ready-to-paste mcpServers JSON snippet and exit")
    p_mcp.add_argument("--enable-ui", action="store_true", help="enable Assistant MCP App")
    p_mcp.add_argument("--ui-html", help="override Assistant HTML resource")
    p_mcp.add_argument("--untrusted-workspace", dest="untrusted_workspace", action="store_true",
                       help="block git diff execution and outside-cwd paths in council_review")
    p_mcp.add_argument("--allow-tools", dest="allow_tools", default=None,
                       help="comma-separated server-side allowlist of exposed MCP tool names")
    p_mcp.add_argument("--caller-role", dest="caller_role", choices=["host", "external"], default=None,
                       help="server-side caller role (default: host on stdio, external on http; external blocks app-only UI tools)")
    p_mcp.add_argument("--transport", choices=["stdio", "http"], default="stdio",
                       help="MCP transport: stdio (default, local-only) or Watch-status opt-in http")
    p_mcp.add_argument("--allow-http-mcp", dest="allow_http_mcp", action="store_true",
                       help="explicit opt-in required to run Watch-status --transport http")
    p_mcp.add_argument("--http-host", dest="http_host", default="127.0.0.1",
                       help="bind address for --transport http (default: 127.0.0.1; no 0.0.0.0/::)")
    p_mcp.add_argument("--http-port", dest="http_port", type=int, default=8765,
                       help="TCP port for --transport http (default: 8765)")
    p_mcp.add_argument("--allow-http-lan", dest="allow_http_lan", action="store_true",
                       help="opt-in: allow RFC1918 LAN or Tailnet CGNAT bind IP for --transport http")
    p_mcp.add_argument("--http-auth-token-env", dest="http_auth_token_env", default=None,
                       help="env var holding a dedicated >=32-char Bridge bearer token for --transport http")
    p_mcp.add_argument("--http-auth-token-file", dest="http_auth_token_file", default=None,
                       help="mode-0600 file holding a dedicated >=32-char Bridge bearer token for --transport http")
    p_mcp.add_argument("--ephemeral-http-token", dest="ephemeral_http_token", action="store_true",
                       help="generate a fresh in-memory >=32-char bearer token for --transport http")
    p_mcp.add_argument("--ephemeral-token-file", dest="ephemeral_token_file", default=None,
                       help="optional mode-0600 path to save generated ephemeral HTTP MCP bearer token")
    p_mcp.set_defaults(func=cmd_mcp_serve)

    p_vision = sub.add_parser(
        "vision",
        parents=[common],
        help="analyze an image/screenshot using a hardware-TEE vision model",
    )
    p_vision.add_argument("image", help="path to image file (PNG, JPEG, WebP, GIF)")
    p_vision.add_argument("--prompt", default=DEFAULT_VISION_PROMPT, help="question or instruction for image analysis")
    p_vision.add_argument("--model", default=DEFAULT_VISION_MODEL, help=f"TEE vision model ID (default: {DEFAULT_VISION_MODEL})")
    p_vision.add_argument("--gateway", help="override NEAR AI gateway URL")
    p_vision.add_argument("--max-tokens", dest="max_tokens", type=int, default=2048, help="max response tokens (default: 2048)")
    p_vision.add_argument("--timeout", type=int, default=120, help="request timeout in seconds (default: 120)")
    p_vision.add_argument("--json", dest="json_out", action="store_true", help="emit JSON output")
    p_vision.set_defaults(func=cmd_vision)

    p_search = sub.add_parser(
        "search",
        parents=[common],
        help="private hardware-TEE or local semantic code search (index, query, purge, status)",
    )
    search_sub = p_search.add_subparsers(dest="search_command")

    p_search_index = search_sub.add_parser(
        "index",
        parents=[common],
        help="index a directory into a local SQLite vector store using TEE or local embeddings",
    )
    p_search_index.add_argument("directory", nargs="?", default=".", help="directory to index (default: .)")
    p_search_index.add_argument("--index", help="custom SQLite index path")
    p_search_index.add_argument("--model", default=None, help=f"embedding model ID (default: {DEFAULT_EMBED_MODEL} for tee, {DEFAULT_LOCAL_EMBED_MODEL} for local)")
    p_search_index.add_argument("--backend", choices=VALID_SEARCH_BACKENDS, default="tee", help="embedding backend: tee (default) or local")
    p_search_index.add_argument("--local-url", dest="local_url", default=None, help="local OpenAI-compatible base URL when --backend local")
    p_search_index.add_argument("--allow-lan", dest="allow_lan", action="store_true", help="allow private RFC1918/.local HTTP URLs for --local-url")
    p_search_index.add_argument("--rebuild", action="store_true", help="clear existing chunks and re-embed (required when switching model/backend)")
    p_search_index.add_argument("--per-model-index", dest="per_model_index", action="store_true", help="store vectors in .agy_search_index.<sha8>.sqlite per model")
    p_search_index.add_argument("--batch-size", dest="batch_size", type=int, default=16, help="embedding batch size (default: 16)")
    p_search_index.add_argument("--gateway", help="override NEAR AI gateway URL")
    p_search_index.add_argument("--timeout", type=int, default=60, help="request timeout in seconds (default: 60)")
    p_search_index.add_argument("--json", dest="json_out", action="store_true", help="emit JSON output")
    p_search_index.set_defaults(func=cmd_search)

    p_search_query = search_sub.add_parser(
        "query",
        parents=[common],
        help="query a local semantic index with TEE or local embeddings",
    )
    p_search_query.add_argument("query", help="natural-language or code search query")
    p_search_query.add_argument("--dir", dest="directory", default=".", help="indexed directory (default: .)")
    p_search_query.add_argument("--index", help="custom SQLite index path")
    p_search_query.add_argument("--backend", choices=VALID_SEARCH_BACKENDS, default="tee", help="embedding backend: tee (default) or local")
    p_search_query.add_argument("--local-url", dest="local_url", default=None, help="local OpenAI-compatible base URL when --backend local")
    p_search_query.add_argument("--allow-lan", dest="allow_lan", action="store_true", help="allow private RFC1918/.local HTTP URLs for --local-url")
    p_search_query.add_argument("--per-model-index", dest="per_model_index", action="store_true", help="resolve .agy_search_index.<sha8>.sqlite per model")
    p_search_query.add_argument("--top-k", dest="top_k", type=int, default=5, help="number of results to return (default: 5)")
    p_search_query.add_argument("--candidates", type=int, default=20, help="cosine candidates to send to reranker (default: 20)")
    p_search_query.add_argument("--no-rerank", dest="no_rerank", action="store_true", help="skip TEE reranker step")
    p_search_query.add_argument("--embed-model", dest="embed_model", default=None, help=f"embedding model ID (default: {DEFAULT_EMBED_MODEL} for tee, {DEFAULT_LOCAL_EMBED_MODEL} for local)")
    p_search_query.add_argument("--rerank-model", dest="rerank_model", default=DEFAULT_RERANK_MODEL, help=f"TEE reranker model ID (default: {DEFAULT_RERANK_MODEL})")
    p_search_query.add_argument("--gateway", help="override NEAR AI gateway URL")
    p_search_query.add_argument("--timeout", type=int, default=60, help="request timeout in seconds (default: 60)")
    p_search_query.add_argument("--json", dest="json_out", action="store_true", help="emit JSON output")
    p_search_query.set_defaults(func=cmd_search)

    p_search_purge = search_sub.add_parser(
        "purge",
        parents=[common],
        help="purge stale chunks by pattern or age, or delete a local SQLite search index",
    )
    p_search_purge.add_argument("--directory", "--dir", dest="directory", default=".", help="indexed directory (default: .)")
    p_search_purge.add_argument("--index", help="custom SQLite index path")
    p_search_purge.add_argument("--path-pattern", dest="path_pattern", default=None, help="fnmatch pattern matching indexed relative paths")
    p_search_purge.add_argument("--older-than", dest="older_than", default=None, help="delete chunks older than duration (e.g. 7d, 12h, 30m)")
    p_search_purge.add_argument("--all", dest="purge_all", action="store_true", help="delete the entire SQLite index file")
    p_search_purge.add_argument("--json", dest="json_out", action="store_true", help="emit JSON output")
    p_search_purge.set_defaults(func=cmd_search)

    p_search_status = search_sub.add_parser(
        "status",
        parents=[common],
        help="inspect local SQLite search index metadata, backend, dims, and retention timestamps",
    )
    p_search_status.add_argument("--directory", "--dir", dest="directory", default=".", help="indexed directory (default: .)")
    p_search_status.add_argument("--index", help="custom SQLite index path")
    p_search_status.add_argument("--json", dest="json_out", action="store_true", help="emit JSON output")
    p_search_status.set_defaults(func=cmd_search)

    p_transcribe = sub.add_parser(
        "transcribe",
        parents=[common],
        help="transcribe audio to text using a hardware-TEE Whisper model",
    )
    p_transcribe.add_argument("audio", help="path to audio file (mp3, wav, m4a, webm, ogg, flac)")
    p_transcribe.add_argument("--model", default=DEFAULT_TRANSCRIBE_MODEL, help=f"TEE transcription model ID (default: {DEFAULT_TRANSCRIBE_MODEL})")
    p_transcribe.add_argument("--language", help="optional ISO-639-1 language hint (e.g. en)")
    p_transcribe.add_argument("--prompt", help="optional context/vocabulary prompt")
    p_transcribe.add_argument("--copy", action="store_true", help="copy transcript to clipboard (pbcopy/wl-copy/xclip)")
    p_transcribe.add_argument("--gateway", help="override NEAR AI gateway URL")
    p_transcribe.add_argument("--timeout", type=int, default=120, help="request timeout in seconds (default: 120)")
    p_transcribe.add_argument("--json", dest="json_out", action="store_true", help="emit JSON output")
    p_transcribe.set_defaults(func=cmd_transcribe)

    p_colab = sub.add_parser("colab", parents=[common], help="manage Colab GPU & Hugging Face peer plugin and bridges")
    colab_sub = p_colab.add_subparsers(dest="colab_command")

    p_colab_status = colab_sub.add_parser("status", parents=[common], help="inspect uv/uvx, colab-mcp, google-colab-cli, and colab-hf plugin")
    p_colab_status.add_argument("--workspace", action="store_true", help="check workspace (.agents/plugins/colab-hf)")
    p_colab_status.add_argument("--path", help="custom plugin directory to inspect")
    p_colab_status.add_argument("--json", dest="json_out", action="store_true", help="emit status as JSON")
    p_colab_status.set_defaults(func=colab_hf.cmd_colab_status)

    p_colab_setup = colab_sub.add_parser("setup", parents=[common], help="configure colab-mcp, colab-hf peer plugin, and google-colab-cli guidance")
    p_colab_setup.add_argument("--mcp", action="store_true", help="register colab-mcp in ~/.gemini/config/mcp_config.json")
    p_colab_setup.add_argument("--cli", action="store_true", help="check and print google-colab-cli install guidance")
    p_colab_setup.add_argument("--plugin", action="store_true", help="install the colab-hf peer plugin")
    p_colab_setup.add_argument("--workspace", action="store_true", help="install plugin to workspace (.agents/plugins/colab-hf)")
    p_colab_setup.add_argument("--path", help="custom target plugin directory")
    p_colab_setup.add_argument("--uvx-path", dest="uvx_path", help="explicit uvx command/path to record in mcp_config.json")
    p_colab_setup.add_argument("--dry-run", action="store_true", help="preview changes without writing files")
    p_colab_setup.add_argument("--force", action="store_true", help="overwrite existing mcp_config entry or plugin files")
    p_colab_setup.set_defaults(func=lambda a: colab_hf.cmd_colab_setup(a, version=VERSION))

    p_colab_uninst = colab_sub.add_parser("uninstall", parents=[common], help="remove colab-mcp entry and/or colab-hf peer plugin")
    p_colab_uninst.add_argument("--mcp", action="store_true", help="remove colab-mcp from mcp_config.json")
    p_colab_uninst.add_argument("--plugin", action="store_true", help="remove the colab-hf peer plugin directory")
    p_colab_uninst.add_argument("--workspace", action="store_true", help="uninstall plugin from workspace")
    p_colab_uninst.add_argument("--path", help="custom plugin directory to remove")
    p_colab_uninst.add_argument("--dry-run", action="store_true", help="preview removal without deleting files")
    p_colab_uninst.set_defaults(func=colab_hf.cmd_colab_uninstall)

    p_colab_list_hf = colab_sub.add_parser("list-hf", parents=[common], help="browse and filter public Hugging Face Hub models with suggested Colab GPU tiers")
    p_colab_list_hf.add_argument("query", nargs="?", help="optional search string (e.g., Qwen2.5, Llama, mistral)")
    p_colab_list_hf.add_argument("--search", help="explicit search string (overrides positional query)")
    p_colab_list_hf.add_argument("--author", help="filter by Hugging Face org or user (e.g., Qwen, meta-llama, unsloth)")
    p_colab_list_hf.add_argument("--task", default="text-generation", help="pipeline tag filter (default: text-generation)")
    p_colab_list_hf.add_argument("--all-tasks", dest="all_tasks", action="store_true", help="include all Hugging Face pipeline tasks")
    p_colab_list_hf.add_argument("--sort", default="downloads", choices=colab_hf.VALID_HF_SORTS, help="sort order (default: downloads)")
    p_colab_list_hf.add_argument("--limit", type=int, default=15, help="number of models to display, 1..50 (default: 15)")
    p_colab_list_hf.add_argument("--open-only", dest="open_only", action="store_true", help="exclude gated models requiring access approval")
    p_colab_list_hf.add_argument("--json", dest="json_out", action="store_true", help="emit catalog results as JSON")
    p_colab_list_hf.set_defaults(func=colab_hf.cmd_colab_list_hf)

    p_colab_fit = colab_sub.add_parser("fit", parents=[common], help="estimate Hugging Face model VRAM/RAM fit across Colab GPUs, Apple Silicon, and Lenovo M90n-1")
    p_colab_fit.add_argument("model_id", help="Hugging Face repo ID (e.g., Qwen/Qwen2.5-1.5B-Instruct)")
    p_colab_fit.add_argument("--target", default="all", help="hardware target or comma-separated list (all, colab-t4, colab-l4, colab-a100-40, colab-a100-80, colab-h100, apple-silicon, m90n-edge, apple-ane, nvidia-rtx-16, intel-npu)")
    p_colab_fit.add_argument("--context", type=int, default=colab_hf.DEFAULT_CONTEXT_LENGTH, help="context length in tokens for KV-cache sizing (default: 4096)")
    p_colab_fit.add_argument("--apple-ram-gb", dest="apple_ram_gb", type=float, default=colab_hf.DEFAULT_APPLE_RAM_GB, help="Apple Silicon unified memory in GB (default: 24)")
    p_colab_fit.add_argument("--revision", default="main", help="Hugging Face git revision/branch (default: main)")
    p_colab_fit.add_argument("--config-file", dest="config_file", help="read local config.json instead of fetching from Hugging Face Hub (offline mode)")
    p_colab_fit.add_argument("--explain", action="store_true", help="include plain-English educational breakdown of params, quantization, KV cache, and headroom")
    p_colab_fit.add_argument("--json", dest="json_out", action="store_true", help="emit full fit analysis as JSON")
    p_colab_fit.set_defaults(func=colab_hf.cmd_colab_fit)

    p_colab_script = colab_sub.add_parser("script-hf", parents=[common], help="generate a reproducible Mode A Colab GPU Python runner script for a Hugging Face model")
    p_colab_script.add_argument("model_id", help="Hugging Face repo ID (e.g., Qwen/Qwen2.5-1.5B-Instruct)")
    p_colab_script.add_argument("--prompt", default="Explain what quantization is in two clear sentences.", help="prompt to run on the model")
    p_colab_script.add_argument("--quant", default="auto", choices=colab_hf.VALID_SCRIPT_QUANTS, help="precision/quantization mode (default: auto)")
    p_colab_script.add_argument("--max-new-tokens", dest="max_new_tokens", type=int, default=256, help="maximum generated tokens (default: 256)")
    p_colab_script.add_argument("--temperature", type=float, default=0.2, help="sampling temperature; 0 for greedy decoding (default: 0.2)")
    p_colab_script.add_argument("--compare-tool-call", dest="compare_tool_call", action="store_true", help="append a structured JSON / tool-calling adherence probe")
    p_colab_script.add_argument("--output", help="write generated script to a file instead of stdout")
    p_colab_script.set_defaults(func=colab_hf.cmd_colab_script_hf)

    p_colab_shrink = colab_sub.add_parser("shrink-hf", parents=[common], help="generate a reproducible Colab GGUF + imatrix quantization & shrinking script")
    p_colab_shrink.add_argument("model_id", help="Hugging Face repo ID (e.g., Qwen/Qwen2.5-1.5B-Instruct)")
    p_colab_shrink.add_argument("--quants", default=",".join(colab_hf.DEFAULT_SHRINK_QUANTS), help="comma-separated GGUF quantization tiers (default: Q8_0,Q4_K_M,Q3_K_S,Q2_K)")
    p_colab_shrink.add_argument("--no-imatrix", dest="no_imatrix", action="store_true", help="skip llama-imatrix calibration (imatrix is enabled by default)")
    p_colab_shrink.add_argument("--calibration-file", dest="calibration_file", help="path to a public/sanitized calibration text file for llama-imatrix")
    p_colab_shrink.add_argument("--eval-prompt", dest="eval_prompt", help="sample prompt used to test each quantized GGUF")
    p_colab_shrink.add_argument("--target-budget-gb", dest="target_budget_gb", type=float, default=2.0, help="edge RAM budget in GiB for winner selection (default: 2.0 for m90n-edge)")
    p_colab_shrink.add_argument("--mlx", action="store_true", help="include Apple Silicon mlx_lm.convert / mlx_lm.generate commands in the report")
    p_colab_shrink.add_argument("--litertlm", action="store_true", help="attempt optional isolated .litertlm export for LiteRT-LM local silicon runtimes")
    p_colab_shrink.add_argument("--perplexity", action="store_true", help="also run llama-perplexity on each quantized tier")
    p_colab_shrink.add_argument("--output-dir", dest="output_dir", default="/content/shrink_out", help="Colab output directory for GGUF artifacts (default: /content/shrink_out)")
    p_colab_shrink.add_argument("--output", help="write generated script to a file instead of stdout")
    p_colab_shrink.set_defaults(func=colab_hf.cmd_colab_shrink_hf)

    p_colab_ft = colab_sub.add_parser("finetune-hf", parents=[common], help="validate a sanitized JSONL dataset and/or generate a guided Colab LoRA fine-tuning script")
    p_colab_ft.add_argument("model_id", nargs="?", help="Hugging Face repo ID (required unless --validate-only is set)")
    p_colab_ft.add_argument("--validate-dataset", dest="validate_dataset", help="validate a local ChatML/Alpaca JSONL dataset for schema & secret hygiene")
    p_colab_ft.add_argument("--validate-only", dest="validate_only", action="store_true", help="exit after validating --validate-dataset without emitting a script")
    p_colab_ft.add_argument("--dataset", default="/content/dataset.jsonl", help="dataset path inside Colab runtime (default: /content/dataset.jsonl)")
    p_colab_ft.add_argument("--lora-r", dest="lora_r", type=int, default=16, help="LoRA rank r (default: 16)")
    p_colab_ft.add_argument("--lora-alpha", dest="lora_alpha", type=int, default=32, help="LoRA alpha scaling (default: 32)")
    p_colab_ft.add_argument("--epochs", type=int, default=3, help="training epochs (default: 3)")
    p_colab_ft.add_argument("--lr", type=float, default=2e-4, help="learning rate (default: 2e-4)")
    p_colab_ft.add_argument("--max-seq-len", dest="max_seq_len", type=int, default=1024, help="maximum sequence length (default: 1024)")
    p_colab_ft.add_argument("--eval-prompt", dest="eval_prompt", help="prompt for side-by-side Base vs. Fine-Tuned evaluation")
    p_colab_ft.add_argument("--quant-gguf", dest="quant_gguf", default="Q4_K_M", help="GGUF quant tier for post-merge export, or 'none' (default: Q4_K_M)")
    p_colab_ft.add_argument("--litertlm", action="store_true", help="attempt optional isolated .litertlm export from the merged checkpoint")
    p_colab_ft.add_argument("--output-dir", dest="output_dir", default="/content/finetune_out", help="Colab output directory for adapter/merged weights (default: /content/finetune_out)")
    p_colab_ft.add_argument("--output", help="write generated script to a file instead of stdout")
    p_colab_ft.add_argument("--json", dest="json_out", action="store_true", help="emit dataset validation result as JSON (with --validate-only)")
    p_colab_ft.set_defaults(func=colab_hf.cmd_colab_finetune_hf)

    p_colab_serve = colab_sub.add_parser("serve", parents=[common], help="generate a Mode B Colab GPU OpenAI-compatible serving script (llama-server or vLLM) with ephemeral bearer auth")
    p_colab_serve.add_argument("model_id", help="Hugging Face repo ID (e.g., Qwen/Qwen2.5-1.5B-Instruct)")
    p_colab_serve.add_argument("--backend", default="llama-server", choices=colab_hf.VALID_SERVE_BACKENDS, help="serving backend on Colab GPU: llama-server (default) or vllm")
    p_colab_serve.add_argument("--quant", help="quantization tier (llama-server: Q4_K_M/Q8_0/Q3_K_S/Q2_K/FP16; vllm: auto/fp16/bf16/4bit/8bit)")
    p_colab_serve.add_argument("--context", type=int, default=colab_hf.DEFAULT_CONTEXT_LENGTH, help="context window length in tokens (default: 4096)")
    p_colab_serve.add_argument("--port", type=int, default=18080, help="local loopback port inside Colab runtime (default: 18080; avoids Colab's built-in 8080)")
    p_colab_serve.add_argument("--tunnel", default="cloudflared", choices=colab_hf.VALID_SERVE_TUNNELS, help="HTTPS tunnel mode: cloudflared (default) or none")
    p_colab_serve.add_argument("--max-minutes", dest="max_minutes", type=int, default=60, help="auto-shutdown timer in minutes to protect Colab compute units (default: 60)")
    p_colab_serve.add_argument("--token", help="explicit ephemeral bearer token (auto-generated via secrets.token_urlsafe(32) if omitted)")
    p_colab_serve.add_argument("--gguf-file", dest="gguf_file", help="optional path to an existing .gguf file on Colab when using llama-server")
    p_colab_serve.add_argument("--target", choices=LAUNCH_TARGETS, default="cli", help="target Antigravity client printed in the connect command: cli (default), ide, or app")
    p_colab_serve.add_argument("--output", help="write generated Mode B serving script to a chmod-600 file instead of stdout")
    p_colab_serve.add_argument("--json", dest="json_out", action="store_true", help="emit serving metadata and proxy policy notice as JSON")
    p_colab_serve.set_defaults(func=colab_hf.cmd_colab_serve)

    p_colab_hosted = colab_sub.add_parser("hosted", parents=[common], help="ownership-safe Hosted Colab MCP/REST discovery, sessions, recovery, and teardown")
    p_colab_hosted.add_argument("--action", default="sessions", choices=("discover", "sessions", "recover", "close", "delete-runtime"), help="hosted Colab action (default: sessions)")
    p_colab_hosted.add_argument("--session-id", dest="session_id", default=None, help="tracked session ID (for recover/close)")
    p_colab_hosted.add_argument("--execution-id", dest="execution_id", default=None, help="persisted execution ID (for recover; never retries blindly)")
    p_colab_hosted.add_argument("--runtime-id", dest="runtime_id", default=None, help="Bridge-owned runtime ID (for delete-runtime)")
    p_colab_hosted.add_argument("--confirm-runtime-id", dest="confirm_runtime_id", default=None, help="explicit confirmation matching --runtime-id (required for delete-runtime)")
    p_colab_hosted.add_argument("--json", dest="json_out", action="store_true", help="emit hosted Colab result as JSON")
    p_colab_hosted.set_defaults(func=colab_hosted.cmd_colab_hosted)

    p_colab_lease = colab_sub.add_parser("lease", parents=[common], help="advisory multi-process Colab runtime lease manager")
    colab_lease_sub = p_colab_lease.add_subparsers(dest="lease_command")

    p_cl_acq = colab_lease_sub.add_parser("acquire", parents=[common], help="acquire an advisory local lease on a Colab runtime")
    p_cl_acq.add_argument("--runtime", required=True, help="Colab runtime identifier")
    p_cl_acq.add_argument("--ttl", type=int, default=colab_hf.DEFAULT_LEASE_TTL_SECONDS, help="lease TTL in seconds (default: 3600)")
    p_cl_acq.add_argument("--note", default=None, help="optional short note (redacted & bounded)")
    p_cl_acq.add_argument("--json", dest="json_out", action="store_true", help="emit lease result as JSON")
    p_cl_acq.set_defaults(func=colab_hf.cmd_colab_lease)

    p_cl_ren = colab_lease_sub.add_parser("renew", parents=[common], help="renew an existing advisory local lease")
    p_cl_ren.add_argument("--runtime", required=True, help="Colab runtime identifier")
    p_cl_ren.add_argument("--lease-id", dest="lease_id", required=True, help="lease ID returned by acquire")
    p_cl_ren.add_argument("--owner-token", dest="owner_token", required=True, help="owner token returned by acquire")
    p_cl_ren.add_argument("--ttl", type=int, default=colab_hf.DEFAULT_LEASE_TTL_SECONDS, help="new TTL in seconds from now (default: 3600)")
    p_cl_ren.add_argument("--json", dest="json_out", action="store_true", help="emit lease result as JSON")
    p_cl_ren.set_defaults(func=colab_hf.cmd_colab_lease)

    p_cl_rel = colab_lease_sub.add_parser("release", parents=[common], help="release an advisory local lease (never auto-deletes remote VMs)")
    p_cl_rel.add_argument("--runtime", required=True, help="Colab runtime identifier")
    p_cl_rel.add_argument("--lease-id", dest="lease_id", required=True, help="lease ID returned by acquire")
    p_cl_rel.add_argument("--owner-token", dest="owner_token", required=True, help="owner token returned by acquire")
    p_cl_rel.add_argument("--json", dest="json_out", action="store_true", help="emit lease result as JSON")
    p_cl_rel.set_defaults(func=colab_hf.cmd_colab_lease)

    p_cl_st = colab_lease_sub.add_parser("status", parents=[common], help="inspect active and expired_unverified advisory leases")
    p_cl_st.add_argument("--runtime", default=None, help="optional runtime ID filter")
    p_cl_st.add_argument("--json", dest="json_out", action="store_true", help="emit lease status as JSON")
    p_cl_st.set_defaults(func=colab_hf.cmd_colab_lease)

    p_local = sub.add_parser(
        "local-model",
        parents=[common],
        help="connect a local (Apple Silicon / Lenovo M90n-1) or remote HTTPS OpenAI-compatible server to Antigravity",
    )
    local_sub = p_local.add_subparsers(dest="local_command")

    p_local_run = local_sub.add_parser(
        "run",
        parents=[common],
        help="route an OpenAI-compatible endpoint (llama-server, ollama, mlx_lm.server, vLLM) into Antigravity via GatewayProxy",
    )
    p_local_run.add_argument("--url", required=True, help="OpenAI-compatible base URL (e.g., http://127.0.0.1:8080/v1 or https://<tunnel>/v1)")
    p_local_run.add_argument("--model", help="model name (or comma-separated list); if omitted, auto-discovers from GET <url>/models")
    p_local_run.add_argument("--fallback", help="comma-separated fallback model IDs for automatic GatewayProxy failover")
    p_local_run.add_argument("--context", type=int, default=4096, help="context window tokens for settings.json budget sync (default: 4096)")
    p_local_run.add_argument("--max-output", dest="max_output", type=int, help="max output tokens (clamped to <= context/2 to prevent ErrNoMessagesFit)")
    p_local_run.add_argument("--api-key", dest="api_key", help="optional upstream bearer token (prefer --api-key-env to avoid shell history exposure)")
    p_local_run.add_argument("--api-key-env", dest="api_key_env", help="environment variable name containing upstream bearer token (e.g., COLAB_SERVE_TOKEN)")
    p_local_run.add_argument("--allow-lan", dest="allow_lan", action="store_true", help="allow http:// for private RFC1918 or .local LAN hosts (e.g., Lenovo M90n-1)")
    p_local_run.add_argument("--target", choices=LAUNCH_TARGETS, default="cli", help="Antigravity target: cli (default), ide, or app")
    p_local_run.add_argument("--isolated", action="store_true", help="launch IDE/Desktop App with an isolated --user-data-dir")
    p_local_run.add_argument("--debug-proxy", dest="debug_proxy", action="store_true", help="write redacted proxy request/response diagnostics JSONL")
    p_local_run.add_argument("--proxy-log", dest="proxy_log", help="explicit file path for redacted proxy debug JSONL")
    p_local_run.add_argument("--dlp", choices=DLP_MODES, default=None, help="local outbound secret scanner mode on non-TEE routes (default: warn)")
    p_local_run.add_argument("--strict-dlp", dest="strict_dlp", action="store_true", help="shorthand for --dlp block")
    p_local_run.add_argument("--privacy-filter", dest="privacy_filter", action="store_true", help="enable Layer B TEE semantic check via openai/privacy-filter")
    p_local_run.add_argument("--max-spend-usd", dest="max_spend_usd", default=None, help="per-session hard USD SpendFuse limit")
    p_local_run.add_argument("--dry-run", dest="dry_run", action="store_true", help="validate URL, token budget, and settings without launching Antigravity")
    p_local_run.add_argument("--json", dest="json_out", action="store_true", help="emit dry-run plan as JSON")
    p_local_run.add_argument("agy_args", nargs=argparse.REMAINDER, help="extra arguments forwarded to Antigravity")
    p_local_run.set_defaults(func=cmd_local_model_run)

    p_local_silicon = local_sub.add_parser(
        "silicon",
        parents=[common],
        help="offline read-only local accelerator (Apple ANE, RTX, Intel NPU) and runtime binary inventory",
    )
    p_local_silicon.add_argument("--json", dest="json_out", action="store_true", help="emit inventory as JSON")
    p_local_silicon.set_defaults(func=cmd_local_model_silicon)

    p_connect = sub.add_parser(
        "connect",
        parents=[common],
        help="connect a universal provider preset (ollama, mlx, lmstudio, llama-server, litert, openrouter, openai, anthropic, grok, gemini, nim) to Antigravity",
    )
    p_connect.add_argument("preset", choices=CONNECT_PRESET_NAMES, help="provider preset name")
    p_connect.add_argument("--url", help="override preset upstream OpenAI-compatible base URL")
    p_connect.add_argument("--model", help="model name (or comma-separated list); if omitted, auto-discovers from provider")
    p_connect.add_argument("--fallback", help="comma-separated fallback model IDs for automatic GatewayProxy failover")
    p_connect.add_argument("--context", type=int, default=None, help="context window tokens for settings.json budget sync")
    p_connect.add_argument("--max-output", dest="max_output", type=int, help="max output tokens (clamped to <= context/2)")
    p_connect.add_argument("--api-key", dest="api_key", help="optional upstream bearer token (prefer --api-key-env)")
    p_connect.add_argument("--api-key-env", dest="api_key_env", help="override environment variable name for upstream bearer token")
    p_connect.add_argument("--allow-lan", dest="allow_lan", action="store_true", help="allow http:// for private RFC1918 or .local LAN hosts")
    p_connect.add_argument("--target", choices=LAUNCH_TARGETS, default="cli", help="Antigravity target: cli (default), ide, or app")
    p_connect.add_argument("--isolated", action="store_true", help="launch IDE/Desktop App with an isolated --user-data-dir")
    p_connect.add_argument("--debug-proxy", dest="debug_proxy", action="store_true", help="write redacted proxy request/response diagnostics JSONL")
    p_connect.add_argument("--proxy-log", dest="proxy_log", help="explicit file path for redacted proxy debug JSONL")
    p_connect.add_argument("--dlp", choices=DLP_MODES, default=None, help="local outbound secret scanner mode on non-TEE routes (default: warn)")
    p_connect.add_argument("--strict-dlp", dest="strict_dlp", action="store_true", help="shorthand for --dlp block")
    p_connect.add_argument("--privacy-filter", dest="privacy_filter", action="store_true", help="enable Layer B TEE semantic check via openai/privacy-filter")
    p_connect.add_argument("--max-spend-usd", dest="max_spend_usd", default=None, help="per-session hard USD SpendFuse limit")
    p_connect.add_argument("--dry-run", dest="dry_run", action="store_true", help="validate preset, token budget, and settings without launching Antigravity")
    p_connect.add_argument("--json", dest="json_out", action="store_true", help="emit dry-run plan as JSON")
    p_connect.add_argument("agy_args", nargs="*", help="extra arguments forwarded to Antigravity (after --)")
    p_connect.set_defaults(func=cmd_connect)

    from agy_bridge.peers.ui_plugin import cmd_ui

    ui = sub.add_parser("ui", help="manage the Assistant plugin")
    actions = ui.add_subparsers(dest="ui_action", required=True)
    for action in ("status", "setup", "uninstall"):
        cmd = actions.add_parser(action)
        cmd.add_argument("--plugin-dir")
        cmd.add_argument("--force", action="store_true")
        cmd.add_argument("--dry-run", action="store_true")
        cmd.add_argument("--json", dest="json_out", action="store_true")
        cmd.set_defaults(func=cmd_ui)

    p_grok = sub.add_parser("grok", parents=[common], help="manage Grok (xAI) Peer 3 plugin and dual auth detection")
    grok_sub = p_grok.add_subparsers(dest="grok_command")

    p_grok_status = grok_sub.add_parser("status", parents=[common], help="inspect xAI OAuth/grok-cli, XAI_API_KEY, and grok peer plugin")
    p_grok_status.add_argument("--workspace", action="store_true", help="check workspace (.agents/plugins/grok)")
    p_grok_status.add_argument("--path", help="custom plugin directory to inspect")
    p_grok_status.add_argument("--probe", action="store_true", help="opt-in live GET https://api.x.ai/v1/models check using XAI_API_KEY")
    p_grok_status.add_argument("--json", dest="json_out", action="store_true", help="emit status as JSON")
    p_grok_status.set_defaults(func=grok_peer.cmd_grok_status)

    p_grok_setup = grok_sub.add_parser("setup", parents=[common], help="install the grok peer plugin and print dual auth guidance")
    p_grok_setup.add_argument("--plugin", action="store_true", help="install the grok peer plugin (default)")
    p_grok_setup.add_argument("--workspace", action="store_true", help="install plugin to workspace (.agents/plugins/grok)")
    p_grok_setup.add_argument("--path", help="custom target plugin directory")
    p_grok_setup.add_argument("--dry-run", action="store_true", help="preview changes without writing files")
    p_grok_setup.add_argument("--force", action="store_true", help="overwrite existing plugin files")
    p_grok_setup.set_defaults(func=lambda a: grok_peer.cmd_grok_setup(a, version=VERSION))

    p_grok_uninst = grok_sub.add_parser("uninstall", parents=[common], help="remove the grok peer plugin directory")
    p_grok_uninst.add_argument("--plugin", action="store_true", help="remove the grok peer plugin directory (default)")
    p_grok_uninst.add_argument("--workspace", action="store_true", help="uninstall plugin from workspace")
    p_grok_uninst.add_argument("--path", help="custom plugin directory to remove")
    p_grok_uninst.add_argument("--dry-run", action="store_true", help="preview removal without deleting files")
    p_grok_uninst.set_defaults(func=grok_peer.cmd_grok_uninstall)

    p_grok_doctor = grok_sub.add_parser("doctor", parents=[common], help="run focused Grok (xAI) peer diagnostics")
    p_grok_doctor.add_argument("--workspace", action="store_true", help="check workspace (.agents/plugins/grok)")
    p_grok_doctor.add_argument("--path", help="custom plugin directory to inspect")
    p_grok_doctor.set_defaults(func=grok_peer.cmd_grok_doctor)

    def _register_peer_cli(cmd_name: str, sub_attr: str, help_text: str, plugin_label: str, mod, prefix: str):
        p_peer = sub.add_parser(cmd_name, parents=[common], help=help_text)
        peer_sub = p_peer.add_subparsers(dest=sub_attr)

        p_st = peer_sub.add_parser("status", parents=[common], help=f"inspect {plugin_label} auth and plugin")
        p_st.add_argument("--workspace", action="store_true", help=f"check workspace (.agents/plugins/{plugin_label})")
        p_st.add_argument("--path", help="custom plugin directory to inspect")
        p_st.add_argument("--json", dest="json_out", action="store_true", help="emit status as JSON")
        p_st.set_defaults(func=getattr(mod, f"cmd_{prefix}_status"))

        p_su = peer_sub.add_parser("setup", parents=[common], help=f"install the {plugin_label} peer plugin")
        p_su.add_argument("--plugin", action="store_true", help=f"install the {plugin_label} peer plugin (default)")
        p_su.add_argument("--workspace", action="store_true", help=f"install plugin to workspace (.agents/plugins/{plugin_label})")
        p_su.add_argument("--path", help="custom target plugin directory")
        p_su.add_argument("--dry-run", action="store_true", help="preview changes without writing files")
        p_su.add_argument("--force", action="store_true", help="overwrite existing plugin files")
        p_su.set_defaults(func=lambda a, _fn=getattr(mod, f"cmd_{prefix}_setup"): _fn(a, version=VERSION))

        p_un = peer_sub.add_parser("uninstall", parents=[common], help=f"remove the {plugin_label} peer plugin directory")
        p_un.add_argument("--plugin", action="store_true", help=f"remove the {plugin_label} peer plugin directory (default)")
        p_un.add_argument("--workspace", action="store_true", help="uninstall plugin from workspace")
        p_un.add_argument("--path", help="custom plugin directory to remove")
        p_un.add_argument("--dry-run", action="store_true", help="preview removal without deleting files")
        p_un.set_defaults(func=getattr(mod, f"cmd_{prefix}_uninstall"))

        p_dr = peer_sub.add_parser("doctor", parents=[common], help=f"run focused {plugin_label} peer diagnostics")
        p_dr.add_argument("--workspace", action="store_true", help=f"check workspace (.agents/plugins/{plugin_label})")
        p_dr.add_argument("--path", help="custom plugin directory to inspect")
        p_dr.set_defaults(func=getattr(mod, f"cmd_{prefix}_doctor"))
        return p_peer

    p_codex = _register_peer_cli(
        "codex", "codex_command",
        "manage OpenAI Codex Peer 4 plugin and dual auth detection",
        "codex", codex_peer, "codex",
    )
    p_claude = _register_peer_cli(
        "claude", "claude_command",
        "manage Claude Code Peer 5 plugin and dual auth detection",
        "claude-code", claude_peer, "claude",
    )

    def _is_forbidden_gateway_out(dest: Path) -> bool:
        raw_str = str(dest.expanduser())
        resolved_str = str(dest.expanduser().resolve(strict=False))
        forbidden_prefixes = (
            "/Library/Application Support/",
            "/Library/Managed Preferences/",
            "/etc/antigravity",
        )
        for candidate in (raw_str, resolved_str):
            for prefix in forbidden_prefixes:
                if candidate == prefix.rstrip("/") or candidate.startswith(prefix):
                    return True
        for protected in (AGY_SETTINGS_PATH, AGY_STATE_PATH):
            try:
                if dest.expanduser().resolve(strict=False) == protected.expanduser().resolve(strict=False):
                    return True
            except OSError:
                pass
        return False

    def _load_gateway_profile_arg(args):
        file_arg = getattr(args, "file", None)
        if file_arg:
            p = Path(file_arg).expanduser()
            if not p.is_file():
                sys.stderr.write(f"agy-bridge gateway: profile file not found: {p}\n")
                return None, None
            try:
                with open(p, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                if is_router_profile(data):
                    data = load_router_profile_file(p)
            except Exception as exc:
                sys.stderr.write(f"agy-bridge gateway: invalid profile JSON {p}: {exc}\n")
                return None, None
            return p.stem, data
        profile_name = getattr(args, "profile", None) or "frontier"
        p = PROFILE_DIR / f"{profile_name}.json"
        if not p.is_file():
            candidate = Path(profile_name).expanduser()
            if candidate.is_file():
                p = candidate
            else:
                sys.stderr.write(f"agy-bridge gateway: no such profile: {profile_name}\n")
                return None, None
        try:
            with open(p, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if is_router_profile(data):
                data = load_router_profile_file(p)
        except Exception as exc:
            sys.stderr.write(f"agy-bridge gateway: invalid profile JSON {p}: {exc}\n")
            return None, None
        return Path(profile_name).stem, data

    def _load_gateway_catalog_safe(cfg: dict, args):
        offline = bool(getattr(args, "offline", False))
        try:
            return _catalog.load_catalog(
                cfg,
                force_refresh=bool(getattr(args, "refresh", False)),
                offline=offline,
            )
        except (Exception, SystemExit):
            return None

    def cmd_gateway(args) -> int:
        from agy_bridge.core.fs_safe import safe_atomic_write_text
        from agy_bridge.core.gateway import (
            gateway_capabilities,
            generate_admin_settings_fragment,
            inspect_gateway_profile,
            validate_gateway_fragment,
        )

        subcmd = getattr(args, "gateway_command", None)
        json_out = bool(getattr(args, "json_out", False))
        cfg = load_config()

        if subcmd == "capabilities":
            caps = gateway_capabilities()
            if json_out:
                print(json.dumps(caps, indent=2))
            else:
                print(bold("Gateway Surface Capabilities"))
                print(f"  CLI Method 1          : {'supported' if caps['cli_method1']['supported'] else 'unsupported'}")
                print(f"  Hub Method 1 (--hub)  : supported (requires '--' separator)")
                for caveat in caps["hub_method1"]["caveats"]:
                    print(f"    - {caveat}")
                print(f"  ACP (agy acp)         : unsupported ({caps['acp']['reason']})")
                print(f"  Shared Remote Control : unsupported ({caps['shared_remote_control']['reason']})")
                print(f"  Setting precedence    : {' > '.join(caps['setting_precedence'])}")
            return 0

        if subcmd == "inspect":
            profile_name, profile_data = _load_gateway_profile_arg(args)
            if profile_data is None:
                return 2
            offline = bool(getattr(args, "offline", False))
            catalog = _load_gateway_catalog_safe(cfg, args)
            report = inspect_gateway_profile(
                profile_data,
                profile_name=profile_name,
                catalog=catalog,
                offline=offline,
                allow_lan=bool(getattr(args, "allow_lan", False)),
                cfg=cfg,
            )
            if json_out:
                print(json.dumps(report, indent=2))
            else:
                print(bold(f"Gateway Inspect: {report['profile_name']} ({report['kind']})"))
                print(f"  Slots         : {report['slot_count']}/{report['max_slots']} (ok={report['slot_limit_ok']})")
                print(f"  Invalid budget: {len(report['invalid_budgets'])}")
                print(f"  Precedence    : {' > '.join(report['setting_precedence'])}")
                for route in report["routes"]:
                    print(
                        f"    - {route['modelId']} [{route['provider']}] "
                        f"ctx={route['maxTokens']} out={route['maxOutputTokens']} "
                        f"trust={route['trust']['execution_location']}/{route['trust']['attestation']}"
                    )
            return 0

        if subcmd == "generate":
            profile_name, profile_data = _load_gateway_profile_arg(args)
            if profile_data is None:
                return 2
            offline = bool(getattr(args, "offline", False))
            catalog = _load_gateway_catalog_safe(cfg, args)
            try:
                fragment = generate_admin_settings_fragment(
                    profile_data,
                    profile_name=profile_name,
                    catalog=catalog,
                    wire_protocol=str(getattr(args, "wire_protocol", "openai") or "openai"),
                    list_source_url=getattr(args, "list_source", None),
                    offline=offline,
                    allow_lan=bool(getattr(args, "allow_lan", False)),
                    cfg=cfg,
                )
            except ValueError as exc:
                sys.stderr.write(f"agy-bridge gateway generate: {redact_secrets(str(exc))}\n")
                return 2

            payload_text = json.dumps(fragment, indent=2) + "\n"
            out_arg = getattr(args, "out", None)
            if out_arg:
                dest = Path(out_arg).expanduser()
                if _is_forbidden_gateway_out(dest):
                    sys.stderr.write(
                        f"agy-bridge gateway generate: refusing to write to MDM or user settings path: {dest}\n"
                    )
                    return 2
                try:
                    safe_atomic_write_text(dest, payload_text, mode=0o600)
                except Exception as exc:
                    sys.stderr.write(f"agy-bridge gateway generate: write failed: {redact_secrets(str(exc))}\n")
                    return 2
                if json_out:
                    print(payload_text, end="")
                else:
                    print(f"wrote gateway fragment ({len(fragment['models']['list'])} model(s)) to {dest}")
            else:
                print(payload_text, end="")
            return 0

        if subcmd == "validate":
            file_arg = getattr(args, "file", None)
            if not file_arg:
                sys.stderr.write("agy-bridge gateway validate: --file is required\n")
                return 2
            p = Path(file_arg).expanduser()
            if not p.is_file():
                sys.stderr.write(f"agy-bridge gateway validate: file not found: {p}\n")
                return 2
            try:
                with open(p, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
            except Exception as exc:
                res = {
                    "valid": False,
                    "errors": [f"Invalid JSON: {exc}"],
                    "warnings": [],
                    "slot_count": 0,
                }
                if json_out:
                    print(json.dumps(res, indent=2))
                else:
                    sys.stderr.write(f"INVALID: {res['errors'][0]}\n")
                return 2
            res = validate_gateway_fragment(data)
            if json_out:
                print(json.dumps(res, indent=2))
            else:
                status_label = "VALID" if res["valid"] else "INVALID"
                print(f"{status_label}: {res['slot_count']} slot(s)")
                for err_msg in res["errors"]:
                    print(f"  ERROR: {err_msg}")
                for warn_msg in res["warnings"]:
                    print(f"  WARN : {warn_msg}")
            return 0 if res["valid"] else 2

        return 0

    p_gateway = sub.add_parser(
        "gateway",
        parents=[common],
        help="inspect, generate, validate Enterprise Gateway admin_settings.json fragments, and check surface capabilities",
    )
    gw_sub = p_gateway.add_subparsers(dest="gateway_command")

    p_gw_inspect = gw_sub.add_parser("inspect", parents=[common], help="inspect profile slots, budgets, precedence, and surface compatibility")
    p_gw_inspect.add_argument("--profile", default=None, help="profile name to inspect (default: frontier)")
    p_gw_inspect.add_argument("--file", default=None, help="explicit profile JSON path")
    p_gw_inspect.add_argument("--allow-lan", dest="allow_lan", action="store_true", help="allow private/LAN HTTP upstreams for router profiles")
    p_gw_inspect.add_argument("--json", dest="json_out", action="store_true", help="emit inspection report as JSON")
    p_gw_inspect.set_defaults(func=cmd_gateway)

    p_gw_gen = gw_sub.add_parser("generate", parents=[common], help="emit an Enterprise Gateway admin_settings.json fragment to stdout or --out")
    p_gw_gen.add_argument("--profile", default=None, help="profile name to export (default: frontier)")
    p_gw_gen.add_argument("--file", default=None, help="explicit profile JSON path")
    p_gw_gen.add_argument("--out", default=None, help="write fragment atomically (mode 0600); never writes MDM or user settings.json")
    p_gw_gen.add_argument("--list-source", dest="list_source", default=None, help="optional models.listSource URL (e.g. .../v1/models?format=antigravity)")
    p_gw_gen.add_argument("--wire-protocol", dest="wire_protocol", default="openai", help="gateway wireProtocol (openai or genai; default: openai)")
    p_gw_gen.add_argument("--allow-lan", dest="allow_lan", action="store_true", help="allow private/LAN HTTP upstreams for router profiles")
    p_gw_gen.add_argument("--json", dest="json_out", action="store_true", help="emit fragment JSON to stdout")
    p_gw_gen.set_defaults(func=cmd_gateway)

    p_gw_val = gw_sub.add_parser("validate", parents=[common], help="validate an Enterprise Gateway admin_settings.json fragment file")
    p_gw_val.add_argument("--file", required=True, help="path to fragment JSON file")
    p_gw_val.add_argument("--json", dest="json_out", action="store_true", help="emit validation result as JSON")
    p_gw_val.set_defaults(func=cmd_gateway)

    p_gw_cap = gw_sub.add_parser("capabilities", parents=[common], help="show Method 1, --hub, ACP, and Remote Control gateway compatibility")
    p_gw_cap.add_argument("--json", dest="json_out", action="store_true", help="emit capabilities as JSON")
    p_gw_cap.set_defaults(func=cmd_gateway)

    def _load_privacy_catalog_offline(cfg: dict):
        try:
            return _catalog.load_catalog(cfg, force_refresh=False, offline=True)
        except (Exception, SystemExit):
            return None

    def cmd_privacy(args) -> int:
        from agy_bridge.core.dataflow import (
            explain_profile_dataflow,
            simulate_payload_dataflow,
            validate_privacy_policy,
        )

        subcmd = getattr(args, "privacy_command", None)
        json_out = bool(getattr(args, "json_out", False))
        cfg = load_config()
        profile_name, profile_data = _load_gateway_profile_arg(args)
        if profile_data is None:
            return 2
        catalog = _load_privacy_catalog_offline(cfg)
        allow_lan = bool(getattr(args, "allow_lan", False))

        if subcmd == "explain":
            try:
                report = explain_profile_dataflow(
                    profile_data,
                    profile_name=profile_name,
                    catalog=catalog,
                    dlp_mode=str(getattr(args, "dlp", None) or "warn"),
                    privacy_filter=bool(getattr(args, "privacy_filter", False)),
                    include_search_hop=bool(getattr(args, "include_search", False)),
                    offline=True,
                    allow_lan=allow_lan,
                    cfg=cfg,
                )
            except ValueError as exc:
                sys.stderr.write(f"agy-bridge privacy explain: {redact_secrets(str(exc))}\n")
                return 2
            if json_out:
                print(json.dumps(report, indent=2))
            else:
                s = report["summary"]
                print(bold(f"Privacy Data-Flow: {report['profile_name']} ({report['kind']})"))
                print(f"  DLP mode      : {report['dlp_mode']}")
                print(
                    f"  Hops          : primary={s['primary_hops']} secondary={s['secondary_hops']} "
                    f"tee_eligible={s['tee_eligible_hops']} local={s['local_hops']} "
                    f"external={s['external_hops']} unprotected_external={s['unprotected_external_hops']}"
                )
                for hop in report["hops"]:
                    t = hop["trust"]
                    print(
                        f"    - [{hop['hop_kind']}] {hop['stage']} -> {hop['destination']} "
                        f"({hop['peer']}, {t['execution_location']}/{t['attestation']})"
                    )
                for adv in report["secondary_advisories"]:
                    print(f"  ADVISORY: {adv}")
            return 0

        if subcmd == "simulate":
            parts: list[str] = []
            text_arg = getattr(args, "text", None)
            if text_arg is not None:
                parts.append(str(text_arg))
            input_file = getattr(args, "input_file", None)
            if input_file:
                p = Path(input_file).expanduser()
                if not p.is_file():
                    sys.stderr.write(f"agy-bridge privacy simulate: input file not found: {p}\n")
                    return 2
                try:
                    parts.append(p.read_text(encoding="utf-8"))
                except (OSError, UnicodeDecodeError) as exc:
                    sys.stderr.write(f"agy-bridge privacy simulate: could not read input file: {exc}\n")
                    return 2
            if not parts:
                sys.stderr.write("agy-bridge privacy simulate: pass --text or --input-file\n")
                return 2
            try:
                res = simulate_payload_dataflow(
                    "\n\n".join(parts),
                    profile_data=profile_data,
                    profile_name=profile_name,
                    route_id=getattr(args, "route", None),
                    dlp_mode=str(getattr(args, "dlp", None) or "warn"),
                    strict_dlp=bool(getattr(args, "strict_dlp", False)),
                    catalog=catalog,
                    offline=True,
                    allow_lan=allow_lan,
                    cfg=cfg,
                )
            except ValueError as exc:
                sys.stderr.write(f"agy-bridge privacy simulate: {redact_secrets(str(exc))}\n")
                return 2
            if json_out:
                print(json.dumps(res, indent=2))
            else:
                kinds = ", ".join(res["finding_kinds"]) or "none"
                print(
                    f"{'ALLOWED' if res['allowed'] else 'BLOCKED'}: "
                    f"action={res['action']} findings={res['findings_count']} kinds={kinds}"
                )
            return 0 if res["allowed"] else 2

        if subcmd == "validate":
            try:
                report = explain_profile_dataflow(
                    profile_data,
                    profile_name=profile_name,
                    catalog=catalog,
                    dlp_mode=str(getattr(args, "dlp", None) or "warn"),
                    privacy_filter=bool(getattr(args, "privacy_filter", False)),
                    include_search_hop=bool(getattr(args, "include_search", False)),
                    offline=True,
                    allow_lan=allow_lan,
                    cfg=cfg,
                )
                res = validate_privacy_policy(
                    report,
                    require_zero_external=bool(getattr(args, "require_zero_external", False)),
                    require_dlp_on_external=bool(getattr(args, "require_dlp_on_external", False)),
                )
            except ValueError as exc:
                sys.stderr.write(f"agy-bridge privacy validate: {redact_secrets(str(exc))}\n")
                return 2
            if json_out:
                print(json.dumps(res, indent=2))
            else:
                print("VALID" if res["valid"] else "INVALID")
                for v in res["violations"]:
                    print(f"  VIOLATION: {v}")
            return 0 if res["valid"] else 2

        return 0

    p_privacy = sub.add_parser(
        "privacy",
        parents=[common],
        help="offline data-flow inspector (explain, simulate, validate)",
    )
    priv_sub = p_privacy.add_subparsers(dest="privacy_command")

    p_priv_explain = priv_sub.add_parser("explain", parents=[common], help="enumerate primary and secondary data-flow hops offline")
    profile_choice = p_priv_explain.add_mutually_exclusive_group()
    profile_choice.add_argument("profile", nargs="?", default=argparse.SUPPRESS,
                                help="profile name to inspect")
    profile_choice.add_argument("--profile", default=None, help="profile name to inspect (default: frontier)")
    p_priv_explain.add_argument("--file", default=None, help="explicit profile JSON path")
    p_priv_explain.add_argument("--dlp", choices=["off", "warn", "redact", "block"], default="warn", help="effective DLP mode (default: warn)")
    p_priv_explain.add_argument("--privacy-filter", dest="privacy_filter", action="store_true", help="include Layer B TEE privacy-filter hop when external hops exist")
    p_priv_explain.add_argument("--include-search", dest="include_search", action="store_true", help="include remote semantic_search embedding hop")
    p_priv_explain.add_argument("--allow-lan", dest="allow_lan", action="store_true", help="allow private/LAN HTTP upstreams for router profiles")
    p_priv_explain.add_argument("--json", dest="json_out", action="store_true", help="emit data-flow report as JSON")
    p_priv_explain.set_defaults(func=cmd_privacy)

    p_priv_sim = priv_sub.add_parser("simulate", parents=[common], help="dry-run Layer A DLP against text or file without echoing secrets")
    p_priv_sim.add_argument("--profile", default=None, help="profile name to inspect (default: frontier)")
    p_priv_sim.add_argument("--file", default=None, help="explicit profile JSON path")
    p_priv_sim.add_argument("--route", default=None, help="specific route virtual ID or destination model")
    p_priv_sim.add_argument("--dlp", choices=["off", "warn", "redact", "block"], default="warn", help="effective DLP mode (default: warn)")
    p_priv_sim.add_argument("--strict-dlp", dest="strict_dlp", action="store_true", help="shorthand for --dlp block")
    p_priv_sim.add_argument("--text", default=None, help="payload text to scan (never echoed)")
    p_priv_sim.add_argument("--input-file", dest="input_file", default=None, help="file containing payload text to scan")
    p_priv_sim.add_argument("--allow-lan", dest="allow_lan", action="store_true", help="allow private/LAN HTTP upstreams for router profiles")
    p_priv_sim.add_argument("--json", dest="json_out", action="store_true", help="emit simulation result as JSON")
    p_priv_sim.set_defaults(func=cmd_privacy)

    p_priv_val = priv_sub.add_parser("validate", parents=[common], help="validate profile data-flow against privacy policy gates")
    p_priv_val.add_argument("--profile", default=None, help="profile name to validate (default: frontier)")
    p_priv_val.add_argument("--file", default=None, help="explicit profile JSON path")
    p_priv_val.add_argument("--dlp", choices=["off", "warn", "redact", "block"], default="warn", help="effective DLP mode (default: warn)")
    p_priv_val.add_argument("--privacy-filter", dest="privacy_filter", action="store_true", help="include Layer B TEE privacy-filter hop when external hops exist")
    p_priv_val.add_argument("--include-search", dest="include_search", action="store_true", help="include remote semantic_search embedding hop")
    p_priv_val.add_argument("--require-zero-external", dest="require_zero_external", action="store_true", help="fail if any external hop is present")
    p_priv_val.add_argument("--require-dlp-on-external", dest="require_dlp_on_external", action="store_true", help="fail if external hops lack redact/block DLP")
    p_priv_val.add_argument("--allow-lan", dest="allow_lan", action="store_true", help="allow private/LAN HTTP upstreams for router profiles")
    p_priv_val.add_argument("--json", dest="json_out", action="store_true", help="emit validation result as JSON")
    p_priv_val.set_defaults(func=cmd_privacy)

    def cmd_statusline(args) -> int:
        from agy_bridge.workflows.statusline import (
            INVALID_INPUT_LINE,
            MAX_INPUT_BYTES,
            render_statusline,
            render_statusline_settings_snippet,
        )

        json_out = bool(getattr(args, "json_out", False))
        if bool(getattr(args, "snippet", False)):
            snippet = render_statusline_settings_snippet(
                stack_with_default=bool(getattr(args, "stack_with_default", False))
            )
            print(json.dumps(snippet, indent=2))
            return 0

        def _emit_invalid() -> int:
            if json_out:
                print(json.dumps({"line": INVALID_INPUT_LINE, "fields": {"error": "invalid_input"}}))
            else:
                print(INVALID_INPUT_LINE)
            return 0

        payload: dict = {}
        input_arg = getattr(args, "input", None)
        if input_arg:
            try:
                p = Path(input_arg).expanduser()
                with open(p, "rb") as fh:
                    raw_bytes = fh.read(MAX_INPUT_BYTES + 1)
                if len(raw_bytes) > MAX_INPUT_BYTES:
                    return _emit_invalid()
                parsed = json.loads(raw_bytes.decode("utf-8"))
                if not isinstance(parsed, dict):
                    return _emit_invalid()
                payload = parsed
            except (OSError, ValueError, UnicodeDecodeError):
                return _emit_invalid()
        elif not sys.stdin.isatty():
            try:
                raw_text = sys.stdin.read(MAX_INPUT_BYTES + 1)
                if len(raw_text) > MAX_INPUT_BYTES:
                    return _emit_invalid()
                if raw_text.strip():
                    parsed = json.loads(raw_text)
                    if not isinstance(parsed, dict):
                        return _emit_invalid()
                    payload = parsed
            except (OSError, ValueError, UnicodeDecodeError):
                return _emit_invalid()

        try:
            result = render_statusline(
                payload,
                show_model=args.show_model,
                window=getattr(args, "window", "24h") or "24h",
                cap_usd=getattr(args, "cap_usd", None),
                max_width=getattr(args, "max_width", None),
            )
        except Exception:
            return _emit_invalid()

        if json_out:
            print(json.dumps(result))
        else:
            print(result["line"])
        return 0

    p_statusline = sub.add_parser(
        "statusline",
        parents=[common],
        help="zero-network live CLI statusLine widget (context %%, quota, trust, spend, Colab leases)",
    )
    p_statusline.add_argument("--show-model", action="store_true", help="show compact model name after trust tag")
    p_statusline.add_argument("--input", default=None, help="optional JSON payload file (otherwise reads stdin when piped)")
    p_statusline.add_argument("--window", choices=("24h", "7d", "30d"), default="24h", help="ledger spend window (default: 24h)")
    p_statusline.add_argument("--cap-usd", dest="cap_usd", type=float, default=None, help="optional advisory USD cap display")
    p_statusline.add_argument("--max-width", dest="max_width", type=int, default=None, help="optional max line width override")
    p_statusline.add_argument("--snippet", action="store_true", help="print settings.json statusLine snippet and exit")
    p_statusline.add_argument("--stack-with-default", dest="stack_with_default", action="store_true", help="set stack_with_default=true in --snippet output")
    p_statusline.add_argument("--json", dest="json_out", action="store_true", help="emit full {'line', 'fields'} JSON")
    p_statusline.set_defaults(func=cmd_statusline)

    def cmd_drift(args) -> int:
        from agy_bridge.core.drift import (
            DEFAULT_BASELINE_PATH,
            build_catalog_snapshot,
            collect_profile_models,
            diff_catalog_snapshots,
            load_catalog_snapshot,
            save_catalog_snapshot,
        )

        subcmd = getattr(args, "drift_command", None)
        json_out = bool(getattr(args, "json_out", False))
        offline = bool(getattr(args, "offline", False))
        baseline_arg = getattr(args, "baseline", None)
        baseline_path = Path(baseline_arg).expanduser() if baseline_arg else DEFAULT_BASELINE_PATH
        cfg = load_config()

        try:
            catalog = _catalog.load_catalog(cfg, force_refresh=False, offline=offline)
        except (Exception, SystemExit) as exc:
            msg = redact_secrets(str(exc))
            if json_out:
                print(json.dumps({"error": msg}))
            else:
                sys.stderr.write(f"agy-bridge drift: failed to load catalog: {msg}\n")
            return 2

        current_snap = build_catalog_snapshot(catalog, source="offline" if offline else "live")

        if subcmd == "snapshot":
            try:
                saved = save_catalog_snapshot(current_snap, baseline_path)
            except (OSError, ValueError) as exc:
                msg = redact_secrets(str(exc))
                if json_out:
                    print(json.dumps({"error": msg}))
                else:
                    sys.stderr.write(f"agy-bridge drift snapshot: {msg}\n")
                return 2
            result = {
                "baseline_path": str(saved),
                "captured_at_utc": current_snap["captured_at_utc"],
                "source": current_snap["source"],
                "model_count": len(current_snap["models"]),
            }
            if json_out:
                print(json.dumps(result, indent=2))
            else:
                print(
                    f"Saved catalog baseline ({result['model_count']} models, {result['source']}) "
                    f"to {saved}"
                )
            return 0

        if subcmd == "check":
            try:
                baseline_snap = load_catalog_snapshot(baseline_path)
            except (OSError, ValueError) as exc:
                msg = redact_secrets(str(exc))
                if json_out:
                    print(json.dumps({"error": msg}))
                else:
                    sys.stderr.write(f"agy-bridge drift check: {msg}\n")
                return 2
            report = diff_catalog_snapshots(
                baseline_snap,
                current_snap,
                profile_models=collect_profile_models(),
                price_jump_pct=float(getattr(args, "price_jump_pct", 20.0)),
            )
            report["baseline_path"] = str(baseline_path)
            if json_out:
                print(json.dumps(report, indent=2))
            else:
                print(bold(f"Catalog Drift Check: severity={report['severity']}"))
                print(
                    f"  removed={len(report['removed_models'])} "
                    f"added={len(report['added_models'])} "
                    f"tee_downgrades={len(report['tee_downgrades'])} "
                    f"context_regressions={len(report['context_regressions'])} "
                    f"pricing_changes={len(report['pricing_changes'])}"
                )
                for pname, mids in sorted((report.get("affected_profiles") or {}).items()):
                    print(f"  affected profile `{pname}`: {', '.join(mids)}")
                for rec in report.get("recommendations") or []:
                    print(f"  - {rec}")
            return 2 if report["severity"] == "critical" else 0

        return 0

    p_drift = sub.add_parser(
        "drift",
        parents=[common],
        help="snapshot catalog baselines and detect model retirements, TEE downgrades, or pricing shifts",
    )
    drift_sub = p_drift.add_subparsers(dest="drift_command")

    p_drift_snap = drift_sub.add_parser("snapshot", parents=[common], help="write a normalized 0600 catalog baseline snapshot")
    p_drift_snap.add_argument("--baseline", default=None, help="baseline JSON path (default: ~/.config/nearai-agy/catalog_baseline.json)")
    p_drift_snap.add_argument("--json", dest="json_out", action="store_true", help="emit snapshot metadata as JSON")
    p_drift_snap.set_defaults(func=cmd_drift)

    p_drift_check = drift_sub.add_parser("check", parents=[common], help="compare current catalog against baseline (exit 2 on critical drift)")
    p_drift_check.add_argument("--baseline", default=None, help="baseline JSON path (default: ~/.config/nearai-agy/catalog_baseline.json)")
    p_drift_check.add_argument("--price-jump-pct", dest="price_jump_pct", type=float, default=20.0, help="price increase threshold percent (default: 20.0)")
    p_drift_check.add_argument("--json", dest="json_out", action="store_true", help="emit drift report as JSON")
    p_drift_check.set_defaults(func=cmd_drift)

    def cmd_watchdog(args) -> int:
        from agy_bridge.workflows.watchdog import (
            run_council_audit,
            run_health_digest,
            run_lease_watchdog,
        )

        subcmd = getattr(args, "watchdog_command", None)
        json_out = bool(getattr(args, "json_out", False))

        if subcmd == "digest":
            baseline_arg = getattr(args, "baseline", None)
            try:
                report = run_health_digest(
                    offline=bool(getattr(args, "offline", False)),
                    since=str(getattr(args, "since", "24h") or "24h"),
                    baseline_path=Path(baseline_arg).expanduser() if baseline_arg else None,
                    include_quota=bool(getattr(args, "include_quota", False)),
                    out_path=getattr(args, "out", None),
                )
            except (OSError, ValueError, FileExistsError) as exc:
                msg = redact_secrets(str(exc))
                if json_out:
                    print(json.dumps({"error": msg}))
                else:
                    sys.stderr.write(f"agy-bridge watchdog digest: {msg}\n")
                return 2
            if json_out:
                print(json.dumps(report, indent=2))
            else:
                print(bold(f"Health Digest: status={report['status']} (llm_calls=0)"))
                for item in report.get("findings") or []:
                    print(f"  - {item}")
                if not report.get("findings"):
                    print("  No issues detected.")
                if report.get("artifact"):
                    print(f"  artifact: {report['artifact']} ({report['artifact_bytes']} bytes)")
            return 0

        if subcmd == "leases":
            report = run_lease_watchdog(
                warn_minutes_remaining=int(getattr(args, "warn_minutes", 15))
            )
            if json_out:
                print(json.dumps(report, indent=2))
            else:
                print(
                    bold(
                        f"Colab Lease Watchdog: status={report['status']} "
                        f"active={len(report['active_leases'])} "
                        f"expiring_soon={len(report['expiring_soon'])} "
                        f"expired_unverified={len(report['expired_unverified'])}"
                    )
                )
                for rem in report.get("reminders") or []:
                    print(f"  - {rem}")
                if not report.get("reminders"):
                    print("  No expiring or unverified local Colab leases.")
                owned = report.get("owned_sessions") or {}
                if owned.get("status") == "ok":
                    print(
                        f"  Owned Hosted Colab sessions: open={owned.get('open_count', 0)} "
                        f"stale={owned.get('stale_count', 0)}"
                    )
            return 0

        if subcmd == "council-audit":
            out_path = getattr(args, "out", None)
            if not out_path:
                sys.stderr.write("agy-bridge watchdog council-audit: --out is required\n")
                return 2
            try:
                result = run_council_audit(
                    staged=bool(getattr(args, "staged", False)),
                    diff_range=getattr(args, "range_spec", None),
                    preset=str(getattr(args, "preset", "tee-security") or "tee-security"),
                    tee_only=bool(getattr(args, "tee_only", True)),
                    dlp_mode=str(getattr(args, "dlp", "redact") or "redact"),
                    timeout=float(getattr(args, "timeout", 90.0)),
                    out_path=out_path,
                    delegation_receipt=bool(getattr(args, "delegation_receipt", False)),
                )
            except (PermissionError, ValueError, OSError, FileExistsError) as exc:
                msg = redact_secrets(str(exc))
                if json_out or getattr(args, "delegation_receipt", False):
                    print(json.dumps({"error": msg}))
                else:
                    sys.stderr.write(f"agy-bridge watchdog council-audit: {msg}\n")
                return 2
            print(json.dumps(result))
            return 0 if result.get("status") == "ok" else 1

        return 0

    p_watchdog = sub.add_parser(
        "watchdog",
        parents=[common],
        help="deterministic zero-LLM health digests, read-only Colab lease checks, and draft-only council audits",
    )
    wd_sub = p_watchdog.add_subparsers(dest="watchdog_command")

    p_wd_digest = wd_sub.add_parser("digest", parents=[common], help="generate deterministic zero-LLM health digest")
    p_wd_digest.add_argument("--since", default="24h", help="ledger summary window (default: 24h)")
    p_wd_digest.add_argument("--baseline", default=None, help="optional catalog baseline JSON path")
    p_wd_digest.add_argument("--include-quota", dest="include_quota", action="store_true", help="include sanctioned quota probes")
    p_wd_digest.add_argument("--out", default=None, help="write redacted digest report atomically (mode 0600)")
    p_wd_digest.add_argument("--json", dest="json_out", action="store_true", help="emit digest as JSON")
    p_wd_digest.set_defaults(func=cmd_watchdog)

    p_wd_leases = wd_sub.add_parser("leases", parents=[common], help="read-only advisory Colab lease watchdog (never deletes VMs)")
    p_wd_leases.add_argument("--warn-minutes", dest="warn_minutes", type=int, default=15, help="warn when lease has <= N minutes left (default: 15)")
    p_wd_leases.add_argument("--json", dest="json_out", action="store_true", help="emit lease watchdog report as JSON")
    p_wd_leases.set_defaults(func=cmd_watchdog)

    p_wd_audit = wd_sub.add_parser("council-audit", parents=[common], help="run draft-only read-only git council audit writing 0600 artifact")
    p_wd_audit.add_argument("--staged", action="store_true", help="review staged git diff")
    p_wd_audit.add_argument("--range", dest="range_spec", default=None, help="review git diff range (e.g. HEAD~1..HEAD)")
    p_wd_audit.add_argument("--preset", default="tee-security", help="council preset (default: tee-security)")
    p_wd_audit.add_argument("--tee-only", dest="tee_only", action=argparse.BooleanOptionalAction, default=True, help="enforce TEE-only panel (default: true)")
    p_wd_audit.add_argument("--dlp", choices=["off", "warn", "redact", "block"], default="redact", help="DLP mode (default: redact)")
    p_wd_audit.add_argument("--timeout", type=float, default=90.0, help="council workflow timeout in seconds (default: 90)")
    p_wd_audit.add_argument("--out", required=True, help="output report path (atomic 0600 write)")
    p_wd_audit.add_argument("--delegation-receipt", dest="delegation_receipt", action="store_true", help="emit minimal path-free UC16 delegation receipt")
    p_wd_audit.add_argument("--json", dest="json_out", action="store_true", help="emit compact JSON result")
    p_wd_audit.set_defaults(func=cmd_watchdog)

    def cmd_sidecar(args) -> int:
        from agy_bridge.core.fs_safe import safe_atomic_write_text
        from agy_bridge.peers.sidecars import (
            FAIL_OPEN_HOOK_WARNING,
            install_sidecar,
            list_sidecars,
            render_advisory_hooks_json,
            render_dlp_hook_script,
            uninstall_sidecar,
        )

        subcmd = getattr(args, "sidecar_command", None)
        json_out = bool(getattr(args, "json_out", False))
        target_dir = getattr(args, "dir", None)
        dry_run = bool(getattr(args, "dry_run", False))
        force = bool(getattr(args, "force", False))

        try:
            if subcmd == "list":
                result = list_sidecars(target_dir=target_dir)
                if json_out:
                    print(json.dumps(result, indent=2))
                else:
                    print(bold(f"Desktop-App Sidecars ({result['target_dir']})"))
                    print(f"  {result['scope']}")
                    for sc in result["sidecars"]:
                        state = "installed" if sc.get("installed") else ("unsafe-symlink" if sc.get("unsafe_symlink") else "not installed")
                        print(f"  - {sc['template']}: {state} ({sc['path']})")
                return 0

            if subcmd == "install":
                template = getattr(args, "template", None) or "bridge-health-digest"
                result = install_sidecar(
                    template,
                    target_dir=target_dir,
                    force=force,
                    dry_run=dry_run,
                    profile=str(getattr(args, "profile", "swarm-tee") or "swarm-tee"),
                    cron=str(getattr(args, "cron", "0 9 * * 1-5") or "0 9 * * 1-5"),
                    tz=str(getattr(args, "tz", "UTC") or "UTC"),
                )
                if json_out:
                    print(json.dumps(result, indent=2))
                else:
                    print(
                        f"sidecar install ({template}, dry_run={result['dry_run']}): "
                        f"written={len(result['written'])} skipped={len(result['skipped'])}"
                    )
                    print(f"  {result['scope']}")
                return 0

            if subcmd == "uninstall":
                template = getattr(args, "template", None) or "bridge-health-digest"
                result = uninstall_sidecar(template, target_dir=target_dir, dry_run=dry_run)
                if json_out:
                    print(json.dumps(result, indent=2))
                else:
                    print(
                        f"sidecar uninstall ({template}, dry_run={result['dry_run']}): "
                        f"removed={result['removed']}"
                    )
                return 0

            if subcmd == "hooks-template":
                script_text = render_dlp_hook_script()
                if target_dir:
                    root = Path(target_dir).expanduser()
                    if root.is_symlink():
                        raise ValueError(f"Unsafe hooks directory (symlink): {root}")
                    script_path = root / "dlp_advisory_hook.py"
                    hooks_path = root / "hooks.json"
                    hooks_obj = render_advisory_hooks_json(script_path=str(script_path))
                    written: list[str] = []
                    skipped: list[str] = []
                    for path, content, mode in (
                        (script_path, script_text, 0o755),
                        (hooks_path, json.dumps(hooks_obj, indent=2) + "\n", 0o600),
                    ):
                        if path.exists() and not force:
                            skipped.append(str(path))
                            continue
                        if not dry_run:
                            safe_atomic_write_text(
                                path, content, mode=mode, allowed_root=root, overwrite=force
                            )
                        written.append(str(path))
                    result = {
                        "target_dir": str(root),
                        "advisory": FAIL_OPEN_HOOK_WARNING,
                        "written": written,
                        "skipped": skipped,
                        "dry_run": dry_run,
                        "hooks": hooks_obj,
                    }
                    if json_out:
                        print(json.dumps(result, indent=2))
                    else:
                        print(FAIL_OPEN_HOOK_WARNING)
                        print(
                            f"hooks-template (dry_run={dry_run}): "
                            f"written={len(written)} skipped={len(skipped)}"
                        )
                    return 0

                hooks_obj = render_advisory_hooks_json(script_path="./dlp_advisory_hook.py")
                result = {
                    "advisory": FAIL_OPEN_HOOK_WARNING,
                    "hooks": hooks_obj,
                    "script": script_text,
                }
                if json_out:
                    print(json.dumps(result, indent=2))
                else:
                    print(f"# {FAIL_OPEN_HOOK_WARNING}")
                    print(json.dumps(hooks_obj, indent=2))
                    print("\n# dlp_advisory_hook.py\n" + script_text)
                return 0
        except (OSError, ValueError, FileExistsError) as exc:
            msg = redact_secrets(str(exc))
            if json_out:
                print(json.dumps({"error": msg}))
            else:
                sys.stderr.write(f"agy-bridge sidecar: {msg}\n")
            return 2

        return 0

    p_sidecar = sub.add_parser(
        "sidecar",
        parents=[common],
        help="manage Desktop-App sidecar.json configs and advisory fail-open hooks.json templates",
    )
    sc_sub = p_sidecar.add_subparsers(dest="sidecar_command")

    p_sc_list = sc_sub.add_parser("list", parents=[common], help="list Desktop-App sidecar templates and install status")
    p_sc_list.add_argument("--dir", default=None, help="override sidecars directory")
    p_sc_list.add_argument("--json", dest="json_out", action="store_true", help="emit list as JSON")
    p_sc_list.set_defaults(func=cmd_sidecar)

    p_sc_install = sc_sub.add_parser("install", parents=[common], help="install a Desktop-App sidecar.json template")
    p_sc_install.add_argument("--template", default="bridge-health-digest", help="bridge-proxy|bridge-health-digest|bridge-council-audit")
    p_sc_install.add_argument("--dir", default=None, help="override sidecars directory")
    p_sc_install.add_argument("--profile", default="swarm-tee", help="profile for bridge-proxy (default: swarm-tee)")
    p_sc_install.add_argument("--cron", default="0 9 * * 1-5", help="5-field cron expression for scheduled sidecars")
    p_sc_install.add_argument("--tz", default="UTC", help="CRON_TZ timezone (default: UTC)")
    p_sc_install.add_argument("--dry-run", dest="dry_run", action="store_true", help="preview without writing files")
    p_sc_install.add_argument("--force", action="store_true", help="overwrite existing sidecar.json")
    p_sc_install.add_argument("--json", dest="json_out", action="store_true", help="emit result as JSON")
    p_sc_install.set_defaults(func=cmd_sidecar)

    p_sc_uninstall = sc_sub.add_parser("uninstall", parents=[common], help="uninstall a bridge-managed Desktop-App sidecar.json")
    p_sc_uninstall.add_argument("--template", default="bridge-health-digest", help="bridge-proxy|bridge-health-digest|bridge-council-audit")
    p_sc_uninstall.add_argument("--dir", default=None, help="override sidecars directory")
    p_sc_uninstall.add_argument("--dry-run", dest="dry_run", action="store_true", help="preview without deleting files")
    p_sc_uninstall.add_argument("--json", dest="json_out", action="store_true", help="emit result as JSON")
    p_sc_uninstall.set_defaults(func=cmd_sidecar)

    p_sc_hooks = sc_sub.add_parser("hooks-template", parents=[common], help="emit advisory fail-open hooks.json and PreToolUse DLP hook script")
    p_sc_hooks.add_argument("--dir", default=None, help="optional directory to write hooks.json and dlp_advisory_hook.py")
    p_sc_hooks.add_argument("--dry-run", dest="dry_run", action="store_true", help="preview without writing files")
    p_sc_hooks.add_argument("--force", action="store_true", help="overwrite existing hook files")
    p_sc_hooks.add_argument("--json", dest="json_out", action="store_true", help="emit template as JSON")
    p_sc_hooks.set_defaults(func=cmd_sidecar)

    from agy_bridge.peers.marketplace import cmd_marketplace

    p_mkt = sub.add_parser(
        "marketplace",
        parents=[common],
        help="package and validate self-contained Antigravity Marketplace plugin bundles",
    )
    mkt_sub = p_mkt.add_subparsers(dest="marketplace_command")

    p_mkt_build = mkt_sub.add_parser(
        "build-council",
        parents=[common],
        help="generate the self-contained Bridge Council Marketplace plugin bundle",
    )
    p_mkt_build.add_argument("--out", required=True, help="output plugin directory")
    p_mkt_build.add_argument("--force", action="store_true", help="overwrite existing plugin files")
    p_mkt_build.add_argument("--dry-run", dest="dry_run", action="store_true", help="preview without writing files")
    p_mkt_build.add_argument("--json", dest="json_out", action="store_true", help="emit build summary as JSON")
    p_mkt_build.set_defaults(func=cmd_marketplace)

    p_mkt_val = mkt_sub.add_parser(
        "validate",
        parents=[common],
        help="validate a Marketplace plugin directory (stdlib + optional agy plugin validate --strict)",
    )
    p_mkt_val.add_argument("--dir", required=True, help="plugin directory to validate")
    p_mkt_val.add_argument("--no-agy-cli", dest="no_agy_cli", action="store_true", help="skip invoking external `agy plugin validate`")
    p_mkt_val.add_argument("--json", dest="json_out", action="store_true", help="emit validation report as JSON")
    p_mkt_val.set_defaults(func=cmd_marketplace)

    p_kaggle = sub.add_parser(
        "kaggle",
        parents=[common],
        help="Kaggle free weekly GPU/TPU sibling peer for sanitized cloud evaluation and shrinking (non-TEE, pricing unknown)",
    )
    kaggle_sub = p_kaggle.add_subparsers(dest="kaggle_command")

    p_kg_status = kaggle_sub.add_parser("status", parents=[common], help="inspect local Kaggle CLI/env/file auth readiness (never prints keys)")
    p_kg_status.add_argument("--json", dest="json_out", action="store_true", help="emit status as JSON")
    p_kg_status.set_defaults(func=kaggle_peer.cmd_kaggle)

    p_kg_fit = kaggle_sub.add_parser("fit", parents=[common], help="estimate Hugging Face model fit across Kaggle T4x2/P100/TPU v3 profiles")
    p_kg_fit.add_argument("model_id", help="Hugging Face repo ID (e.g., Qwen/Qwen2.5-1.5B-Instruct)")
    p_kg_fit.add_argument("--context", type=int, default=colab_hf.DEFAULT_CONTEXT_LENGTH, help="context length for KV-cache sizing (default: 4096)")
    p_kg_fit.add_argument("--config-file", dest="config_file", default=None, help="read local config.json instead of fetching from Hugging Face Hub")
    p_kg_fit.add_argument("--json", dest="json_out", action="store_true", help="emit fit analysis as JSON")
    p_kg_fit.set_defaults(func=kaggle_peer.cmd_kaggle)

    p_kg_bundle = kaggle_sub.add_parser("bundle", parents=[common], help="generate a private, secret-scanned Kaggle kernel bundle")
    p_kg_bundle.add_argument("model_id", help="Hugging Face repo ID")
    p_kg_bundle.add_argument("--task", default="eval", choices=kaggle_peer.VALID_KAGGLE_TASKS, help="kernel task: eval (default) or shrink")
    p_kg_bundle.add_argument("--accelerator", default="gpu", choices=kaggle_peer.VALID_KAGGLE_ACCELERATORS, help="accelerator: gpu (default), tpu, or none")
    p_kg_bundle.add_argument("--out-dir", dest="out_dir", default=None, help="write kernel-metadata.json and run.py atomically (mode 0600)")
    p_kg_bundle.add_argument("--dataset", default=None, help="optional local dataset path to scan for secrets before bundling")
    p_kg_bundle.add_argument("--prompt", default=None, help="sanitized prompt text for the kernel script")
    p_kg_bundle.add_argument("--json", dest="json_out", action="store_true", help="emit bundle metadata as JSON")
    p_kg_bundle.set_defaults(func=kaggle_peer.cmd_kaggle)

    p_graduate = sub.add_parser(
        "graduate",
        parents=[common],
        help="UC22 held-out local acceptance harness for shrunk/fine-tuned open models",
    )
    graduate_sub = p_graduate.add_subparsers(dest="graduate_command")

    p_grad_init = graduate_sub.add_parser("init-suite", parents=[common], help="emit a starter secret-free JSONL acceptance suite")
    p_grad_init.add_argument("--out", default=None, help="write starter suite atomically (mode 0600)")
    p_grad_init.add_argument("--json", dest="json_out", action="store_true", help="emit JSON status when --out is used")
    p_grad_init.set_defaults(func=graduate_wf.cmd_graduate)

    p_grad_run = graduate_sub.add_parser("run", parents=[common], help="evaluate a local/LAN endpoint against a held-out JSONL suite")
    p_grad_run.add_argument("--model", required=True, help="model ID served by the endpoint")
    p_grad_run.add_argument("--url", required=True, help="OpenAI-compatible base URL (loopback or --allow-lan / https://)")
    p_grad_run.add_argument("--suite", required=True, help="path to held-out JSONL acceptance suite")
    p_grad_run.add_argument("--baseline", default=None, help="optional baseline graduation report JSON for prompt-profile equivalence checks")
    p_grad_run.add_argument("--prompt-profile", dest="prompt_profile", default="full", help="prompt profile label (default: full)")
    p_grad_run.add_argument("--min-pass-rate", dest="min_pass_rate", type=float, default=0.85, help="minimum pass rate for GRADUATE verdict (default: 0.85)")
    p_grad_run.add_argument("--max-p95-s", dest="max_p95_s", type=float, default=None, help="optional max p95 latency in seconds")
    p_grad_run.add_argument("--preset", default="litert", help="connect preset used in emitted registration command (default: litert)")
    p_grad_run.add_argument("--allow-lan", dest="allow_lan", action="store_true", help="allow private RFC1918/.local LAN http:// endpoint")
    p_grad_run.add_argument("--allow-local-secrets", dest="allow_local_secrets", action="store_true", help="permit secrets in suite ONLY for loopback endpoints")
    p_grad_run.add_argument("--timeout", type=float, default=60.0, help="per-case HTTP timeout in seconds (default: 60)")
    p_grad_run.add_argument("--out", default=None, help="write redacted graduation report atomically (mode 0600)")
    p_grad_run.add_argument("--json", dest="json_out", action="store_true", help="emit full graduation report as JSON")
    p_grad_run.set_defaults(func=graduate_wf.cmd_graduate)

    p_eval = sub.add_parser(
        "eval",
        parents=[common],
        help="UC18 two-tier empirical model/team benchmarking, Harbor export, OTel ingest & local eval history",
    )
    eval_sub = p_eval.add_subparsers(dest="eval_command")

    p_eval_qual = eval_sub.add_parser("qualify", parents=[common], help="Tier 1 transport and agent capability qualification")
    p_eval_qual.add_argument("--candidates", default=None, help="JSON/JSONL path or comma-separated provider:model_id list")
    p_eval_qual.add_argument("--task-class", dest="task_class", default="agentic", help="task class (default: agentic)")
    p_eval_qual.add_argument("--min-context", dest="min_context", type=int, default=4096, help="minimum context window (default: 4096)")
    p_eval_qual.add_argument("--json", dest="json_out", action="store_true", help="emit qualification report as JSON")
    p_eval_qual.set_defaults(func=eval_bench_wf.cmd_eval)

    p_eval_run = eval_sub.add_parser("run", parents=[common], help="Tier 2 empirical cost-per-successful-task evaluation")
    p_eval_run.add_argument("--candidates", required=True, help="JSON/JSONL path containing candidate models/teams with task_results")
    p_eval_run.add_argument("--tasks", required=True, help="JSON/JSONL path containing sanitized evaluation tasks")
    p_eval_run.add_argument("--sandbox-mode", "--sandbox", dest="sandbox_mode", default=None, help="mandatory sandbox: disposable_tempdir | worktree_only | external_harbor")
    p_eval_run.add_argument("--task-class", dest="task_class", default="agentic", help="task class (default: agentic)")
    p_eval_run.add_argument("--max-workers", dest="max_workers", type=int, default=1, help="concurrency limit (NVIDIA NIM requires 1)")
    p_eval_run.add_argument("--record-history", dest="record_history", action="store_true", help="append sanitized summary results to local eval_history.jsonl")
    p_eval_run.add_argument("--history", default=None, help="override eval_history.jsonl path")
    p_eval_run.add_argument("--out", default=None, help="write evaluation report atomically (mode 0600)")
    p_eval_run.add_argument("--json", dest="json_out", action="store_true", help="emit evaluation report as JSON")
    p_eval_run.set_defaults(func=eval_bench_wf.cmd_eval)

    p_eval_rank = eval_sub.add_parser("rank", parents=[common], help="rank recorded local eval history entries")
    p_eval_rank.add_argument("--task-class", dest="task_class", default=None, help="filter by task class")
    p_eval_rank.add_argument("--tee-only", dest="tee_only", action="store_true", help="include only provider_tee eligible entries")
    p_eval_rank.add_argument("--include-prototyping", dest="include_prototyping", action="store_true", help="include prototyping_only tiers (e.g. NVIDIA NIM)")
    p_eval_rank.add_argument("--history", default=None, help="override eval_history.jsonl path")
    p_eval_rank.add_argument("--json", dest="json_out", action="store_true", help="emit ranked entries as JSON")
    p_eval_rank.set_defaults(func=eval_bench_wf.cmd_eval)

    p_eval_harbor = eval_sub.add_parser("export-harbor", parents=[common], help="export secret-scanned Cloud Harbor JSON bundle (with GCS notice)")
    p_eval_harbor.add_argument("--tasks", required=True, help="JSON/JSONL path containing evaluation tasks")
    p_eval_harbor.add_argument("--out", required=True, help="output Harbor JSON bundle path (mode 0600)")
    p_eval_harbor.add_argument("--json", dest="json_out", action="store_true", help="emit export summary as JSON")
    p_eval_harbor.set_defaults(func=eval_bench_wf.cmd_eval)

    p_eval_otel = eval_sub.add_parser("ingest-otel", parents=[common], help="ingest OpenTelemetry JSON spans into canonical eval rankings")
    p_eval_otel.add_argument("--input", required=True, help="path to OTel JSON trace file")
    p_eval_otel.add_argument("--record-history", dest="record_history", action="store_true", help="append ingested summary entries to local eval_history.jsonl")
    p_eval_otel.add_argument("--history", default=None, help="override eval_history.jsonl path")
    p_eval_otel.add_argument("--json", dest="json_out", action="store_true", help="emit ingested entries as JSON")
    p_eval_otel.set_defaults(func=eval_bench_wf.cmd_eval)

    p_eval_hist = eval_sub.add_parser("history", parents=[common], help="inspect or purge local sanitized eval_history.jsonl")
    p_eval_hist.add_argument("--action", choices=("show", "purge"), default="show", help="show (default) or purge history")
    p_eval_hist.add_argument("--limit", type=int, default=50, help="max entries to show (default: 50)")
    p_eval_hist.add_argument("--history", default=None, help="override eval_history.jsonl path")
    p_eval_hist.add_argument("--json", dest="json_out", action="store_true", help="emit history output as JSON")
    p_eval_hist.set_defaults(func=eval_bench_wf.cmd_eval)

    from agy_bridge.workflows.decisions_eval import cmd_eval_decisions

    p_eval_decisions = eval_sub.add_parser(
        "decisions",
        parents=[common],
        help="Watch-status non-TEE evaluation of Gemini Decisions API on sanitized triage/clustering",
    )
    p_eval_decisions.add_argument("--input", required=True, help="JSON/JSONL path containing sanitized evaluation cases")
    p_eval_decisions.add_argument(
        "--task",
        required=True,
        help="allowed task: council_clustering | sanitized_triage (security/authz/privacy tasks blocked)",
    )
    p_eval_decisions.add_argument("--model", default="gemini-decision-1", help="gemini-decision-1 | gemini-decision-2")
    p_eval_decisions.add_argument("--dlp", choices=("block", "redact"), default="block", help="mandatory Layer-A DLP mode (default: block)")
    p_eval_decisions.add_argument("--live", action="store_true", help="send sanitized cases to live Decisions API (requires GEMINI_API_KEY)")
    p_eval_decisions.add_argument("--timeout", type=float, default=30.0, help="HTTP timeout in seconds (default: 30)")
    p_eval_decisions.add_argument("--out", default=None, help="write evaluation report atomically (mode 0600)")
    p_eval_decisions.add_argument("--json", dest="json_out", action="store_true", help="emit evaluation report as JSON")
    p_eval_decisions.set_defaults(func=cmd_eval_decisions)

    from agy_bridge.core.compat import DEFAULT_COMPAT_MAX_AGE_DAYS, cmd_compat

    p_compat = sub.add_parser(
        "compat",
        parents=[common],
        help="export, check, and diff sanitized model-hardware compatibility snapshots",
    )
    compat_sub = p_compat.add_subparsers(dest="compat_command")

    p_compat_exp = compat_sub.add_parser(
        "export",
        parents=[common],
        help="export a sanitized, SHA-256-hashed compatibility snapshot from probe cache",
    )
    p_compat_exp.add_argument("--probe-cache", dest="probe_cache", default=None, help="override probe.json path")
    p_compat_exp.add_argument("--agy-version", dest="agy_version", default=None, help="override Antigravity version stamp")
    p_compat_exp.add_argument("--include-silicon", dest="include_silicon", action="store_true", help="include coarse non-identifying hardware class (no paths)")
    p_compat_exp.add_argument("--out", default=None, help="write snapshot atomically (mode 0600); omits stdout dump")
    p_compat_exp.add_argument("--json", dest="json_out", action="store_true", help="emit JSON output")
    p_compat_exp.set_defaults(func=cmd_compat)

    p_compat_chk = compat_sub.add_parser(
        "check",
        parents=[common],
        help="validate a compatibility snapshot and cross-check against local probes",
    )
    p_compat_chk.add_argument("--snapshot", default=None, help="snapshot JSON path (default: bundled compat_snapshot.json)")
    p_compat_chk.add_argument("--agy-version", dest="agy_version", default=None, help="override current Antigravity version")
    p_compat_chk.add_argument("--provider", default=None, help="filter by provider name")
    p_compat_chk.add_argument("--model", default=None, help="filter by model ID substring")
    p_compat_chk.add_argument("--hardware", default=None, help="filter by hardware target or accelerator ID")
    p_compat_chk.add_argument("--tools-only", dest="tools_only", action="store_true", help="show only models with tool_call_ok=true")
    p_compat_chk.add_argument("--max-age-days", dest="max_age_days", type=int, default=DEFAULT_COMPAT_MAX_AGE_DAYS, help="staleness threshold in days (default: 30)")
    p_compat_chk.add_argument("--no-local-probe", dest="no_local_probe", action="store_true", help="skip cross-checking local probe cache")
    p_compat_chk.add_argument("--strict", action="store_true", help="exit 2 on tampered hash or local regressions")
    p_compat_chk.add_argument("--json", dest="json_out", action="store_true", help="emit check report as JSON")
    p_compat_chk.set_defaults(func=cmd_compat)

    p_compat_diff = compat_sub.add_parser(
        "diff",
        parents=[common],
        help="diff two compatibility snapshots for regressions and improvements",
    )
    p_compat_diff.add_argument("old", help="baseline snapshot JSON path")
    p_compat_diff.add_argument("new", help="new snapshot JSON path")
    p_compat_diff.add_argument("--fail-on-regression", dest="fail_on_regression", action="store_true", help="exit 2 if any regression is detected")
    p_compat_diff.add_argument("--json", dest="json_out", action="store_true", help="emit diff report as JSON")
    p_compat_diff.set_defaults(func=cmd_compat)

    from agy_bridge.workflows.batch import (
        DEFAULT_BATCH_PROVIDER,
        DEFAULT_GEMINI_BATCH_MODEL,
        cmd_batch,
    )

    p_batch = sub.add_parser(
        "batch",
        parents=[common],
        help="discounted asynchronous non-TEE batch offload with mandatory Layer-A DLP",
    )
    batch_sub = p_batch.add_subparsers(dest="batch_command")

    p_batch_sub = batch_sub.add_parser("submit", parents=[common], help="DLP-scan, deduplicate, and submit a JSONL batch job")
    p_batch_sub.add_argument("--input", required=True, help="UTF-8 JSONL input file path")
    p_batch_sub.add_argument("--provider", default=DEFAULT_BATCH_PROVIDER, help=f"batch provider (default: {DEFAULT_BATCH_PROVIDER})")
    p_batch_sub.add_argument("--model", default=DEFAULT_GEMINI_BATCH_MODEL, help=f"model ID (default: {DEFAULT_GEMINI_BATCH_MODEL})")
    p_batch_sub.add_argument("--dlp", default="block", help="mandatory Layer-A DLP mode: block | redact (default: block)")
    p_batch_sub.add_argument("--display-name", dest="display_name", default=None, help="optional provider job display name")
    p_batch_sub.add_argument("--idempotency-key", dest="idempotency_key", default=None, help="optional idempotency key override")
    p_batch_sub.add_argument("--manifest-dir", dest="manifest_dir", default=None, help="override local 0600 batch manifest directory")
    p_batch_sub.add_argument("--force-resubmit", dest="force_resubmit", action="store_true", help="bypass active idempotency match and resubmit")
    p_batch_sub.add_argument("--dry-run", dest="dry_run", action="store_true", help="validate and DLP-scan without network calls or manifest writes")
    p_batch_sub.add_argument("--tee-only", dest="tee_only", action="store_true", help="enforce TEE-only policy (always rejects non-TEE batch providers)")
    p_batch_sub.add_argument("--timeout", type=float, default=60.0, help="HTTP timeout in seconds (default: 60)")
    p_batch_sub.add_argument("--json", dest="json_out", action="store_true", help="emit submit result as JSON")
    p_batch_sub.set_defaults(func=cmd_batch)

    p_batch_st = batch_sub.add_parser("status", parents=[common], help="check remote batch job status and update local manifest")
    p_batch_st.add_argument("job", help="local job_id or remote batch job name")
    p_batch_st.add_argument("--provider", default=DEFAULT_BATCH_PROVIDER, help=f"batch provider (default: {DEFAULT_BATCH_PROVIDER})")
    p_batch_st.add_argument("--manifest-dir", dest="manifest_dir", default=None, help="override local 0600 batch manifest directory")
    p_batch_st.add_argument("--timeout", type=float, default=30.0, help="HTTP timeout in seconds (default: 30)")
    p_batch_st.add_argument("--json", dest="json_out", action="store_true", help="emit status result as JSON")
    p_batch_st.set_defaults(func=cmd_batch)

    p_batch_fetch = batch_sub.add_parser("fetch", parents=[common], help="fetch completed batch results to mode-0600 JSONL via ArtifactSink")
    p_batch_fetch.add_argument("job", help="local job_id or remote batch job name")
    p_batch_fetch.add_argument("--out", required=True, help="output JSONL path (mode 0600)")
    p_batch_fetch.add_argument("--provider", default=DEFAULT_BATCH_PROVIDER, help=f"batch provider (default: {DEFAULT_BATCH_PROVIDER})")
    p_batch_fetch.add_argument("--manifest-dir", dest="manifest_dir", default=None, help="override local 0600 batch manifest directory")
    p_batch_fetch.add_argument("--ack-json", dest="ack_json", action="store_true", help="emit bounded single-line tiny-ack JSON")
    p_batch_fetch.add_argument("--timeout", type=float, default=60.0, help="HTTP timeout in seconds (default: 60)")
    p_batch_fetch.add_argument("--json", dest="json_out", action="store_true", help="emit fetch summary as JSON")
    p_batch_fetch.set_defaults(func=cmd_batch)

    p_batch_cancel = batch_sub.add_parser("cancel", parents=[common], help="cancel an in-flight batch job (guards already-succeeded jobs)")
    p_batch_cancel.add_argument("job", help="local job_id or remote batch job name")
    p_batch_cancel.add_argument("--provider", default=DEFAULT_BATCH_PROVIDER, help=f"batch provider (default: {DEFAULT_BATCH_PROVIDER})")
    p_batch_cancel.add_argument("--manifest-dir", dest="manifest_dir", default=None, help="override local 0600 batch manifest directory")
    p_batch_cancel.add_argument("--force", action="store_true", help="override guard protecting already-succeeded batch responses")
    p_batch_cancel.add_argument("--timeout", type=float, default=30.0, help="HTTP timeout in seconds (default: 30)")
    p_batch_cancel.add_argument("--json", dest="json_out", action="store_true", help="emit cancel result as JSON")
    p_batch_cancel.set_defaults(func=cmd_batch)

    from agy_bridge.peers.cloudrun import (
        DEFAULT_CLOUDRUN_CONCURRENCY,
        DEFAULT_CLOUDRUN_GPU,
        DEFAULT_CLOUDRUN_IMAGE,
        DEFAULT_CLOUDRUN_PORT,
        DEFAULT_CLOUDRUN_REGION,
        DEFAULT_CLOUDRUN_STARTUP_TIMEOUT_SECONDS,
        DEFAULT_CLOUDRUN_TIMEOUT_SECONDS,
        cmd_cloudrun,
    )

    p_cloudrun = sub.add_parser(
        "cloudrun",
        parents=[common],
        help="scale-to-zero IAM-authenticated Cloud Run GPU vLLM peer (external, non-TEE)",
    )
    cloudrun_sub = p_cloudrun.add_subparsers(dest="cloudrun_command")

    p_cr_plan = cloudrun_sub.add_parser(
        "plan",
        parents=[common],
        help="generate an inspectable dry-run Cloud Run GPU deployment plan (zero resources created)",
    )
    p_cr_plan.add_argument("--project", required=True, help="GCP project ID")
    p_cr_plan.add_argument("--model", required=True, help="Hugging Face model ID to serve via vLLM")
    p_cr_plan.add_argument("--service", default=None, help="Cloud Run service name (default: derived from model)")
    p_cr_plan.add_argument("--region", default=DEFAULT_CLOUDRUN_REGION, help=f"GCP region (default: {DEFAULT_CLOUDRUN_REGION})")
    p_cr_plan.add_argument("--gpu", default=DEFAULT_CLOUDRUN_GPU, help=f"GPU type (default: {DEFAULT_CLOUDRUN_GPU})")
    p_cr_plan.add_argument("--image", default=DEFAULT_CLOUDRUN_IMAGE, help=f"vLLM container image (default: {DEFAULT_CLOUDRUN_IMAGE})")
    p_cr_plan.add_argument("--cpu", type=int, default=None, help="vCPU count (default: GPU minimum)")
    p_cr_plan.add_argument("--memory", default=None, help="memory size, e.g. 16Gi (default: GPU minimum)")
    p_cr_plan.add_argument("--min-instances", dest="min_instances", type=int, default=0, help="min instances (default: 0, scale-to-zero)")
    p_cr_plan.add_argument("--max-instances", dest="max_instances", type=int, default=1, help="max instances (NOT a hard USD cap; default: 1)")
    p_cr_plan.add_argument("--concurrency", type=int, default=DEFAULT_CLOUDRUN_CONCURRENCY, help=f"request concurrency (default: {DEFAULT_CLOUDRUN_CONCURRENCY})")
    p_cr_plan.add_argument("--port", type=int, default=DEFAULT_CLOUDRUN_PORT, help=f"container port (default: {DEFAULT_CLOUDRUN_PORT})")
    p_cr_plan.add_argument("--request-timeout", dest="request_timeout", type=int, default=DEFAULT_CLOUDRUN_TIMEOUT_SECONDS, help=f"request timeout seconds (default: {DEFAULT_CLOUDRUN_TIMEOUT_SECONDS})")
    p_cr_plan.add_argument("--hf-secret", dest="hf_secret", default=None, help="GCP Secret Manager ref (e.g. hf-token:latest; raw tokens rejected)")
    p_cr_plan.add_argument("--tool-call-parser", dest="tool_call_parser", default=None, help="optional vLLM --tool-call-parser name")
    p_cr_plan.add_argument("--gpu-zonal-redundancy", dest="gpu_zonal_redundancy", action=argparse.BooleanOptionalAction, default=False, help="enable GPU zonal redundancy (default: false for lower cost and self-serve quota)")
    p_cr_plan.add_argument("--max-model-len", dest="max_model_len", type=int, default=None, help="optional vLLM --max-model-len (256..131072)")
    p_cr_plan.add_argument("--startup-timeout", dest="startup_timeout", type=int, default=DEFAULT_CLOUDRUN_STARTUP_TIMEOUT_SECONDS, help=f"startup probe window in seconds (60..1800, default: {DEFAULT_CLOUDRUN_STARTUP_TIMEOUT_SECONDS})")
    p_cr_plan.add_argument("--enforce-eager", dest="enforce_eager", action=argparse.BooleanOptionalAction, default=False, help="pass --enforce-eager to vLLM to skip CUDA graph/compile warmup on cold starts")
    p_cr_plan.add_argument("--tee-only", dest="tee_only", action="store_true", help="enforce TEE-only policy (always rejects non-TEE Cloud Run GPUs)")
    p_cr_plan.add_argument("--out", default=None, help="write plan JSON atomically (mode 0600)")
    p_cr_plan.add_argument("--json", dest="json_out", action="store_true", help="emit plan JSON")
    p_cr_plan.set_defaults(func=cmd_cloudrun)

    p_cr_deploy = cloudrun_sub.add_parser(
        "deploy",
        parents=[common],
        help="provision a Cloud Run GPU service after explicit --confirm-service match",
    )
    p_cr_deploy.add_argument("--plan", default=None, help="path to previously generated plan JSON")
    p_cr_deploy.add_argument("--project", default=None, help="GCP project ID (if not using --plan)")
    p_cr_deploy.add_argument("--model", default=None, help="Hugging Face model ID (if not using --plan)")
    p_cr_deploy.add_argument("--service", default=None, help="Cloud Run service name")
    p_cr_deploy.add_argument("--region", default=DEFAULT_CLOUDRUN_REGION, help=f"GCP region (default: {DEFAULT_CLOUDRUN_REGION})")
    p_cr_deploy.add_argument("--gpu", default=DEFAULT_CLOUDRUN_GPU, help=f"GPU type (default: {DEFAULT_CLOUDRUN_GPU})")
    p_cr_deploy.add_argument("--image", default=DEFAULT_CLOUDRUN_IMAGE, help=f"vLLM container image (default: {DEFAULT_CLOUDRUN_IMAGE})")
    p_cr_deploy.add_argument("--cpu", type=int, default=None, help="vCPU count")
    p_cr_deploy.add_argument("--memory", default=None, help="memory size, e.g. 16Gi")
    p_cr_deploy.add_argument("--min-instances", dest="min_instances", type=int, default=0, help="min instances (default: 0)")
    p_cr_deploy.add_argument("--max-instances", dest="max_instances", type=int, default=1, help="max instances (default: 1)")
    p_cr_deploy.add_argument("--concurrency", type=int, default=DEFAULT_CLOUDRUN_CONCURRENCY, help=f"request concurrency (default: {DEFAULT_CLOUDRUN_CONCURRENCY})")
    p_cr_deploy.add_argument("--port", type=int, default=DEFAULT_CLOUDRUN_PORT, help=f"container port (default: {DEFAULT_CLOUDRUN_PORT})")
    p_cr_deploy.add_argument("--request-timeout", dest="request_timeout", type=int, default=DEFAULT_CLOUDRUN_TIMEOUT_SECONDS, help=f"request timeout seconds (default: {DEFAULT_CLOUDRUN_TIMEOUT_SECONDS})")
    p_cr_deploy.add_argument("--hf-secret", dest="hf_secret", default=None, help="GCP Secret Manager ref (e.g. hf-token:latest)")
    p_cr_deploy.add_argument("--tool-call-parser", dest="tool_call_parser", default=None, help="optional vLLM --tool-call-parser name")
    p_cr_deploy.add_argument("--gpu-zonal-redundancy", dest="gpu_zonal_redundancy", action=argparse.BooleanOptionalAction, default=False, help="enable GPU zonal redundancy (default: false)")
    p_cr_deploy.add_argument("--max-model-len", dest="max_model_len", type=int, default=None, help="optional vLLM --max-model-len (256..131072)")
    p_cr_deploy.add_argument("--startup-timeout", dest="startup_timeout", type=int, default=DEFAULT_CLOUDRUN_STARTUP_TIMEOUT_SECONDS, help=f"startup probe window in seconds (60..1800, default: {DEFAULT_CLOUDRUN_STARTUP_TIMEOUT_SECONDS})")
    p_cr_deploy.add_argument("--enforce-eager", dest="enforce_eager", action=argparse.BooleanOptionalAction, default=False, help="pass --enforce-eager to vLLM")
    p_cr_deploy.add_argument("--account", default=None, help="optional gcloud --account override at runtime (never persisted)")
    p_cr_deploy.add_argument("--tee-only", dest="tee_only", action="store_true", help="enforce TEE-only policy (always rejects non-TEE Cloud Run GPUs)")
    p_cr_deploy.add_argument("--confirm-service", dest="confirm_service", default=None, help="exact service name required to confirm live provisioning")
    p_cr_deploy.add_argument("--state-dir", dest="state_dir", default=None, help="override local 0600 Cloud Run manifest directory")
    p_cr_deploy.add_argument("--timeout", type=float, default=600.0, help="gcloud deploy timeout in seconds (default: 600)")
    p_cr_deploy.add_argument("--json", dest="json_out", action="store_true", help="emit deploy result JSON")
    p_cr_deploy.set_defaults(func=cmd_cloudrun)

    p_cr_status = cloudrun_sub.add_parser(
        "status",
        parents=[common],
        help="inspect local manifests or live gcloud Cloud Run service status",
    )
    p_cr_status.add_argument("--service", default=None, help="Cloud Run service name (omit to list local manifests)")
    p_cr_status.add_argument("--project", default=None, help="GCP project ID override")
    p_cr_status.add_argument("--region", default=None, help="GCP region override")
    p_cr_status.add_argument("--account", default=None, help="optional gcloud --account override at runtime (never persisted)")
    p_cr_status.add_argument("--state-dir", dest="state_dir", default=None, help="override local 0600 Cloud Run manifest directory")
    p_cr_status.add_argument("--timeout", type=float, default=30.0, help="gcloud describe timeout in seconds (default: 30)")
    p_cr_status.add_argument("--json", dest="json_out", action="store_true", help="emit status JSON")
    p_cr_status.set_defaults(func=cmd_cloudrun)

    p_cr_probe = cloudrun_sub.add_parser(
        "probe",
        parents=[common],
        help="verify IAM negative-auth (401/403), cold-start/TTFT, and tool-calling before registering",
    )
    p_cr_probe.add_argument("--service", required=True, help="Cloud Run service name")
    p_cr_probe.add_argument("--url", default=None, help="Cloud Run *.run.app URL (defaults to local manifest)")
    p_cr_probe.add_argument("--model", default=None, help="served model ID (defaults to local manifest)")
    p_cr_probe.add_argument("--project", default=None, help="GCP project ID override")
    p_cr_probe.add_argument("--region", default=None, help="GCP region override")
    p_cr_probe.add_argument("--account", default=None, help="optional gcloud --account override at runtime (never persisted)")
    p_cr_probe.add_argument("--register", action="store_true", help="register route locally only if all probes pass")
    p_cr_probe.add_argument("--require-tool-calls", dest="require_tool_calls", action=argparse.BooleanOptionalAction, default=True, help="require tool-calling probe to pass (default: true)")
    p_cr_probe.add_argument("--profile-out", dest="profile_out", default=None, help="write verified route descriptor JSON (mode 0600)")
    p_cr_probe.add_argument("--state-dir", dest="state_dir", default=None, help="override local 0600 Cloud Run manifest directory")
    p_cr_probe.add_argument("--timeout", type=float, default=120.0, help="HTTP probe timeout in seconds (default: 120)")
    p_cr_probe.add_argument("--json", dest="json_out", action="store_true", help="emit probe report JSON")
    p_cr_probe.set_defaults(func=cmd_cloudrun)

    p_cr_retire = cloudrun_sub.add_parser(
        "retire",
        parents=[common],
        help="delete a Cloud Run GPU service after --confirm-service and verify NOT_FOUND",
    )
    p_cr_retire.add_argument("--service", required=True, help="Cloud Run service name")
    p_cr_retire.add_argument("--project", default=None, help="GCP project ID override")
    p_cr_retire.add_argument("--region", default=None, help="GCP region override")
    p_cr_retire.add_argument("--account", default=None, help="optional gcloud --account override at runtime (never persisted)")
    p_cr_retire.add_argument("--confirm-service", dest="confirm_service", default=None, help="exact service name required to confirm deletion")
    p_cr_retire.add_argument("--state-dir", dest="state_dir", default=None, help="override local 0600 Cloud Run manifest directory")
    p_cr_retire.add_argument("--timeout", type=float, default=120.0, help="gcloud delete timeout in seconds (default: 120)")
    p_cr_retire.add_argument("--json", dest="json_out", action="store_true", help="emit retire report JSON")
    p_cr_retire.set_defaults(func=cmd_cloudrun)

    # ------------------------------------------------------------------
    # a2a (v2.7 Phase 4 — Track 4: read-only A2A Agent Card export/validate)
    # ------------------------------------------------------------------
    from agy_bridge.workflows.a2a import cmd_a2a

    p_a2a = sub.add_parser(
        "a2a",
        parents=[common],
        help="export and validate sanitized read-only A2A Agent Cards (export, validate)",
    )
    a2a_sub = p_a2a.add_subparsers(dest="a2a_command")

    p_a2a_exp = a2a_sub.add_parser(
        "export",
        parents=[common],
        help="export a sanitized read-only A2A Agent Card describing scoped Bridge capabilities",
    )
    p_a2a_exp.add_argument("--out", default=None, help="write mode-0600 JSON card to path")
    p_a2a_exp.add_argument("--name", default="Antigravity Bridge", help="Agent Card display name")
    p_a2a_exp.add_argument(
        "--description",
        default="Scoped multi-provider AI governance, two-layer DLP filtering, evidence-only TEE attestation preflight, and multi-model council review.",
        help="Agent Card description",
    )
    p_a2a_exp.add_argument("--transport", choices=["stdio", "http"], default="stdio", help="transport declared in card (default: stdio)")
    p_a2a_exp.add_argument("--url", default=None, help="endpoint URL override (must match transport scheme; no credentials)")
    p_a2a_exp.add_argument("--skills", default=None, help="comma-separated allowlist of skill IDs to export")
    p_a2a_exp.add_argument("--enable-swarm-tools", dest="enable_swarm_tools", action="store_true", help="include quota_status and semantic_search skills")
    p_a2a_exp.add_argument("--enable-ui", dest="enable_ui", action="store_true", help="include server-side UI visibility hint note")
    p_a2a_exp.add_argument("--profile", default=None, help="include sanitized virtual_router skill summary for profile")
    p_a2a_exp.add_argument("--json", dest="json_out", action="store_true", help="emit JSON to stdout even with --out")
    p_a2a_exp.set_defaults(func=cmd_a2a)

    p_a2a_val = a2a_sub.add_parser(
        "validate",
        parents=[common],
        help="validate an A2A Agent Card JSON file for schema, HTTP auth, and secret hygiene",
    )
    p_a2a_val.add_argument("path", help="path to A2A Agent Card JSON file")
    p_a2a_val.add_argument("--json", dest="json_out", action="store_true", help="emit validation report JSON")
    p_a2a_val.set_defaults(func=cmd_a2a)

    # ------------------------------------------------------------------
    # adapter (v2.7 Phase 4 — Track 4: optional SDK/ADK router adapter)
    # ------------------------------------------------------------------
    from agy_bridge.adapters import cmd_adapter

    p_adapter = sub.add_parser(
        "adapter",
        parents=[common],
        help="inspect and emit snippets for optional google-antigravity SDK / google-adk adapters (status, snippet)",
    )
    adapter_sub = p_adapter.add_subparsers(dest="adapter_command")

    p_adp_st = adapter_sub.add_parser(
        "status",
        parents=[common],
        help="probe optional SDK/ADK availability without importing third-party packages",
    )
    p_adp_st.add_argument("--json", dest="json_out", action="store_true", help="emit JSON status")
    p_adp_st.set_defaults(func=cmd_adapter)

    p_adp_sn = adapter_sub.add_parser(
        "snippet",
        parents=[common],
        help="emit sanitized Python integration snippet for sdk or adk",
    )
    p_adp_sn.add_argument("--target", choices=["sdk", "adk"], default="sdk", help="adapter target (default: sdk)")
    p_adp_sn.add_argument("--profile", default=None, help="optional Bridge profile name for trust-policy checks")
    p_adp_sn.add_argument("--model", default=None, help="optional model ID override")
    p_adp_sn.add_argument("--base-url", dest="base_url", default=None, help="optional OpenAI-compatible router URL override")
    p_adp_sn.add_argument("--tee-only", dest="tee_only", action="store_true", help="reject profiles containing non-TEE routes")
    p_adp_sn.add_argument("--allow-unverified", dest="allow_unverified", action="store_true", help="allow attestation_required profiles after attest-evidence")
    p_adp_sn.add_argument("--allow-lan", dest="allow_lan", action="store_true", help="allow private LAN URLs in snippet")
    p_adp_sn.add_argument("--enable-swarm-tools", dest="enable_swarm_tools", action="store_true", help="include --enable-swarm-tools in MCP config")
    p_adp_sn.add_argument("--allow-tools", dest="allow_tools", default=None, help="comma-separated server-side MCP tool allowlist")
    p_adp_sn.add_argument("--untrusted-workspace", dest="untrusted_workspace", action="store_true", help="include --untrusted-workspace in MCP config")
    p_adp_sn.add_argument("--json", dest="json_out", action="store_true", help="emit structured spec and snippet JSON")
    p_adp_sn.set_defaults(func=cmd_adapter)

    return parser


def main(argv=None) -> int:
    parser = build_parser()
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    for token in raw_argv:
        if token == "--":
            break
        if token == "--help-all":
            print(parser.format_help_all(), end="")
            return 0
    run_passthrough_after_sep = None
    if raw_argv and raw_argv[0] == "run" and "--" in raw_argv:
        sep_idx = raw_argv.index("--")
        run_passthrough_after_sep = raw_argv[sep_idx:]
        parse_argv = raw_argv[:sep_idx]
    else:
        parse_argv = raw_argv

    args = parser.parse_args(parse_argv)
    if run_passthrough_after_sep is not None and getattr(args, "command", None) == "run":
        args.agy_args = list(getattr(args, "agy_args", []) or []) + run_passthrough_after_sep
    if not hasattr(args, "func"):
        current = parser
        while True:
            sub = next((a for a in current._actions if isinstance(a, argparse._SubParsersAction)), None)
            child = sub.choices.get(getattr(args, sub.dest, None)) if sub else None
            if child is None:
                current.print_help()
                return 0
            current = child

    # `--strict` is honoured inside _build, which returns non-zero on overflow.
    return args.func(args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print()
        sys.exit(130)

