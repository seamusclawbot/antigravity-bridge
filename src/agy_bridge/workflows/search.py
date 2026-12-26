"""Private hardware-TEE semantic code search (`agy-bridge search index` / `query`)."""
from __future__ import annotations

import fnmatch
import hashlib
import http.client
import json
import math
import os
import re
import sqlite3
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from agy_bridge.attestation.evidence import redact_secrets
from agy_bridge.core.catalog import load_catalog
from agy_bridge.core.config import (
    DEFAULT_GATEWAY,
    _NO_REDIRECT_OPENER,
    _read_http_bounded,
    _validate_gateway_url,
    bold,
    dim,
    err,
    green,
    load_config,
    resolve_api_key,
    warn,
)
from agy_bridge.core.ledger import record_ledger_entry
from agy_bridge.workflows.council import require_tee_model

DEFAULT_EMBED_MODEL = "Qwen/Qwen3-Embedding-0.6B"
DEFAULT_RERANK_MODEL = "Qwen/Qwen3-Reranker-0.6B"
DEFAULT_LOCAL_EMBED_MODEL = "google/embeddinggemma-2"
VALID_SEARCH_BACKENDS = ("tee", "local")
DEFAULT_LOCAL_EMBED_URL = "http://127.0.0.1:8090/v1"
DEFAULT_INDEX_FILENAME = ".agy_search_index.sqlite"
MEDIA_SIDECAR_EXTS = frozenset({".caption.txt", ".transcript.txt", ".ocr.txt"})

MAX_INDEX_FILE_BYTES = 256 * 1024
MAX_SEARCH_RESPONSE_BYTES = 8 * 1024 * 1024
DEFAULT_CHUNK_LINES = 60
DEFAULT_OVERLAP_LINES = 10
DEFAULT_MAX_CHUNK_CHARS = 4000

DEFAULT_EXCLUDED_DIRS = frozenset({
    ".git",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "dist",
    "build",
})

SECRET_FILE_EXACT = frozenset({
    ".env",
    "credentials.json",
    "secrets.json",
    "secrets.yaml",
    "secrets.yml",
    "id_rsa",
    "id_ed25519",
    "id_dsa",
    "id_ecdsa",
    ".netrc",
    ".npmrc",
    ".pypirc",
})

SECRET_FILE_PREFIXES = (
    ".env.",
    "service-account",
)

SECRET_OR_BINARY_EXTS = frozenset({
    ".pem",
    ".key",
    ".p12",
    ".pfx",
    ".jks",
    ".keystore",
    ".kdbx",
    ".sqlite",
    ".db",
    ".pyc",
    ".pyo",
    ".so",
    ".dylib",
    ".dll",
    ".exe",
    ".bin",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".pdf",
    ".zip",
    ".tar",
    ".gz",
    ".gguf",
    ".safetensors",
    ".mp3",
    ".wav",
    ".m4a",
    ".mp4",
    ".ogg",
    ".flac",
    ".webm",
})


def is_secret_or_binary_path(rel_path: Path) -> bool:
    """Return True if ``rel_path`` matches a secret/credential or binary file pattern."""
    name_low = rel_path.name.lower()
    if name_low in SECRET_FILE_EXACT:
        return True
    if any(name_low.startswith(pref) for pref in SECRET_FILE_PREFIXES):
        return True
    if ".secret." in name_low or ".secrets." in name_low:
        return True
    if rel_path.suffix.lower() in SECRET_OR_BINARY_EXTS:
        return True
    return False


def _load_gitignore_rules(root: Path) -> list[tuple[bool, bool, str]]:
    """Parse ``<root>/.gitignore`` into ``(negated, dir_only, pattern)`` tuples."""
    gi = root / ".gitignore"
    if not gi.is_file() or gi.is_symlink():
        return []
    rules: list[tuple[bool, bool, str]] = []
    try:
        raw_lines = gi.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    for raw in raw_lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        negated = line.startswith("!")
        if negated:
            line = line[1:].strip()
        if not line:
            continue
        dir_only = line.endswith("/")
        pat = line.strip("/")
        if pat:
            rules.append((negated, dir_only, pat))
    return rules


def _match_gitignore_pattern(rel_posix: str, name: str, pat: str) -> bool:
    """Match a single gitignore pattern against a relative POSIX path or basename."""
    if "/" not in pat:
        return fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(rel_posix, pat)
    if pat.startswith("**/"):
        sub = pat[3:]
        return fnmatch.fnmatch(rel_posix, sub) or fnmatch.fnmatch(rel_posix, f"*/{sub}")
    return fnmatch.fnmatch(rel_posix, pat)


def is_gitignored(rel_path: Path, *, is_dir: bool, rules: list[tuple[bool, bool, str]]) -> bool:
    """Evaluate parsed ``.gitignore`` rules for ``rel_path``."""
    if not rules:
        return False
    rel_posix = rel_path.as_posix()
    name = rel_path.name
    ignored = False
    for negated, dir_only, pat in rules:
        if dir_only and not is_dir:
            # Also ignore files under an ignored directory pattern.
            parts = rel_path.parts[:-1]
            matched = any(fnmatch.fnmatch(part, pat) for part in parts)
        else:
            matched = _match_gitignore_pattern(rel_posix, name, pat)
        if matched:
            ignored = not negated
    return ignored


