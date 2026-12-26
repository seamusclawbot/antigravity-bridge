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
import platform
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
from typing import Any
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
from agy_bridge.core.providers import PROVIDERS, connect_presets
from agy_bridge.core.launchers import (
    LAUNCH_TARGETS, TARGET_DISPLAY_NAMES, build_target_command,
    is_gui_target_running, resolve_target_executable,
)
from agy_bridge.core.proxy import GatewayProxy
from agy_bridge.core.router import SpendFuse, _require_finite_decimal
from agy_bridge.core.settings_sync import _clamp_token_limits, sync_custom_models

_NON_CHAT_MODEL_TOKENS = (
    "grok-imagine-image",
    "grok-imagine-video",
    "dall-e",
    "whisper",
    "tts-",
    "text-embedding",
    "gemini-embedding",
    "embedding",
    "rerank",
    "moderation",
    "omni-moderation",
    "bge-",
    "imagen",
    "veo",
    "aqa",
)

_NON_CHAT_MODEL_TYPES = frozenset({
    "image",
    "video",
    "audio",
    "embedding",
    "embeddings",
    "rerank",
    "moderation",
    "tts",
    "stt",
    "transcription",
})


def _is_non_chat_metadata(item: dict) -> bool:
    """Return True when explicit OpenAI-compatible model metadata excludes text/chat."""
    out_mods = item.get("output_modalities")
    if not out_mods:
        arch = item.get("architecture")
        if isinstance(arch, dict):
            out_mods = arch.get("output_modalities")
    if not out_mods:
        out_mods = item.get("modalities")
    if isinstance(out_mods, (list, tuple, set)) and out_mods:
        norm_mods = {str(m).strip().lower() for m in out_mods if str(m).strip()}
        if norm_mods and not (norm_mods & {"text", "chat"}):
            return True

    for key in ("type", "task", "mode", "model_type"):
        val = item.get(key)
        if isinstance(val, str) and val.strip().lower() in _NON_CHAT_MODEL_TYPES:
            return True

    caps = item.get("capabilities")
    if isinstance(caps, dict):
        if caps.get("chat") is False:
            return True
        if caps.get("completions") is False and caps.get("chat") is not True:
            return True
    return False


def _filter_chat_capable_models(items: list[dict | str]) -> list[str]:
    """Filter out non-chat media/embedding/rerank models while preserving order and deduplicating.

    If filtering removes every valid model ID, falls back to the unfiltered deduplicated list
    with a warning so custom local servers with unusual naming never break unexpectedly.
    """
    unfiltered: list[str] = []
    filtered: list[str] = []
    seen: set[str] = set()
    for item in items:
        if isinstance(item, dict):
            mid = item.get("id")
            if not isinstance(mid, str):
                continue
            clean = mid.strip()
            meta_excluded = _is_non_chat_metadata(item)
        elif isinstance(item, str):
            clean = item.strip()
            meta_excluded = False
        else:
            continue
        if not clean or clean in seen:
            continue
        seen.add(clean)
        unfiltered.append(clean)
        low = clean.lower()
        if meta_excluded or any(tok in low for tok in _NON_CHAT_MODEL_TOKENS):
            continue
        filtered.append(clean)

    if unfiltered and not filtered:
        warn("all %d discovered models matched non-chat filters; keeping unfiltered list" % len(unfiltered))
        return unfiltered
    return filtered


def _discover_openai_models(base_url: str, api_key: str = "", timeout: int = 5) -> list[str]:
    """Query GET <base_url>/models on an OpenAI-compatible server to auto-discover served chat model IDs."""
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
    return _filter_chat_capable_models(items)


