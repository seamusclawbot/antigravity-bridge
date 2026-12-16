"""Uniform Peer protocol and shared peer-plugin helpers for Antigravity Bridge."""
from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Optional, Protocol, runtime_checkable

# Canonical Antigravity 2.x plugin tool names (never mix with read_file /
# write_file / edit_file aliases, which causes subagent startup collisions).
CANONICAL_PLUGIN_TOOLS = (
    "view_file",
    "grep_search",
    "find_by_name",
    "list_dir",
    "run_command",
)

_ANSI_ESC_RE = re.compile(r"\x1b(?:\][^\x07\x1b]*(?:\x07|\x1b\\)|\[[0-9;?]*[ -/]*[@-~]|[@-Z\\-_])")


@runtime_checkable
class PeerAdapter(Protocol):
    """Contract implemented by peer modules (nearai, colab, grok, local, codex, claude)."""

    name: str

    def status(self) -> Dict[str, Any]:
        """Return structured readiness and auth status without leaking secrets."""
        ...

    def print_doctor_section(self) -> None:
        """Render a non-fatal health summary section for `agy-bridge doctor`."""
        ...


def default_gemini_config_dir() -> Path:
    """Return the Antigravity config root (~/.gemini/config or GEMINI_CONFIG_DIR)."""
    override = os.environ.get("GEMINI_CONFIG_DIR")
    if override:
        return Path(override).expanduser()
    return Path.home() / ".gemini" / "config"


def default_peer_plugin_dir(
    plugin_name: str,
    *,
    workspace: bool = False,
    custom_path: Optional[str] = None,
) -> Path:
    """Resolve global, workspace, or custom plugin installation directory."""
    if custom_path:
        return Path(custom_path).expanduser()
    if workspace:
        return Path.cwd() / ".agents" / "plugins" / plugin_name
    return default_gemini_config_dir() / "plugins" / plugin_name


def atomic_write_text(
    path: Path,
    content: str,
    *,
    make_backup: bool = False,
    mode: Optional[int] = None,
) -> Optional[Path]:
    """Atomically write UTF-8 text to ``path`` with optional ``.bak`` backup."""
    path.parent.mkdir(parents=True, exist_ok=True)
    backup_path: Optional[Path] = None
    if make_backup and path.exists():
        backup_path = path.with_name(path.name + ".bak")
        shutil.copy2(path, backup_path)

    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        if mode is not None:
            os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return backup_path


def is_safe_executable(path_str: str) -> bool:
    """Return True if path_str is an existing regular file not group/world-writable."""
    try:
        st = os.stat(path_str)
    except OSError:
        return False
    if not stat.S_ISREG(st.st_mode):
        return False
    if (st.st_mode & (stat.S_IWGRP | stat.S_IWOTH)) != 0:
        return False
    return True


