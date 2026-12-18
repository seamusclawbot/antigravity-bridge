"""Private hardware-TEE semantic code search (`agy-bridge search index` / `query`)."""
from __future__ import annotations

import fnmatch
import hashlib
import http.client
import json
import math
import os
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
DEFAULT_INDEX_FILENAME = ".agy_search_index.sqlite"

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


def resolve_index_path(target_dir: Path, index_path: str | Path | None = None) -> Path:
    """Resolve the SQLite index path for ``target_dir``."""
    if index_path is not None and str(index_path).strip():
        return Path(index_path).expanduser().resolve()
    return target_dir.resolve() / DEFAULT_INDEX_FILENAME


def _open_index_db(db_path: Path) -> sqlite3.Connection:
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
        "embedding_json TEXT NOT NULL)"
    )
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
    if len(ordered) != len(texts):
        raise RuntimeError(
            f"Embedding count mismatch: sent {len(texts)} chunks, got {len(ordered)} embeddings"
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
) -> dict[str, Any]:
    """Index all non-ignored, non-secret text files under ``directory`` into local SQLite."""
    root = Path(directory).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Directory not found: {root}")

    cfg = load_config()
    if catalog is None:
        try:
            catalog = load_catalog(cfg, offline=True)
        except (Exception, SystemExit):
            catalog = {"models": []}
    resolved_model = require_tee_model(model, catalog, purpose="private semantic search (index)")
    db_path = resolve_index_path(root, index_path)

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
            if existing_map.get(key) == chunk["content_hash"]:
                reused_count += 1
            else:
                to_embed.append(chunk)

        bsize = max(1, int(batch_size))
        for start in range(0, len(to_embed), bsize):
            batch = to_embed[start : start + bsize]
            vectors, tok = fetch_embeddings(
                [f"{c['path']}:{c['start_line']}-{c['end_line']}\n{c['content']}" for c in batch],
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
                    "INSERT INTO chunks (path, start_line, end_line, content_hash, content, embedding_json) "
                    "VALUES (?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(path, start_line, end_line) DO UPDATE SET "
                    "content_hash = excluded.content_hash, "
                    "content = excluded.content, "
                    "embedding_json = excluded.embedding_json",
                    (
                        chunk["path"],
                        chunk["start_line"],
                        chunk["end_line"],
                        chunk["content_hash"],
                        chunk["content"],
                        json.dumps(vec),
                    ),
                )
                embedded_count += 1
            conn.commit()

        meta_items = {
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
            record_ledger_entry(resolved_model, total_tokens, 0, caller="search index", peer="nearai")
        except Exception:
            pass

    return {
        "ok": True,
        "root_dir": str(root),
        "index_path": str(db_path),
        "embed_model": resolved_model,
        "tee": True,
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
) -> dict[str, Any]:
    """Query a local semantic index using TEE embeddings and optional TEE reranking."""
    clean_query = (query or "").strip()
    if not clean_query:
        raise ValueError("Search query cannot be empty")

    root = Path(directory).expanduser().resolve()
    db_path = resolve_index_path(root, index_path)
    if not db_path.is_file():
        raise FileNotFoundError(
            f"Search index not found at {db_path}; run `agy-bridge search index {root}` first."
        )

    cfg = load_config()
    if catalog is None:
        try:
            catalog = load_catalog(cfg, offline=True)
        except (Exception, SystemExit):
            catalog = {"models": []}
    resolved_embed = require_tee_model(embed_model, catalog, purpose="private semantic search (embed)")
    resolved_rerank = require_tee_model(rerank_model, catalog, purpose="private semantic search (rerank)")

    t0 = time.monotonic()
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
        record_ledger_entry(resolved_embed, q_tokens, 0, caller="search query", peer="nearai")
    except Exception:
        pass

    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute(
            "SELECT path, start_line, end_line, content, embedding_json FROM chunks"
        ).fetchall()
    finally:
        conn.close()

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
    if use_rerank and top_cands:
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
        "embed_model": resolved_embed,
        "rerank_model": resolved_rerank if reranked else None,
        "reranked": reranked,
        "rerank_warning": rerank_warning or None,
        "tee": True,
        "total_chunks_searched": len(rows),
        "results": final_results,
        "elapsed_s": round(time.monotonic() - t0, 3),
    }


def cmd_search(args: Any) -> int:
    """CLI entrypoint for ``agy-bridge search {index,query}``."""
    subcmd = getattr(args, "search_command", None)
    json_out = bool(getattr(args, "json_out", False))
    gateway = getattr(args, "gateway", None)
    timeout = int(getattr(args, "timeout", 60) or 60)

    try:
        if subcmd == "index":
            res = index_directory(
                getattr(args, "directory", "."),
                index_path=getattr(args, "index", None),
                model=getattr(args, "model", None) or DEFAULT_EMBED_MODEL,
                batch_size=int(getattr(args, "batch_size", 16) or 16),
                gateway=gateway,
                timeout=timeout,
            )
            if json_out:
                print(json.dumps(res, indent=2))
                return 0
            print(green(f"Indexed {res['files_indexed']} files ({res['chunks_total']} chunks)"))
            print(dim(
                f"  embedded: {res['chunks_embedded']} · reused: {res['chunks_reused']} · "
                f"model: {res['embed_model']} (TEE) · index: {res['index_path']} ({res['elapsed_s']}s)"
            ))
            return 0

        if subcmd == "query":
            res = search_index(
                getattr(args, "query", ""),
                directory=getattr(args, "directory", "."),
                index_path=getattr(args, "index", None),
                embed_model=getattr(args, "embed_model", None) or DEFAULT_EMBED_MODEL,
                rerank_model=getattr(args, "rerank_model", None) or DEFAULT_RERANK_MODEL,
                top_k=int(getattr(args, "top_k", 5) or 5),
                candidates=int(getattr(args, "candidates", 20) or 20),
                use_rerank=not bool(getattr(args, "no_rerank", False)),
                gateway=gateway,
                timeout=timeout,
            )
            if json_out:
                print(json.dumps(res, indent=2))
                return 0
            if res.get("rerank_warning"):
                warn(f"Reranker skipped ({res['rerank_warning']}); showing cosine similarity order.")
            mode_str = f"embed + rerank ({res['rerank_model']})" if res["reranked"] else f"embed ({res['embed_model']})"
            print(bold(f"Private TEE Search Results [{mode_str}]"))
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

        err("Specify a search subcommand: `agy-bridge search index <dir>` or `agy-bridge search query \"...\"`")
        return 2
    except (ValueError, FileNotFoundError, OSError, RuntimeError) as exc:
        if json_out:
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        else:
            err(str(exc))
        return 1
