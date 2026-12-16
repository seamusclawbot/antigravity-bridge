"""Atomic Antigravity settings.json and jetski_state.pbtxt context-budget synchronization."""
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
from pathlib import Path
try:
    import fcntl as _fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    _fcntl = None
from agy_bridge.core import config as _config
from agy_bridge.core.config import _atomic_write_text, dim, info, warn

# Antigravity CLI global settings.json path where `customModels` metadata is stored.
# agy requires custom gateway models to have positive `maxTokens` and `maxOutputTokens`
# defined in `customModels`; otherwise it defaults to a zero context window and fails with:
#   "no messages fit within the context token budget"
AGY_SETTINGS_PATH = Path(
    os.environ.get(
        "AGY_SETTINGS_PATH",
        str(Path.home() / ".gemini" / "antigravity-cli" / "settings.json"),
    )
)

AGY_STATE_PATH = Path(
    os.environ.get(
        "AGY_STATE_PATH",
        str(Path.home() / ".gemini" / "antigravity-cli" / "jetski_state.pbtxt"),
    )
)

_SYNC_THREAD_LOCK = threading.Lock()


@contextmanager
def _sync_lock(lock_dir: Path):
    """Acquire a process- and thread-safe lock for settings/state synchronization."""
    lock_dir.mkdir(parents=True, exist_ok=True)
    lock_path = lock_dir / ".agy_sync.lock"
    with _SYNC_THREAD_LOCK:
        with open(lock_path, "a+", encoding="utf-8") as fh:
            if _fcntl is not None:
                _fcntl.flock(fh.fileno(), _fcntl.LOCK_EX)
            try:
                yield
            finally:
                if _fcntl is not None:
                    try:
                        _fcntl.flock(fh.fileno(), _fcntl.LOCK_UN)
                    except OSError:
                        pass


def _safe_backup(path) -> None:
    """Create a .bak copy of path if the target file exists."""
    try:
        p = Path(path)
        if p.is_file():
            bak = p.with_name(p.name + ".bak")
            shutil.copy2(p, bak)
    except Exception:
        pass


def _build_meta_map(catalog) -> dict:
    """Normalize catalog structures into a {model_id: meta_dict} mapping."""
    meta_map = {}
    if isinstance(catalog, dict):
        if "models" in catalog:
            for m in catalog["models"]:
                if isinstance(m, dict) and "id" in m:
                    meta_map[m["id"]] = m
        else:
            meta_map = catalog
    elif isinstance(catalog, (list, tuple)):
        for m in catalog:
            if isinstance(m, dict) and "id" in m:
                meta_map[m["id"]] = m
    return meta_map


