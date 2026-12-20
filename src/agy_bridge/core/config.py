"""Core configuration, paths, terminal formatting, and HTTP/file security helpers."""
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

VERSION = "2.2.0"

DEFAULT_GATEWAY = "https://cloud-api.near.ai/v1"
DEFAULT_TTL = 3600
CAP_FALLBACK = 32

# Models whose IDs contain these tokens are served on dedicated non-chat
# endpoints (/v1/rerank, /v1/embeddings, /v1/audio/transcriptions,
# /v1/privacy/classify) even when their catalog output_modalities lists "text".
NON_CHAT_KEYWORDS = ("rerank", "embed", "whisper", "privacy-filter", "classify")

# Model ids are passed verbatim to agy (they are case sensitive, e.g.
# "Qwen/Qwen3.8-27B"), but they are embedded in a bash script, so validate
# them to keep the generated file bullet-proof.
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/+-]*$")
SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MAX_API_RESPONSE_BYTES = 16 * 1024 * 1024  # 16 MiB

_HERE = Path(__file__).resolve()
TOOL_DIR = _HERE.parents[3] if len(_HERE.parents) > 3 and (_HERE.parents[3] / "profiles").is_dir() else _HERE.parent
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "nearai-agy"
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME", str(Path.home() / ".cache"))) / "nearai-agy"
if (TOOL_DIR / "profiles").is_dir():
    PROFILE_DIR = TOOL_DIR / "profiles"
    LAUNCHER_DIR = TOOL_DIR / "bin"
elif (Path.cwd() / "profiles").is_dir() and (Path.cwd() / "nearai_agy.py").is_file():
    PROFILE_DIR = Path.cwd() / "profiles"
    LAUNCHER_DIR = Path.cwd() / "bin"
else:
    PROFILE_DIR = CONFIG_DIR / "profiles"
    LAUNCHER_DIR = Path.home() / ".local" / "bin"
CONFIG_PATH = CONFIG_DIR / "config.json"
CACHE_PATH = CACHE_DIR / "models.json"
# Launchers use a separate, ids-only cache: they only need liveness, and keeping
# the schemas apart means a launcher refresh can never degrade `list` metadata.
ALIVE_CACHE_PATH = CACHE_DIR / "alive.json"
# Results of the live request probe: {model_id: {"ok": bool, "code": int,
# "error": str, "at": epoch}}. Probed on demand, never trusted forever.
PROBE_CACHE_PATH = CACHE_DIR / "probe.json"
BENCHMARK_CACHE_PATH = CACHE_DIR / "benchmark_matrix.json"
LEDGER_PATH = CACHE_DIR / "usage_ledger.jsonl"


# agy subcommands: never inject a default --model in front of these.
AGY_SUBCOMMANDS = {
    "models", "help", "version", "changelog", "install", "mcp", "plugin",
    "plugins", "agent", "agents", "acp", "mic-serve", "update", "remote-control",
    "usage", "conversations",
}


def is_router_profile(profile: dict) -> bool:
    """Return True when profile declares a v2 multi-upstream router profile."""
    return isinstance(profile, dict) and profile.get("kind") == "router"


