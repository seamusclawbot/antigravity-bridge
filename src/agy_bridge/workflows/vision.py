"""Private hardware-TEE vision workflow (`agy-bridge vision`)."""
from __future__ import annotations

import base64
import http.client
import json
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
    load_config,
    resolve_api_key,
)
from agy_bridge.core.ledger import record_ledger_entry
from agy_bridge.workflows.council import require_tee_model

DEFAULT_VISION_MODEL = "Qwen/Qwen3-VL-30B-A3B-Instruct"
MAX_VISION_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MiB
MAX_VISION_RESPONSE_BYTES = 4 * 1024 * 1024
DEFAULT_VISION_PROMPT = "Describe this image in clear, technical detail."

SUPPORTED_IMAGE_MIMES = frozenset({
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/gif",
})

_EXT_TO_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


def detect_image_mime(data: bytes, path: Path | None = None) -> str:
    """Detect supported image MIME type from magic bytes (with extension check)."""
    if not data:
        raise ValueError("Image file is empty")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"

    suffix = path.suffix.lower() if path is not None else ""
    hint = f" (extension {suffix!r})" if suffix else ""
    raise ValueError(
        f"Unsupported or unrecognized image format{hint}; supported: PNG, JPEG, WebP, GIF"
    )


def validate_vision_image(
    image_path: str | Path,
    *,
    max_bytes: int = MAX_VISION_IMAGE_BYTES,
) -> tuple[Path, bytes, str]:
    """Validate image path, file size, and MIME type, returning ``(path, bytes, mime)``."""
    p = Path(image_path).expanduser()
    if not p.exists():
        raise FileNotFoundError(f"Image file not found: {p}")
    if not p.is_file():
        raise ValueError(f"Image path is not a regular file: {p}")

    size = p.stat().st_size
    if size <= 0:
        raise ValueError(f"Image file is empty: {p}")
    if size > max_bytes:
        raise ValueError(
            f"Image file exceeds {max_bytes // (1024 * 1024)} MiB limit ({size} bytes): {p}"
        )

    data = p.read_bytes()
    mime = detect_image_mime(data, p)
    ext_mime = _EXT_TO_MIME.get(p.suffix.lower())
    if ext_mime and ext_mime != mime:
        raise ValueError(
            f"Image extension {p.suffix!r} ({ext_mime}) does not match detected content ({mime})"
        )
    return p, data, mime


def run_vision(
    image_path: str | Path,
    prompt: str = DEFAULT_VISION_PROMPT,
    *,
    model: str = DEFAULT_VISION_MODEL,
    gateway: str | None = None,
    api_key: str | None = None,
    max_tokens: int = 2048,
    temperature: float = 0.2,
    timeout: int = 120,
    catalog: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Send an image + prompt to a hardware-TEE vision model on NEAR AI Cloud."""
    cfg = load_config()
    if catalog is None:
        try:
            catalog = load_catalog(cfg, offline=True)
        except (Exception, SystemExit):
            catalog = {"models": []}

    resolved_model = require_tee_model(model, catalog, purpose="private vision")
    resolved_gateway = (gateway or cfg.get("gateway_url") or cfg.get("gateway") or DEFAULT_GATEWAY).strip().rstrip("/")
    _validate_gateway_url(resolved_gateway, allow_lan=False)
    key = api_key if api_key is not None else resolve_api_key(cfg)

    p, img_bytes, mime = validate_vision_image(image_path)
    clean_prompt = (prompt or DEFAULT_VISION_PROMPT).strip()
    if not clean_prompt:
        clean_prompt = DEFAULT_VISION_PROMPT

    b64 = base64.b64encode(img_bytes).decode("ascii")
    payload = {
        "model": resolved_model,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are a precise visual analysis assistant running inside a hardware-attested "
                    "Trusted Execution Environment (TEE). Answer accurately and concisely."
                ),
            },
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": clean_prompt},
                    {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                ],
            },
        ],
        "max_tokens": max(1, int(max_tokens)),
        "temperature": float(temperature),
        "stream": False,
    }

    url = f"{resolved_gateway}/chat/completions"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "User-Agent": "agy-bridge/2.0",
        },
        method="POST",
    )

    t0 = time.monotonic()
    try:
        with _NO_REDIRECT_OPENER.open(req, timeout=max(5, int(timeout))) as resp:
            raw_body = _read_http_bounded(resp, MAX_VISION_RESPONSE_BYTES)
    except urllib.error.HTTPError as exc:
        body = exc.read(4096).decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} from {resolved_model}: {redact_secrets(body)}") from exc
    except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
        raise RuntimeError(f"Vision request failed: {redact_secrets(str(exc))}") from exc

    elapsed = round(time.monotonic() - t0, 3)
    try:
        parsed = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Invalid JSON from vision endpoint: {exc}") from exc

    if not isinstance(parsed, dict):
        raise RuntimeError("Invalid JSON from vision endpoint: expected object")

    choices = parsed.get("choices") or []
    content = ""
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        msg = choices[0].get("message") or {}
        if isinstance(msg, dict):
            content = str(msg.get("content") or "")

    usage = parsed.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    def _safe_int(val: Any) -> int:
        try:
            return int(val or 0)
        except (TypeError, ValueError):
            return 0
    p_tok = _safe_int(usage.get("prompt_tokens"))
    c_tok = _safe_int(usage.get("completion_tokens"))
    record_ledger_entry(resolved_model, p_tok, c_tok, caller="vision", peer="nearai")

    return {
        "ok": True,
        "model": resolved_model,
        "tee": True,
        "image": str(p),
        "mime": mime,
        "bytes": len(img_bytes),
        "prompt": clean_prompt,
        "response": content,
        "prompt_tokens": p_tok,
        "completion_tokens": c_tok,
        "elapsed_s": elapsed,
    }


def cmd_vision(args: Any) -> int:
    """CLI entrypoint for ``agy-bridge vision <image>``."""
    prompt = getattr(args, "prompt", None) or DEFAULT_VISION_PROMPT
    model = getattr(args, "model", None) or DEFAULT_VISION_MODEL
    gateway = getattr(args, "gateway", None)
    max_tokens = int(getattr(args, "max_tokens", 2048) or 2048)
    timeout = int(getattr(args, "timeout", 120) or 120)
    json_out = bool(getattr(args, "json_out", False))

    try:
        result = run_vision(
            args.image,
            prompt=prompt,
            model=model,
            gateway=gateway,
            max_tokens=max_tokens,
            timeout=timeout,
        )
    except (ValueError, FileNotFoundError, OSError, RuntimeError) as exc:
        if json_out:
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        else:
            err(str(exc))
        return 1

    if json_out:
        print(json.dumps(result, indent=2))
        return 0

    print(bold(f"Private TEE Vision ({result['model']})"))
    print(dim(f"  image: {result['image']} ({result['mime']}, {result['bytes']} bytes, {result['elapsed_s']}s)"))
    print()
    print(result["response"].strip())
    return 0
