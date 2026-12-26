"""Private hardware-TEE audio transcription workflow (`agy-bridge transcribe`)."""
from __future__ import annotations

import http.client
import json
import math
import shutil
import subprocess
import time
import urllib.error
import urllib.request
import uuid
import wave
from pathlib import Path
from typing import Any

from agy_bridge.attestation.evidence import redact_secrets
from agy_bridge.core.catalog import load_catalog
from agy_bridge.core.config import (
    DEFAULT_GATEWAY,
    _NO_REDIRECT_OPENER,
    _read_http_bounded,
    _validate_gateway_url,
    err,
    load_config,
    resolve_api_key,
    warn,
)
from agy_bridge.core.ledger import record_ledger_entry
from agy_bridge.workflows.council import require_tee_model

DEFAULT_TRANSCRIBE_MODEL = "openai/whisper-large-v3"
GEMMA4_MAX_AUDIO_SECONDS = 30.0
MAX_AUDIO_BYTES = 25 * 1024 * 1024  # 25 MiB
MAX_TRANSCRIBE_RESPONSE_BYTES = 4 * 1024 * 1024

SUPPORTED_AUDIO_MIMES: dict[str, str] = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".mp4": "audio/mp4",
    ".mpeg": "audio/mpeg",
    ".mpga": "audio/mpeg",
    ".webm": "audio/webm",
    ".ogg": "audio/ogg",
    ".flac": "audio/flac",
}


def inspect_local_audio_budget(
    audio_path: str | Path,
    *,
    max_seconds: float = GEMMA4_MAX_AUDIO_SECONDS,
) -> dict[str, Any]:
    """Inspect whether an audio file fits within Gemma 4's local ``<= 30s`` audio budget.

    Uses Python stdlib ``wave`` for ``.wav`` files; compressed formats return
    ``duration_known=False`` without requiring third-party audio decoders.
    """
    if not isinstance(max_seconds, (int, float)) or not math.isfinite(float(max_seconds)) or float(max_seconds) <= 0:
        raise ValueError("max_seconds must be a positive finite number")
    budget_s = float(max_seconds)
    p = Path(audio_path).expanduser()
    if not p.exists():
        raise FileNotFoundError(f"Audio file not found: {p}")
    if not p.is_file():
        raise ValueError(f"Audio path is not a regular file: {p}")

    ext = p.suffix.lower()
    duration_s: float | None = None
    duration_known = False
    if ext == ".wav":
        try:
            with wave.open(str(p), "rb") as wf:
                framerate = wf.getframerate()
                nframes = wf.getnframes()
                if framerate > 0:
                    duration_s = round(nframes / float(framerate), 3)
                    duration_known = True
        except (wave.Error, OSError, EOFError):
            duration_s = None
            duration_known = False

    if duration_known and duration_s is not None:
        within_budget: bool | None = duration_s <= budget_s
        segments_needed: int | None = 1 if within_budget else math.ceil(duration_s / budget_s)
        if within_budget:
            recommendation = (
                f"Audio duration ({duration_s:.2f}s) fits within the {budget_s:g}s Gemma 4 local audio limit."
            )
        else:
            recommendation = (
                f"Audio duration ({duration_s:.2f}s) exceeds Gemma 4 local audio checkpoints' "
                f"<= {budget_s:g}s segment limit; split into {segments_needed} segment(s) before local transcription."
            )
    else:
        within_budget = None
        segments_needed = None
        recommendation = (
            f"Duration cannot be inspected offline for {ext or 'unknown'} without third-party decoders; "
            f"verify the clip is <= {budget_s:g}s for Gemma 4 local audio checkpoints or convert/chunk into <= {budget_s:g}s WAV segments."
        )

    return {
        "audio": str(p),
        "format": ext,
        "max_seconds": budget_s,
        "duration_s": duration_s,
        "duration_known": duration_known,
        "within_budget": within_budget,
        "segments_needed": segments_needed,
        "recommendation": recommendation,
    }


