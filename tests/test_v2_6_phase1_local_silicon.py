"""v2.6 Phase 1 tests: LiteRT-LM, local silicon, .litertlm export, local search & 30s audio budget."""
from __future__ import annotations

import io
import json
import sqlite3
import tempfile
import time
import unittest
import wave
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from agy_bridge.cli import main as cli_main
from agy_bridge.core import dataflow, ledger, providers, router
from agy_bridge.peers import colab as colab_hf
from agy_bridge.peers import local
from agy_bridge.workflows import mcp_server, search, transcribe

_SMALL_MODEL_CFG = {
    "model_type": "qwen2",
    "architectures": ["Qwen2ForCausalLM"],
    "vocab_size": 151936,
    "hidden_size": 1536,
    "num_hidden_layers": 28,
    "num_attention_heads": 12,
    "num_key_value_heads": 2,
    "intermediate_size": 8960,
    "tie_word_embeddings": True,
    "max_position_embeddings": 32768,
}


class _FakeHTTPResponse:
    def __init__(self, payload: dict) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self, n: int = -1) -> bytes:
        data = self._body if n < 0 else self._body[:n]
        self._body = b"" if n < 0 else self._body[n:]
        return data

    def __enter__(self) -> "_FakeHTTPResponse":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        return None


def _write_wav(path: Path, duration_s: float, sample_rate: int = 8000) -> None:
    nframes = int(round(duration_s * sample_rate))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * nframes)


def _sample_local_profile() -> dict:
    return {
        "schema_version": 1,
        "kind": "router",
        "attestation_required": False,
        "upstreams": {
            "ollama_local": {
                "preset": "ollama",
                "url": "http://127.0.0.1:11434/v1",
                "optional": True,
            },
        },
        "routes": [
            {
                "virtual_model_id": "local-coder",
                "physical_model_id": "qwen2.5-coder:7b",
                "upstream": "ollama_local",
                "policy": "local_restricted",
                "context_length": 32768,
                "max_output_tokens": 8192,
                "free": True,
            },
        ],
    }


def _run_mcp_stdio(lines: list[str], **server_kwargs) -> list[dict]:
    stdin = io.StringIO("\n".join(lines) + "\n")
    stdout = io.StringIO()
    stderr = io.StringIO()
    srv = mcp_server.McpServer(stdin=stdin, stdout=stdout, stderr=stderr, **server_kwargs)
    assert srv.serve() == 0
    return [json.loads(ln) for ln in stdout.getvalue().splitlines() if ln.strip()]


