"""CLI/IDE/App launcher generation, single-instance guards, and profile resolution."""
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
from agy_bridge.core import settings_sync as _settings_sync
from agy_bridge.core.config import (
    AGY_SUBCOMMANDS, CAP_FALLBACK, CONFIG_DIR, DEFAULT_GATEWAY, DEFAULT_TTL, ID_RE,
    LAUNCHER_DIR, PROFILE_DIR, TIER_APPEND_ORDER, VERSION,
    _atomic_write_text, _validate_gateway_url, _validate_safe_name,
    bold, cyan, die, dim, err, green, info, red, warn, yellow,
)
from agy_bridge.core.catalog import (
    _probe_models, apply_filters, fmt_ctx, fmt_tee, index_models, load_catalog,
    load_probe_cache, plan_slots, print_table, probe_verdict, report_drops,
    report_evictions, resolve_floating_selector, sort_models, take_slice,
)
from agy_bridge.core.privacy import _is_tee_model, provider_trust_class
from agy_bridge.core.settings_sync import (
    AGY_SETTINGS_PATH, sync_custom_models, validate_custom_models_configured,
)

LAUNCH_TARGETS = ("cli", "ide", "app")

TARGET_DISPLAY_NAMES = {
    "cli": "Antigravity CLI (agy)",
    "ide": "Antigravity IDE",
    "app": "Antigravity Desktop App",
}


def launcher_filename(name: str, target: str = "cli") -> str:
    """Return the bin/ launcher filename for a profile name and target."""
    safe_name = _validate_safe_name(name, "launcher name")
    if target == "cli":
        return "nearai-" + safe_name
    if target in ("ide", "app"):
        return "nearai-%s-%s" % (target, safe_name)
    raise ValueError("unsupported target: %r" % target)


def resolve_target_executable(target: str) -> tuple[Optional[str], bool]:
    """Resolve the launch executable for target ('cli', 'ide', or 'app').

    Returns (executable_path_or_None, is_cli_wrapper).
    For macOS .app bundles, prefers the direct Contents/MacOS/<binary> so the
    launcher stays attached for clean GatewayProxy teardown on app exit.
    """
    if target == "cli":
        return shutil.which("agy"), False

    if target == "ide":
        override = os.environ.get("AGY_IDE_BIN", "").strip()
        if override:
            expanded = os.path.expanduser(override)
            if os.path.isfile(expanded) and os.access(expanded, os.X_OK):
                return expanded, False
        app_override = os.environ.get("AGY_IDE_APP", "").strip()
        candidates = []
        if app_override:
            candidates.append(Path(app_override).expanduser() / "Contents" / "MacOS" / "Electron")
        candidates.extend([
            Path("/Applications/Antigravity IDE.app/Contents/MacOS/Electron"),
            Path.home() / "Applications" / "Antigravity IDE.app" / "Contents" / "MacOS" / "Electron",
        ])
        for cand in candidates:
            if cand.is_file() and os.access(cand, os.X_OK):
                return str(cand), False
        cli_bin = shutil.which("antigravity-ide")
        if cli_bin:
            return cli_bin, True
        return None, False

    if target == "app":
        override = os.environ.get("AGY_DESKTOP_BIN", "").strip()
        if override:
            expanded = os.path.expanduser(override)
            if os.path.isfile(expanded) and os.access(expanded, os.X_OK):
                return expanded, False
        app_override = os.environ.get("AGY_DESKTOP_APP", "").strip()
        candidates = []
        if app_override:
            candidates.append(Path(app_override).expanduser() / "Contents" / "MacOS" / "Antigravity")
        candidates.extend([
            Path("/Applications/Antigravity.app/Contents/MacOS/Antigravity"),
            Path.home() / "Applications" / "Antigravity.app" / "Contents" / "MacOS" / "Antigravity",
        ])
        for cand in candidates:
            if cand.is_file() and os.access(cand, os.X_OK):
                return str(cand), False
        cli_bin = shutil.which("antigravity")
        if cli_bin:
            return cli_bin, True
        return None, False

    raise ValueError("unsupported target: %r" % target)


def _read_macos_app_version(executable_path: str) -> str:
    """Read CFBundleShortVersionString from a macOS .app Info.plist if present."""
    try:
        p = Path(executable_path)
        if p.parent.name == "MacOS" and p.parent.parent.name == "Contents":
            plist = p.parent.parent / "Info.plist"
            if plist.is_file():
                import plistlib
                with open(plist, "rb") as fh:
                    info_dict = plistlib.load(fh)
                ver = info_dict.get("CFBundleShortVersionString") or info_dict.get("CFBundleVersion")
                if ver:
                    return str(ver)
    except Exception:
        pass
    return ""