def load_shipped_profiles() -> dict[str, dict]:
    """Load bundled shipped profile JSON documents (checkout ``profiles/`` or wheel data)."""
    from importlib import resources

    shipped: dict[str, dict] = {}
    checkout_dir = TOOL_DIR / "profiles"
    if checkout_dir.is_dir():
        for path in sorted(checkout_dir.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if isinstance(data, dict):
                shipped[path.stem] = data
        if shipped:
            return shipped

    try:
        pkg_dir = resources.files("agy_bridge") / "data" / "profiles"
        for entry in sorted(pkg_dir.iterdir(), key=lambda e: e.name):
            if not entry.name.endswith(".json"):
                continue
            try:
                data = json.loads(entry.read_text(encoding="utf-8"))
            except Exception:
                continue
            if isinstance(data, dict):
                shipped[entry.name[:-5]] = data
    except Exception:
        pass
    return shipped


def seed_default_profiles(profile_dir: Path | None = None, *, overwrite: bool = False) -> list[Path]:
    """Copy any missing shipped profiles into ``profile_dir`` without overwriting user edits."""
    target_dir = Path(profile_dir) if profile_dir is not None else PROFILE_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    shipped = load_shipped_profiles()
    written: list[Path] = []
    for name, data in sorted(shipped.items()):
        dest = target_dir / (name + ".json")
        if dest.exists() and not overwrite:
            continue
        dest.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        written.append(dest)
    return written

# The order agy appends tier models into the pool (verified empirically).
TIER_APPEND_ORDER = ("flash", "pro", "flash_lite")


# ---------------------------------------------------------------------------
# tiny terminal helpers
# ---------------------------------------------------------------------------

_COLOR = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


def _c(code: str, text: str) -> str:
    return "\033[%sm%s\033[0m" % (code, text) if _COLOR else text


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


def cyan(t: str) -> str:
    return _c("36", t)


def warn(msg: str) -> None:
    sys.stderr.write(yellow("  warning: ") + msg + "\n")


def info(msg: str) -> None:
    sys.stderr.write(dim("  " + msg) + "\n")


def err(msg: str) -> None:
    """Print a credential-redacted error to stderr without exiting."""
    safe_msg = str(redact_secrets(str(msg)))
    sys.stderr.write(red("error: ") + safe_msg + "\n")


def die(msg: str) -> None:
    """Print a credential-redacted error to stderr and exit with code 1."""
    err(msg)
    raise SystemExit(1)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Disable automatic HTTP redirects so Authorization headers never leak cross-origin."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirectHandler())


def _validate_safe_name(value: str, label: str = "name") -> str:
    """Validate a profile, launcher, or subagent identifier (no path traversal or shell metachars)."""
    cleaned = (value or "").strip()
    if not cleaned or ".." in cleaned or not SAFE_NAME_RE.match(cleaned):
        raise ValueError("unsafe %s: %r" % (label, value))
    return cleaned


def _read_http_bounded(resp, max_bytes: int = MAX_API_RESPONSE_BYTES) -> bytes:
    """Read an HTTP response body up to max_bytes."""
    try:
        data = resp.read(max_bytes + 1)
    except TypeError:
        data = resp.read()
    if len(data) > max_bytes:
        raise ValueError("HTTP response exceeded %d byte limit" % max_bytes)
    return data


def _atomic_write_text(path: Path, text: str, *, mode: int = None, dir_mode: int = None) -> None:
    """Atomically write text via mkstemp + fsync + os.replace with optional strict permissions."""
    if dir_mode is not None:
        path.parent.mkdir(parents=True, mode=dir_mode, exist_ok=True)
        try:
            os.chmod(path.parent, dir_mode)
        except OSError:
            pass
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = None
    fd = None
    try:
        fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix="." + path.name + ".", suffix=".tmp")
        tmp_path = Path(tmp_name)
        if mode is not None:
            os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fd = None
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
        tmp_path = None
        if mode is not None:
            try:
                os.chmod(path, mode)
            except OSError:
                pass
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _append_private_line(path: Path, line: str, *, chmod_parent: bool = True) -> None:
    """Append a line to a private (0600) regular file without following symlinks."""
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    if chmod_parent:
        try:
            os.chmod(path.parent, 0o700)
        except OSError:
            pass
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(str(path), flags, 0o600)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError("refusing to append to non-regular file: %s" % path)
        try:
            os.fchmod(fd, 0o600)
        except OSError:
            pass
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        raise
    with os.fdopen(fd, "a", encoding="utf-8") as fh:
        fh.write(line)


# ---------------------------------------------------------------------------
# config
# ---------------------------------------------------------------------------

_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}
_LAN_MDNS_SUFFIXES = (".local", ".lan", ".home.arpa")