def _discover_ollama_models(base_url: str, api_key: str = "", timeout: int = 5) -> list[str]:
    """Auto-discover installed Ollama models via GET <origin>/api/tags, falling back to /v1/models."""
    parts = urllib.parse.urlsplit(base_url)
    tags_url = f"{parts.scheme}://{parts.netloc}/api/tags"
    headers = {"Accept": "application/json", "Accept-Encoding": "identity"}
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    req = urllib.request.Request(tags_url, headers=headers, method="GET")
    try:
        with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as resp:
            raw = _read_http_bounded(resp, MAX_API_RESPONSE_BYTES)
        data = json.loads(raw.decode("utf-8"))
        items = data.get("models") if isinstance(data, dict) else None
        if isinstance(items, list):
            out: list[str] = []
            seen: set[str] = set()
            for item in items:
                if not isinstance(item, dict):
                    continue
                mid = item.get("name") or item.get("model")
                if isinstance(mid, str) and mid.strip() and mid.strip() not in seen:
                    seen.add(mid.strip())
                    out.append(mid.strip())
            if out:
                return out
    except Exception:
        pass
    return _discover_openai_models(base_url, api_key=api_key, timeout=timeout)


def _ollama_default_url() -> str:
    raw = (os.environ.get("OLLAMA_HOST") or "").strip()
    if not raw:
        return "http://127.0.0.1:11434/v1"
    if "://" not in raw:
        raw = "http://" + raw
    parts = urllib.parse.urlsplit(raw)
    host_port = (parts.netloc or parts.path).split("/")[0]
    host, _, port_str = host_port.partition(":")
    if not host:
        return "http://127.0.0.1:11434/v1"
    if port_str:
        try:
            port_num = int(port_str)
            if not (1 <= port_num <= 65535):
                return "http://127.0.0.1:11434/v1"
        except ValueError:
            return "http://127.0.0.1:11434/v1"
    else:
        host_port = f"{host}:11434"
    scheme = parts.scheme if parts.scheme in ("http", "https") else "http"
    return f"{scheme}://{host_port}/v1"


PROVIDER_PRESETS: dict[str, dict[str, object]] = connect_presets()

CONNECT_PRESET_NAMES = tuple(PROVIDER_PRESETS.keys())

NIM_MAX_RPM = 40


def resolve_connect_preset(preset: str, args) -> dict[str, object]:
    """Resolve preset defaults merged with explicit CLI overrides."""
    key = (preset or "").strip().lower()
    if key not in PROVIDER_PRESETS:
        raise ValueError(
            "unknown preset %r (expected one of: %s)" % (preset, ", ".join(CONNECT_PRESET_NAMES))
        )
    spec = dict(PROVIDER_PRESETS[key])
    raw_url = (getattr(args, "url", None) or "").strip()
    if not raw_url:
        raw_url = _ollama_default_url() if key == "ollama" else str(spec["default_url"])

    api_key_arg = getattr(args, "api_key", None) or ""
    api_key_env = (getattr(args, "api_key_env", None) or "").strip()
    if not api_key_arg and not api_key_env and spec.get("api_key_env"):
        api_key_env = str(spec["api_key_env"])

    context_val = getattr(args, "context", None)
    if context_val is None:
        context_val = int(spec["default_context"])

    return {
        "preset": key,
        "url": raw_url,
        "api_key": api_key_arg,
        "api_key_env": api_key_env,
        "context": context_val,
        "peer": str(spec["peer"]),
        "discovery": str(spec["discovery"]),
        "force_strip_effort": bool(spec["force_strip_effort"]),
    }