def iter_indexable_files(
    root: Path,
    *,
    max_file_bytes: int = MAX_INDEX_FILE_BYTES,
) -> list[Path]:
    """Walk ``root`` yielding UTF-8 text files while respecting ``.gitignore`` and secret exclusions."""
    resolved_root = root.resolve()
    rules = _load_gitignore_rules(resolved_root)
    results: list[Path] = []

    for dirpath, dirnames, filenames in os.walk(resolved_root, followlinks=False):
        cur_dir = Path(dirpath)
        kept_dirs: list[str] = []
        for dname in sorted(dirnames):
            dpath = cur_dir / dname
            if dpath.is_symlink():
                continue
            if dname in DEFAULT_EXCLUDED_DIRS or dname.endswith(".egg-info"):
                continue
            rel_d = dpath.relative_to(resolved_root)
            if is_gitignored(rel_d, is_dir=True, rules=rules):
                continue
            kept_dirs.append(dname)
        dirnames[:] = kept_dirs

        for fname in sorted(filenames):
            fpath = cur_dir / fname
            if fpath.is_symlink() or not fpath.is_file():
                continue
            if fname == DEFAULT_INDEX_FILENAME:
                continue
            rel_f = fpath.relative_to(resolved_root)
            if is_secret_or_binary_path(rel_f):
                continue
            if is_gitignored(rel_f, is_dir=False, rules=rules):
                continue
            try:
                size = fpath.stat().st_size
                if size <= 0 or size > max_file_bytes:
                    continue
                with fpath.open("rb") as fh:
                    head = fh.read(8192)
                if b"\x00" in head:
                    continue
            except OSError:
                continue
            results.append(fpath)

    return results


def chunk_file_lines(
    rel_path: str,
    text: str,
    *,
    chunk_lines: int = DEFAULT_CHUNK_LINES,
    overlap_lines: int = DEFAULT_OVERLAP_LINES,
    max_chars: int = DEFAULT_MAX_CHUNK_CHARS,
) -> list[dict[str, Any]]:
    """Split file text into overlapping line-numbered chunks."""
    lines = text.splitlines()
    if not lines:
        return []
    step = max(1, chunk_lines - max(0, overlap_lines))
    chunks: list[dict[str, Any]] = []
    idx = 0
    while idx < len(lines):
        end = min(len(lines), idx + chunk_lines)
        snippet = "\n".join(lines[idx:end])
        if len(snippet) > max_chars:
            snippet = snippet[:max_chars]
        if snippet.strip():
            digest = hashlib.sha256(snippet.encode("utf-8", errors="replace")).hexdigest()
            chunks.append({
                "path": rel_path,
                "start_line": idx + 1,
                "end_line": end,
                "content": snippet,
                "content_hash": digest,
            })
        if end >= len(lines):
            break
        idx += step
    return chunks


def _raw_index_path(
    target_dir: Path,
    index_path: str | Path | None = None,
    *,
    model: str | None = None,
    per_model_index: bool = False,
) -> Path:
    """Return the candidate SQLite index path without resolving a symlink on the target file."""
    if index_path is not None and str(index_path).strip():
        expanded = Path(index_path).expanduser()
        return expanded.parent.resolve() / expanded.name
    if per_model_index and model and model.strip():
        short_sha8 = hashlib.sha256(model.strip().encode("utf-8")).hexdigest()[:8]
        return target_dir.resolve() / f".agy_search_index.{short_sha8}.sqlite"
    return target_dir.resolve() / DEFAULT_INDEX_FILENAME


def resolve_model_index_path(
    target_dir: Path,
    *,
    model: str,
    index_path: str | Path | None = None,
) -> Path:
    """Resolve a per-model SQLite index path so different embedding models never collide."""
    if index_path is not None and str(index_path).strip():
        return Path(index_path).expanduser().resolve()
    short_sha8 = hashlib.sha256(model.strip().encode("utf-8")).hexdigest()[:8]
    return target_dir.resolve() / f".agy_search_index.{short_sha8}.sqlite"


def resolve_index_path(target_dir: Path, index_path: str | Path | None = None) -> Path:
    """Resolve the SQLite index path for ``target_dir``."""
    if index_path is not None and str(index_path).strip():
        return Path(index_path).expanduser().resolve()
    return target_dir.resolve() / DEFAULT_INDEX_FILENAME


def _assert_not_symlink_index(raw_db_path: Path) -> None:
    if raw_db_path.is_symlink():
        raise ValueError(f"Refusing symlink search index path: {raw_db_path}")


def _ensure_indexed_at_column(conn: sqlite3.Connection) -> None:
    cols = {row[1] for row in conn.execute("PRAGMA table_info(chunks)").fetchall()}
    if "indexed_at" not in cols:
        conn.execute("ALTER TABLE chunks ADD COLUMN indexed_at REAL NOT NULL DEFAULT 0")
        conn.commit()