def _unwrap_ip(host: str):
    """Parse an IP literal and unwrap IPv4-mapped / 6to4 IPv6 addresses to IPv4."""
    ip = ipaddress.ip_address(host)
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return ip.ipv4_mapped
        if ip.sixtofour is not None:
            return ip.sixtofour
    return ip


def _is_loopback_host(host: str) -> bool:
    """Return True only when host is localhost or a loopback IP address."""
    h = (host or "").strip().lower()
    if h in _LOOPBACK_HOSTS:
        return True
    try:
        return _unwrap_ip(h).is_loopback
    except ValueError:
        return False


def _is_blocked_ip_host(host: str) -> bool:
    """Return True for link-local (cloud metadata SSRF), unspecified, or multicast IPs."""
    h = (host or "").strip().lower()
    if not h:
        return True
    try:
        ip = _unwrap_ip(h)
    except ValueError:
        return False
    return bool(ip.is_link_local or ip.is_unspecified or ip.is_multicast)


def _is_private_lan_host(host: str) -> bool:
    """Return True for private RFC1918/ULA LAN IPs or local mDNS hostnames (excluding loopback/link-local)."""
    h = (host or "").strip().lower()
    if not h or _is_loopback_host(h) or _is_blocked_ip_host(h):
        return False
    try:
        ip = _unwrap_ip(h)
        return bool(ip.is_private and not ip.is_reserved)
    except ValueError:
        pass
    if any(h.endswith(sfx) for sfx in _LAN_MDNS_SUFFIXES):
        if not h.startswith(".") and ".." not in h and all(
            c.isalnum() or c in ".-" for c in h
        ):
            return True
    return False


def _validate_gateway_url(url: str, *, allow_lan: bool = False) -> str:
    """Validate that a gateway URL is a well-formed https:// (or loopback / opt-in LAN http://) URL."""
    u = (url or "").strip()
    if not u or any(ord(c) <= 0x20 or ord(c) == 0x7F for c in u):
        raise ValueError("gateway_url must be a non-empty URL without whitespace or control characters")
    if any(ch in u for ch in ('"', "'", "`", "$", ";", "|")):
        raise ValueError("gateway_url contains unsafe characters")
    p = urllib.parse.urlsplit(u)
    if p.scheme not in ("https", "http"):
        raise ValueError("gateway_url must use https:// (or loopback http://)")
    if not p.hostname:
        raise ValueError("gateway_url must include a valid hostname")
    if p.username is not None or p.password is not None:
        raise ValueError("gateway_url must not contain embedded userinfo")
    if p.fragment:
        raise ValueError("gateway_url must not contain a fragment")
    try:
        port = p.port
    except ValueError as exc:
        raise ValueError("gateway_url contains an invalid port") from exc
    if port is not None and not (1 <= port <= 65535):
        raise ValueError("gateway_url port out of range")
    if _is_blocked_ip_host(p.hostname):
        raise ValueError("gateway_url host is a blocked link-local, unspecified, or multicast address")
    if p.scheme == "http":
        if _is_loopback_host(p.hostname):
            pass
        elif allow_lan and _is_private_lan_host(p.hostname):
            pass
        elif allow_lan:
            raise ValueError(
                "http:// with --allow-lan is only permitted for loopback or private RFC1918/.local LAN hosts; "
                "remote hosts must use https://"
            )
        else:
            raise ValueError(
                "http:// gateway_url is only permitted for loopback hosts "
                "(pass --allow-lan for private LAN hosts, or use https://)"
            )
    elif p.scheme == "https" and not allow_lan and _is_private_lan_host(p.hostname):
        raise ValueError(
            "https:// to private RFC1918/.local LAN hosts requires --allow-lan"
        )
    return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path.rstrip("/"), p.query, ""))


def _validate_api_key(key: str) -> str:
    """Reject API keys with control characters or internal whitespace (HTTP header safety)."""
    cleaned = (key or "").strip()
    if not cleaned:
        return ""
    if any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in cleaned):
        raise ValueError("API key contains whitespace or control characters")
    return cleaned


