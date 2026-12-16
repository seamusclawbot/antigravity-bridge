"""Local and custom OpenAI-compatible provider bridge (Mode B)."""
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
from agy_bridge.attestation.evidence import redact_secrets
from agy_bridge.core import config as _config
from agy_bridge.core import launchers as _launchers
from agy_bridge.core import settings_sync as _settings_sync
from agy_bridge.core.config import (
    CACHE_DIR, DEFAULT_GATEWAY, MAX_API_RESPONSE_BYTES, _NO_REDIRECT_OPENER, _NoRedirectHandler,
    _read_http_bounded, _validate_api_key, _validate_gateway_url,
    bold, cyan, die, dim, green, info, load_config, resolve_api_key, warn,
)
from agy_bridge.core.privacy import DEFAULT_DLP_MODE, normalize_dlp_mode
from agy_bridge.core.launchers import (
    LAUNCH_TARGETS, TARGET_DISPLAY_NAMES, build_target_command,
    is_gui_target_running, resolve_target_executable,
)
from agy_bridge.core.proxy import GatewayProxy
from agy_bridge.core.settings_sync import _clamp_token_limits, sync_custom_models

def _discover_openai_models(base_url: str, api_key: str = "", timeout: int = 5) -> list[str]:
    """Query GET <base_url>/models on an OpenAI-compatible server to auto-discover served model IDs."""
    url = base_url.rstrip("/") + "/models"
    headers = {"Accept": "application/json", "Accept-Encoding": "identity"}
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    req = urllib.request.Request(url, headers=headers, method="GET")
    with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as resp:
        raw = _read_http_bounded(resp, MAX_API_RESPONSE_BYTES)
    data = json.loads(raw.decode("utf-8"))
    items = data.get("data") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    out: list[str] = []
    seen = set()
    for item in items:
        mid = item.get("id") if isinstance(item, dict) else None
        if isinstance(mid, str) and mid.strip() and mid.strip() not in seen:
            seen.add(mid.strip())
            out.append(mid.strip())
    return out


