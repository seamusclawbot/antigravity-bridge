"""Symlink-safe atomic file writer shared by snapshots and artifact sinks."""
from __future__ import annotations

import os
import stat
import sys
import tempfile
from pathlib import Path

# OS-level top-level symlinks on macOS (/var -> /private/var, /tmp -> /private/tmp,
# /etc -> /private/etc) so tempfile.TemporaryDirectory() paths are not falsely rejected.
_MACOS_OS_SYMLINKS = frozenset({"/var", "/tmp", "/etc"})


def _is_os_level_symlink(path: Path) -> bool:
    if sys.platform != "darwin":
        return False
    return len(path.parts) == 2 and str(path) in _MACOS_OS_SYMLINKS


def _walk_existing_ancestors_no_symlinks(start: Path) -> None:
    """Reject any symlink component along ``start`` downward from ``/``."""
    parts = start.parts
    if not parts:
        return
    cur = Path(parts[0])
    for part in parts[1:]:
        if part in ("", "."):
            continue
        if part == "..":
            cur = cur.parent
            continue
        cur = cur / part
        if _is_os_level_symlink(cur):
            continue
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            break
        if stat.S_ISLNK(st.st_mode):
            raise ValueError(f"Refusing to write through symlink parent: {cur}")


def _validate_safe_destination(
    dest: Path,
    *,
    allowed_root: Path | None = None,
    overwrite: bool = True,
) -> tuple[Path, Path | None]:
    """Validate destination path against symlinks, non-regular files, and root escape.

    Returns ``(raw_dest, root_real)`` where ``raw_dest`` is anchored without calling
    ``resolve()`` on the destination itself (preserving symlink detection).
    """
    raw_dest = Path(dest).expanduser()
    if not raw_dest.is_absolute():
        raw_dest = Path.cwd() / raw_dest

    root_real: Path | None = None
    if allowed_root is not None:
        root_raw = Path(allowed_root).expanduser()
        if not root_raw.is_absolute():
            root_raw = Path.cwd() / root_raw
        root_real = root_raw.resolve(strict=False)

        dest_parent_real = raw_dest.parent.resolve(strict=False)
        try:
            dest_parent_real.relative_to(root_real)
        except ValueError as exc:
            raise ValueError(
                f"Destination escapes allowed root {root_real}: {dest}"
            ) from exc

        # Pick matching lexical prefix (raw root vs resolved root) and inspect
        # every parent component strictly below that root for symlinks.
        matched_prefix: Path | None = None
        rel_parts: tuple[str, ...] = ()
        for candidate_root in (root_raw, root_real):
            try:
                rel = raw_dest.relative_to(candidate_root)
                matched_prefix = candidate_root
                rel_parts = rel.parts
                break
            except ValueError:
                continue

        if matched_prefix is not None and ".." not in rel_parts:
            cur = matched_prefix
            for part in rel_parts[:-1]:
                if part in ("", "."):
                    continue
                cur = cur / part
                if _is_os_level_symlink(cur):
                    continue
                try:
                    st = os.lstat(cur)
                except FileNotFoundError:
                    break
                if stat.S_ISLNK(st.st_mode):
                    raise ValueError(
                        f"Refusing to traverse symlink parent component: {cur}"
                    )
        else:
            # Lexical mismatch (e.g. '..' inside path) — check all ancestors.
            _walk_existing_ancestors_no_symlinks(raw_dest.parent)
    else:
        _walk_existing_ancestors_no_symlinks(raw_dest.parent)

    # Also ensure the immediate target itself is not a symlink or non-regular file.
    try:
        st = os.lstat(raw_dest)
    except FileNotFoundError:
        st = None
    if st is not None:
        if stat.S_ISLNK(st.st_mode):
            raise ValueError(f"Refusing to write to symlink destination: {raw_dest}")
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(
                f"Destination exists and is not a regular file: {raw_dest}"
            )
        if not overwrite:
            raise FileExistsError(f"Destination already exists: {raw_dest}")

    return raw_dest, root_real


def safe_atomic_write_text(
    dest: Path,
    text: str,
    *,
    mode: int = 0o600,
    allowed_root: Path | None = None,
    overwrite: bool = True,
) -> Path:
    """Atomically write UTF-8 text to ``dest`` without following symlinks.

    Creates a same-directory temporary file with permissions ``mode``, writes and
    fsyncs UTF-8 content, then atomically replaces ``dest``. Rejects symlink
    targets, symlink parent components, non-regular existing targets, and paths
    escaping ``allowed_root``.
    """
    raw_dest, root_real = _validate_safe_destination(
        dest,
        allowed_root=allowed_root,
        overwrite=overwrite,
    )

    raw_dest.parent.mkdir(parents=True, exist_ok=True)
    if raw_dest.parent.is_symlink() and not _is_os_level_symlink(raw_dest.parent):
        raise ValueError(f"Refusing to write into symlink parent: {raw_dest.parent}")
    if root_real is not None:
        try:
            raw_dest.parent.resolve().relative_to(root_real)
        except ValueError as exc:
            raise ValueError(
                f"Destination escapes allowed root {root_real}: {dest}"
            ) from exc

    fd: int | None = None
    tmp_path: Path | None = None
    try:
        fd, tmp_name = tempfile.mkstemp(
            dir=str(raw_dest.parent),
            prefix=f".{raw_dest.name}.",
            suffix=".tmp",
        )
        tmp_path = Path(tmp_name)
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fd = None
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())

        # Re-verify destination immediately before replace.
        try:
            st = os.lstat(raw_dest)
        except FileNotFoundError:
            st = None
        if st is not None:
            if stat.S_ISLNK(st.st_mode):
                raise ValueError(
                    f"Refusing to write to symlink destination: {raw_dest}"
                )
            if not stat.S_ISREG(st.st_mode):
                raise ValueError(
                    f"Destination exists and is not a regular file: {raw_dest}"
                )
            if not overwrite:
                raise FileExistsError(f"Destination already exists: {raw_dest}")

        os.replace(tmp_path, raw_dest)
        tmp_path = None
        try:
            os.chmod(raw_dest, mode)
        except OSError:
            pass
        return raw_dest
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