def _run_bridge_session(
    args,
    *,
    raw_url_arg: str,
    api_key_arg: str,
    api_key_env: str,
    context_raw: int,
    discovery_mode: str = "openai",
    ledger_peer: str = "local",
    ledger_caller: str = "local-model",
    force_strip_effort: bool = False,
    preset_label: str = "Local / Custom OpenAI Model Bridge",
) -> int:
    """Shared execution engine for `local-model run` and `agy-bridge connect <preset>`."""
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

    try:
        upstream_url = _validate_gateway_url(raw_url_arg, allow_lan=allow_lan)
    except ValueError as exc:
        sys.stderr.write("nearai: invalid --url: %s\n" % exc)
        return 1

    parsed_url = urllib.parse.urlsplit(upstream_url)
    if not parsed_url.path:
        warn("URL %s has no /v1 path suffix; OpenAI-compatible servers typically serve at %s/v1" % (upstream_url, upstream_url))

    if api_key_arg:
        raw_key = api_key_arg
    elif api_key_env:
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*(_API_KEY|_KEY|_TOKEN)", api_key_env):
            sys.stderr.write("nearai: --api-key-env must name a *_API_KEY, *_KEY, or *_TOKEN variable\n")
            return 1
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
            sys.stderr.write("nearai: --model is required with --dry-run (or omit --dry-run to auto-discover)\n")
            return 1
        try:
            if discovery_mode == "ollama":
                models = _discover_ollama_models(upstream_url, upstream_key)
            else:
                models = _discover_openai_models(upstream_url, upstream_key)
        except Exception as exc:
            sys.stderr.write("nearai: could not auto-discover models from %s: %s\n" % (upstream_url, redact_secrets(str(exc))))
            sys.stderr.write("  pass --model <name> explicitly\n")
            return 1
        if not models:
            sys.stderr.write("nearai: no models returned by %s; pass --model <name> explicitly\n" % upstream_url)
            return 1

    if len(models) > 32:
        warn("truncating model list from %d to agy's 32-model slot cap" % len(models))
        models = models[:32]

    fallback_arg = (getattr(args, "fallback", None) or "").strip()
    if fallback_arg:
        default_fallbacks = [m.strip() for m in fallback_arg.split(",") if m.strip()]
    else:
        default_fallbacks = models[1:] if len(models) > 1 else []

    default_model = models[0]
    custom_catalog = {
        mid: {"id": mid, "context": ctx, "max_output": out_tok}
        for mid in models
    }

    max_spend_raw = getattr(args, "max_spend_usd", None)
    if max_spend_raw is not None:
        if bool(getattr(args, "direct", False)):
            sys.stderr.write("nearai: --max-spend-usd cannot be combined with --direct/--no-proxy\n")
            return 2
        sys.stderr.write(
            "agy-bridge: --max-spend-usd is not supported for connect/local-model without a pricing table; "
            "use a router profile or standard NEAR AI profile\n"
        )
        return 2
    max_spend_usd = None
    spend_fuse = None

    if dry_run:
        plan_summary = {
            "peer": ledger_peer,
            "upstream_url": upstream_url,
            "allow_lan": allow_lan,
            "auth_configured": bool(upstream_key),
            "target": target,
            "isolated": isolated,
            "models": models,
            "default_model": default_model,
            "fallback_models": default_fallbacks,
            "maxTokens": ctx,
            "maxOutputTokens": out_tok,
            "summaryInputBudget": summary_input_budget,
            "max_spend_usd": str(max_spend_usd) if max_spend_usd is not None else None,
        }
        if json_out:
            print(json.dumps(plan_summary, indent=2))
        else:
            print(bold(f"{preset_label} (dry-run)"))
            print("  Peer:                 %s" % ledger_peer)
            print("  Upstream URL:         %s" % upstream_url)
            print("  LAN opt-in:           %s" % ("enabled (--allow-lan)" if allow_lan else "disabled (loopback or HTTPS only)"))
            print("  Upstream Auth:        %s" % ("bearer token configured" if upstream_key else "none (keyless local server)"))
            print("  Target:               %s%s" % (TARGET_DISPLAY_NAMES[target], " (isolated)" if isolated else ""))
            print("  Models (%d):           %s" % (len(models), ", ".join(models)))
            if default_fallbacks:
                print("  Fallback chain:       %s" % ", ".join(default_fallbacks))
            if max_spend_usd is not None:
                print("  Spend fuse:           $%s per session" % max_spend_usd)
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
            force_strip_effort=force_strip_effort,
            default_fallbacks=default_fallbacks,
            dlp_mode=dlp_mode,
            privacy_filter=privacy_filter,
            privacy_filter_gateway=pf_gateway,
            privacy_filter_key=pf_key,
            ledger_peer=ledger_peer,
            ledger_caller=ledger_caller,
            spend_fuse=spend_fuse,
        ) as proxy:
            env["AGY_LLM_GATEWAY_URL"] = proxy.gateway_url
            env["AGY_LLM_GATEWAY_API_KEY"] = proxy.session_token
            scrub_vars = {p.api_key_env for p in PROVIDERS.values() if p.api_key_env}
            if api_key_env:
                scrub_vars.add(api_key_env)
            for _var in scrub_vars:
                env.pop(_var, None)
            try:
                return subprocess.call(cmd, env=env)
            except KeyboardInterrupt:
                return 130
            except OSError as exc:
                sys.stderr.write("nearai: failed to launch target: %s\n" % redact_secrets(str(exc)))
                return 126
    except (RuntimeError, ValueError) as exc:
        sys.stderr.write("nearai: %s\n" % redact_secrets(str(exc)))
        return 1