def is_gui_target_running(target: str, executable_path: Optional[str] = None) -> bool:
    """Return True if a non-isolated GUI instance of target ('ide'|'app') is running."""
    if target not in ("ide", "app"):
        return False
    exe = executable_path or resolve_target_executable(target)[0]
    if not exe:
        return False
    try:
        proc = subprocess.run(
            ["ps", "-eo", "args"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode != 0:
            return False
        for line in proc.stdout.splitlines():
            s = line.strip()
            if not s:
                continue
            if exe in s and "--type=" not in s and "--user-data-dir" not in s:
                return True
    except (OSError, subprocess.SubprocessError):
        return False
    return False


def isolated_user_data_dir(target: str, profile_name: str, *, unique: bool = False) -> Path:
    """Return a clean isolated --user-data-dir path for a GUI target + profile."""
    raw_target = (target or "gui").strip()
    if raw_target not in LAUNCH_TARGETS:
        raise ValueError("unsupported target for isolated user-data-dir: %r" % target)
    raw_name = str(profile_name or "default").strip()
    if raw_name in ("", ".", ".."):
        raise ValueError("unsafe profile name for isolated user-data-dir: %r" % profile_name)
    if "/" in raw_name or "\\" in raw_name:
        base_name = Path(raw_name).name
        if base_name in ("", ".", ".."):
            raise ValueError("unsafe profile path for isolated user-data-dir: %r" % profile_name)
        raw_name = base_name
    if raw_name.endswith(".json"):
        raw_name = raw_name[:-5]
    safe = re.sub(r"[^A-Za-z0-9_-]+", "-", raw_name).strip("-")
    if not safe or safe in (".", ".."):
        raise ValueError("unsafe profile name for isolated user-data-dir: %r" % profile_name)
    if unique:
        safe = "%s-%s" % (safe, secrets.token_hex(4))
    base_dir = (CONFIG_DIR / ("%s-profiles" % raw_target)).resolve()
    candidate = (base_dir / safe).resolve()
    try:
        candidate.relative_to(base_dir)
    except ValueError as exc:
        raise ValueError("isolated user-data-dir escapes profile root: %r" % profile_name) from exc
    return candidate


def build_target_command(
    target: str,
    executable: str,
    is_cli_wrapper: bool,
    passthrough_args: list[str],
    default_model: str = "",
    isolated: bool = False,
    profile_name: str = "default",
) -> list[str]:
    """Build the command argv list for 'cli', 'ide', or 'app'."""
    args_list = list(passthrough_args)
    if target == "cli":
        inject = True
        if args_list:
            if args_list[0] in AGY_SUBCOMMANDS:
                inject = False
            for a in args_list:
                if a == "--model" or a.startswith("--model="):
                    inject = False
                    break
        cmd = [executable]
        if inject and default_model:
            cmd.extend(["--model", default_model])
        cmd.extend(args_list)
        return cmd

    cmd = [executable]
    has_user_data_dir = any(
        a == "--user-data-dir" or a.startswith("--user-data-dir=") for a in args_list
    )
    if isolated and not has_user_data_dir:
        CONFIG_DIR.mkdir(parents=True, mode=0o700, exist_ok=True)
        try:
            os.chmod(CONFIG_DIR, 0o700)
        except OSError:
            pass
        udd = isolated_user_data_dir(target, profile_name, unique=True)
        udd.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(udd, 0o700)
        except OSError:
            pass
        cmd.append("--user-data-dir=%s" % udd)
        if target == "ide" and "--new-window" not in args_list and "-n" not in args_list:
            cmd.append("--new-window")
    if is_cli_wrapper and target == "ide" and "--wait" not in args_list and "-w" not in args_list:
        cmd.append("--wait")
    cmd.extend(args_list)
    return cmd


FORWARDER_TEMPLATE = r'''#!/usr/bin/env bash
# @@NAME@@ -- forwarder generated by nearai_agy.py @@VERSION@@ on @@DATE@@
#
# Profile : @@PROFILE@@
# Target  : @@TARGET@@
# Rebuild : ./nearai_agy.py build @@REBUILD_ARGS@@
#
_MODELS_CSV="@@MODELS@@"

_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ -f "$_DIR/../nearai_agy.py" ]]; then
  exec python3 "$_DIR/../nearai_agy.py" run @@RUN_ARGS@@ "$@"
elif [[ -f "$_DIR/nearai_agy.py" ]]; then
  exec python3 "$_DIR/nearai_agy.py" run @@RUN_ARGS@@ "$@"
elif command -v nearai-agy >/dev/null 2>&1; then
  exec nearai-agy run @@RUN_ARGS@@ "$@"
elif command -v nearai_agy.py >/dev/null 2>&1; then
  exec nearai_agy.py run @@RUN_ARGS@@ "$@"
else
  printf '%s\n' "@@NAME@@: cannot find nearai_agy.py" >&2
  exit 1
fi
'''

BASH_TEMPLATE = FORWARDER_TEMPLATE


def render_launcher(name: str, profile_ref: str, url: str, ttl: int, cap: int,
                    plan: dict, default_model: str, strip_effort: bool = False,
                    target: str = "cli") -> str:
    if target not in LAUNCH_TARGETS:
        raise ValueError("unsupported target: %r" % target)
    name = _validate_safe_name(name, "launcher name")
    profile_ref = _validate_safe_name(profile_ref, "profile name")
    url = _validate_gateway_url(url)
    for mid in plan["models"]:
        if not ID_RE.match(mid):
            raise ValueError("unsafe model id: %r" % mid)
    tiers = plan["tiers"]
    for tval in (tiers.get("pro", ""), tiers.get("flash", ""), tiers.get("flash_lite", ""), default_model or ""):
        if tval and not ID_RE.match(tval):
            raise ValueError("unsafe model id: %r" % tval)

    models_csv = ",".join(plan["models"])
    tiers_csv = "|".join([tiers.get("pro", ""), tiers.get("flash", ""),
                          tiers.get("flash_lite", "")])

    if target == "cli":
        rebuild_args = profile_ref
        run_args = profile_ref
    else:
        rebuild_args = "%s --target %s" % (profile_ref, target)
        run_args = "%s --target %s" % (profile_ref, target)

    out = BASH_TEMPLATE
    out = out.replace("@@VERSION@@", VERSION)
    out = out.replace("@@DATE@@", time.strftime("%Y-%m-%d %H:%M:%S"))
    out = out.replace("@@PROFILE_REF@@", profile_ref)
    out = out.replace("@@PROFILE@@", profile_ref)
    out = out.replace("@@TARGET@@", target)
    out = out.replace("@@REBUILD_ARGS@@", rebuild_args)
    out = out.replace("@@RUN_ARGS@@", run_args)
    out = out.replace("@@NAME@@", launcher_filename(name, target))
    out = out.replace("@@URL@@", url)
    out = out.replace("@@TTL@@", str(int(ttl)))
    out = out.replace("@@CAP@@", str(int(cap)))
    out = out.replace("@@TIERS@@", tiers_csv)
    out = out.replace("@@DEFAULT_MODEL@@", default_model or "")
    out = out.replace("@@MODELS@@", models_csv)
    out = out.replace("@@STRIP_EFFORT@@", "1" if strip_effort else "0")
    return out


# ---------------------------------------------------------------------------
# agy interaction
# ---------------------------------------------------------------------------


def detect_cap() -> int:
    """Probe agy's real model cap with synthetic ids (offline, no API quota)."""
    ids = ",".join("probe/m%03d" % i for i in range(1, 41))
    env = dict(os.environ)
    env.update({
        "AGY_LLM_GATEWAY_URL": "https://probe.invalid/v1",
        "AGY_LLM_GATEWAY_WIRE_PROTOCOL": "openai",
        "AGY_LLM_GATEWAY_API_KEY": "probe",
        "AGY_LLM_GATEWAY_MODELS": ids,
    })
    for var in ("AGY_LLM_GATEWAY_TIER_PRO", "AGY_LLM_GATEWAY_TIER_FLASH",
                "AGY_LLM_GATEWAY_TIER_FLASH_LITE"):
        env.pop(var, None)
    try:
        proc = subprocess.run(["agy", "models"], env=env, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=45)
        lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
        if lines:
            return len(lines)
    except (OSError, subprocess.SubprocessError):
        pass
    return CAP_FALLBACK


def verify_launcher(path: Path) -> list:
    """Ask agy which models actually registered, via the generated launcher."""
    try:
        proc = subprocess.run([str(path), "models"], capture_output=True,
                              text=True, timeout=90)
    except (OSError, subprocess.SubprocessError) as exc:
        warn("could not run %s: %s" % (path.name, exc))
        return []
    out = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line or line.startswith("Fetching"):
            continue
        out.append(line.split("\t")[0])
    return out


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------



def parse_selection(text: str, count: int) -> list:
    """Parse '1-5,9,20' (1-based) into a list of 0-based indexes."""
    picked = []
    for chunk in text.replace(" ", ",").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "-" in chunk:
            lo, _, hi = chunk.partition("-")
            try:
                a, b = int(lo), int(hi)
            except ValueError:
                continue
            if a > b:
                a, b = b, a
            lo_idx = max(0, a - 1)
            hi_idx = min(count, b)
            if lo_idx < hi_idx:
                picked.extend(range(lo_idx, hi_idx))
        else:
            try:
                picked.append(int(chunk) - 1)
            except ValueError:
                continue
    seen, out = set(), []
    for i in picked:
        if 0 <= i < count and i not in seen:
            seen.add(i)
            out.append(i)
    return sorted(out)


def pick_numbered(models: list, preselected: list, cap: int, reserved: int,
                  probes: dict = None) -> list:
    index = index_models(models)
    print_table(models, index, show_all_note=False, probes=probes)
    usable = max(0, cap - reserved)
    print()
    print("Enter numbers/ranges (e.g. %s), " % cyan("1-5,9,20")
          + cyan("f") + "=first %d " % usable
          + cyan("l") + "=last %d " % usable + cyan("a") + "=all "
          + cyan("q") + "=quit")
    if preselected:
        print(dim("preselected: " + ",".join(str(index[m]) for m in preselected if m in index)))
    try:
        raw = input("> ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return []
    if raw.lower() in ("q", "quit", ""):
        return []
    if raw.lower() == "a":
        return [m["id"] for m in models[:usable]]
    if raw.lower() == "f":
        return [m["id"] for m in models[:usable]]
    if raw.lower() == "l":
        return [m["id"] for m in models[-usable:]] if usable > 0 else []
    return [models[i]["id"] for i in parse_selection(raw, len(models))]


def pick_curses(models: list, preselected: list, cap: int, reserved: int,
                probes: dict = None) -> list:
    import curses

    chosen = set(preselected)

    def _run(screen):
        curses.curs_set(0)
        screen.keypad(True)
        try:
            curses.start_color()
            curses.use_default_colors()
            curses.init_pair(1, curses.COLOR_CYAN, -1)
            curses.init_pair(2, curses.COLOR_GREEN, -1)
            curses.init_pair(3, curses.COLOR_YELLOW, -1)
            curses.init_pair(4, curses.COLOR_RED, -1)
        except curses.error:
            pass

        query = ""
        cursor = 0
        top = 0
        searching = False

        def visible():
            if not query:
                return models
            q = query.lower()
            return [m for m in models if q in m["id"].lower()]

        while True:
            rows = visible()
            usable = max(0, cap - reserved)
            height, width = screen.getmaxyx()
            list_rows = max(1, height - 4)

            if cursor >= len(rows):
                cursor = max(0, len(rows) - 1)
            if cursor < top:
                top = cursor
            if cursor >= top + list_rows:
                top = cursor - list_rows + 1

            screen.erase()
            header = " NEAR AI - %d models (%d shown) [ctx / tools / tee / agy]" % (len(models), len(rows))
            if query:
                header += "  search: %s" % query
            _safe_addstr(screen, 0, 0, header.ljust(width - 1), curses.A_BOLD)

            for offset, model in enumerate(rows[top:top + list_rows]):
                y = 1 + offset
                is_cur = (top + offset) == cursor
                mark = "[x]" if model["id"] in chosen else "[ ]"
                tee_txt = fmt_tee(model)
                if probes is not None:
                    state = probe_verdict(probes.get(model["id"]))
                    agy_txt = {"ok": "agy:ok", "incompatible": "  FAIL",
                               "unknown": " agy:?"}[state]
                else:
                    ready = model["is_ready"]
                    agy_txt = " ready" if ready else ("  idle" if ready is False else "     -")
                label = " %s %-44s %6s %5s %-7s %6s" % (
                    mark, model["id"][:44], fmt_ctx(model["context"]),
                    "tool" if model["has_tools"] else "  -", tee_txt, agy_txt,
                )
                attr = curses.A_REVERSE if is_cur else 0
                if model["id"] in chosen and not is_cur:
                    attr |= curses.color_pair(2)
                elif probes is not None and probe_verdict(probes.get(model["id"])) == "incompatible" and not is_cur:
                    attr |= curses.A_DIM
                _safe_addstr(screen, y, 0, label[: width - 1], attr)

            sel = len(chosen)
            free = usable - sel
            status_y = height - 2
            status = " %d selected - %d usable slots (%d reserved for tiers) - %d free" % (
                sel, usable, reserved, free)
            attr = curses.color_pair(3) if free < 0 else curses.color_pair(1)
            _safe_addstr(screen, status_y, 0, status[: width - 1], attr)
            hint = " up/down move  space toggle  a all  n none  / search  enter build  q quit"
            _safe_addstr(screen, height - 1, 0, hint[: width - 1], curses.A_DIM)

            screen.refresh()
            key = screen.getch()

            if searching:
                if key in (10, 13, curses.KEY_ENTER):
                    searching = False
                    cursor = 0
                    top = 0
                elif key == 27:
                    searching = False
                    query = ""
                    cursor = 0
                    top = 0
                elif key in (curses.KEY_BACKSPACE, 127, 8):
                    query = query[:-1]
                    cursor = 0
                    top = 0
                elif 32 <= key < 127:
                    query += chr(key)
                    cursor = 0
                    top = 0
                continue

            if key in (ord("q"), 27):
                return []
            if key in (curses.KEY_UP, ord("k")):
                cursor = max(0, cursor - 1)
            elif key in (curses.KEY_DOWN, ord("j")):
                cursor = min(len(rows) - 1, cursor + 1) if rows else 0
            elif key == curses.KEY_PPAGE:
                cursor = max(0, cursor - list_rows)
            elif key == curses.KEY_NPAGE:
                cursor = min(max(0, len(rows) - 1), cursor + list_rows)
            elif key in (ord(" "), 10, 13, curses.KEY_ENTER):
                if key in (10, 13, curses.KEY_ENTER):
                    return [m["id"] for m in models if m["id"] in chosen]
                if rows:
                    mid = rows[cursor]["id"]
                    chosen.symmetric_difference_update({mid})
            elif key == ord("a"):
                chosen.clear()
                chosen.update(m["id"] for m in rows[:usable])
            elif key == ord("n"):
                chosen.clear()
            elif key == ord("/"):
                searching = True
                query = ""

    return curses.wrapper(_run)


def _safe_addstr(screen, y, x, text, attr=0) -> None:
    try:
        screen.addstr(y, x, text, attr)
    except Exception:  # writing the last cell of the last line raises
        pass



def _build(args, cfg, chosen_ids, tiers, name, catalog=None, compiled_router=None) -> int:
    cap = int(cfg.get("model_cap") or CAP_FALLBACK)
    ttl = int(cfg.get("cache_ttl") or DEFAULT_TTL)
    url = DEFAULT_GATEWAY if compiled_router is not None else (cfg.get("gateway_url") or DEFAULT_GATEWAY)

    plan = compiled_router.plan if compiled_router is not None else plan_slots(chosen_ids, tiers, cap)
    report_evictions(plan)
    if not plan["fits"] and getattr(args, "strict", False):
        sys.stderr.write(red("  error: selection overflows the %d model cap (--strict)\n") % cap)
        return 2

    default_model = args.model or (compiled_router.default_model if compiled_router is not None else "")
    if default_model and default_model not in plan["models"]:
        warn("default model %s is not in the selected list; ignoring" % default_model)
        default_model = ""
    if not default_model and plan["models"]:
        default_model = plan["models"][0]

    profile_ref = getattr(args, "profile_name", None) or name
    strip_effort = bool(getattr(args, "strip_effort", False))
    target = getattr(args, "target", "cli") or "cli"
    script = render_launcher(name, profile_ref, url, ttl, cap, plan, default_model,
                             strip_effort=strip_effort, target=target)

    outdir = Path(args.output_dir).expanduser() if args.output_dir else LAUNCHER_DIR
    path = outdir / launcher_filename(name, target)

    if args.dry_run:
        print(script)
        return 0

    outdir.mkdir(parents=True, exist_ok=True)

    path.write_text(script, encoding="utf-8")
    try:
        os.chmod(path, 0o755)
    except OSError:
        pass

    synced_models_msg = ""
    if compiled_router is not None:
        sync_catalog = {"models": compiled_router.synthetic_catalog}
    else:
        sync_catalog = catalog
        if sync_catalog is None:
            try:
                sync_catalog = load_catalog(cfg, offline=getattr(args, "offline", False))
            except Exception:
                sync_catalog = None
    models_to_sync = list(plan["models"])
    for t in plan["tiers"].values():
        if t and t not in models_to_sync:
            models_to_sync.append(t)
    if compiled_router is not None:
        try:
            synced = sync_custom_models(sync_catalog, models_to_sync)
            if synced > 0:
                synced_models_msg = "synced %d custom model(s) to %s" % (synced, AGY_SETTINGS_PATH)
        except Exception as exc:
            warn("could not sync customModels to settings.json: %s" % exc)
    else:
        missing = validate_custom_models_configured(models_to_sync)
        if missing:
            try:
                synced = sync_custom_models(sync_catalog or {}, missing)
                if synced > 0:
                    synced_models_msg = "synced %d custom model(s) to %s" % (synced, AGY_SETTINGS_PATH)
            except Exception as exc:
                warn("could not sync customModels to settings.json: %s" % exc)
        else:
            synced_models_msg = "verified %d custom model(s) in %s" % (len(models_to_sync), AGY_SETTINGS_PATH)

    print()
    print(green("built ") + str(path))
    print("  profile   : %s" % profile_ref)
    print("  target    : %s (%s)" % (target, TARGET_DISPLAY_NAMES.get(target, target)))
    print("  models    : %d of %d slots" % (len(plan["models"]), cap))
    if synced_models_msg:
        print("  settings  : %s" % synced_models_msg)
    if strip_effort:
        print("  shim      : " + cyan("local reasoning_effort stripper enabled (anthropic/*)"))
    dropped = getattr(args, "dropped_ids", None) or []
    if dropped:
        print(yellow("  skipped   : ")
              + "%d agy-incompatible model(s) replaced with usable ones" % len(dropped))
        print(dim("              ./nearai_agy.py probe --search <id>  for the reason"))
    if any(plan["tiers"].values()):
        used = [k for k, v in plan["tiers"].items() if v]
        print("  tiers     : " + ", ".join("%s=%s" % (k, plan["tiers"][k]) for k in used))
    print("  default   : %s" % (default_model or "(agy picks)"))
    print("  run it    : %s" % cyan(str(path)))
    print(dim("  models are re-validated against the catalog at launch (ttl %ds)" % ttl))

    if args.verify:
        print()
        print(dim("verifying against agy..."))
        actual = verify_launcher(path)
        intended = list(plan["models"])
        for tier in ("pro", "flash", "flash_lite"):
            value = plan["tiers"].get(tier)
            if value and value not in intended:
                intended.append(value)
        missing = [m for m in intended if m not in actual]
        extra = [m for m in actual if m not in intended]
        if not missing and not extra:
            print(green("  verified: %d/%d registered, no surprises" % (len(actual), len(intended))))
        else:
            if missing:
                print(yellow("  not registered: ") + ", ".join(missing))
            if extra:
                print(yellow("  unexpected:     ") + ", ".join(extra))
            print(dim("  (agy reports %d; we intended %d)" % (len(actual), len(intended))))
    return 0


def _load_profile(name: str) -> dict:
    try:
        safe_name = _validate_safe_name(name, "profile name")
    except ValueError as exc:
        raise SystemExit("error: %s" % exc)
    path = PROFILE_DIR / (safe_name + ".json")
    if not path.is_file():
        raise SystemExit("error: no such profile: %s\n       looked for %s" % (name, path))
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except ValueError as exc:
        raise SystemExit("error: %s is not valid JSON: %s" % (path, exc))
    if not isinstance(data, dict):
        raise SystemExit("error: %s must contain a JSON object" % path)
    return data


def resolve_profile_models(profile: dict, catalog: dict, cfg: dict,
                           overrides: argparse.Namespace = None) -> tuple[dict, str, bool, list]:
    """Resolve active models, tiers, default model and effort stripping for a profile."""
    select = profile.get("select") or {}
    tiers = profile.get("tiers") or {}
    launch = profile.get("launch") or {}

    def pick_value(flag, key, default=None):
        if overrides is not None:
            val = getattr(overrides, flag, None)
            if val is not None:
                return val
        return select.get(key, default)

    family = pick_value("family", "family") or []
    provider = pick_value("provider", "provider") or []
    exclude = pick_value("exclude", "exclude") or []
    tools_only = (getattr(overrides, "tools_only", False) if overrides else False) or bool(select.get("tools_only"))
    tools_verified = (getattr(overrides, "tools_verified", False) if overrides else False) or bool(select.get("tools_verified"))
    ready_only = (getattr(overrides, "ready_only", False) if overrides else False) or bool(select.get("ready_only"))
    tee_only = (getattr(overrides, "tee_only", False) if overrides else False) or bool(select.get("tee_only") or select.get("private_only"))
    chat_only = select.get("chat_only", True) if (overrides is None or getattr(overrides, "chat_only", None) is None) else overrides.chat_only
    attestation_required = bool(profile.get("attestation_required"))
    if attestation_required and not tee_only:
        raise SystemExit("error: attestation_required profiles must select tee_only/private_only models")
    strip_effort = (getattr(overrides, "strip_effort", False) if overrides else False) or bool(launch.get("strip_effort") or profile.get("strip_effort"))

    include = profile.get("include") or select.get("include") or []

    take = profile.get("take") or {}
    first = getattr(overrides, "first", None) if overrides else None
    if first is None:
        first = take.get("first")
    last = getattr(overrides, "last", None) if overrides else None
    if last is None:
        last = take.get("last")
    count = profile.get("count")
    if count is not None and first is None and last is None:
        first = int(count)

    sort_how = getattr(overrides, "sort", None) if overrides else None
    if sort_how is None:
        sort_how = profile.get("sort", "catalog")

    view = argparse.Namespace(family=family, provider=provider, exclude=exclude,
                              tools_only=tools_only, tools_verified=tools_verified,
                              ready_only=ready_only, tee_only=tee_only, chat_only=chat_only)
    models = apply_filters(catalog["models"], view)
    if attestation_required and not models:
        raise SystemExit("error: attestation_required profile has no recognized TEE models")

    by_id = {m["id"]: m for m in catalog["models"]}
    probe_cache_for_selectors = load_probe_cache()
    ordered = []
    valid_include = []
    for raw_mid in include:
        mid = resolve_floating_selector(
            raw_mid,
            catalog["models"],
            probe_cache=probe_cache_for_selectors,
            tee_only=bool(attestation_required or tee_only),
        )
        if not mid:
            if attestation_required:
                raise SystemExit(
                    "error: attestation_required profile includes unresolved selector %s" % raw_mid
                )
            warn("include: %s did not match any model in the catalog" % raw_mid)
            continue
        if mid in valid_include:
            continue
        if mid in by_id:
            if (attestation_required or tee_only) and not _is_tee_model(by_id[mid]):
                if attestation_required:
                    raise SystemExit(
                        "error: attestation_required profile includes non-TEE model %s" % mid
                    )
                warn("include: skipping non-TEE model %s (tee_only active)" % mid)
                continue
            valid_include.append(mid)
            ordered.append(by_id[mid])
        else:
            if attestation_required:
                raise SystemExit(
                    "error: attestation_required profile includes unknown model %s" % mid
                )
            warn("include: %s is not in the catalog any more" % mid)
    for m in models:
        if m["id"] not in valid_include:
            ordered.append(m)

    ordered = sort_models(ordered, sort_how)

    if valid_include and sort_how != "catalog":
        head = [by_id[mid] for mid in valid_include if mid in by_id]
        ordered = head + [m for m in ordered if m["id"] not in valid_include]

    explicit_drop_probes = bool(overrides and getattr(overrides, "drop_probe_failures", False))
    drop_probes = explicit_drop_probes or bool((profile.get("probe") or {}).get("drop_failures"))

    dropped_hits = []
    if drop_probes:
        candidates = ordered
        refresh = getattr(overrides, "refresh", False) if overrides else False
        quiet = not sys.stderr.isatty() if overrides else True
        results = {}
        try:
            results = _probe_models(cfg, candidates, force=refresh,
                                    quiet=quiet, strip_effort=strip_effort)
        except SystemExit:
            cached_probe = load_probe_cache()
            if cached_probe:
                results = cached_probe
            elif explicit_drop_probes:
                raise
            else:
                warn("probe skipped (no API key and no cached probe results)")
        rejected = {m["id"] for m in candidates
                    if probe_verdict(results.get(m["id"])) == "incompatible"}
        if rejected:
            would_fit = {m["id"] for m in
                         take_slice(candidates, first=first, last=last)}
            dropped_hits = sorted(rejected & would_fit)
            rest = sorted(rejected - would_fit)
            if overrides:
                report_drops(dropped_hits, results)
                if rest:
                    info("%d further incompatible model(s) were outside this "
                         "selection anyway" % len(rest))
            ordered = [m for m in candidates if m["id"] not in rejected]

    ordered = take_slice(ordered, first=first, last=last)
    chosen = [m["id"] for m in ordered]

    tier_vals = {
        "pro": (overrides and getattr(overrides, "tier_pro", None)) if (overrides and getattr(overrides, "tier_pro", None) is not None) else tiers.get("pro", ""),
        "flash": (overrides and getattr(overrides, "tier_flash", None)) if (overrides and getattr(overrides, "tier_flash", None) is not None) else tiers.get("flash", ""),
        "flash_lite": (overrides and getattr(overrides, "tier_flash_lite", None)) if (overrides and getattr(overrides, "tier_flash_lite", None) is not None) else tiers.get("flash_lite", ""),
    }
    for tkey, raw_tid in list(tier_vals.items()):
        if raw_tid and ("latest:" in raw_tid or "|" in raw_tid):
            tier_vals[tkey] = resolve_floating_selector(
                raw_tid,
                catalog["models"],
                probe_cache=probe_cache_for_selectors,
                tee_only=bool(attestation_required or tee_only),
            )
    if attestation_required or tee_only:
        for tkey, tid in list(tier_vals.items()):
            if not tid:
                continue
            tmeta = by_id.get(tid)
            if not _is_tee_model(tmeta):
                if attestation_required:
                    raise SystemExit(
                        "error: attestation_required profile tier %s=%s is not a recognized TEE model"
                        % (tkey, tid)
                    )
                warn("tier %s=%s is not a TEE model; clearing tier (tee_only active)" % (tkey, tid))
                tier_vals[tkey] = ""

    cap = int(cfg.get("model_cap") or CAP_FALLBACK)
    plan = plan_slots(chosen, tier_vals, cap)

    default_model = (overrides and getattr(overrides, "model", None)) if (overrides and getattr(overrides, "model", None) is not None) else launch.get("model", "")
    if default_model and ("latest:" in default_model or "|" in default_model):
        default_model = resolve_floating_selector(
            default_model,
            catalog["models"],
            probe_cache=probe_cache_for_selectors,
            tee_only=bool(attestation_required or tee_only),
        )
    if default_model and default_model not in plan["models"]:
        default_model = ""
    if not default_model and plan["models"]:
        default_model = plan["models"][0]

    return plan, default_model, strip_effort, dropped_hits



def _namespace_for_profile(args, name):
    sub = argparse.Namespace(**vars(args))
    sub.profile_or_name = name
    sub.all_profiles = False
    sub.name = None
    return sub



SAMPLE_PROFILES = {
    "private": {
        "description": "Hardware-attested TEE models only (vllm / chutes / tinfoil), tool-capable",
        "attestation_required": True,
        "sort": "expensive",
        "take": {"first": 32},
        "launch": {"model": "Qwen/Qwen3.8-27B"},
        "probe": {"drop_failures": True},
    },
    "anthropic": {
        "description": "Anthropic Claude model family (with local reasoning_effort stripper shim)",
        "select": {"family": ["anthropic"], "tools_only": True},
        "sort": "expensive",
        "take": {"first": 32},
        "launch": {"model": "anthropic/claude-sonnet-5-5", "strip_effort": True},
        "probe": {"drop_failures": True},
    },
    "lite": {
        "description": "Cheapest tool-capable, agy-verified models, low cost per token",
        "select": {"tools_only": True},
        "sort": "cheap",
        "count": 8,
        "launch": {"model": ""},
        "probe": {"drop_failures": True},
    },
    "frontier": {
        "description": "Most capable agy-verified models first, including Claude via local shim (includes external non-TEE providers)",
        "select": {"tools_only": True},
        "sort": "expensive",
        "take": {"first": 32},
        "launch": {"model": "latest:openai/gpt-*-astra|openai/gpt-6.3-astra", "strip_effort": True},
        "probe": {"drop_failures": True},
    },
}


# ---------------------------------------------------------------------------
# Agy Pro Plugin & External Subagents (Method 2)
# ---------------------------------------------------------------------------



