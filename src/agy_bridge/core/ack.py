"""Streaming-safe direct-write artifact sink and bounded tiny-ack JSON contract."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
import sys
import tempfile
from pathlib import Path
from typing import Any

from agy_bridge.attestation.evidence import redact_secrets
from agy_bridge.core.fs_safe import _is_os_level_symlink, _validate_safe_destination
from agy_bridge.core.ledger import _detect_process_worktree
from agy_bridge.core.privacy import redact_text_secrets, scan_text_for_secrets
from agy_bridge.core.trust import TrustDescriptor

ACK_SCHEMA_VERSION = 1
MAX_ACK_BYTES = 2048
MAX_ACK_SUMMARY_CHARS = 256
MAX_ACK_METRIC_STR_CHARS = 80

DELEGATION_RECEIPT_SCHEMA_VERSION = 1
MAX_DELEGATION_RECEIPT_BYTES = 1024
MAX_DELEGATION_SUMMARY_CHARS = 160
_DELEGATION_POLICY_VERDICTS = frozenset({"passed", "redacted", "blocked", "failed"})
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_PATH_LEAK_RE = re.compile(r"(?:/Users/|/home/|/private/|[A-Za-z]:\\)")


def _sanitize_text(text: str) -> str:
    """Redact credentials/secrets and collapse control whitespace."""
    raw = str(text or "")
    redacted = str(redact_secrets(raw))
    redacted, _hits = redact_text_secrets(redacted)
    return " ".join(redacted.replace("\r", " ").replace("\n", " ").replace("\t", " ").split())


def _truncate_chars(text: str, max_chars: int) -> str:
    if max_chars <= 0:
        return ""
    if len(text) <= max_chars:
        return text
    if max_chars <= 3:
        return text[:max_chars]
    return text[: max_chars - 3].rstrip() + "..."


def _sanitize_summary(summary: str, max_chars: int = MAX_ACK_SUMMARY_CHARS) -> str:
    return _truncate_chars(_sanitize_text(summary), max_chars)


def _sanitize_metrics(metrics: dict[str, Any] | None) -> dict[str, Any]:
    """Filter ``metrics`` to safe scalar values only."""
    if not isinstance(metrics, dict):
        return {}
    clean: dict[str, Any] = {}
    for key, val in metrics.items():
        if not isinstance(key, str) or not key.strip():
            continue
        clean_key = key.strip()[:64]
        if val is None or isinstance(val, bool) or isinstance(val, int):
            clean[clean_key] = val
        elif isinstance(val, float):
            clean[clean_key] = val if math.isfinite(val) else None
        elif isinstance(val, str):
            clean[clean_key] = _truncate_chars(_sanitize_text(val), MAX_ACK_METRIC_STR_CHARS)
    return clean


def _current_worktree_label() -> str | None:
    try:
        wt, branch = _detect_process_worktree()
        return (branch or wt or None)
    except Exception:
        return None


def _recheck_destination_before_replace(raw_dest: Path, *, overwrite: bool) -> None:
    try:
        st = os.lstat(raw_dest)
    except FileNotFoundError:
        st = None
    if st is not None:
        if stat.S_ISLNK(st.st_mode):
            raise ValueError(f"Refusing to write to symlink destination: {raw_dest}")
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f"Destination exists and is not a regular file: {raw_dest}")
        if not overwrite:
            raise FileExistsError(f"Destination already exists: {raw_dest}")


class ArtifactSink:
    """Stream chunks directly to a same-directory ``0o600`` temp file and replace atomically.

    Validates symlink safety and optional ``allowed_root`` containment before creating
    directories or files, counts UTF-8 bytes incrementally without buffering the full
    artifact in RAM, and always removes the temp file on abort or error.
    """

    def __init__(
        self,
        dest: str | Path,
        *,
        mode: int = 0o600,
        allowed_root: str | Path | None = None,
        overwrite: bool = True,
    ) -> None:
        self.dest = Path(dest)
        self.mode = mode
        self.allowed_root = Path(allowed_root) if allowed_root is not None else None
        self.overwrite = overwrite
        self._raw_dest: Path | None = None
        self._root_real: Path | None = None
        self._tmp_path: Path | None = None
        self._fh: Any = None
        self._bytes = 0
        self._hasher = hashlib.sha256()
        self._committed = False
        self._aborted = False

    @property
    def bytes_written(self) -> int:
        return self._bytes

    @property
    def sha256_hex(self) -> str:
        return self._hasher.hexdigest()

    @property
    def path(self) -> Path | None:
        return self._raw_dest

    def open(self) -> "ArtifactSink":
        if self._fh is not None or self._committed or self._aborted:
            raise RuntimeError("ArtifactSink cannot be reopened")
        raw_dest, root_real = _validate_safe_destination(
            self.dest,
            allowed_root=self.allowed_root,
            overwrite=self.overwrite,
        )
        raw_dest.parent.mkdir(parents=True, exist_ok=True)
        if raw_dest.parent.is_symlink() and not _is_os_level_symlink(raw_dest.parent):
            raise ValueError(f"Refusing to write into symlink parent: {raw_dest.parent}")
        if root_real is not None:
            try:
                raw_dest.parent.resolve().relative_to(root_real)
            except ValueError as exc:
                raise ValueError(
                    f"Destination escapes allowed root {root_real}: {self.dest}"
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
            os.fchmod(fd, self.mode)
            fh = os.fdopen(fd, "wb")
            fd = None
        except BaseException:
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
            raise

        self._raw_dest = raw_dest
        self._root_real = root_real
        self._tmp_path = tmp_path
        self._fh = fh
        return self

    def write_chunk(self, text: str) -> int:
        if self._fh is None or self._committed or self._aborted:
            raise RuntimeError("ArtifactSink is not open for writing")
        data = text.encode("utf-8")
        if data:
            self._fh.write(data)
            self._hasher.update(data)
            self._bytes += len(data)
        return len(data)

    def commit(self) -> tuple[Path, int]:
        if self._committed:
            assert self._raw_dest is not None
            return self._raw_dest, self._bytes
        if self._aborted or self._fh is None or self._tmp_path is None or self._raw_dest is None:
            raise RuntimeError("ArtifactSink is not open for commit")
        try:
            self._fh.flush()
            os.fsync(self._fh.fileno())
            self._fh.close()
            self._fh = None
            _recheck_destination_before_replace(self._raw_dest, overwrite=self.overwrite)
            os.replace(self._tmp_path, self._raw_dest)
            self._tmp_path = None
            self._committed = True
            try:
                os.chmod(self._raw_dest, self.mode)
            except OSError:
                pass
            return self._raw_dest, self._bytes
        except BaseException:
            self.abort()
            raise

    def abort(self) -> None:
        self._aborted = True
        if self._fh is not None:
            try:
                self._fh.close()
            except OSError:
                pass
            self._fh = None
        if self._tmp_path is not None:
            try:
                self._tmp_path.unlink()
            except OSError:
                pass
            self._tmp_path = None

    def __enter__(self) -> "ArtifactSink":
        return self.open()

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        if not self._committed:
            self.abort()
        return False


def serialize_tiny_ack(ack: dict[str, Any]) -> str:
    """Serialize a tiny ack dictionary to compact single-line JSON."""
    return json.dumps(ack, separators=(",", ":"), ensure_ascii=False)


def _encoded_ack_size(ack: dict[str, Any]) -> int:
    return len((serialize_tiny_ack(ack) + "\n").encode("utf-8"))


def build_tiny_ack(
    *,
    status: str,
    command: str,
    artifact: str | None,
    bytes_written: int,
    summary: str,
    metrics: dict[str, Any] | None = None,
    worktree: str | None = None,
) -> dict[str, Any]:
    """Build a bounded, redacted tiny-ack JSON payload guaranteed ``<= 2048`` UTF-8 bytes."""
    norm_status = str(status or "error").strip().lower()
    if norm_status not in ("ok", "error"):
        norm_status = "error"
    resolved_wt = worktree if worktree is not None else _current_worktree_label()
    clean_wt = _truncate_chars(_sanitize_text(resolved_wt), 80) if resolved_wt else None
    clean_summary = _sanitize_summary(summary, MAX_ACK_SUMMARY_CHARS)
    clean_metrics = _sanitize_metrics(metrics)

    ack: dict[str, Any] = {
        "schema_version": ACK_SCHEMA_VERSION,
        "status": norm_status,
        "command": _truncate_chars(_sanitize_text(command), 64),
        "artifact": str(artifact) if artifact is not None else None,
        "bytes": max(0, int(bytes_written)),
        "summary": clean_summary,
        "metrics": clean_metrics,
        "worktree": clean_wt,
    }

    # Guarantee total serialized UTF-8 line size <= MAX_ACK_BYTES.
    if _encoded_ack_size(ack) > MAX_ACK_BYTES:
        lo, hi = 0, len(clean_summary)
        best = ""
        while lo <= hi:
            mid = (lo + hi) // 2
            candidate = _truncate_chars(clean_summary, mid)
            ack["summary"] = candidate
            if _encoded_ack_size(ack) <= MAX_ACK_BYTES:
                best = candidate
                lo = mid + 1
            else:
                hi = mid - 1
        ack["summary"] = best

    while _encoded_ack_size(ack) > MAX_ACK_BYTES and ack["metrics"]:
        last_key = next(reversed(ack["metrics"]))
        del ack["metrics"][last_key]

    if _encoded_ack_size(ack) > MAX_ACK_BYTES and isinstance(ack["artifact"], str):
        art = ack["artifact"]
        lo, hi = 0, len(art)
        best_art = ""
        while lo <= hi:
            mid = (lo + hi) // 2
            cand_art = art[-mid:] if mid > 0 else ""
            ack["artifact"] = cand_art
            if _encoded_ack_size(ack) <= MAX_ACK_BYTES:
                best_art = cand_art
                lo = mid + 1
            else:
                hi = mid - 1
        ack["artifact"] = best_art or None

    return ack


def emit_tiny_ack(ack: dict[str, Any], stream: Any = None) -> None:
    """Write a single compact JSON ack line to stdout (or provided stream)."""
    target = sys.stdout if stream is None else stream
    target.write(serialize_tiny_ack(ack) + "\n")
    target.flush()


def default_pro_exec_summary(
    model: str,
    bytes_written: int,
    prompt_tokens: int,
    completion_tokens: int,
) -> str:
    return (
        f"Completed with {model} ({bytes_written} bytes, "
        f"{prompt_tokens} in / {completion_tokens} out)."
    )


def default_council_summary(
    succeeded: int,
    total: int,
    consensus: int,
    unique: int,
) -> str:
    return (
        f"Review completed with {succeeded}/{total} models "
        f"({consensus} consensus, {unique} unique)."
    )


def build_delegation_receipt(
    *,
    status: str,
    task_class: str,
    trust: TrustDescriptor,
    artifact_sha256: str | None,
    bytes_written: int,
    summary: str,
    findings_count: int = 0,
    policy_verdict: str = "passed",
) -> dict[str, Any]:
    """Build a minimal allowlisted UC16 delegation receipt guaranteed ``<= 1024`` UTF-8 bytes.

    Strictly excludes filesystem paths, worktree/branch labels, account IDs,
    and raw prompt text. Distinct from ``build_tiny_ack()``.
    """
    norm_status = str(status or "").strip().lower()
    if norm_status not in ("ok", "error"):
        raise ValueError(f"Invalid delegation receipt status: {status!r} (expected 'ok' or 'error')")

    norm_verdict = str(policy_verdict or "").strip().lower()
    if norm_verdict not in _DELEGATION_POLICY_VERDICTS:
        raise ValueError(
            f"Invalid policy_verdict: {policy_verdict!r} "
            f"(expected one of {', '.join(sorted(_DELEGATION_POLICY_VERDICTS))})"
        )

    if not isinstance(trust, TrustDescriptor):
        raise TypeError(f"trust must be a TrustDescriptor, got {type(trust).__name__}")

    if artifact_sha256 is not None:
        if not isinstance(artifact_sha256, str) or not _SHA256_HEX_RE.match(artifact_sha256):
            raise ValueError(
                "artifact_sha256 must be None or a 64-character lowercase hex SHA-256 digest"
            )

    raw_task_class = str(task_class or "")
    sanitized_task_class = _sanitize_text(raw_task_class)
    if scan_text_for_secrets(raw_task_class) or _PATH_LEAK_RE.search(raw_task_class):
        clean_task_class = "redacted"
    elif scan_text_for_secrets(sanitized_task_class) or _PATH_LEAK_RE.search(sanitized_task_class):
        clean_task_class = "redacted"
    else:
        clean_task_class = _truncate_chars(sanitized_task_class, 64) or "unspecified"

    raw_summary = str(summary or "")
    sanitized_summary = _sanitize_text(raw_summary)
    if (
        scan_text_for_secrets(raw_summary)
        or _PATH_LEAK_RE.search(raw_summary)
        or scan_text_for_secrets(sanitized_summary)
        or _PATH_LEAK_RE.search(sanitized_summary)
    ):
        clean_summary = "Summary redacted."
    else:
        clean_summary = _truncate_chars(sanitized_summary, MAX_DELEGATION_SUMMARY_CHARS)

    receipt: dict[str, Any] = {
        "schema_version": DELEGATION_RECEIPT_SCHEMA_VERSION,
        "kind": "delegation_receipt",
        "status": norm_status,
        "task_class": clean_task_class,
        "trust": trust.to_dict(),
        "artifact_sha256": artifact_sha256,
        "bytes": max(0, int(bytes_written)),
        "findings_count": max(0, int(findings_count)),
        "policy_verdict": norm_verdict,
        "summary": clean_summary,
    }

    if _encoded_ack_size(receipt) > MAX_DELEGATION_RECEIPT_BYTES:
        lo, hi = 0, len(clean_summary)
        best = ""
        while lo <= hi:
            mid = (lo + hi) // 2
            candidate = _truncate_chars(clean_summary, mid)
            receipt["summary"] = candidate
            if _encoded_ack_size(receipt) <= MAX_DELEGATION_RECEIPT_BYTES:
                best = candidate
                lo = mid + 1
            else:
                hi = mid - 1
        receipt["summary"] = best

    return receipt