def _stage_temp_text(target: Path, text: str) -> Path:
    """Write and fsync text into a sibling temporary file, returning its Path."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(target.parent),
            prefix=target.name + ".",
            suffix=".tmp",
            delete=False,
        ) as fh:
            tmp_path = Path(fh.name)
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        return tmp_path
    except Exception:
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


_PBTXT_TOK_RE = re.compile(
    r'(?P<str>"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\')'
    r"|(?P<comment>#[^\n]*)"
    r"|(?P<lbrace>\{)"
    r"|(?P<rbrace>\})"
    r"|(?P<ident>[A-Za-z_][A-Za-z0-9_]*)"
    r"|(?P<colon>:)"
    r"|(?P<num>-?\d+)"
)
_PB_UNESC_RE = re.compile(r"\\(.)")
_PB_UNESC_MAP = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "'": "'", "\\": "\\"}


def _unescape_pb(raw_quoted: str) -> str:
    return _PB_UNESC_RE.sub(lambda m: _PB_UNESC_MAP.get(m.group(1), m.group(1)), raw_quoted[1:-1])


def _escape_pb(val) -> str:
    return (
        str(val)
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )


def _pos_int(val, default: int) -> int:
    try:
        iv = int(val)
        return iv if iv > 0 else default
    except (TypeError, ValueError):
        return default


def _skip_brace_block(tokens: list, open_pos: int) -> int:
    """Given tokens[open_pos].lastgroup == 'lbrace', return index of matching 'rbrace', or -1."""
    depth = 1
    k = open_pos + 1
    n = len(tokens)
    while k < n and depth > 0:
        tk = tokens[k].lastgroup
        if tk == "lbrace":
            depth += 1
        elif tk == "rbrace":
            depth -= 1
        k += 1
    return (k - 1) if depth == 0 else -1


def _parse_entry_tokens(tokens: list, start: int, end: int, models_map: dict,
                        default_limits: bool = True) -> None:
    key = None
    val_span = None
    i = start
    depth = 0
    while i < end:
        kind = tokens[i].lastgroup
        if kind == "lbrace":
            depth += 1
        elif kind == "rbrace":
            depth = max(0, depth - 1)
        elif depth == 0 and kind == "ident":
            field = tokens[i].group()
            j = i + 1
            if j < end and tokens[j].lastgroup == "colon":
                j += 1
            if field == "key" and j < end and tokens[j].lastgroup == "str":
                key = _unescape_pb(tokens[j].group())
                i = j + 1
                continue
            elif field == "value" and j < end and tokens[j].lastgroup == "lbrace":
                close_pos = _skip_brace_block(tokens, j)
                if close_pos != -1 and close_pos < end:
                    val_span = (j + 1, close_pos)
                    i = close_pos + 1
                    continue
        i += 1

    if not key:
        return

    model_name = key
    max_tokens = 131072 if default_limits else 0
    max_output_tokens = 8192 if default_limits else -1
    if val_span is not None:
        vi, vend = val_span
        vdepth = 0
        while vi < vend:
            kind = tokens[vi].lastgroup
            if kind == "lbrace":
                vdepth += 1
            elif kind == "rbrace":
                vdepth = max(0, vdepth - 1)
            elif vdepth == 0 and kind == "ident":
                field = tokens[vi].group()
                j = vi + 1
                if j < vend and tokens[j].lastgroup == "colon":
                    j += 1
                if field == "model_name" and j < vend and tokens[j].lastgroup == "str":
                    model_name = _unescape_pb(tokens[j].group())
                    vi = j + 1
                    continue
                elif field == "max_tokens" and j < vend and tokens[j].lastgroup == "num":
                    max_tokens = int(tokens[j].group())
                    vi = j + 1
                    continue
                elif field == "max_output_tokens" and j < vend and tokens[j].lastgroup == "num":
                    max_output_tokens = int(tokens[j].group())
                    vi = j + 1
                    continue
            vi += 1

    models_map[key] = {
        "model_name": model_name,
        "max_tokens": max_tokens,
        "max_output_tokens": max_output_tokens,
    }


def _parse_custom_models_tokens(tokens: list, start: int, end: int, models_map: dict,
                                default_limits: bool = True) -> None:
    """Parse all top-level `custom_models [:]{ ... }` entries in tokens[start:end]."""
    i = start
    depth = 0
    while i < end:
        kind = tokens[i].lastgroup
        if kind == "lbrace":
            depth += 1
        elif kind == "rbrace":
            depth = max(0, depth - 1)
        elif depth == 0 and kind == "ident" and tokens[i].group() == "custom_models":
            j = i + 1
            if j < end and tokens[j].lastgroup == "colon":
                j += 1
            if j < end and tokens[j].lastgroup == "lbrace":
                close_pos = _skip_brace_block(tokens, j)
                if close_pos != -1 and close_pos < end:
                    _parse_entry_tokens(tokens, j + 1, close_pos, models_map, default_limits=default_limits)
                    i = close_pos + 1
                    continue
        i += 1


def _clamp_token_limits(ctx_raw, out_raw) -> tuple[int, int]:
    """Return safe (max_tokens, max_output_tokens) with positive input budget.

    agy computes summaryInputBudget = maxTokens - maxOutputTokens.  Some catalog
    entries (e.g. z-ai/glm-5.3-flash) report max_output == context_length, which
    yields a 0-token input budget and triggers ErrNoMessagesFit immediately.
    Clamp maxOutputTokens to at most min(65536, max(1, ctx // 2)) whenever it
    exceeds half the context window, guaranteeing at least 50% of ctx for input.
    """
    ctx = _pos_int(ctx_raw, 131072)
    out_tok = _pos_int(out_raw, 8192)
    if ctx <= 1:
        ctx = 131072
    cap = min(65536, max(1, ctx // 2))
    if out_tok > cap:
        out_tok = cap
    return ctx, out_tok


def _prepare_jetski_state_text(target: Path, meta_map: dict, model_ids: list) -> tuple[str, int]:
    """Read, merge, and serialize updated jetski_state.pbtxt contents."""
    # Only a missing file defaults to empty; other read errors propagate so we
    # never silently overwrite unrelated protobuf fields after a transient I/O error.
    content = ""
    try:
        with open(target, "r", encoding="utf-8") as fh:
            content = fh.read()
    except FileNotFoundError:
        content = ""

    models_map = {}
    remaining = content
    if content:
        tokens = list(_PBTXT_TOK_RE.finditer(content))
        spans = []
        depth = 0
        i = 0
        n = len(tokens)
        while i < n:
            kind = tokens[i].lastgroup
            if kind == "lbrace":
                depth += 1
            elif kind == "rbrace":
                depth = max(0, depth - 1)
            elif depth == 0 and kind == "ident" and tokens[i].group() == "custom_models_config":
                start_char = tokens[i].start()
                j = i + 1
                if j < n and tokens[j].lastgroup == "colon":
                    j += 1
                if j < n and tokens[j].lastgroup == "lbrace":
                    close_pos = _skip_brace_block(tokens, j)
                    if close_pos != -1:
                        _parse_custom_models_tokens(tokens, j + 1, close_pos, models_map)
                        spans.append((start_char, tokens[close_pos].end()))
                        i = close_pos + 1
                        continue
            i += 1

        if spans:
            chunks = []
            prev = 0
            for s, e in spans:
                chunks.append(content[prev:s])
                prev = e
            chunks.append(content[prev:])
            remaining = "".join(chunks).strip()

    for mid in model_ids:
        if not mid:
            continue
        m = meta_map.get(mid) or {}
        ctx, out_tok = _clamp_token_limits(
            m.get("context") or m.get("context_length"),
            m.get("max_output") or m.get("max_output_length"),
        )
        models_map[mid] = {
            "model_name": mid,
            "max_tokens": ctx,
            "max_output_tokens": out_tok,
        }

    lines = ["custom_models_config: {"]
    for mid in sorted(models_map):
        mdata = models_map[mid]
        lines.append("  custom_models: {")
        lines.append('    key: "%s"' % _escape_pb(mid))
        lines.append("    value: {")
        lines.append('      model_name: "%s"' % _escape_pb(mdata["model_name"]))
        lines.append("      max_tokens: %d" % mdata["max_tokens"])
        lines.append("      max_output_tokens: %d" % mdata["max_output_tokens"])
        lines.append("    }")
        lines.append("  }")
    lines.append("}")
    new_block = "\n".join(lines)

    final_content = (remaining + "\n\n" if remaining else "") + new_block + "\n"
    return final_content, len(models_map)


def sync_jetski_state(catalog, model_ids: list, state_path: Path = None) -> int:
    """Sync model definitions into ~/.gemini/antigravity-cli/jetski_state.pbtxt.

    Uses a single-pass O(L) quote/comment-aware lexical scanner, protobuf string
    escaping, and atomic fsync'd writes to prevent corruption of surrounding fields.

    Returns the number of custom models configured in jetski_state.pbtxt.
    """
    target = Path(state_path) if state_path else AGY_STATE_PATH
    meta_map = _build_meta_map(catalog)
    with _sync_lock(target.parent):
        final_content, count = _prepare_jetski_state_text(target, meta_map, model_ids)
        tmp_path = _stage_temp_text(target, final_content)
        try:
            _safe_backup(target)
            os.replace(tmp_path, target)
            tmp_path = None
        finally:
            if tmp_path is not None:
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
    return count


def _prepare_custom_models_text(target: Path, meta_map: dict, model_ids: list) -> tuple[str, int]:
    """Read, validate, merge, and serialize updated settings.json contents."""
    settings = {}
    try:
        with open(target, "r", encoding="utf-8") as fh:
            settings = json.load(fh)
    except FileNotFoundError:
        settings = {}
    except (OSError, ValueError) as exc:
        raise RuntimeError(
            "refusing to overwrite unreadable or invalid JSON settings file %s: %s"
            % (target, exc)
        ) from exc
    if not isinstance(settings, dict):
        raise RuntimeError(
            "refusing to overwrite %s: expected a JSON object at top level" % target
        )

    # `customModels` in settings.json must be a dictionary mapping model IDs to config dicts.
    # If it was erroneously set to a boolean (e.g. True), reset to dict.
    cms = settings.get("customModels")
    if not isinstance(cms, dict):
        cms = settings["customModels"] = {}

    # Migrate any entries from obsolete customModelsConfig if present
    if "customModelsConfig" in settings:
        old_cfg = settings.pop("customModelsConfig", {})
        if isinstance(old_cfg, dict):
            for k, v in old_cfg.items():
                if k not in cms and isinstance(v, dict):
                    cms[k] = v

    seen_ids: set[str] = set()
    for mid in model_ids:
        if not mid:
            continue
        seen_ids.add(mid)
        m = meta_map.get(mid) or {}
        ctx, out_tok = _clamp_token_limits(
            m.get("context") or m.get("context_length"),
            m.get("max_output") or m.get("max_output_length"),
        )

        # Model entry matching agy's customModels JSON configuration schema
        cms[mid] = {
            "modelName": mid,
            "label": m.get("id") or mid,
            "maxTokens": int(ctx),
            "maxOutputTokens": int(out_tok),
        }

    return json.dumps(settings, indent=2) + "\n", len(seen_ids)


def sync_custom_models(catalog, model_ids: list, settings_path: Path = None, state_path: Path = None) -> int:
    """Sync model definitions into ~/.gemini/antigravity-cli/settings.json and jetski_state.pbtxt.

    Ensures:
      1. `settings["customModels"]` is a map (dict) where each model key has
         `modelName`, `label`, `maxTokens`, and `maxOutputTokens`.
      2. `jetski_state.pbtxt` has corresponding `custom_models_config` protobuf entries.

    Without `maxTokens` in `customModels`, agy defaults to a zero context budget
    for custom gateway models, causing context compaction to fail immediately with:
        "no messages fit within the context token budget"

    Existing fields in settings.json (like `model`, `toolPermission`, `trustedWorkspaces`)
    are strictly preserved. Both files are validated and staged under a shared lock
    before committing; if the second commit fails, settings.json is rolled back.

    Returns the number of unique requested custom models synchronized.
    """
    target = Path(settings_path) if settings_path else AGY_SETTINGS_PATH
    state_target = (
        Path(state_path)
        if state_path
        else (target.parent / "jetski_state.pbtxt" if settings_path else AGY_STATE_PATH)
    )
    meta_map = _build_meta_map(catalog)

    with _sync_lock(target.parent):
        settings_text, count = _prepare_custom_models_text(target, meta_map, model_ids)
        state_text, _ = _prepare_jetski_state_text(state_target, meta_map, model_ids)

        tmp_settings = None
        tmp_state = None
        try:
            tmp_settings = _stage_temp_text(target, settings_text)
            tmp_state = _stage_temp_text(state_target, state_text)

            existed_before = target.is_file()
            _safe_backup(target)
            _safe_backup(state_target)

            os.replace(tmp_settings, target)
            tmp_settings = None
            try:
                os.replace(tmp_state, state_target)
                tmp_state = None
            except Exception as exc:
                # Roll back settings.json so the two files never silently diverge.
                bak = target.with_name(target.name + ".bak")
                try:
                    if existed_before and bak.is_file():
                        shutil.copy2(bak, target)
                    elif not existed_before and target.exists():
                        target.unlink()
                except OSError:
                    pass
                raise RuntimeError(
                    "failed to commit %s after updating %s (rolled back): %s"
                    % (state_target, target, exc)
                ) from exc
        finally:
            for leftover in (tmp_settings, tmp_state):
                if leftover is not None:
                    try:
                        leftover.unlink()
                    except OSError:
                        pass

    return count


def validate_custom_models_configured(model_ids: list, settings_path: Path = None, state_path: Path = None) -> list:
    """Validate that model_ids are configured with positive token limits in settings.json.

    Returns a list of missing model IDs. Returns an empty list if all models
    are properly configured.
    """
    if not model_ids:
        return []

    if settings_path:
        target_settings = Path(settings_path)
        target_state = Path(state_path) if state_path else target_settings.parent / "jetski_state.pbtxt"
    else:
        target_settings = AGY_SETTINGS_PATH
        target_state = Path(state_path) if state_path else AGY_STATE_PATH

    # Deduplicate while preserving order
    deduped = []
    seen = set()
    for m in model_ids:
        if m and m not in seen:
            seen.add(m)
            deduped.append(m)

    if not target_settings.is_file():
        return list(deduped)

    try:
        with open(target_settings, "r", encoding="utf-8") as fh:
            settings_data = json.load(fh)
    except Exception:
        return list(deduped)

    if not isinstance(settings_data, dict):
        return list(deduped)

    cms = settings_data.get("customModels")
    if not isinstance(cms, dict):
        return list(deduped)

    valid_settings = set()
    for mid, cfg in cms.items():
        if isinstance(cfg, dict):
            mt_raw = cfg.get("maxTokens")
            mo_raw = cfg.get("maxOutputTokens")
            mt = mt_raw if (isinstance(mt_raw, int) and not isinstance(mt_raw, bool)) else 0
            if mo_raw is None:
                mo_ok = True
            elif isinstance(mo_raw, int) and not isinstance(mo_raw, bool):
                mo_ok = 0 <= mo_raw < mt
            else:
                mo_ok = False
            if mt > 0 and mo_ok:
                valid_settings.add(mid)

    # Check jetski_state.pbtxt only if it exists (verify positive input budget too)
    valid_state = None
    if target_state.is_file():
        try:
            with open(target_state, "r", encoding="utf-8") as fh:
                state_text = fh.read()
            tokens = list(_PBTXT_TOK_RE.finditer(state_text))
            parsed_state = {}
            depth = 0
            i = 0
            n_tok = len(tokens)
            while i < n_tok:
                kind = tokens[i].lastgroup
                if kind == "lbrace":
                    depth += 1
                elif kind == "rbrace":
                    depth = max(0, depth - 1)
                elif depth == 0 and kind == "ident" and tokens[i].group() == "custom_models_config":
                    j = i + 1
                    if j < n_tok and tokens[j].lastgroup == "colon":
                        j += 1
                    if j < n_tok and tokens[j].lastgroup == "lbrace":
                        close_pos = _skip_brace_block(tokens, j)
                        if close_pos != -1:
                            _parse_custom_models_tokens(
                                tokens, j + 1, close_pos, parsed_state, default_limits=False
                            )
                            i = close_pos + 1
                            continue
                i += 1
            valid_state = {
                k for k, v in parsed_state.items()
                if isinstance(v, dict)
                and isinstance(v.get("max_tokens"), int)
                and isinstance(v.get("max_output_tokens"), int)
                and v["max_tokens"] > 0
                and 0 <= v["max_output_tokens"] < v["max_tokens"]
            }
        except Exception:
            valid_state = set()

    missing = []
    for mid in deduped:
        if mid not in valid_settings:
            missing.append(mid)
        elif valid_state is not None and mid not in valid_state:
            missing.append(mid)

    return missing