class TestV26Phase1LocalSilicon(unittest.TestCase):
    def test_litert_provider_registered_and_connect_preset_dry_run(self) -> None:
        desc = providers.get_provider("litert")
        self.assertIsNotNone(desc)
        assert desc is not None
        self.assertEqual(desc.provider_id, "litert")
        self.assertEqual(desc.peer, "local")
        self.assertEqual(desc.kind, "local")
        self.assertEqual(desc.default_url, "http://127.0.0.1:8090/v1")
        self.assertIsNone(desc.trusted_origin)
        self.assertEqual(desc.api_key_env, "")
        self.assertEqual(desc.default_context, 32768)
        self.assertEqual(desc.discovery_mode, "openai")
        self.assertFalse(desc.force_strip_effort)
        self.assertFalse(desc.tee_capable)
        self.assertEqual(desc.pricing_source, "free_local")
        self.assertTrue(desc.connect_preset)

        self.assertIn("litert", local.CONNECT_PRESET_NAMES)
        self.assertIn("litert", local.PROVIDER_PRESETS)
        self.assertEqual(router.PRESET_DEFAULT_PEER["litert"], "local")
        self.assertIn("local", ledger.KNOWN_PEERS)

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main.main(
                ["connect", "litert", "--model", "gemma-4-e2b", "--dry-run", "--json"]
            )
        self.assertEqual(rc, 0)
        plan = json.loads(buf.getvalue())
        self.assertEqual(plan["peer"], "local")
        self.assertEqual(plan["upstream_url"], "http://127.0.0.1:8090/v1")
        self.assertEqual(plan["models"], ["gemma-4-e2b"])
        self.assertFalse(plan["auth_configured"])

    def test_silicon_hardware_profiles_fit_and_preserves_existing_keys(self) -> None:
        profiles = colab_hf.get_hardware_profiles(apple_ram_gb=32.0)
        for existing in (
            "colab-t4",
            "colab-l4",
            "colab-a100-40",
            "colab-a100-80",
            "colab-h100",
            "apple-silicon",
            "m90n-edge",
        ):
            self.assertIn(existing, profiles)

        self.assertAlmostEqual(profiles["apple-ane"]["usable_memory_gb"], round(32.0 * 0.55, 2), places=2)
        self.assertAlmostEqual(profiles["apple-ane"]["ideal_memory_gb"], round(32.0 * 0.45, 2), places=2)
        self.assertEqual(profiles["apple-ane"]["category"], "local-npu")
        self.assertFalse(profiles["apple-ane"]["supports_fp8"])
        self.assertTrue(profiles["apple-ane"]["supports_bf16"])

        self.assertEqual(profiles["nvidia-rtx-16"]["total_memory_gb"], 16.0)
        self.assertEqual(profiles["nvidia-rtx-16"]["usable_memory_gb"], 14.0)
        self.assertEqual(profiles["nvidia-rtx-16"]["ideal_memory_gb"], 12.5)
        self.assertTrue(profiles["nvidia-rtx-16"]["supports_fp8"])
        self.assertTrue(profiles["nvidia-rtx-16"]["supports_bf16"])

        self.assertEqual(profiles["intel-npu"]["total_memory_gb"], 16.0)
        self.assertEqual(profiles["intel-npu"]["usable_memory_gb"], 6.0)
        self.assertEqual(profiles["intel-npu"]["ideal_memory_gb"], 4.5)
        self.assertFalse(profiles["intel-npu"]["supports_fp8"])
        self.assertFalse(profiles["intel-npu"]["supports_bf16"])

        report = colab_hf.estimate_model_fit(
            "Qwen/Qwen2.5-1.5B-Instruct",
            _SMALL_MODEL_CFG,
            targets=["apple-ane", "nvidia-rtx-16", "intel-npu"],
        )
        by_target = {t["target"]: t for t in report["targets"]}
        self.assertEqual(set(by_target.keys()), {"apple-ane", "nvidia-rtx-16", "intel-npu"})
        for tid in ("apple-ane", "nvidia-rtx-16", "intel-npu"):
            self.assertIn(by_target[tid]["verdict"], ("GO", "TIGHT", "NO-GO"))

    def test_detect_local_accelerators_offline_and_cli_silicon(self) -> None:
        def _fake_which(name: str):
            return f"/usr/local/bin/{name}" if name in ("litert-lm", "ollama") else None

        with (
            mock.patch.object(local.shutil, "which", side_effect=_fake_which),
            mock.patch.object(local.platform, "machine", return_value="arm64"),
            mock.patch.object(local.sys, "platform", "darwin"),
            mock.patch("subprocess.run", side_effect=AssertionError("must not execute binaries")),
            mock.patch("subprocess.Popen", side_effect=AssertionError("must not execute binaries")),
        ):
            inv = local.detect_local_accelerators()
            self.assertTrue(inv["offline"])
            self.assertEqual(inv["binaries"]["litert-lm"], "/usr/local/bin/litert-lm")
            self.assertIsNone(inv["binaries"]["nvidia-smi"])
            acc_map = {a["id"]: a["detected"] for a in inv["accelerators"]}
            self.assertTrue(acc_map["apple-ane"])
            self.assertFalse(acc_map["nvidia-rtx-16"])
            self.assertFalse(acc_map["intel-npu"])

            st = local.status()
            self.assertEqual(st["litert_binary"], "/usr/local/bin/litert-lm")

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main.main(["local-model", "silicon", "--json"])
            self.assertEqual(rc, 0)
            cli_inv = json.loads(buf.getvalue())
            self.assertTrue(cli_inv["offline"])
            self.assertEqual(cli_inv["binaries"]["litert-lm"], "/usr/local/bin/litert-lm")

    def test_shrink_and_finetune_scripts_support_optional_litertlm_export(self) -> None:
        shrink_default = colab_hf.generate_hf_shrink_script("google/gemma-4-2b-it")
        self.assertNotIn("litertlm_status", shrink_default)
        self.assertNotIn("ai_edge_torch", shrink_default)

        shrink_litert = colab_hf.generate_hf_shrink_script(
            "google/gemma-4-2b-it", include_litertlm=True
        )
        self.assertIn("litertlm_status", shrink_litert)
        self.assertIn("skipped_unsupported", shrink_litert)
        self.assertIn("ai_edge_torch", shrink_litert)
        self.assertIn("hashlib.sha256", shrink_litert)
        self.assertIn("agy-bridge connect litert --model", shrink_litert)
        self.assertIn("NOT a hardware-attested TEE", shrink_litert)

        ft_default = colab_hf.generate_hf_finetune_script("google/gemma-4-2b-it")
        self.assertNotIn("litertlm_status", ft_default)
        self.assertNotIn("ai_edge_torch", ft_default)

        ft_litert = colab_hf.generate_hf_finetune_script(
            "google/gemma-4-2b-it", include_litertlm=True
        )
        self.assertIn("litertlm_status", ft_litert)
        self.assertIn("skipped_unsupported", ft_litert)
        self.assertIn("ai_edge_torch", ft_litert)
        self.assertIn("hashlib.sha256", ft_litert)
        self.assertIn("agy-bridge connect litert --model", ft_litert)
        self.assertIn("NOT a hardware-attested TEE", ft_litert)

        # CLI flags forward cleanly to stdout
        s_buf = io.StringIO()
        with redirect_stdout(s_buf):
            rc = cli_main.main(["colab", "shrink-hf", "google/gemma-4-2b-it", "--litertlm"])
        self.assertEqual(rc, 0)
        self.assertIn("litertlm_status", s_buf.getvalue())

        f_buf = io.StringIO()
        with redirect_stdout(f_buf):
            rc = cli_main.main(["colab", "finetune-hf", "google/gemma-4-2b-it", "--litertlm"])
        self.assertEqual(rc, 0)
        self.assertIn("litertlm_status", f_buf.getvalue())

    def test_local_search_index_query_no_remote_calls(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "alpha.py").write_text("def alpha():\n    return 'local silicon'\n", encoding="utf-8")
            (root / "beta.py").write_text("def beta():\n    return 'cloud backup'\n", encoding="utf-8")

            def _fake_local_open(req, timeout=60):
                body = json.loads(req.data.decode("utf-8"))
                self.assertEqual(body["model"], search.DEFAULT_LOCAL_EMBED_MODEL)
                items = []
                for idx, txt in enumerate(body["input"]):
                    vec = [1.0, 0.0] if "silicon" in txt or "alpha" in txt else [0.0, 1.0]
                    items.append({"index": idx, "embedding": vec})
                return _FakeHTTPResponse({"data": items, "usage": {"prompt_tokens": 7}})

            with (
                mock.patch.object(search._NO_REDIRECT_OPENER, "open", side_effect=_fake_local_open),
                mock.patch.object(search, "fetch_embeddings", side_effect=AssertionError("must not call NEAR AI")),
                mock.patch.object(search, "rerank_documents", side_effect=AssertionError("must not rerank remotely")),
                mock.patch.object(search, "require_tee_model", side_effect=AssertionError("must not call require_tee_model")),
                mock.patch.object(search, "record_ledger_entry") as m_ledger,
            ):
                idx_res = search.index_directory(
                    root,
                    model=search.DEFAULT_LOCAL_EMBED_MODEL,
                    backend="local",
                    local_url="http://127.0.0.1:8090/v1",
                    per_model_index=True,
                )
                self.assertTrue(idx_res["ok"])
                self.assertEqual(idx_res["backend"], "local")
                self.assertFalse(idx_res["tee"])
                expected_db = search.resolve_model_index_path(root, model=search.DEFAULT_LOCAL_EMBED_MODEL)
                self.assertEqual(Path(idx_res["index_path"]), expected_db)
                self.assertEqual(m_ledger.call_args.kwargs["peer"], "local")

                q_res = search.search_index(
                    "find local silicon",
                    directory=root,
                    embed_model=search.DEFAULT_LOCAL_EMBED_MODEL,
                    backend="local",
                    local_url="http://127.0.0.1:8090/v1",
                    per_model_index=True,
                    use_rerank=True,
                )
                self.assertTrue(q_res["ok"])
                self.assertEqual(q_res["backend"], "local")
                self.assertFalse(q_res["tee"])
                self.assertFalse(q_res["reranked"])
                self.assertEqual(q_res["results"][0]["path"], "alpha.py")

    def test_search_refuses_mixed_embed_model_without_rebuild(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "doc.txt").write_text("hello world\n", encoding="utf-8")

            with (
                mock.patch.object(search, "fetch_local_embeddings", return_value=([[1.0, 0.0]], 3)),
                mock.patch.object(search, "record_ledger_entry"),
            ):
                search.index_directory(
                    root,
                    model="model-a",
                    backend="local",
                    local_url="http://127.0.0.1:8090/v1",
                )
                with self.assertRaises(ValueError) as ctx:
                    search.index_directory(
                        root,
                        model="model-b",
                        backend="local",
                        local_url="http://127.0.0.1:8090/v1",
                    )
                self.assertIn("--rebuild", str(ctx.exception))

                # Querying with a mismatched model/backend also fails closed before network.
                with self.assertRaises(ValueError):
                    search.search_index(
                        "hello",
                        directory=root,
                        embed_model="model-b",
                        backend="local",
                        local_url="http://127.0.0.1:8090/v1",
                    )

                # Explicit rebuild succeeds and updates model metadata.
                rebuilt = search.index_directory(
                    root,
                    model="model-b",
                    backend="local",
                    local_url="http://127.0.0.1:8090/v1",
                    rebuild=True,
                )
                self.assertEqual(rebuilt["embed_model"], "model-b")
                st = search.get_index_status(root)
                self.assertEqual(st["embed_model"], "model-b")

    def test_search_purge_by_path_age_and_all(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = root / search.DEFAULT_INDEX_FILENAME
            conn = search._open_index_db(db_path)
            now = time.time()
            old_ts = now - (10 * 86400)
            rows = [
                ("src/old.py", 1, 2, "h1", "old code", json.dumps([1.0, 0.0]), old_ts),
                ("logs/app.log", 1, 2, "h2", "log line", json.dumps([0.5, 0.5]), now),
                ("src/fresh.py", 1, 2, "h3", "fresh code", json.dumps([0.0, 1.0]), now),
            ]
            conn.executemany(
                "INSERT INTO chunks (path, start_line, end_line, content_hash, content, embedding_json, indexed_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
            conn.commit()
            conn.close()

            p_pat = search.purge_index(root, path_pattern="logs/*.log")
            self.assertEqual(p_pat["deleted_chunks"], 1)
            self.assertEqual(p_pat["remaining_chunks"], 2)
            self.assertFalse(p_pat["index_removed"])

            p_age = search.purge_index(root, older_than="7d")
            self.assertEqual(p_age["deleted_chunks"], 1)
            self.assertEqual(p_age["remaining_chunks"], 1)
            self.assertFalse(p_age["index_removed"])

            # Symlink index path must be rejected without deleting target.
            real_target = root / "real.sqlite"
            real_target.write_bytes(b"keep")
            sym_path = root / "sym.sqlite"
            sym_path.symlink_to(real_target)
            with self.assertRaises(ValueError):
                search.purge_index(root, index_path=sym_path, purge_all=True)
            self.assertTrue(real_target.exists())

            p_all = search.purge_index(root, purge_all=True)
            self.assertTrue(p_all["index_removed"])
            self.assertEqual(p_all["deleted_chunks"], 1)
            self.assertFalse(db_path.exists())

    def test_gemma4_30s_audio_budget_wav_and_unknown_format(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            short_wav = root / "short.wav"
            long_wav = root / "long.wav"
            mp3_file = root / "clip.mp3"
            _write_wav(short_wav, 12.0)
            _write_wav(long_wav, 75.0)
            mp3_file.write_bytes(b"ID3fake")

            short_res = transcribe.inspect_local_audio_budget(short_wav)
            self.assertTrue(short_res["duration_known"])
            self.assertTrue(short_res["within_budget"])
            self.assertEqual(short_res["segments_needed"], 1)
            self.assertAlmostEqual(short_res["duration_s"], 12.0, places=1)

            long_res = transcribe.inspect_local_audio_budget(long_wav)
            self.assertTrue(long_res["duration_known"])
            self.assertFalse(long_res["within_budget"])
            self.assertEqual(long_res["segments_needed"], 3)
            self.assertIn("30", long_res["recommendation"])

            mp3_res = transcribe.inspect_local_audio_budget(mp3_file)
            self.assertFalse(mp3_res["duration_known"])
            self.assertIsNone(mp3_res["duration_s"])
            self.assertIsNone(mp3_res["within_budget"])
            self.assertIsNone(mp3_res["segments_needed"])

    def test_dataflow_explain_local_search_hop_zero_external(self) -> None:
        report = dataflow.explain_profile_dataflow(
            _sample_local_profile(),
            profile_name="local-only",
            include_search_hop=True,
            search_backend="local",
            offline=True,
        )
        stages = [h["stage"] for h in report["hops"]]
        self.assertIn("semantic_search_embed_local", stages)
        self.assertNotIn("semantic_search_embed", stages)
        hop = next(h for h in report["hops"] if h["stage"] == "semantic_search_embed_local")
        self.assertEqual(hop["destination"], search.DEFAULT_LOCAL_EMBED_MODEL)
        self.assertEqual(hop["peer"], "local")
        self.assertEqual(hop["trust"]["execution_location"], "local")
        self.assertEqual(report["summary"]["external_hops"], 0)
        self.assertIn(dataflow.AUTO_MODE_ADVISORY, report["secondary_advisories"])

    def test_cli_search_status_purge_and_local_backend(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "sample.py").write_text("def greet():\n    return 'hi'\n", encoding="utf-8")

            with (
                mock.patch.object(search, "fetch_local_embeddings", return_value=([[1.0, 0.0]], 4)),
                mock.patch.object(search, "record_ledger_entry"),
            ):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = cli_main.main(
                        [
                            "search",
                            "index",
                            str(root),
                            "--backend",
                            "local",
                            "--local-url",
                            "http://127.0.0.1:8090/v1",
                            "--json",
                        ]
                    )
                self.assertEqual(rc, 0)
                idx_json = json.loads(buf.getvalue())
                self.assertEqual(idx_json["backend"], "local")
                self.assertEqual(idx_json["embed_model"], search.DEFAULT_LOCAL_EMBED_MODEL)

            st_buf = io.StringIO()
            with redirect_stdout(st_buf):
                rc = cli_main.main(["search", "status", "--dir", str(root), "--json"])
            self.assertEqual(rc, 0)
            st_json = json.loads(st_buf.getvalue())
            self.assertTrue(st_json["exists"])
            self.assertEqual(st_json["backend"], "local")
            self.assertEqual(st_json["chunks_count"], 1)

            pg_buf = io.StringIO()
            with redirect_stdout(pg_buf):
                rc = cli_main.main(["search", "purge", "--dir", str(root), "--all", "--json"])
            self.assertEqual(rc, 0)
            pg_json = json.loads(pg_buf.getvalue())
            self.assertTrue(pg_json["index_removed"])

    def test_mcp_semantic_search_respects_local_index_backend(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = root / search.DEFAULT_INDEX_FILENAME
            conn = sqlite3.connect(str(db_path))
            conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            conn.execute(
                "CREATE TABLE chunks ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "path TEXT NOT NULL, start_line INTEGER NOT NULL, end_line INTEGER NOT NULL, "
                "content_hash TEXT NOT NULL, content TEXT NOT NULL, embedding_json TEXT NOT NULL)"
            )
            conn.executemany(
                "INSERT INTO meta (key, value) VALUES (?, ?)",
                [("backend", "local"), ("embed_model", search.DEFAULT_LOCAL_EMBED_MODEL)],
            )
            conn.execute(
                "INSERT INTO chunks (path, start_line, end_line, content_hash, content, embedding_json) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                ("local.py", 1, 2, "h1", "offline embedding hit", json.dumps([1.0, 0.0])),
            )
            conn.commit()
            conn.close()

            # Without --local-url: fail closed, never call NEAR AI.
            with (
                mock.patch.object(mcp_server, "fetch_embeddings", side_effect=AssertionError("must not call NEAR AI")),
                mock.patch.object(mcp_server, "rerank_documents", side_effect=AssertionError("must not rerank")),
            ):
                err_resp = _run_mcp_stdio(
                    [
                        json.dumps(
                            {
                                "jsonrpc": "2.0",
                                "id": 1,
                                "method": "tools/call",
                                "params": {"name": "semantic_search", "arguments": {"query": "offline"}},
                            }
                        )
                    ],
                    enable_swarm_tools=True,
                    search_root=root,
                )[0]
                self.assertEqual(err_resp["error"]["code"], -32602)
                self.assertIn("--local-url", err_resp["error"]["message"])

                # With --local-url: query local embeddings only, never call NEAR AI.
                with (
                    mock.patch.object(
                        mcp_server, "fetch_local_embeddings", return_value=([[1.0, 0.0]], 5)
                    ) as m_local,
                    mock.patch.object(mcp_server, "record_ledger_entry") as m_ledger,
                ):
                    ok_resp = _run_mcp_stdio(
                        [
                            json.dumps(
                                {
                                    "jsonrpc": "2.0",
                                    "id": 2,
                                    "method": "tools/call",
                                    "params": {
                                        "name": "semantic_search",
                                        "arguments": {"query": "offline", "use_rerank": True},
                                    },
                                }
                            )
                        ],
                        enable_swarm_tools=True,
                        search_root=root,
                        local_url="http://127.0.0.1:8090/v1",
                    )[0]
                m_local.assert_called_once()
                self.assertEqual(m_ledger.call_args.kwargs["peer"], "local")
                payload = json.loads(ok_resp["result"]["content"][0]["text"])
                self.assertTrue(payload["ok"])
                self.assertEqual(payload["backend"], "local")
                self.assertFalse(payload["tee"])
                self.assertFalse(payload["reranked"])
                self.assertEqual(payload["results"][0]["path"], "local.py")


if __name__ == "__main__":
    unittest.main()