def _open_index_db(db_path: Path) -> sqlite3.Connection:
    _assert_not_symlink_index(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS chunks ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "path TEXT NOT NULL, "
        "start_line INTEGER NOT NULL, "
        "end_line INTEGER NOT NULL, "
        "content_hash TEXT NOT NULL, "
        "content TEXT NOT NULL, "
        "embedding_json TEXT NOT NULL, "
        "indexed_at REAL NOT NULL DEFAULT 0)"
    )
    _ensure_indexed_at_column(conn)
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_chunks_loc "
        "ON chunks(path, start_line, end_line)"
    )
    conn.commit()
    try:
        os.chmod(db_path, 0o600)
    except OSError:
        pass
    return conn


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two equal-length vectors in pure Python."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b):
        fx = float(x)
        fy = float(y)
        dot += fx * fy
        na += fx * fx
        nb += fy * fy
    denom = math.sqrt(na) * math.sqrt(nb)
    return (dot / denom) if denom > 0.0 else 0.0


def _post_tee_json(
    url: str,
    payload: dict[str, Any],
    *,
    api_key: str,
    timeout: int = 60,
    purpose: str = "search",
) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "agy-bridge/2.0",
        },
        method="POST",
    )
    try:
        with _NO_REDIRECT_OPENER.open(req, timeout=max(5, int(timeout))) as resp:
            raw = _read_http_bounded(resp, MAX_SEARCH_RESPONSE_BYTES)
    except urllib.error.HTTPError as exc:
        body = exc.read(4096).decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} during {purpose}: {redact_secrets(body)}") from exc
    except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
        raise RuntimeError(f"{purpose} request failed: {redact_secrets(str(exc))}") from exc

    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Invalid JSON from {purpose} endpoint: {exc}") from exc


def _parse_embeddings_response(parsed: dict[str, Any], expected_count: int) -> tuple[list[list[float]], int]:
    def _safe_int(val: Any, default: int = 0) -> int:
        try:
            return int(val or 0)
        except (TypeError, ValueError):
            return default

    data = parsed.get("data") or []
    ordered = sorted(
        (d for d in data if isinstance(d, dict) and isinstance(d.get("embedding"), list)),
        key=lambda d: _safe_int(d.get("index"), 0),
    )
    if len(ordered) != expected_count:
        raise RuntimeError(
            f"Embedding count mismatch: sent {expected_count} chunks, got {len(ordered)} embeddings"
        )
    vectors: list[list[float]] = []
    for item in ordered:
        vec: list[float] = []
        for v in item["embedding"]:
            try:
                fv = float(v)
            except (TypeError, ValueError) as exc:
                raise RuntimeError("Invalid non-numeric embedding value") from exc
            if not math.isfinite(fv):
                raise RuntimeError("Invalid non-finite embedding value")
            vec.append(fv)
        vectors.append(vec)
    usage = parsed.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    tokens = _safe_int(usage.get("prompt_tokens") or usage.get("total_tokens"), 0)
    return vectors, tokens


def fetch_local_embeddings(
    texts: list[str],
    *,
    model: str,
    local_url: str,
    allow_lan: bool = False,
    api_key: str = "",
    timeout: int = 60,
) -> tuple[list[list[float]], int]:
    """Request embeddings from a local/LAN OpenAI-compatible endpoint without calling NEAR AI."""
    if not texts:
        return [], 0
    clean_model = (model or "").strip()
    if not clean_model:
        raise ValueError("Local embedding model ID cannot be empty")
    validated_url = _validate_gateway_url(local_url, allow_lan=allow_lan).rstrip("/")
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "agy-bridge/2.6",
    }
    if api_key and api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    req = urllib.request.Request(
        f"{validated_url}/embeddings",
        data=json.dumps({"model": clean_model, "input": texts}).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with _NO_REDIRECT_OPENER.open(req, timeout=max(5, int(timeout))) as resp:
            raw = _read_http_bounded(resp, MAX_SEARCH_RESPONSE_BYTES)
    except urllib.error.HTTPError as exc:
        body = exc.read(4096).decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} during local embeddings: {redact_secrets(body)}") from exc
    except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
        raise RuntimeError(f"local embeddings request failed: {redact_secrets(str(exc))}") from exc

    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Invalid JSON from local embeddings endpoint: {exc}") from exc
    if not isinstance(parsed, dict):
        raise RuntimeError("Invalid JSON object from local embeddings endpoint")
    return _parse_embeddings_response(parsed, len(texts))


def fetch_embeddings(
    texts: list[str],
    *,
    model: str = DEFAULT_EMBED_MODEL,
    gateway: str | None = None,
    api_key: str | None = None,
    timeout: int = 60,
    catalog: dict[str, Any] | None = None,
) -> tuple[list[list[float]], int]:
    """Request embeddings from a hardware-TEE embedding model."""
    if not texts:
        return [], 0
    cfg = load_config()
    if catalog is None:
        try:
            catalog = load_catalog(cfg, offline=True)
        except (Exception, SystemExit):
            catalog = {"models": []}

    resolved_model = require_tee_model(model, catalog, purpose="private semantic search (embed)")
    resolved_gateway = (gateway or cfg.get("gateway_url") or cfg.get("gateway") or DEFAULT_GATEWAY).strip().rstrip("/")
    _validate_gateway_url(resolved_gateway, allow_lan=False)
    key = api_key if api_key is not None else resolve_api_key(cfg)

    parsed = _post_tee_json(
        f"{resolved_gateway}/embeddings",
        {"model": resolved_model, "input": texts},
        api_key=key,
        timeout=timeout,
        purpose="embeddings",
    )
    return _parse_embeddings_response(parsed, len(texts))