def validate_audio_file(
    audio_path: str | Path,
    *,
    max_bytes: int = MAX_AUDIO_BYTES,
) -> tuple[Path, bytes, str]:
    """Validate audio path, file size, and extension/MIME, returning ``(path, bytes, mime)``."""
    p = Path(audio_path).expanduser()
    if not p.exists():
        raise FileNotFoundError(f"Audio file not found: {p}")
    if not p.is_file():
        raise ValueError(f"Audio path is not a regular file: {p}")

    ext = p.suffix.lower()
    mime = SUPPORTED_AUDIO_MIMES.get(ext)
    if not mime:
        supported = ", ".join(sorted(SUPPORTED_AUDIO_MIMES))
        raise ValueError(f"Unsupported audio format {ext!r}; supported: {supported}")

    size = p.stat().st_size
    if size <= 0:
        raise ValueError(f"Audio file is empty: {p}")
    if size > max_bytes:
        raise ValueError(
            f"Audio file exceeds {max_bytes // (1024 * 1024)} MiB limit ({size} bytes): {p}"
        )

    return p, p.read_bytes(), mime


def build_multipart_form_data(
    fields: dict[str, str],
    file_field: str,
    filename: str,
    file_bytes: bytes,
    content_type: str,
    *,
    boundary: str | None = None,
) -> tuple[bytes, str]:
    """Build a ``multipart/form-data`` request body using Python stdlib only."""
    b = boundary or f"----agybridge{uuid.uuid4().hex}"
    while not boundary and b.encode("utf-8") in file_bytes:
        b = f"----agybridge{uuid.uuid4().hex}"
    safe_name = (
        Path(filename).name.replace('"', "").replace("\\", "").replace("\r", "").replace("\n", "")
        or "audio.bin"
    )
    safe_ctype = content_type.replace("\r", "").replace("\n", "")

    parts: list[bytes] = []
    for k, v in fields.items():
        if v is None:
            continue
        safe_k = str(k).replace('"', "").replace("\\", "").replace("\r", "").replace("\n", "")
        parts.append(
            (
                f"--{b}\r\n"
                f'Content-Disposition: form-data; name="{safe_k}"\r\n\r\n'
                f"{v}\r\n"
            ).encode("utf-8")
        )

    safe_field = file_field.replace('"', "").replace("\r", "").replace("\n", "")
    parts.append(
        (
            f"--{b}\r\n"
            f'Content-Disposition: form-data; name="{safe_field}"; filename="{safe_name}"\r\n'
            f"Content-Type: {safe_ctype}\r\n\r\n"
        ).encode("utf-8")
    )
    parts.append(file_bytes)
    parts.append(f"\r\n--{b}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={b}"


def copy_to_clipboard(text: str) -> bool:
    """Best-effort copy of ``text`` to the system clipboard."""
    candidates = [
        ["pbcopy"],
        ["wl-copy"],
        ["xclip", "-selection", "clipboard"],
        ["xsel", "--clipboard", "--input"],
    ]
    for cmd in candidates:
        exe = shutil.which(cmd[0])
        if not exe:
            continue
        try:
            subprocess.run(
                [exe, *cmd[1:]],
                input=text.encode("utf-8"),
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
            )
            return True
        except (OSError, subprocess.SubprocessError):
            continue
    return False


def run_transcribe(
    audio_path: str | Path,
    *,
    model: str = DEFAULT_TRANSCRIBE_MODEL,
    language: str | None = None,
    prompt: str | None = None,
    gateway: str | None = None,
    api_key: str | None = None,
    timeout: int = 120,
    catalog: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Transcribe an audio file using a hardware-TEE Whisper model on NEAR AI Cloud."""
    cfg = load_config()
    if catalog is None:
        try:
            catalog = load_catalog(cfg, offline=True)
        except (Exception, SystemExit):
            catalog = {"models": []}

    resolved_model = require_tee_model(model, catalog, purpose="private audio transcription")
    resolved_gateway = (gateway or cfg.get("gateway_url") or cfg.get("gateway") or DEFAULT_GATEWAY).strip().rstrip("/")
    _validate_gateway_url(resolved_gateway, allow_lan=False)
    key = api_key if api_key is not None else resolve_api_key(cfg)

    p, audio_bytes, mime = validate_audio_file(audio_path)
    fields: dict[str, str] = {"model": resolved_model, "response_format": "json"}
    if language and language.strip():
        fields["language"] = language.strip()
    if prompt and prompt.strip():
        fields["prompt"] = prompt.strip()

    body, content_type = build_multipart_form_data(
        fields,
        file_field="file",
        filename=p.name,
        file_bytes=audio_bytes,
        content_type=mime,
    )

    req = urllib.request.Request(
        f"{resolved_gateway}/audio/transcriptions",
        data=body,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": content_type,
            "User-Agent": "agy-bridge/2.0",
        },
        method="POST",
    )

    t0 = time.monotonic()
    try:
        with _NO_REDIRECT_OPENER.open(req, timeout=max(5, int(timeout))) as resp:
            raw_body = _read_http_bounded(resp, MAX_TRANSCRIBE_RESPONSE_BYTES)
    except urllib.error.HTTPError as exc:
        err_body = exc.read(4096).decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} from {resolved_model}: {redact_secrets(err_body)}") from exc
    except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
        raise RuntimeError(f"Transcription request failed: {redact_secrets(str(exc))}") from exc

    elapsed = round(time.monotonic() - t0, 3)
    raw_text = raw_body.decode("utf-8", errors="replace")
    parsed_json: dict[str, Any] = {}
    try:
        candidate = json.loads(raw_text)
        if isinstance(candidate, dict):
            parsed_json = candidate
            text = str(candidate.get("text") or "")
        else:
            text = raw_text
    except json.JSONDecodeError:
        text = raw_text.strip()

    usage = parsed_json.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    def _safe_int(val: Any, default: int = 0) -> int:
        try:
            return int(val or 0)
        except (TypeError, ValueError):
            return default
    p_tok = _safe_int(usage.get("prompt_tokens") or usage.get("input_tokens"))
    c_tok = _safe_int(usage.get("completion_tokens") or usage.get("output_tokens")) or max(1, len(text) // 4)
    record_ledger_entry(resolved_model, p_tok, c_tok, caller="transcribe", peer="nearai")

    return {
        "ok": True,
        "model": resolved_model,
        "tee": True,
        "audio": str(p),
        "mime": mime,
        "bytes": len(audio_bytes),
        "text": text,
        "language": parsed_json.get("language") or language,
        "duration": parsed_json.get("duration"),
        "elapsed_s": elapsed,
    }


def cmd_transcribe(args: Any) -> int:
    """CLI entrypoint for ``agy-bridge transcribe <audio>``."""
    model = getattr(args, "model", None) or DEFAULT_TRANSCRIBE_MODEL
    language = getattr(args, "language", None)
    prompt = getattr(args, "prompt", None)
    gateway = getattr(args, "gateway", None)
    timeout = int(getattr(args, "timeout", 120) or 120)
    copy_flag = bool(getattr(args, "copy", False))
    json_out = bool(getattr(args, "json_out", False))

    try:
        result = run_transcribe(
            args.audio,
            model=model,
            language=language,
            prompt=prompt,
            gateway=gateway,
            timeout=timeout,
        )
    except (ValueError, FileNotFoundError, OSError, RuntimeError) as exc:
        if json_out:
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        else:
            err(str(exc))
        return 1

    copied = False
    if copy_flag and result["text"]:
        copied = copy_to_clipboard(result["text"])
        if not copied and not json_out:
            warn("Clipboard utility not available (pbcopy/wl-copy/xclip); printing to stdout only.")

    if json_out:
        result["copied"] = copied
        print(json.dumps(result, indent=2))
        return 0

    print(result["text"].strip())
    return 0
