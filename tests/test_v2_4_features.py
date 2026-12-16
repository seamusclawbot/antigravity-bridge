"""Offline unit tests for Phase V2.4: Private Non-Chat TEE Utilities (vision, search, transcribe)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agy_bridge.cli import main as cli_main
from agy_bridge.peers.nearai import render_vision_skill
from agy_bridge.workflows.search import (
    DEFAULT_EMBED_MODEL,
    DEFAULT_RERANK_MODEL,
    index_directory,
    iter_indexable_files,
    search_index,
)
from agy_bridge.workflows.transcribe import (
    DEFAULT_TRANSCRIBE_MODEL,
    build_multipart_form_data,
    run_transcribe,
    validate_audio_file,
)
from agy_bridge.workflows.vision import (
    DEFAULT_VISION_MODEL,
    detect_image_mime,
    run_vision,
    validate_vision_image,
)

# Minimal valid 1x1 PNG bytes
_TINY_PNG = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


class _MockHTTPResp:
    def __init__(self, payload: dict) -> None:
        self._data = json.dumps(payload).encode("utf-8")
        self._offset = 0

    def read(self, n: int = -1) -> bytes:
        if n is None or n < 0:
            chunk = self._data[self._offset :]
            self._offset = len(self._data)
            return chunk
        chunk = self._data[self._offset : self._offset + n]
        self._offset += len(chunk)
        return chunk

    def __enter__(self) -> _MockHTTPResp:
        return self

    def __exit__(self, *args: object) -> None:
        return None


class TestPhaseV24Vision(unittest.TestCase):
    def test_vision_mime_and_size_validation(self) -> None:
        self.assertEqual(detect_image_mime(_TINY_PNG), "image/png")
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "fake.png"
            bad.write_bytes(b"not-a-png-file")
            with self.assertRaises(ValueError):
                validate_vision_image(bad)

            good = Path(tmp) / "ok.png"
            good.write_bytes(_TINY_PNG)
            _, _, mime = validate_vision_image(good)
            self.assertEqual(mime, "image/png")

            with self.assertRaises(ValueError):
                validate_vision_image(good, max_bytes=10)

    def test_vision_strict_tee_routing_and_mock_call(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            img = Path(tmp) / "shot.png"
            img.write_bytes(_TINY_PNG)

            non_tee_catalog = {
                "models": [
                    {"id": "openai/gpt-6.3-astra", "attestable": False, "provider_type": "openai"},
                    {"id": DEFAULT_VISION_MODEL, "attestable": True, "provider_type": "vllm"},
                ]
            }
            with self.assertRaises(ValueError):
                run_vision(
                    img,
                    prompt="Describe",
                    model="openai/gpt-6.3-astra",
                    api_key="sk-test-key",
                    catalog=non_tee_catalog,
                )

            captured: dict = {}

            def _fake_open(req, timeout=60):
                captured["url"] = req.full_url
                captured["body"] = json.loads(req.data.decode("utf-8"))
                return _MockHTTPResp({
                    "choices": [{"message": {"content": "A 1x1 PNG image."}}],
                    "usage": {"prompt_tokens": 25, "completion_tokens": 7},
                })

            with mock.patch("agy_bridge.workflows.vision._NO_REDIRECT_OPENER.open", side_effect=_fake_open), \
                 mock.patch("agy_bridge.workflows.vision.record_ledger_entry") as mock_ledger:
                res = run_vision(
                    img,
                    prompt="What is this?",
                    gateway="https://cloud-api.near.ai/v1",
                    api_key="sk-test-key",
                    catalog=non_tee_catalog,
                )

            self.assertTrue(res["ok"])
            self.assertTrue(res["tee"])
            self.assertEqual(res["model"], DEFAULT_VISION_MODEL)
            self.assertEqual(res["response"], "A 1x1 PNG image.")
            self.assertTrue(captured["url"].endswith("/chat/completions"))
            user_parts = captured["body"]["messages"][1]["content"]
            self.assertEqual(user_parts[1]["type"], "image_url")
            self.assertTrue(user_parts[1]["image_url"]["url"].startswith("data:image/png;base64,"))
            mock_ledger.assert_called_once()

    def test_vision_skill_render(self) -> None:
        skill = render_vision_skill()
        self.assertIn("name: agy-vision", skill)
        self.assertIn("agy-bridge vision", skill)


class TestPhaseV24Search(unittest.TestCase):
    def test_gitignore_and_secret_file_exclusions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / ".gitignore").write_text("ignored_dir/\n*.log\n", encoding="utf-8")
            (root / "app.py").write_text("def hello():\n    return 'world'\n", encoding="utf-8")
            (root / "debug.log").write_text("log line\n", encoding="utf-8")
            (root / ".env").write_text("SECRET=12345\n", encoding="utf-8")
            (root / ".env.local").write_text("SECRET=12345\n", encoding="utf-8")
            (root / "id_rsa").write_text("PRIVATE KEY\n", encoding="utf-8")
            (root / "server.pem").write_text("PEM DATA\n", encoding="utf-8")
            (root / "creds.key").write_text("KEY DATA\n", encoding="utf-8")
            (root / "credentials.json").write_text("{}\n", encoding="utf-8")
            (root / "binary.dat").write_bytes(b"abc\x00def")
            (root / "ignored_dir").mkdir()
            (root / "ignored_dir" / "secret.py").write_text("x = 1\n", encoding="utf-8")
            (root / ".git").mkdir()
            (root / ".git" / "config").write_text("[core]\n", encoding="utf-8")

            files = iter_indexable_files(root)
            rels = {f.relative_to(root).as_posix() for f in files}
            self.assertEqual(rels, {".gitignore", "app.py"})

    def test_search_index_and_query_with_rerank_and_tee_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "auth.py").write_text(
                "def verify_token(tok):\n    return tok.startswith('ok_')\n",
                encoding="utf-8",
            )
            (root / "math_utils.py").write_text(
                "def add_numbers(a, b):\n    return a + b\n",
                encoding="utf-8",
            )

            with self.assertRaises(ValueError):
                index_directory(
                    root,
                    model="openai/gpt-6.3-astra",
                    api_key="sk-test-key",
                    catalog={"models": [{"id": "openai/gpt-6.3-astra", "attestable": False, "provider_type": "openai"}]},
                )

            def _fake_open(req, timeout=60):
                url = req.full_url
                body = json.loads(req.data.decode("utf-8"))
                if url.endswith("/embeddings"):
                    inputs = body["input"]
                    embs = []
                    for i, text in enumerate(inputs):
                        vec = [1.0, 0.0] if "token" in text.lower() or "verify" in text.lower() else [0.0, 1.0]
                        embs.append({"index": i, "embedding": vec})
                    return _MockHTTPResp({"data": embs, "usage": {"prompt_tokens": 12}})
                if url.endswith("/rerank"):
                    return _MockHTTPResp({
                        "results": [{"index": 0, "relevance_score": 0.99}],
                        "usage": {"prompt_tokens": 8},
                    })
                raise AssertionError(f"Unexpected URL: {url}")

            tee_cat = {
                "models": [
                    {"id": DEFAULT_EMBED_MODEL, "attestable": True, "provider_type": "vllm"},
                    {"id": DEFAULT_RERANK_MODEL, "attestable": True, "provider_type": "vllm"},
                ]
            }
            with mock.patch("agy_bridge.workflows.search._NO_REDIRECT_OPENER.open", side_effect=_fake_open), \
                 mock.patch("agy_bridge.workflows.search.record_ledger_entry"):
                idx_res = index_directory(
                    root,
                    gateway="https://cloud-api.near.ai/v1",
                    api_key="sk-test-key",
                    catalog=tee_cat,
                )
                self.assertTrue(idx_res["ok"])
                self.assertEqual(idx_res["files_indexed"], 2)
                self.assertEqual(idx_res["chunks_embedded"], 2)

                q_res = search_index(
                    "verify auth token",
                    directory=root,
                    gateway="https://cloud-api.near.ai/v1",
                    api_key="sk-test-key",
                    catalog=tee_cat,
                )

            self.assertTrue(q_res["ok"])
            self.assertTrue(q_res["reranked"])
            self.assertEqual(q_res["results"][0]["path"], "auth.py")
            self.assertAlmostEqual(q_res["results"][0]["score"], 0.99)


class TestPhaseV24Transcribe(unittest.TestCase):
    def test_multipart_builder_and_audio_validation(self) -> None:
        body, ctype = build_multipart_form_data(
            {"model": DEFAULT_TRANSCRIBE_MODEL, "language": "en"},
            "file",
            'clip"\r\n.wav',
            b"RIFF\x00\x00\x00\x00WAVEfmt ",
            "audio/wav",
            boundary="testboundary",
        )
        self.assertEqual(ctype, "multipart/form-data; boundary=testboundary")
        self.assertIn(b'filename="clip.wav"', body)
        self.assertIn(b'name="model"\r\n\r\nopenai/whisper-large-v3\r\n', body)

        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "note.txt"
            bad.write_text("hello", encoding="utf-8")
            with self.assertRaises(ValueError):
                validate_audio_file(bad)

    def test_transcribe_strict_tee_routing_and_mock_call(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "voice.wav"
            wav.write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")

            with self.assertRaises(ValueError):
                run_transcribe(
                    wav,
                    model="openai/gpt-6.3-astra",
                    api_key="sk-test-key",
                    catalog={"models": [{"id": "openai/gpt-6.3-astra", "attestable": False, "provider_type": "openai"}]},
                )

            captured: dict = {}

            def _fake_open(req, timeout=60):
                captured["url"] = req.full_url
                captured["ctype"] = req.headers.get("Content-type") or req.headers.get("Content-Type")
                captured["body"] = req.data
                return _MockHTTPResp({"text": "Run the security council on proxy.py", "language": "en"})

            with mock.patch("agy_bridge.workflows.transcribe._NO_REDIRECT_OPENER.open", side_effect=_fake_open), \
                 mock.patch("agy_bridge.workflows.transcribe.record_ledger_entry") as mock_ledger:
                res = run_transcribe(
                    wav,
                    language="en",
                    gateway="https://cloud-api.near.ai/v1",
                    api_key="sk-test-key",
                )

            self.assertTrue(res["ok"])
            self.assertTrue(res["tee"])
            self.assertEqual(res["model"], DEFAULT_TRANSCRIBE_MODEL)
            self.assertEqual(res["text"], "Run the security council on proxy.py")
            self.assertTrue(captured["url"].endswith("/audio/transcriptions"))
            self.assertIn("multipart/form-data; boundary=", captured["ctype"])
            self.assertIn(b"WAVEfmt ", captured["body"])
            mock_ledger.assert_called_once()

    def test_cli_subparsers_registered(self) -> None:
        with mock.patch("agy_bridge.workflows.vision.run_vision", return_value={
            "ok": True, "model": DEFAULT_VISION_MODEL, "tee": True,
            "image": "shot.png", "mime": "image/png", "bytes": 10,
            "prompt": "hi", "response": "ok", "prompt_tokens": 1,
            "completion_tokens": 1, "elapsed_s": 0.1,
        }) as m_vis:
            rc = cli_main.main(["vision", "shot.png", "--prompt", "hi", "--json"])
            self.assertEqual(rc, 0)
            m_vis.assert_called_once()

        with mock.patch("agy_bridge.workflows.search.search_index", return_value={
            "ok": True, "query": "auth token", "index_path": "idx.sqlite",
            "embed_model": DEFAULT_EMBED_MODEL, "rerank_model": None,
            "reranked": False, "rerank_warning": None, "tee": True,
            "total_chunks_searched": 1, "results": [], "elapsed_s": 0.1,
        }) as m_search:
            rc = cli_main.main(["search", "query", "auth token", "--no-rerank", "--json"])
            self.assertEqual(rc, 0)
            m_search.assert_called_once()

        with mock.patch("agy_bridge.workflows.transcribe.run_transcribe", return_value={
            "ok": True, "model": DEFAULT_TRANSCRIBE_MODEL, "tee": True,
            "audio": "note.m4a", "mime": "audio/mp4", "bytes": 10,
            "text": "hello", "language": "en", "duration": None, "elapsed_s": 0.1,
        }) as m_tr:
            rc = cli_main.main(["transcribe", "note.m4a", "--json"])
            self.assertEqual(rc, 0)
            m_tr.assert_called_once()


if __name__ == "__main__":
    unittest.main()