def rerank_documents(
    query: str,
    documents: list[str],
    *,
    model: str = DEFAULT_RERANK_MODEL,
    top_n: int = 5,
    gateway: str | None = None,
    api_key: str | None = None,
    timeout: int = 60,
    catalog: dict[str, Any] | None = None,
) -> tuple[list[tuple[int, float]], int]:
    """Rerank candidate documents using a hardware-TEE reranker model."""
    if not documents:
        return [], 0
    cfg = load_config()
    if catalog is None:
        try:
            catalog = load_catalog(cfg, offline=True)
        except (Exception, SystemExit):
            catalog = {"models": []}

    resolved_model = require_tee_model(model, catalog, purpose="private semantic search (rerank)")
    resolved_gateway = (gateway or cfg.get("gateway_url") or cfg.get("gateway") or DEFAULT_GATEWAY).strip().rstrip("/")
    _validate_gateway_url(resolved_gateway, allow_lan=False)
    key = api_key if api_key is not None else resolve_api_key(cfg)

    parsed = _post_tee_json(
        f"{resolved_gateway}/rerank",
        {
            "model": resolved_model,
            "query": query,
            "documents": documents,
            "top_n": max(1, min(int(top_n), len(documents))),
        },
        api_key=key,
        timeout=timeout,
        purpose="rerank",
    )
    raw_results = parsed.get("results") or parsed.get("data") or []
    ranked: list[tuple[int, float]] = []
    seen_idx: set[int] = set()
    for item in raw_results:
        if not isinstance(item, dict):
            continue
        try:
            idx = int(item.get("index", -1))
            score = float(item.get("relevance_score", item.get("score", 0.0)))
        except (TypeError, ValueError):
            continue
        if not math.isfinite(score):
            continue
        if 0 <= idx < len(documents) and idx not in seen_idx:
            seen_idx.add(idx)
            ranked.append((idx, score))
    usage = parsed.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    try:
        tokens = int(usage.get("prompt_tokens") or usage.get("total_tokens") or 0)
    except (TypeError, ValueError):
        tokens = 0
    return ranked, tokens


def _read_index_meta(conn: sqlite3.Connection) -> dict[str, str]:
    try:
        rows = conn.execute("SELECT key, value FROM meta").fetchall()
    except sqlite3.Error:
        return {}
    return {str(k): str(v) for k, v in rows}


def _parse_duration_seconds(raw: str) -> float:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([dhm])", (raw or "").strip().lower())
    if not m:
        raise ValueError(
            f"Invalid --older-than duration {raw!r}; expected Nd, Nh, or Nm (e.g. 7d, 12h, 30m)"
        )
    val = float(m.group(1))
    if not math.isfinite(val) or val <= 0:
        raise ValueError(f"--older-than duration must be positive, got {raw!r}")
    unit = m.group(2)
    mult = {"d": 86400.0, "h": 3600.0, "m": 60.0}[unit]
    return val * mult