def cmd_local_model_run(args) -> int:
    """Connect a local (Apple Silicon / Lenovo M90n-1) or remote HTTPS OpenAI-compatible server to Antigravity."""
    return _run_bridge_session(
        args,
        raw_url_arg=(getattr(args, "url", "") or "").strip(),
        api_key_arg=getattr(args, "api_key", None) or "",
        api_key_env=(getattr(args, "api_key_env", None) or "").strip(),
        context_raw=getattr(args, "context", 4096),
        discovery_mode="openai",
        ledger_peer="local",
        ledger_caller="local-model",
        force_strip_effort=False,
        preset_label="Local / Custom OpenAI Model Bridge",
    )


def cmd_connect(args) -> int:
    """Connect a built-in provider preset (ollama, mlx, lmstudio, llama-server, litert, openrouter, openai, anthropic, grok, gemini, nim)."""
    preset = getattr(args, "preset", "") or ""
    try:
        cfg = resolve_connect_preset(preset, args)
    except ValueError as exc:
        sys.stderr.write("agy-bridge: %s\n" % exc)
        return 1
    if cfg["preset"] == "nim":
        warn(
            "NVIDIA NIM is an external, non-TEE prototyping API (~%d RPM max, unknown trial pricing). "
            "Use sanitized/public inputs only and enable --dlp redact or --strict-dlp." % NIM_MAX_RPM
        )
        key_val = str(cfg["api_key"] or "")
        if not key_val and cfg["api_key_env"]:
            key_val = os.environ.get(str(cfg["api_key_env"]), "")
        if key_val and not key_val.startswith("nvapi-"):
            warn("NVIDIA NIM API key does not start with the expected 'nvapi-' prefix.")
    return _run_bridge_session(
        args,
        raw_url_arg=str(cfg["url"]),
        api_key_arg=str(cfg["api_key"]),
        api_key_env=str(cfg["api_key_env"]),
        context_raw=int(cfg["context"]),
        discovery_mode=str(cfg["discovery"]),
        ledger_peer=str(cfg["peer"]),
        ledger_caller=f"connect:{cfg['preset']}",
        force_strip_effort=bool(cfg["force_strip_effort"]),
        preset_label=f"Provider Preset ({cfg['preset']})",
    )


def _has_linux_intel_npu_device() -> bool:
    for directory, prefix in (("/dev/accel", "accel"), ("/sys/class/accel", "")):
        try:
            if any(entry.name.startswith(prefix) for entry in Path(directory).iterdir()):
                return True
        except OSError:
            continue
    return False


