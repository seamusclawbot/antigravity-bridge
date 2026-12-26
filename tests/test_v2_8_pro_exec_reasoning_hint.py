"""Offline tests for effort-aware reasoning-budget hints in ``cmd_pro_exec``."""
from __future__ import annotations

import argparse
import io
import json
import sys
from pathlib import Path
from unittest import mock

import pytest

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from agy_bridge.peers import nearai


def test_length_hint_unset_effort(capsys):
    with pytest.raises(SystemExit):
        nearai._die_empty_pro_exec_stream(
            "deepseek-ai/DeepSeek-V4.1-Flash-1017", 60, "", 9000, "length", "",
        )
    err = capsys.readouterr().err
    assert "output budget exhausted" in err
    assert "--reasoning-effort none" in err
    assert "--reasoning-effort low" in err
    assert "higher --max-tokens" in err


def test_length_hint_low_effort_with_reasoning(capsys):
    with pytest.raises(SystemExit):
        nearai._die_empty_pro_exec_stream(
            "deepseek-ai/DeepSeek-V4.1-Flash-1017", 60, "", 31217, "length", "",
            reasoning_effort="low",
        )
    err = capsys.readouterr().err
    assert "during reasoning even under --reasoning-effort low" in err
    assert "retry with --reasoning-effort none" in err
    assert "higher --max-tokens" in err
    assert "smaller input chunk" in err
    assert "or --reasoning-effort low" not in err


def test_length_hint_low_effort_without_reasoning(capsys):
    with pytest.raises(SystemExit):
        nearai._die_empty_pro_exec_stream(
            "deepseek-ai/DeepSeek-V4.1-Flash-1017", 60, "", 0, "length", "",
            reasoning_effort="low",
        )
    err = capsys.readouterr().err
    assert "during reasoning even under" not in err
    assert "retry with --reasoning-effort none" in err
    assert "higher --max-tokens" in err
    assert "--reasoning-effort low" not in err


def test_length_hint_none_effort(capsys):
    with pytest.raises(SystemExit):
        nearai._die_empty_pro_exec_stream(
            "deepseek-ai/DeepSeek-V4.1-Flash-1017", 60, "", 0, "length", "",
            reasoning_effort="none",
        )
    err = capsys.readouterr().err
    assert "retry with higher --max-tokens or a smaller input chunk" in err
    assert "--reasoning-effort" not in err


@pytest.mark.parametrize(
    "effort,must_include,must_exclude",
    [
        (None, ["--reasoning-effort none", "--reasoning-effort low", "higher --timeout"], []),
        ("low", ["--reasoning-effort none", "higher --timeout", "smaller input chunk"], ["--reasoning-effort low"]),
        ("none", ["higher --timeout", "smaller input chunk"], ["--reasoning-effort"]),
    ],
)
def test_timeout_hint_effort_aware(capsys, effort, must_include, must_exclude):
    with pytest.raises(SystemExit):
        nearai._die_empty_pro_exec_stream(
            "Qwen/Qwen3.8-27B", 120, "timeout", 500, "", "",
            reasoning_effort=effort,
        )
    err = capsys.readouterr().err
    for needle in must_include:
        assert needle in err
    for needle in must_exclude:
        assert needle not in err


def _make_pro_exec_args(*, stream: bool, reasoning_effort: str = "low") -> argparse.Namespace:
    return argparse.Namespace(
        model="deepseek-ai/DeepSeek-V4.1-Flash-1017",
        profile=None,
        tier=None,
        budget=None,
        tee=True,
        min_context=None,
        list_models=False,
        sort="cheap",
        search=None,
        prompt="hello",
        input_file=None,
        system=None,
        json_out=False,
        out=None,
        ack_json=False,
        delegation_receipt=False,
        fresh_context=False,
        context_file=None,
        strict_dlp=False,
        artifact_root=None,
        stream=stream,
        no_stream=not stream,
        e2ee=False,
        e2ee_version=None,
        show_reasoning=False,
        reasoning_effort=reasoning_effort,
        max_tokens=2048,
        max_retries=0,
        timeout=30,
        offline=True,
        refresh=False,
    )


class _FakeResponse:
    def __init__(self, body: bytes, content_type: str):
        self._buf = io.BytesIO(body)
        self.headers = {"Content-Type": content_type}
        self.status = 200

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def readline(self, n: int = -1) -> bytes:
        return self._buf.readline(n)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_cmd_pro_exec_threads_reasoning_effort_non_stream(capsys):
    payload = json.dumps({
        "choices": [{
            "finish_reason": "length",
            "message": {"role": "assistant", "content": "", "reasoning_content": "x" * 1200},
        }],
        "usage": {"prompt_tokens": 10, "completion_tokens": 2048},
    }).encode("utf-8")

    with (
        mock.patch.object(nearai, "load_config", return_value={"gateway": "https://cloud-api.near.ai/v1"}),
        mock.patch.object(nearai, "resolve_api_key", return_value="sk-test"),
        mock.patch.object(nearai, "load_catalog", return_value={"models": []}),
        mock.patch.object(nearai, "record_ledger_entry"),
        mock.patch.object(nearai._NO_REDIRECT_OPENER, "open", return_value=_FakeResponse(payload, "application/json")),
    ):
        with pytest.raises(SystemExit):
            nearai.cmd_pro_exec(_make_pro_exec_args(stream=False, reasoning_effort="low"))
    err = capsys.readouterr().err
    assert "during reasoning even under --reasoning-effort low" in err
    assert "retry with --reasoning-effort none" in err


def test_cmd_pro_exec_threads_reasoning_effort_stream(capsys):
    sse = (
        'data: {"choices":[{"delta":{"reasoning_content":"think"},"finish_reason":null}]}\n\n'
        'data: {"choices":[{"delta":{},"finish_reason":"length"}]}\n\n'
        'data: [DONE]\n\n'
    ).encode("utf-8")

    with (
        mock.patch.object(nearai, "load_config", return_value={"gateway": "https://cloud-api.near.ai/v1"}),
        mock.patch.object(nearai, "resolve_api_key", return_value="sk-test"),
        mock.patch.object(nearai, "load_catalog", return_value={"models": []}),
        mock.patch.object(nearai, "record_ledger_entry"),
        mock.patch.object(nearai._NO_REDIRECT_OPENER, "open", return_value=_FakeResponse(sse, "text/event-stream")),
    ):
        with pytest.raises(SystemExit):
            nearai.cmd_pro_exec(_make_pro_exec_args(stream=True, reasoning_effort="low"))
    err = capsys.readouterr().err
    assert "during reasoning even under --reasoning-effort low" in err
    assert "retry with --reasoning-effort none" in err