def probe_binary_version(
    binary: Optional[str],
    args: tuple[str, ...] = ("--version",),
) -> Optional[str]:
    """Run ``binary --version`` safely and return a sanitized single-line version string."""
    if not binary or not is_safe_executable(binary):
        return None
    try:
        proc = subprocess.run(
            [binary, *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
        out = _ANSI_ESC_RE.sub("", (proc.stdout or proc.stderr or "")).strip()
        if not out:
            return None
        first_line = "".join(ch for ch in out.splitlines()[0] if ord(ch) >= 0x20 or ch == "\t").strip()
        return first_line[:120] or None
    except (OSError, subprocess.SubprocessError):
        return None


def detect_cli_session_paths(
    *,
    env_vars: tuple[str, ...],
    xdg_subdirs: tuple[str, ...],
    home_rel_paths: tuple[tuple[str, ...], ...],
    home_dir: Optional[Path] = None,
    env: Optional[dict[str, str]] = None,
) -> list[str]:
    """Detect existing local CLI session/config directories without reading secret contents."""
    environ = env if env is not None else os.environ
    home = home_dir or Path.home()
    candidates: list[Path] = []

    for var in env_vars:
        raw = environ.get(var)
        if raw:
            candidates.append(Path(raw).expanduser())

    xdg_cfg = environ.get("XDG_CONFIG_HOME")
    if xdg_cfg:
        cfg_root = Path(xdg_cfg).expanduser()
        for sub in xdg_subdirs:
            candidates.append(cfg_root / sub)

    for parts in home_rel_paths:
        candidates.append(home.joinpath(*parts))

    found: list[str] = []
    seen: set[str] = set()
    for cand in candidates:
        try:
            if cand.is_dir():
                resolved = str(cand.resolve())
                if resolved not in seen:
                    seen.add(resolved)
                    found.append(resolved)
        except OSError:
            continue
    return found


def detect_dual_cli_auth(
    *,
    cli_candidates: tuple[str, ...],
    api_key_env: str,
    api_base_url: str,
    default_model: str,
    connect_preset: str,
    env_vars: tuple[str, ...],
    xdg_subdirs: tuple[str, ...],
    home_rel_paths: tuple[tuple[str, ...], ...],
    env: Optional[dict[str, str]] = None,
    home_dir: Optional[Path] = None,
    cli_binary: Optional[str] = None,
    probe_version: bool = True,
) -> dict[str, Any]:
    """Inspect dual auth paths (OAuth CLI subscription + API key) without reading secrets."""
    environ = env if env is not None else os.environ

    found_cli = cli_binary
    if found_cli is None:
        for cand in cli_candidates:
            hit = shutil.which(cand)
            if hit and is_safe_executable(hit):
                found_cli = hit
                break

    cli_version = probe_binary_version(found_cli) if (found_cli and probe_version) else None
    session_paths = detect_cli_session_paths(
        env_vars=env_vars,
        xdg_subdirs=xdg_subdirs,
        home_rel_paths=home_rel_paths,
        home_dir=home_dir,
        env=environ,
    )
    cli_installed = bool(found_cli)
    oauth_authenticated = bool(found_cli and session_paths)

    raw_api_key = (environ.get(api_key_env) or "").strip()
    api_key_present = bool(raw_api_key)

    if oauth_authenticated and api_key_present:
        preferred_mode = "dual"
    elif oauth_authenticated:
        preferred_mode = "oauth_cli"
    elif api_key_present:
        preferred_mode = "api_key"
    elif cli_installed:
        preferred_mode = "oauth_cli_unauthenticated"
    else:
        preferred_mode = "unconfigured"

    return {
        "preferred_mode": preferred_mode,
        "oauth_cli": {
            "binary": found_cli,
            "version": cli_version,
            "session_paths": session_paths,
            "installed": cli_installed,
            "authenticated": oauth_authenticated,
            "configured": oauth_authenticated,
        },
        "api_key": {
            "env_var": api_key_env,
            "present": api_key_present,
            "base_url": api_base_url,
            "default_model": default_model,
            "connect_command": f"agy-bridge connect {connect_preset} --model {default_model} --target cli",
        },
    }


def install_peer_plugin(
    dest: Path,
    files: dict[Path, str],
    *,
    dry_run: bool = False,
    force: bool = False,
) -> dict[str, Any]:
    """Install a generated peer plugin into ``dest``."""
    written: list[str] = []
    skipped: list[str] = []
    for path, content in files.items():
        if path.exists() and not force:
            skipped.append(str(path))
            continue
        if not dry_run:
            atomic_write_text(path, content, make_backup=False)
        written.append(str(path))

    return {
        "target_dir": str(dest),
        "dry_run": dry_run,
        "written": written,
        "skipped": skipped,
    }


def uninstall_peer_plugin(dest: Path, *, dry_run: bool = False) -> dict[str, Any]:
    """Remove a peer plugin directory."""
    existed = dest.exists()
    if existed and not dry_run:
        shutil.rmtree(dest)
    return {
        "target_dir": str(dest),
        "dry_run": dry_run,
        "removed": existed,
    }


def check_peer_plugin_installed(dest: Path, required_rel_paths: tuple[str, ...]) -> dict[str, Any]:
    """Inspect whether all expected plugin files exist in ``dest``."""
    missing = [rel for rel in required_rel_paths if not (dest / rel).is_file()]
    return {
        "path": str(dest),
        "installed": dest.is_dir() and not missing,
        "missing": missing,
    }


def peer_color_enabled() -> bool:
    return sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def _c(code: str, text: str) -> str:
    return f"\033[{code}m{text}\033[0m" if peer_color_enabled() else text


def bold(t: str) -> str:
    return _c("1", t)


def dim(t: str) -> str:
    return _c("2", t)


def green(t: str) -> str:
    return _c("32", t)


def yellow(t: str) -> str:
    return _c("33", t)


def red(t: str) -> str:
    return _c("31", t)