def index_directory(
    directory: str | Path,
    *,
    index_path: str | Path | None = None,
    model: str = DEFAULT_EMBED_MODEL,
    batch_size: int = 16,
    gateway: str | None = None,
    api_key: str | None = None,
    timeout: int = 60,
    catalog: dict[str, Any] | None = None,
    backend: str = "tee",
    local_url: str | None = None,
    allow_lan: bool = False,
    rebuild: bool = False,
    per_model_index: bool = False,
) -> dict[str, Any]:
    """Index all non-ignored, non-secret text files under ``directory`` into local SQLite."""
    eff_backend = (backend or "tee").strip().lower()
    if eff_backend not in VALID_SEARCH_BACKENDS:
        raise ValueError(
            f"Unsupported search backend {backend!r}; expected one of: {', '.join(VALID_SEARCH_BACKENDS)}"
        )

    root = Path(directory).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Directory not found: {root}")

    if eff_backend == "tee":
        cfg = load_config()
        if catalog is None:
            try:
                catalog = load_catalog(cfg, offline=True)
            except (Exception, SystemExit):
                catalog = {"models": []}
        resolved_model = require_tee_model(model, catalog, purpose="private semantic search (index)")
    else:
        resolved_model = (model or "").strip()
        if not resolved_model:
            raise ValueError("Local embedding model ID cannot be empty")
        if local_url is not None and str(local_url).strip():
            eff_local_url = str(local_url).strip()
        else:
            eff_local_url = DEFAULT_LOCAL_EMBED_URL
        _validate_gateway_url(eff_local_url, allow_lan=allow_lan)

    raw_db_path = _raw_index_path(
        root, index_path, model=resolved_model, per_model_index=per_model_index
    )
    _assert_not_symlink_index(raw_db_path)
    db_path = raw_db_path

    files = iter_indexable_files(root)
    desired_chunks: list[dict[str, Any]] = []
    for fpath in files:
        try:
            text = fpath.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rel = fpath.relative_to(root).as_posix()
        desired_chunks.extend(chunk_file_lines(rel, text))

    conn = _open_index_db(db_path)
    t0 = time.monotonic()
    total_tokens = 0
    embedded_count = 0
    reused_count = 0
    dims = 0
    try:
        meta = _read_index_meta(conn)
        existing_model = meta.get("embed_model")
        existing_backend = meta.get("backend") or ("tee" if existing_model else None)
        if existing_model and (existing_model != resolved_model or existing_backend != eff_backend):
            if not rebuild:
                raise ValueError(
                    f"Index {db_path} was built with backend={existing_backend!r}, "
                    f"model={existing_model!r} (requested backend={eff_backend!r}, "
                    f"model={resolved_model!r}). Re-run with --rebuild, --per-model-index, "
                    f"or --index <separate-path> to avoid mixing vector spaces."
                )
            conn.execute("DELETE FROM chunks")
            conn.commit()
        elif rebuild:
            conn.execute("DELETE FROM chunks")
            conn.commit()

        existing_rows = conn.execute(
            "SELECT path, start_line, end_line, content_hash FROM chunks"
        ).fetchall()
        existing_map = {(r[0], r[1], r[2]): r[3] for r in existing_rows}

        desired_keys = {(c["path"], c["start_line"], c["end_line"]) for c in desired_chunks}
        stale_keys = [k for k in existing_map if k not in desired_keys]
        for path_k, s_line, e_line in stale_keys:
            conn.execute(
                "DELETE FROM chunks WHERE path = ? AND start_line = ? AND end_line = ?",
                (path_k, s_line, e_line),
            )

        to_embed: list[dict[str, Any]] = []
        for chunk in desired_chunks:
            key = (chunk["path"], chunk["start_line"], chunk["end_line"])
            if not rebuild and existing_map.get(key) == chunk["content_hash"]:
                reused_count += 1
            else:
                to_embed.append(chunk)

        bsize = max(1, int(batch_size))
        now_ts = time.time()
        for start in range(0, len(to_embed), bsize):
            batch = to_embed[start : start + bsize]
            batch_texts = [f"{c['path']}:{c['start_line']}-{c['end_line']}\n{c['content']}" for c in batch]
            if eff_backend == "local":
                vectors, tok = fetch_local_embeddings(
                    batch_texts,
                    model=resolved_model,
                    local_url=eff_local_url,
                    allow_lan=allow_lan,
                    api_key=api_key or "",
                    timeout=timeout,
                )
            else:
                vectors, tok = fetch_embeddings(
                    batch_texts,
                    model=resolved_model,
                    gateway=gateway,
                    api_key=api_key,
                    timeout=timeout,
                    catalog=catalog,
                )
            total_tokens += tok
            for chunk, vec in zip(batch, vectors):
                if not dims and vec:
                    dims = len(vec)
                elif dims and vec and len(vec) != dims:
                    raise RuntimeError(
                        f"Embedding dimension mismatch: expected {dims}, got {len(vec)}"
                    )
                conn.execute(
                    "INSERT INTO chunks (path, start_line, end_line, content_hash, content, embedding_json, indexed_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(path, start_line, end_line) DO UPDATE SET "
                    "content_hash = excluded.content_hash, "
                    "content = excluded.content, "
                    "embedding_json = excluded.embedding_json, "
                    "indexed_at = excluded.indexed_at",
                    (
                        chunk["path"],
                        chunk["start_line"],
                        chunk["end_line"],
                        chunk["content_hash"],
                        chunk["content"],
                        json.dumps(vec),
                        now_ts,
                    ),
                )
                embedded_count += 1
            conn.commit()

        meta_items = {
            "backend": eff_backend,
            "embed_model": resolved_model,
            "root_dir": str(root),
            "updated_at": str(time.time()),
        }
        if dims:
            meta_items["dims"] = str(dims)
        for mk, mv in meta_items.items():
            conn.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (mk, mv),
            )
        conn.commit()
    finally:
        conn.close()

    if total_tokens > 0 or embedded_count > 0:
        try:
            record_ledger_entry(
                resolved_model,
                total_tokens,
                0,
                caller="search index",
                peer="local" if eff_backend == "local" else "nearai",
            )
        except Exception:
            pass

    return {
        "ok": True,
        "root_dir": str(root),
        "index_path": str(db_path),
        "backend": eff_backend,
        "embed_model": resolved_model,
        "tee": eff_backend == "tee",
        "files_indexed": len(files),
        "chunks_total": len(desired_chunks),
        "chunks_embedded": embedded_count,
        "chunks_reused": reused_count,
        "prompt_tokens": total_tokens,
        "elapsed_s": round(time.monotonic() - t0, 3),
    }