def cmd_local_model_run(args) -> int:
    """Connect a local (Apple Silicon / Lenovo M90n-1) or remote HTTPS OpenAI-compatible server to Antigravity."""
    target = getattr(args, "target", "cli") or "cli"
    isolated = bool(getattr(args, "isolated", False))
    allow_lan = bool(getattr(args, "allow_lan", False))
    dry_run = bool(getattr(args, "dry_run", False))
    json_out = bool(getattr(args, "json_out", False))
    debug_proxy = bool(getattr(args, "debug_proxy", False))
    proxy_log = getattr(args, "proxy_log", None) or ""
    agy_args = list(getattr(args, "agy_args", []) or [])
    if agy_args and agy_args[0] == "--":
        agy_args = agy_args[1:]

    if target not in LAUNCH_TARGETS:
        sys.stderr.write("nearai: unsupported target: %s (expected cli, ide, or app)\n" % target)
        return 1

    raw_url_arg = (getattr(args, "url", "") or "").strip()
    try:
        upstream_url = _validate_gateway_url(raw_url_arg, allow_lan=allow_lan)
    except ValueError as exc:
        sys.stderr.write("nearai: invalid --url: %s\n" % exc)
        return 1

    parsed_url = urllib.parse.urlsplit(upstream_url)
    if not parsed_url.path:
        warn("URL %s has no /v1 path suffix; OpenAI-compatible servers typically serve at %s/v1" % (upstream_url, upstream_url))

    api_key_arg = getattr(args, "api_key", None) or ""
    api_key_env = (getattr(args, "api_key_env", None) or "").strip()
    if api_key_arg:
        raw_key = api_key_arg
    elif api_key_env:
        raw_key = os.environ.get(api_key_env, "")
        if not raw_key:
            sys.stderr.write("nearai: environment variable %s is not set or empty\n" % api_key_env)
            return 1
    else:
        raw_key = ""

    try:
        upstream_key = _validate_api_key(raw_key) if raw_key else ""
    except ValueError as exc:
        sys.stderr.write("nearai: invalid API key: %s\n" % exc)
        return 1

    context_raw = getattr(args, "context", 4096)
    if not isinstance(context_raw, int) or context_raw < 256:
        sys.stderr.write("nearai: --context must be an integer >= 256\n")
        return 1
    max_output_raw = getattr(args, "max_output", None)
    if max_output_raw is None:
        max_output_raw = min(8192, max(1, context_raw // 2))
    ctx, out_tok = _clamp_token_limits(context_raw, max_output_raw)
    summary_input_budget = ctx - out_tok

    model_arg = (getattr(args, "model", None) or "").strip()
    models = [m.strip() for m in model_arg.split(",") if m.strip()]
    if not models:
        if dry_run:
            sys.stderr.write("nearai: --model is required with --dry-run (or omit --dry-run to auto-discover from /models)\n")
            return 1
        try:
            models = _discover_openai_models(upstream_url, upstream_key)
        except Exception as exc:
            sys.stderr.write("nearai: could not auto-discover models from %s/models: %s\n" % (upstream_url, redact_secrets(str(exc))))
            sys.stderr.write("  pass --model <name> explicitly\n")
            return 1
        if not models:
            sys.stderr.write("nearai: no models returned by %s/models; pass --model <name> explicitly\n" % upstream_url)
            return 1

    if len(models) > 32:
        warn("truncating model list from %d to agy's 32-model slot cap" % len(models))
        models = models[:32]

    default_model = models[0]
    custom_catalog = {
        mid: {"id": mid, "context": ctx, "max_output": out_tok}
        for mid in models
    }

    if dry_run:
        plan_summary = {
            "upstream_url": upstream_url,
            "allow_lan": allow_lan,
            "auth_configured": bool(upstream_key),
            "target": target,
            "isolated": isolated,
            "models": models,
            "default_model": default_model,
            "maxTokens": ctx,
            "maxOutputTokens": out_tok,
            "summaryInputBudget": summary_input_budget,
        }
        if json_out:
            print(json.dumps(plan_summary, indent=2))
        else:
            print(bold("Local / Custom OpenAI Model Bridge (dry-run)"))
            print("  Upstream URL:         %s" % upstream_url)
            print("  LAN opt-in:           %s" % ("enabled (--allow-lan)" if allow_lan else "disabled (loopback or HTTPS only)"))
            print("  Upstream Auth:        %s" % ("bearer token configured" if upstream_key else "none (keyless local server)"))
            print("  Target:               %s%s" % (TARGET_DISPLAY_NAMES[target], " (isolated)" if isolated else ""))
            print("  Models (%d):           %s" % (len(models), ", ".join(models)))
            print("  Context budget sync:  maxTokens=%d, maxOutputTokens=%d (summaryInputBudget=%d)" % (ctx, out_tok, summary_input_budget))
            print("  GatewayProxy:         ephemeral 127.0.0.1 loopback proxy with per-session bearer token")
        return 0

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

    settings_override = getattr(args, "settings_path", None)
    state_override = getattr(args, "state_path", None)
    try:
        sync_custom_models(
            custom_catalog,
            models,
            settings_path=Path(settings_override) if settings_override else None,
            state_path=Path(state_override) if state_override else None,
        )
    except Exception as exc:
        warn("could not sync customModels to settings.json: %s" % exc)

    cmd = build_target_command(
        target=target,
        executable=executable,
        is_cli_wrapper=is_cli_wrapper,
        passthrough_args=agy_args,
        default_model=default_model,
        isolated=isolated,
        profile_name="local-model",
    )

    env = dict(os.environ)
    env["AGY_LLM_GATEWAY_WIRE_PROTOCOL"] = "openai"
    env["AGY_LLM_GATEWAY_MODELS"] = ",".join(models)
    env["AGY_LLM_GATEWAY_TIER_PRO"] = default_model
    env["AGY_LLM_GATEWAY_TIER_FLASH"] = default_model
    env["AGY_LLM_GATEWAY_TIER_FLASH_LITE"] = default_model

    debug_log_path = None
    if proxy_log:
        debug_log_path = Path(proxy_log).expanduser()
    elif os.environ.get("NEARAI_PROXY_LOG", "").strip():
        debug_log_path = Path(os.environ["NEARAI_PROXY_LOG"].strip()).expanduser()
    elif debug_proxy or os.environ.get("NEARAI_PROXY_DEBUG", "").strip().lower() in ("1", "true", "yes"):
        debug_log_path = CACHE_DIR / "proxy_debug.log"

    if target in ("ide", "app"):
        mode_note = "isolated" if (isolated or has_explicit_udd) else "attached"
        info(
            "launching %s (%s, local-model=%s, upstream=%s); keep this terminal open until you quit %s"
            % (TARGET_DISPLAY_NAMES[target], mode_note, default_model, upstream_url, TARGET_DISPLAY_NAMES[target])
        )
    if debug_log_path:
        info("proxy debug logging enabled -> %s" % debug_log_path)

    try:
        dlp_mode = normalize_dlp_mode(
            getattr(args, "dlp", None) or DEFAULT_DLP_MODE,
            strict=bool(getattr(args, "strict_dlp", False)),
        )
    except ValueError as exc:
        sys.stderr.write("nearai: %s\n" % exc)
        return 1
    privacy_filter = bool(getattr(args, "privacy_filter", False))
    pf_cfg = load_config() if privacy_filter else {}
    pf_gateway = (pf_cfg.get("gateway_url") or DEFAULT_GATEWAY) if privacy_filter else ""
    pf_key = resolve_api_key(pf_cfg) if privacy_filter else ""

    try:
        with GatewayProxy(
            upstream_url,
            upstream_key,
            debug_log_path=debug_log_path,
            allow_lan=allow_lan,
            dlp_mode=dlp_mode,
            privacy_filter=privacy_filter,
            privacy_filter_gateway=pf_gateway,
            privacy_filter_key=pf_key,
        ) as proxy:
            env["AGY_LLM_GATEWAY_URL"] = proxy.gateway_url
            env["AGY_LLM_GATEWAY_API_KEY"] = proxy.session_token
            env.pop("NEAR_AI_KEY", None)
            try:
                return subprocess.call(cmd, env=env)
            except KeyboardInterrupt:
                return 130
    except (RuntimeError, ValueError) as exc:
        sys.stderr.write("nearai: %s\n" % redact_secrets(str(exc)))
        return 1



