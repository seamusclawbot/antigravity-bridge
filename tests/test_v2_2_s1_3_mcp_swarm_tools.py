"""Offline unit & security tests for Phase S1.3 opt-in MCP swarm tools."""
from __future__ import annotations

import io
import json
import sqlite3
from pathlib import Path
from unittest import mock

import pytest

from agy_bridge.cli import main as cli_main
from agy_bridge.workflows import mcp_server
from agy_bridge.workflows.search import DEFAULT_INDEX_FILENAME


def _run_stdio(lines: list[str], **server_kwargs) -> list[dict]:
    stdin = io.StringIO("\n".join(lines) + "\n")
    stdout = io.StringIO()
    stderr = io.StringIO()
    srv = mcp_server.McpServer(stdin=stdin, stdout=stdout, stderr=stderr, **server_kwargs)
    rc = srv.serve()
    assert rc == 0
    out_lines = [ln for ln in stdout.getvalue().splitlines() if ln.strip()]
    return [json.loads(ln) for ln in out_lines]


def _create_index_db(db_path: Path, rows: list[tuple[str, int, int, str, list[float]]]) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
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
    for path_s, s_line, e_line, content, vec in rows:
        conn.execute(
            "INSERT INTO chunks (path, start_line, end_line, content_hash, content, embedding_json) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (path_s, s_line, e_line, "hash", content, json.dumps(vec)),
        )
    conn.commit()
    conn.close()


def test_s02_default_mcp_discovery_and_direct_call_rejection(tmp_path: Path):
    resps = _run_stdio(
        [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "quota_status", "arguments": {"offline": True}},
                }
            ),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "semantic_search", "arguments": {"query": "hello"}},
                }
            ),
        ]
    )
    names = {t["name"] for t in resps[0]["result"]["tools"]}
    assert names == {"tee_attestation_preflight", "privacy_filter", "council_review"}
    assert resps[1]["error"]["code"] == -32602
    assert "Unknown tool: quota_status" in resps[1]["error"]["message"]
    assert resps[2]["error"]["code"] == -32602
    assert "Unknown tool: semantic_search" in resps[2]["error"]["message"]


def test_enabled_mcp_exposes_five_tools_and_print_config(capsys):
    resps = _run_stdio(
        [json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})],
        enable_swarm_tools=True,
    )
    names = {t["name"] for t in resps[0]["result"]["tools"]}
    assert names == {
        "tee_attestation_preflight",
        "privacy_filter",
        "council_review",
        "quota_status",
        "semantic_search",
    }

    search_tool = next(t for t in resps[0]["result"]["tools"] if t["name"] == "semantic_search")
    assert "billable" in search_tool["description"].lower()
    assert search_tool["inputSchema"]["properties"]["use_rerank"]["default"] is False
    assert "gateway" not in search_tool["inputSchema"]["properties"]
    assert "api_key" not in search_tool["inputSchema"]["properties"]

    rc = cli_main.main(
        ["mcp-serve", "--print-config", "--enable-swarm-tools", "--search-root", "/tmp/proj"]
    )
    assert rc == 0
    cfg = json.loads(capsys.readouterr().out)
    assert cfg["mcpServers"]["agy-bridge"]["args"] == [
        "mcp-serve",
        "--enable-swarm-tools",
        "--search-root",
        "/tmp/proj",
    ]


def test_quota_status_clamps_timeout_and_is_readonly():
    fake_snap = {"schema_version": 1, "ledger_24h": {"calls": 0}}
    with mock.patch.object(mcp_server, "collect_quota_snapshot", return_value=fake_snap) as m_snap:
        resps = _run_stdio(
            [
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {
                            "name": "quota_status",
                            "arguments": {"include_local": False, "offline": True, "timeout": 999},
                        },
                    }
                ),
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {"name": "quota_status", "arguments": {"timeout": 0.01}},
                    }
                ),
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {"name": "quota_status", "arguments": {"timeout": True}},
                    }
                ),
            ],
            enable_swarm_tools=True,
        )
    assert m_snap.call_args_list[0].kwargs == {"include_local": False, "offline": True, "timeout": 15.0}
    assert m_snap.call_args_list[1].kwargs == {"include_local": False, "offline": False, "timeout": 1.0}
    assert json.loads(resps[0]["result"]["content"][0]["text"]) == fake_snap
    assert resps[2]["error"]["code"] == -32602


def test_s05_semantic_search_rejects_traversal_absolute_and_symlink_before_network(tmp_path: Path):
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    _create_index_db(outside / DEFAULT_INDEX_FILENAME, [("a.py", 1, 1, "secret", [1.0, 0.0])])

    # Symlink subdir pointing outside root
    (root / "escape_dir").symlink_to(outside)

    # Symlink DB directly inside root pointing outside root
    (root / DEFAULT_INDEX_FILENAME).symlink_to(outside / DEFAULT_INDEX_FILENAME)

    with (
        mock.patch.object(mcp_server, "fetch_embeddings") as m_embed,
        mock.patch.object(mcp_server.sqlite3, "connect") as m_sql,
    ):
        resps = _run_stdio(
            [
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {"name": "semantic_search", "arguments": {"query": "q", "subpath": "../outside"}},
                    }
                ),
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {"name": "semantic_search", "arguments": {"query": "q", "subpath": str(outside)}},
                    }
                ),
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {"name": "semantic_search", "arguments": {"query": "q", "subpath": "escape_dir"}},
                    }
                ),
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 4,
                        "method": "tools/call",
                        "params": {"name": "semantic_search", "arguments": {"query": "q", "subpath": "."}},
                    }
                ),
            ],
            enable_swarm_tools=True,
            search_root=root,
        )
    assert all(r["error"]["code"] == -32602 for r in resps)
    m_sql.assert_not_called()
    m_embed.assert_not_called()