def load_config() -> dict:
    cfg = {
        "gateway_url": DEFAULT_GATEWAY,
        "api_key": "",
        "cache_ttl": DEFAULT_TTL,
        "model_cap": CAP_FALLBACK,
    }
    try:
        st = os.lstat(CONFIG_PATH)
    except FileNotFoundError:
        return cfg
    except OSError as exc:
        warn("could not stat config %s: %s" % (CONFIG_PATH, exc))
        return cfg

    if stat.S_ISLNK(st.st_mode):
        warn("config %s is a symlink; refusing to load untrusted config" % CONFIG_PATH)
        return cfg
    if hasattr(os, "getuid") and st.st_uid != os.getuid():
        warn("config %s is not owned by current user; ignoring stored api_key" % CONFIG_PATH)
        return cfg
    if (st.st_mode & 0o077) != 0:
        warn("config %s has overly permissive mode %04o (expected 0600)" % (CONFIG_PATH, stat.S_IMODE(st.st_mode)))

    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
            stored = json.load(fh)
        if isinstance(stored, dict):
            cfg.update({k: v for k, v in stored.items() if v is not None})
        else:
            warn("config %s is not a JSON object; using defaults" % CONFIG_PATH)
    except (OSError, ValueError) as exc:
        warn("could not parse config %s (%s); using defaults" % (CONFIG_PATH, exc))
        return cfg

    try:
        cfg["gateway_url"] = _validate_gateway_url(str(cfg.get("gateway_url") or DEFAULT_GATEWAY))
    except ValueError as exc:
        die("invalid gateway_url in %s (%s); refusing to fall back to default gateway" % (CONFIG_PATH, exc))
    return cfg


def save_config(cfg: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, mode=0o700, exist_ok=True)
    os.chmod(CONFIG_DIR, 0o700)
    tmp_path = None
    fd = None
    try:
        fd, tmp_name = tempfile.mkstemp(dir=str(CONFIG_DIR), prefix=".config.", suffix=".tmp")
        tmp_path = Path(tmp_name)
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fd = None
            json.dump(cfg, fh, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, CONFIG_PATH)
        tmp_path = None
        os.chmod(CONFIG_PATH, 0o600)
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except OSError:
                pass


def resolve_api_key(cfg: dict, prompt: bool = False, save: bool = None) -> str:
    """Environment wins, then the config file, then (optionally) an interactive prompt.

    When `prompt=True`, keys are kept ephemeral by default unless `save=True` is
    passed explicitly or the user confirms saving to `CONFIG_PATH`.
    """
    env_raw = os.environ.get("NEAR_AI_KEY", "")
    if env_raw.strip():
        return _validate_api_key(env_raw)
    cfg_raw = cfg.get("api_key") or ""
    if cfg_raw.strip():
        return _validate_api_key(cfg_raw)
    if prompt and sys.stdin.isatty():
        try:
            entered = _validate_api_key(getpass.getpass("NEAR AI API key (sk-...): "))
        except (EOFError, KeyboardInterrupt):
            entered = ""
        except ValueError as exc:
            warn(str(exc))
            entered = ""
        if entered:
            should_save = save
            if should_save is None:
                try:
                    ans = input("Save API key to %s (mode 0600)? [y/N]: " % CONFIG_PATH).strip().lower()
                    should_save = ans in ("y", "yes")
                except (EOFError, KeyboardInterrupt):
                    should_save = False
            if should_save:
                updated = dict(cfg)
                updated["api_key"] = entered
                save_config(updated)
                cfg["api_key"] = entered
                info("stored in %s (mode 600)" % CONFIG_PATH)
            else:
                info("using API key for this session only (not saved to disk)")
            return entered
    return ""


# ---------------------------------------------------------------------------
# catalog: fetch + cache
# ---------------------------------------------------------------------------