def detect_local_accelerators() -> dict[str, Any]:
    """Return a strictly read-only, offline local silicon and runtime binary inventory.

    Never executes discovered binaries and performs zero network calls.
    """
    plat = sys.platform
    machine = platform.machine() or ""
    mach_low = machine.lower()
    cpu_count = os.cpu_count()

    binary_names = (
        "ollama",
        "litert-lm",
        "litert",
        "llama-server",
        "mlx_lm.server",
        "nvidia-smi",
    )
    binaries = {name: shutil.which(name) for name in binary_names}

    apple_ane_detected = plat == "darwin" and mach_low in ("arm64", "aarch64")
    nvidia_detected = bool(binaries["nvidia-smi"])
    intel_npu_hint = (
        plat == "linux" and mach_low in ("x86_64", "amd64") and _has_linux_intel_npu_device()
    )

    accelerators = [
        {
            "id": "apple-ane",
            "name": "Apple ANE / Metal",
            "detected": apple_ane_detected,
            "runtime_hint": "LiteRT-LM (.litertlm) / MLX (Apple ANE + Metal)",
        },
        {
            "id": "nvidia-rtx-16",
            "name": "NVIDIA CUDA / TensorRT-RTX",
            "detected": nvidia_detected,
            "runtime_hint": "TensorRT-RTX / LiteRT-LM / llama.cpp CUDA",
        },
        {
            "id": "intel-npu",
            "name": "Intel OpenVINO NPU",
            "detected": intel_npu_hint,
            "runtime_hint": "OpenVINO NPU / LiteRT-LM (.litertlm)",
        },
    ]

    recommended_targets: list[str] = []
    if apple_ane_detected:
        recommended_targets.extend(["apple-silicon", "apple-ane"])
    if nvidia_detected:
        recommended_targets.append("nvidia-rtx-16")
    if intel_npu_hint:
        recommended_targets.append("intel-npu")
    if not recommended_targets:
        recommended_targets.append("m90n-edge")

    return {
        "offline": True,
        "platform": plat,
        "machine": machine,
        "cpu_count": cpu_count,
        "binaries": binaries,
        "accelerators": accelerators,
        "recommended_targets": recommended_targets,
    }


def cmd_local_model_silicon(args) -> int:
    """Print offline read-only local accelerator and inference binary inventory."""
    info_dict = detect_local_accelerators()
    if bool(getattr(args, "json_out", False)):
        print(json.dumps(info_dict, indent=2))
        return 0

    print(bold("Local Silicon & Runtime Inventory (offline, read-only)"))
    print(f"  Platform: {info_dict['platform']} ({info_dict['machine'] or 'unknown'})")
    print(f"  CPU cores: {info_dict['cpu_count'] if info_dict['cpu_count'] is not None else 'unknown'}")
    print(bold("  Accelerators:"))
    for acc in info_dict["accelerators"]:
        mark = green("✓") if acc["detected"] else dim("·")
        print(f"    {mark} {acc['id']:14s} {acc['name']} — {acc['runtime_hint']}")
    print(bold("  Runtime Binaries:"))
    for name, path in info_dict["binaries"].items():
        mark = green("✓") if path else dim("·")
        print(f"    {mark} {name:14s} {path or 'not on PATH'}")
    print(f"  Recommended fit targets: {', '.join(info_dict['recommended_targets'])}")
    return 0


name = "local"


def status() -> dict[str, object]:
    """Return local/provider preset readiness without network calls."""
    env_keys = {
        pid: bool((os.environ.get(p.api_key_env) or "").strip())
        for pid, p in PROVIDERS.items()
        if p.connect_preset and p.api_key_env
    }
    return {
        "presets": list(CONNECT_PRESET_NAMES),
        "ollama_binary": shutil.which("ollama"),
        "litert_binary": shutil.which("litert-lm") or shutil.which("litert"),
        "env_keys": env_keys,
    }


def print_doctor_section() -> None:
    """Print local/universal preset readiness for `agy-bridge doctor`."""
    st = status()
    print(bold("\nProvider Presets (agy-bridge connect)"))
    print(f"  Supported presets: {', '.join(st['presets'])}")
    ollama_bin = st.get("ollama_binary")
    if ollama_bin:
        print(f"  {green('✓')} ollama CLI: {ollama_bin}")
    else:
        print(f"  {dim('·')} ollama CLI: not on PATH (optional)")
    litert_bin = st.get("litert_binary")
    if litert_bin:
        print(f"  {green('✓')} litert-lm CLI: {litert_bin}")
    else:
        print(f"  {dim('·')} litert-lm CLI: not on PATH (optional)")
    for k, present in st["env_keys"].items():
        mark = green("✓") if present else dim("·")
        env_name = str(PROVIDER_PRESETS[k]["api_key_env"])
        state = "set" if present else "not set"
        print(f"  {mark} {k:10s} ({env_name}): {state}")



