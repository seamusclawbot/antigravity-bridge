"""Install the opt-in MCP App.

The wrapper pins sys.executable. After moving or removing the interpreter
or venv, run 'agy-bridge ui setup --force'.
"""
import importlib.resources
import json
import os
import shlex
import sys
from pathlib import Path

from agy_bridge.core.config import VERSION
from agy_bridge.core.fs_safe import safe_atomic_write_text
from .base import check_peer_plugin_installed

NAME = "agy-bridge-ui"
SERVER = "bin/agy-bridge-ui-server"
LOGO = "assets/logo.svg"
FILES = ("plugin.json", "mcp_config.json", SERVER, LOGO)


def _load_packaged_logo() -> str:
    return importlib.resources.files("agy_bridge.resources").joinpath(
        "assets", "logo.svg"
    ).read_text(encoding="utf-8")


def _root(plugin_dir):
    root = Path(plugin_dir or os.environ.get("AGY_BRIDGE_UI_PLUGIN_DIR")
                or Path.home() / ".gemini/config/plugins" / NAME).expanduser()
    if any(d.is_symlink() for d in (root, root / "bin", root / "assets")):
        raise ValueError("Unsafe plugin directory")
    return root


def get_ui_plugin_status(plugin_dir=None):
    return check_peer_plugin_installed(_root(plugin_dir), FILES)


def install_ui_plugin(plugin_dir=None, force=False, dry_run=False):
    root = _root(plugin_dir)
    python = shlex.quote(os.path.abspath(sys.executable))
    manifest = dict(name=NAME, version=VERSION, description="Antigravity Bridge Assistant", logo=LOGO)
    server = dict(command="bash", args=["${PLUGIN_ROOT}/" + SERVER])
    files = {
        FILES[0]: json.dumps(manifest, indent=2) + "\n",
        FILES[1]: json.dumps({"mcpServers": {"assistant": server}}, indent=2) + "\n",
        SERVER: (
            "#!/usr/bin/env bash\n"
            "# Pinned interpreter. If moved or removed, run 'agy-bridge ui setup --force'.\n"
            f'exec {python} -m agy_bridge.cli.main mcp-serve --enable-ui "$@"\n'
        ),
        LOGO: _load_packaged_logo(),
    }
    written, skipped = [], []
    for name, content in files.items():
        path = root / name
        if path.exists() and not force:
            skipped.append(str(path))
            continue
        if not dry_run:
            safe_atomic_write_text(path, content, mode=0o755 if name == SERVER else 0o644,
                                   allowed_root=root, overwrite=force)
        written.append(str(path))
    return dict(target_dir=str(root), written=written, skipped=skipped, dry_run=dry_run)


def uninstall_ui_plugin(plugin_dir=None, dry_run=False):
    root = _root(plugin_dir)
    manifest = root / "plugin.json"
    if manifest.is_symlink():
        raise ValueError("Unrecognized plugin manifest")
    exists = manifest.is_file()
    if not exists and manifest.exists():
        raise ValueError("Refusing to remove non-file plugin entry")
    if exists:
        try:
            metadata = json.loads(manifest.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError("Unrecognized plugin manifest") from exc
        if not isinstance(metadata, dict) or metadata.get("name") != NAME:
            raise ValueError("Unrecognized plugin manifest")
        if not dry_run:
            for name in reversed(FILES):
                path = root / name
                if path.is_symlink() or path.is_file():
                    path.unlink()
                elif path.exists():
                    raise ValueError("Refusing to remove non-file plugin entry")
            for directory in (root / "assets", root / "bin", root):
                if directory.is_dir() and not directory.is_symlink() and not any(directory.iterdir()):
                    directory.rmdir()
    return dict(target_dir=str(root), removed=exists, dry_run=dry_run)


def cmd_ui(args):
    try:
        if args.ui_action == "setup":
            result = install_ui_plugin(args.plugin_dir, args.force, args.dry_run)
        elif args.ui_action == "uninstall":
            result = uninstall_ui_plugin(args.plugin_dir, args.dry_run)
        else:
            result = get_ui_plugin_status(args.plugin_dir)
    except (ValueError, OSError) as exc:
        print(json.dumps({"error": str(exc)}) if args.json_out else str(exc))
        return 1
    print(json.dumps(result, indent=2) if args.json_out else "\n".join(
        f"{key} = {value}" for key, value in result.items()))
    return 0