def search_index(
    query: str,
    *,
    directory: str | Path = ".",
    index_path: str | Path | None = None,
    embed_model: str = DEFAULT_EMBED_MODEL,
    rerank_model: str = DEFAULT_RERANK_MODEL,
    top_k: int = 5,
    candidates: int = 20,
    use_rerank: bool = True,
    gateway: str | None = None,
    api_key: str | None = None,
    timeout: int = 60,
    catalog: dict[str, Any] | None = None,
    backend: str = "tee",
    local_url: str | None = None,
    allow_lan: bool = False,
    per_model_index: bool = False,
) -> dict[str, Any]:
    """Query a local semantic index using TEE or local embeddings and optional TEE reranking."""
    eff_backend = (backend or "tee").strip().lower()
    if eff_backend not in VALID_SEARCH_BACKENDS:
        raise ValueError(
            f"Unsupported search backend {backend!r}; expected one of: {', '.join(VALID_SEARCH_BACKENDS)}"
        )

    clean_query = (query or "").strip()
    if not clean_query:
        raise ValueError("Search query cannot be empty")

    if eff_backend == "tee":
        cfg = load_config()
        if catalog is None:
            try:
                catalog = load_catalog(cfg, offline=True)
            except (Exception, SystemExit):
                catalog = {"models": []}
        resolved_embed = require_tee_model(embed_model, catalog, purpose="private semantic search (embed)")
        resolved_rerank = require_tee_model(rerank_model, catalog, purpose="private semantic search (rerank)")
    else:
        resolved_embed = (embed_model or "").strip()
        if not resolved_embed:
            raise ValueError("Local embedding model ID cannot be empty")
        resolved_rerank = ""
        eff_local_url = (local_url or "").strip() or DEFAULT_LOCAL_EMBED_URL
        _validate_gateway_url(eff_local_url, allow_lan=allow_lan)

    root = Path(directory).expanduser().resolve()
    raw_db_path = _raw_index_path(
        root, index_path, model=resolved_embed, per_model_index=per_model_index
    )
    _assert_not_symlink_index(raw_db_path)
    db_path = raw_db_path
    if not db_path.is_file():
        raise FileNotFoundError(
            f"Search index not found at {db_path}; run `agy-bridge search index {root}` first."
        )

    # Read index metadata and rows BEFORE any embedding call to prevent mixing vector spaces.
    conn = sqlite3.connect(str(db_path))
    try:
        meta = _read_index_meta(conn)
        existing_model = meta.get("embed_model")
        existing_backend = meta.get("backend") or ("tee" if existing_model else None)
        if existing_model and (existing_model != resolved_embed or existing_backend != eff_backend):
            raise ValueError(
                f"Index {db_path} was built with backend={existing_backend!r}, "
                f"model={existing_model!r} (requested backend={eff_backend!r}, "
                f"model={resolved_embed!r}). Use matching --backend/--embed-model, "
                f"--per-model-index, --index <separate-path>, or rebuild with --rebuild."
            )
        rows = conn.execute(
            "SELECT path, start_line, end_line, content, embedding_json FROM chunks"
        ).fetchall()
    finally:
        conn.close()

    t0 = time.monotonic()
    if eff_backend == "local":
        q_vecs, q_tokens = fetch_local_embeddings(
            [clean_query],
            model=resolved_embed,
            local_url=eff_local_url,
            allow_lan=allow_lan,
            api_key=api_key or "",
            timeout=timeout,
        )
    else:
        q_vecs, q_tokens = fetch_embeddings(
            [clean_query],
            model=resolved_embed,
            gateway=gateway,
            api_key=api_key,
            timeout=timeout,
            catalog=catalog,
        )
    q_vec = q_vecs[0]
    try:
        record_ledger_entry(
            resolved_embed,
            q_tokens,
            0,
            caller="search query",
            peer="local" if eff_backend == "local" else "nearai",
        )
    except Exception:
        pass

    scored: list[dict[str, Any]] = []
    for path_s, s_line, e_line, content, emb_json in rows:
        try:
            vec = json.loads(emb_json)
        except json.JSONDecodeError:
            continue
        sim = cosine_similarity(q_vec, vec)
        scored.append({
            "path": path_s,
            "start_line": int(s_line),
            "end_line": int(e_line),
            "content": content,
            "cosine_score": round(sim, 6),
            "score": round(sim, 6),
        })

    scored.sort(key=lambda r: r["cosine_score"], reverse=True)
    top_cands = scored[: max(1, int(candidates))]

    reranked = False
    rerank_tokens = 0
    rerank_warning = ""
    if eff_backend == "tee" and use_rerank and top_cands:
        docs = [f"{c['path']}:{c['start_line']}-{c['end_line']}\n{c['content']}" for c in top_cands]
        try:
            ranked_pairs, rerank_tokens = rerank_documents(
                clean_query,
                docs,
                model=resolved_rerank,
                top_n=max(1, int(top_k)),
                gateway=gateway,
                api_key=api_key,
                timeout=timeout,
                catalog=catalog,
            )
            if ranked_pairs:
                reranked = True
                try:
                    record_ledger_entry(
                        resolved_rerank, rerank_tokens, 0, caller="search rerank", peer="nearai"
                    )
                except Exception:
                    pass
                reordered: list[dict[str, Any]] = []
                for idx, rel_score in ranked_pairs:
                    item = dict(top_cands[idx])
                    item["rerank_score"] = round(rel_score, 6)
                    item["score"] = round(rel_score, 6)
                    reordered.append(item)
                top_cands = reordered
        except RuntimeError as exc:
            rerank_warning = str(exc)

    final_results = top_cands[: max(1, int(top_k))]
    return {
        "ok": True,
        "query": clean_query,
        "index_path": str(db_path),
        "backend": eff_backend,
        "embed_model": resolved_embed,
        "rerank_model": resolved_rerank if reranked else None,
        "reranked": reranked,
        "rerank_warning": rerank_warning or None,
        "tee": eff_backend == "tee",
        "total_chunks_searched": len(rows),
        "results": final_results,
        "elapsed_s": round(time.monotonic() - t0, 3),
    }