def test_semantic_search_rejects_oversized_db_and_too_many_chunks_before_network(tmp_path: Path):
    big_dir = tmp_path / "big"
    big_dir.mkdir()
    big_db = big_dir / DEFAULT_INDEX_FILENAME
    _create_index_db(big_db, [("a.py", 1, 1, "hi", [1.0, 0.0])])

    # 1. Oversized DB (> 50 MiB) rejected before SQLite or network
    with (
        mock.patch.object(mcp_server, "MAX_MCP_INDEX_BYTES", 16),
        mock.patch.object(mcp_server.sqlite3, "connect") as m_sql,
        mock.patch.object(mcp_server, "fetch_embeddings") as m_embed,
    ):
        resp_big = _run_stdio(
            [
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {"name": "semantic_search", "arguments": {"query": "q", "subpath": "big"}},
                    }
                )
            ],
            enable_swarm_tools=True,
            search_root=tmp_path,
        )[0]
    assert resp_big["error"]["code"] == -32602
    assert "MiB" in resp_big["error"]["message"]
    m_sql.assert_not_called()
    m_embed.assert_not_called()

    # 2. Too many chunks (> MAX_MCP_INDEX_CHUNKS) rejected before network
    many_dir = tmp_path / "many"
    _create_index_db(
        many_dir / DEFAULT_INDEX_FILENAME,
        [("a.py", 1, 1, "c1", [1.0, 0.0]), ("b.py", 1, 1, "c2", [0.0, 1.0]), ("c.py", 1, 1, "c3", [1.0, 1.0])],
    )
    with (
        mock.patch.object(mcp_server, "MAX_MCP_INDEX_CHUNKS", 2),
        mock.patch.object(mcp_server, "fetch_embeddings") as m_embed,
    ):
        resp_many = _run_stdio(
            [
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {"name": "semantic_search", "arguments": {"query": "q", "subpath": "many"}},
                    }
                )
            ],
            enable_swarm_tools=True,
            search_root=tmp_path,
        )[0]
    assert resp_many["error"]["code"] == -32602
    assert "chunks" in resp_many["error"]["message"]
    m_embed.assert_not_called()


def test_semantic_search_bounds_chunks_before_rerank_and_caps_response(tmp_path: Path):
    rows = [
        (f"f{i}.py", 1, 50, "A" * 3000, [1.0, 0.0])
        for i in range(15)
    ]
    _create_index_db(tmp_path / DEFAULT_INDEX_FILENAME, rows)

    with (
        mock.patch.object(mcp_server, "fetch_embeddings", return_value=([[1.0, 0.0]], 5)) as m_embed,
        mock.patch.object(mcp_server, "rerank_documents", return_value=([(0, 0.99)], 12)) as m_rerank,
        mock.patch.object(mcp_server, "record_ledger_entry"),
    ):
        resp = _run_stdio(
            [
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {
                            "name": "semantic_search",
                            "arguments": {
                                "query": "find A",
                                "top_k": 15,
                                "candidates": 15,
                                "max_chunk_chars": 400,
                                "use_rerank": True,
                            },
                        },
                    }
                )
            ],
            enable_swarm_tools=True,
            search_root=tmp_path,
        )[0]

    m_embed.assert_called_once()
    m_rerank.assert_called_once()
    # Chunk text sent to reranker MUST already be bounded to max_chunk_chars=400.
    sent_docs = m_rerank.call_args.args[1]
    assert all(len(d.split("\n", 1)[1]) <= 400 for d in sent_docs)

    text = resp["result"]["content"][0]["text"]
    assert len(text.encode("utf-8")) <= mcp_server.MAX_MCP_SEARCH_RESPONSE_BYTES
    data = json.loads(text)
    assert data["ok"] is True
    assert data["reranked"] is True
    assert data["results"][0]["truncated"] is True
    assert len(data["results"][0]["content"]) == 400


def test_semantic_search_response_hard_cap_32kib(tmp_path: Path):
    # 15 results x 4000 chars = ~60 KiB before cap -> must be trimmed <= 32 KiB
    rows = [(f"file_{i}.py", 1, 100, "X" * 4000, [1.0, 0.0]) for i in range(15)]
    _create_index_db(tmp_path / DEFAULT_INDEX_FILENAME, rows)

    with (
        mock.patch.object(mcp_server, "fetch_embeddings", return_value=([[1.0, 0.0]], 5)),
        mock.patch.object(mcp_server, "record_ledger_entry"),
    ):
        resp = _run_stdio(
            [
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {
                            "name": "semantic_search",
                            "arguments": {
                                "query": "find X",
                                "top_k": 15,
                                "candidates": 15,
                                "max_chunk_chars": 4000,
                                "use_rerank": False,
                            },
                        },
                    }
                )
            ],
            enable_swarm_tools=True,
            search_root=tmp_path,
        )[0]

    text = resp["result"]["content"][0]["text"]
    assert len(text.encode("utf-8")) <= mcp_server.MAX_MCP_SEARCH_RESPONSE_BYTES
    data = json.loads(text)
    assert data["response_truncated"] is True
    assert len(data["results"]) < 15
