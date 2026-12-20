"""Server-owned UI preferences. Serialize compare-and-replace across MCP processes."""
import fcntl
import json
import math
import os
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from .config import CONFIG_DIR, ID_RE
from .fs_safe import safe_atomic_write_text
from .privacy import DLP_MODES, scan_text_for_secrets

DEFAULT_UI_STATE = {
    "schema_version": 1, "revision": 0, "updated_at": "1970-01-01T00:00:00+00:00",
    "defaults": {
        mode: dict(preset=preset, panel=[], tee_only=False, dlp_mode="warn", budget_target_usd=None)
        for mode, preset in (("swarm", "custom"), ("council", "frontier"))
    },
}


class UiStateConflictError(ValueError):
    """Preferences changed since the client read them."""


def ui_state_path(path=None):
    return Path(path) if path is not None else CONFIG_DIR / "ui_state.json"


def valid_id(value, *, local=True):
    if not isinstance(value, str) or scan_text_for_secrets(value):
        return False
    name = value
    if local and ":" in value:
        peer, name = value.split(":", 1)
        if peer not in {"local", "codex", "grok", "claude"} or scan_text_for_secrets(name):
            return False
    if ".." in name:
        return False
    return bool(ID_RE.fullmatch(name)) and all(part not in ("", ".", "..") for part in name.split("/"))


def validate_budget(value):
    if value is not None and (
        type(value) not in (int, float) or value < 0 or not math.isfinite(value)
    ):
        raise ValueError("Expected a finite nonnegative budget or null")


def validate_mode(mode, values):
    defaults = DEFAULT_UI_STATE["defaults"]
    if not isinstance(mode, str) or mode not in defaults:
        raise ValueError("Invalid mode")
    if not isinstance(values, dict) or values.keys() != defaults[mode].keys():
        raise ValueError("Unexpected or missing preference fields")
    if not valid_id(values["preset"], local=False):
        raise ValueError("Invalid preset")
    panel = values["panel"]
    if not isinstance(panel, list) or not all(valid_id(mid) for mid in panel):
        raise ValueError("Invalid model ID")
    if type(values["tee_only"]) is not bool or values["dlp_mode"] not in DLP_MODES:
        raise ValueError("Invalid TEE or DLP policy")
    validate_budget(values["budget_target_usd"])


def _revision(value):
    if type(value) is not int or value < 0:
        raise ValueError("Invalid revision")
    return value


def load_ui_state(path=None):
    src = ui_state_path(path)
    fallback = deepcopy(DEFAULT_UI_STATE)
    try:
        if src.is_symlink() or (src.exists() and not src.is_file()):
            raise ValueError
        data = json.loads(src.read_text(encoding="utf-8"))
        if data.keys() != fallback.keys() or type(data["schema_version"]) is not int or data["schema_version"] != 1:
            raise ValueError
        _revision(data["revision"])
        datetime.fromisoformat(data["updated_at"].replace("Z", "+00:00"))
        if data["defaults"].keys() != fallback["defaults"].keys():
            raise ValueError
        for mode, values in data["defaults"].items():
            validate_mode(mode, values)
        return data
    except FileNotFoundError:
        return fallback
    except (OSError, ValueError, TypeError, AttributeError, OverflowError, RecursionError):
        return dict(fallback, corrupt=True, error="Unreadable or invalid UI state. Restore or move the file before saving.")


def save_ui_mode_default(mode, values, *, expected_revision: int | None = None, path=None):
    validate_mode(mode, values)
    dest = ui_state_path(path)
    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(dest.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        state = load_ui_state(dest)
        if state.get("corrupt"):
            raise ValueError(state["error"])
        if expected_revision is not None and _revision(expected_revision) != state["revision"]:
            raise UiStateConflictError("Revision conflict. Reload team defaults before saving.")
        state["defaults"][mode] = deepcopy(values)
        state["revision"] += 1
        state["updated_at"] = datetime.now(timezone.utc).isoformat()
        safe_atomic_write_text(dest, json.dumps(state, indent=2, allow_nan=False) + "\n", overwrite=True)
        return state
    finally:
        os.close(fd)