def purge_index(
    directory: str | Path = ".",
    *,
    index_path: str | Path | None = None,
    path_pattern: str | None = None,
    older_than: str | None = None,
    purge_all: bool = False,
) -> dict[str, Any]:
    """Purge chunks from a SQLite semantic search index or remove the index file."""
    root = Path(directory).expanduser().resolve()
    raw_db = _raw_index_path(root, index_path)
    _assert_not_symlink_index(raw_db)
    if not raw_db.exists():
        raise FileNotFoundError(f"Search index not found at {raw_db}")

    if purge_all:
        conn = sqlite3.connect(str(raw_db))
        try:
            count = int(conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0])
        except sqlite3.Error:
            count = 0
        finally:
            conn.close()
        raw_db.unlink()
        return {
            "ok": True,
            "index_path": str(raw_db),
            "deleted_chunks": count,
            "remaining_chunks": 0,
            "index_removed": True,
        }

    pat = (path_pattern or "").strip() or None
    cutoff: float | None = None
    if older_than is not None and str(older_than).strip():
        cutoff = time.time() - _parse_duration_seconds(str(older_than))
    if pat is None and cutoff is None:
        raise ValueError("Specify --path-pattern, --older-than, or --all to purge index entries")

    conn = sqlite3.connect(str(raw_db))
    try:
        _ensure_indexed_at_column(conn)
        rows = conn.execute("SELECT id, path, indexed_at FROM chunks").fetchall()
        to_delete: list[int] = []
        for row_id, rel_path, indexed_at in rows:
            match_pat = (pat is not None) and fnmatch.fnmatch(str(rel_path), pat)
            match_age = (cutoff is not None) and (float(indexed_at or 0.0) < cutoff)
            if pat is not None and cutoff is not None:
                should_delete = match_pat and match_age
            elif pat is not None:
                should_delete = match_pat
            else:
                should_delete = match_age
            if should_delete:
                to_delete.append(int(row_id))

        if to_delete:
            conn.executemany("DELETE FROM chunks WHERE id = ?", [(rid,) for rid in to_delete])
            conn.commit()
            conn.execute("VACUUM")
        remaining = int(conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0])
    finally:
        conn.close()

    return {
        "ok": True,
        "index_path": str(raw_db),
        "deleted_chunks": len(to_delete),
        "remaining_chunks": remaining,
        "index_removed": False,
    }


def get_index_status(
    directory: str | Path = ".",
    *,
    index_path: str | Path | None = None,
) -> dict[str, Any]:
    """Return read-only metadata and chunk retention stats for a SQLite semantic search index."""
    import urllib.parse

    root = Path(directory).expanduser().resolve()
    raw_db = _raw_index_path(root, index_path)
    _assert_not_symlink_index(raw_db)
    if not raw_db.is_file():
        return {
            "exists": False,
            "index_path": str(raw_db),
            "backend": None,
            "embed_model": None,
            "dims": None,
            "chunks_count": 0,
            "db_size_bytes": 0,
            "oldest_indexed_at": None,
            "newest_indexed_at": None,
        }

    size_bytes = raw_db.stat().st_size
    uri = f"file:{urllib.parse.quote(str(raw_db), safe='/')}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        meta = _read_index_meta(conn)
        chunks_count = int(conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0])
        cols = {row[1] for row in conn.execute("PRAGMA table_info(chunks)").fetchall()}
        oldest: float | None = None
        newest: float | None = None
        if chunks_count > 0 and "indexed_at" in cols:
            row = conn.execute("SELECT MIN(indexed_at), MAX(indexed_at) FROM chunks").fetchone()
            if row:
                oldest = float(row[0]) if row[0] is not None else None
                newest = float(row[1]) if row[1] is not None else None
        raw_dims = meta.get("dims")
        try:
            dims = int(raw_dims) if raw_dims is not None else None
        except ValueError:
            dims = None
        embed_model = meta.get("embed_model")
        backend = meta.get("backend") or ("tee" if embed_model else None)
    finally:
        conn.close()

    return {
        "exists": True,
        "index_path": str(raw_db),
        "backend": backend,
        "embed_model": embed_model,
        "dims": dims,
        "chunks_count": chunks_count,
        "db_size_bytes": size_bytes,
        "oldest_indexed_at": oldest,
        "newest_indexed_at": newest,
    }


def cmd_search(args: Any) -> int:
    """CLI entrypoint for ``agy-bridge search {index,query,purge,status}``."""
    subcmd = getattr(args, "search_command", None)
    json_out = bool(getattr(args, "json_out", False))
    gateway = getattr(args, "gateway", None)
    timeout = int(getattr(args, "timeout", 60) or 60)
    backend = str(getattr(args, "backend", None) or "tee").strip().lower()
    local_url = getattr(args, "local_url", None)
    allow_lan = bool(getattr(args, "allow_lan", False))
    per_model_index = bool(getattr(args, "per_model_index", False))

    try:
        if subcmd == "index":
            model_arg = getattr(args, "model", None) or (
                DEFAULT_LOCAL_EMBED_MODEL if backend == "local" else DEFAULT_EMBED_MODEL
            )
            res = index_directory(
                getattr(args, "directory", "."),
                index_path=getattr(args, "index", None),
                model=model_arg,
                batch_size=int(getattr(args, "batch_size", 16) or 16),
                gateway=gateway,
                timeout=timeout,
                backend=backend,
                local_url=local_url,
                allow_lan=allow_lan,
                rebuild=bool(getattr(args, "rebuild", False)),
                per_model_index=per_model_index,
            )
            if json_out:
                print(json.dumps(res, indent=2))
                return 0
            label = "local" if res["backend"] == "local" else "TEE"
            print(green(f"Indexed {res['files_indexed']} files ({res['chunks_total']} chunks)"))
            print(dim(
                f"  embedded: {res['chunks_embedded']} · reused: {res['chunks_reused']} · "
                f"model: {res['embed_model']} ({label}) · index: {res['index_path']} ({res['elapsed_s']}s)"
            ))
            return 0

        if subcmd == "query":
            embed_arg = getattr(args, "embed_model", None) or (
                DEFAULT_LOCAL_EMBED_MODEL if backend == "local" else DEFAULT_EMBED_MODEL
            )
            res = search_index(
                getattr(args, "query", ""),
                directory=getattr(args, "directory", "."),
                index_path=getattr(args, "index", None),
                embed_model=embed_arg,
                rerank_model=getattr(args, "rerank_model", None) or DEFAULT_RERANK_MODEL,
                top_k=int(getattr(args, "top_k", 5) or 5),
                candidates=int(getattr(args, "candidates", 20) or 20),
                use_rerank=not bool(getattr(args, "no_rerank", False)),
                gateway=gateway,
                timeout=timeout,
                backend=backend,
                local_url=local_url,
                allow_lan=allow_lan,
                per_model_index=per_model_index,
            )
            if json_out:
                print(json.dumps(res, indent=2))
                return 0
            if res.get("rerank_warning"):
                warn(f"Reranker skipped ({res['rerank_warning']}); showing cosine similarity order.")
            if res["backend"] == "local":
                mode_str = f"local embed ({res['embed_model']})"
                title = f"Local Search Results [{mode_str}]"
            else:
                mode_str = f"embed + rerank ({res['rerank_model']})" if res["reranked"] else f"embed ({res['embed_model']})"
                title = f"Private TEE Search Results [{mode_str}]"
            print(bold(title))
            print(dim(f"  query: {res['query']} · searched {res['total_chunks_searched']} chunks in {res['elapsed_s']}s"))
            print()
            for rank, item in enumerate(res["results"], start=1):
                print(bold(f"{rank}. {item['path']}:{item['start_line']}-{item['end_line']} ") + dim(f"(score={item['score']:.4f})"))
                preview_lines = item["content"].splitlines()[:8]
                for ln in preview_lines:
                    safe_ln = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", ln)[:240]
                    print(f"   {safe_ln}")
                print()
            return 0

        if subcmd == "purge":
            res = purge_index(
                getattr(args, "directory", "."),
                index_path=getattr(args, "index", None),
                path_pattern=getattr(args, "path_pattern", None),
                older_than=getattr(args, "older_than", None),
                purge_all=bool(getattr(args, "purge_all", False)),
            )
            if json_out:
                print(json.dumps(res, indent=2))
                return 0
            if res["index_removed"]:
                print(green(f"Removed index {res['index_path']} ({res['deleted_chunks']} chunks deleted)"))
            else:
                print(green(
                    f"Purged {res['deleted_chunks']} chunk(s) from {res['index_path']} "
                    f"({res['remaining_chunks']} remaining)"
                ))
            return 0

        if subcmd == "status":
            res = get_index_status(
                getattr(args, "directory", "."),
                index_path=getattr(args, "index", None),
            )
            if json_out:
                print(json.dumps(res, indent=2))
                return 0
            if not res["exists"]:
                print(dim(f"No search index found at {res['index_path']}"))
                return 0
            print(bold(f"Search Index Status: {res['index_path']}"))
            print(f"  backend      : {res['backend'] or 'unknown'}")
            print(f"  embed_model  : {res['embed_model'] or 'unknown'}")
            print(f"  dims         : {res['dims'] if res['dims'] is not None else 'unknown'}")
            print(f"  chunks_count : {res['chunks_count']}")
            print(f"  db_size_bytes: {res['db_size_bytes']}")
            return 0

        err("Specify a search subcommand: `index`, `query`, `purge`, or `status`")
        return 2
    except (ValueError, FileNotFoundError, OSError, RuntimeError) as exc:
        if json_out:
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        else:
            err(str(exc))
        return 1
