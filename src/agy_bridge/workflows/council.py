"""Multi-model adversarial review (`council` / `diff-review`) workflow."""
from __future__ import annotations

import http.client
import json
import os
import queue
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from agy_bridge.attestation.evidence import redact_secrets
from agy_bridge.core.ack import (
    ArtifactSink,
    build_tiny_ack,
    default_council_summary,
    emit_tiny_ack,
)
from agy_bridge.core.catalog import load_catalog
from agy_bridge.core.fs_safe import _validate_safe_destination
from agy_bridge.core.config import (
    DEFAULT_GATEWAY,
    ID_RE,
    _NO_REDIRECT_OPENER,
    _read_http_bounded,
    _validate_gateway_url,
    bold,
    dim,
    err,
    load_config,
    resolve_api_key,
    warn,
)
from agy_bridge.core.ledger import record_ledger_entry
from agy_bridge.core.privacy import (
    _is_tee_model,
    check_privacy_filter_tee,
    normalize_dlp_mode,
    scan_text_for_secrets,
    redact_text_secrets,
)
from agy_bridge.peers.grok import (
    GROK_CLI_CANDIDATES,
    XAI_API_BASE_URL,
    XAI_API_KEY_ENV,
    _is_safe_executable,
)

COUNCIL_PRESETS: dict[str, tuple[str, ...]] = {
    "frontier": (
        "openai/gpt-6.3-astra",
        "anthropic/claude-sonnet-5-5",
        "grok-4.7",
    ),
    "tee-security": (
        "Qwen/Qwen3.8-27B",
        "Qwen/Qwen3.8-27B-abliterated",
        "deepseek-ai/DeepSeek-V4.1-Flash-1017",
    ),
    "fast": (
        "z-ai/glm-5.3-flash",
        "deepseek-ai/DeepSeek-V4.1-Flash-1017",
        "openai/gpt-5.4-nano",
    ),
}

# Known TEE model IDs (lowercase) used as offline fallback when catalog cache is empty.
KNOWN_TEE_MODELS: frozenset[str] = frozenset({
    "qwen/qwen3.8-27b",
    "qwen/qwen3.8-27b-abliterated",
    "deepseek-ai/deepseek-v4.1-flash-1017",
    "deepseek/deepseek-v4.1-flash-1017",
    "deepseek-ai/deepseek-v4.1-flash-1214",
    "deepseek-ai/deepseek-v4.1-flash-1214-abliterated",
    "z-ai/glm-5.3-flash",
    "moonshotai/kimi-k3",
    "moonshotai/kimi-k3.1-pro",
    "moonshotai/kimi-k3.1-pro-abliterated",
    "qwen/qwen3-vl-30b-a3b-instruct",
    "qwen/qwen3-embedding-0.6b",
    "qwen/qwen3-reranker-0.6b",
    "openai/whisper-large-v3",
})

SEVERITY_ORDER = {
    "critical": 0,
    "high": 1,
    "medium": 2,
    "low": 3,
    "info": 4,
}

MAX_COUNCIL_INPUT_CHARS = 80_000
MAX_FILE_BYTES = 64 * 1024
MAX_TOTAL_FILES_BYTES = 256 * 1024

EVIDENCE_KINDS: tuple[str, ...] = ("pytest", "chrome-devtools", "android", "log", "json")
MAX_EVIDENCE_FILE_BYTES = 64 * 1024
MAX_TOTAL_EVIDENCE_BYTES = 192 * 1024

_COUNCIL_EVIDENCE_INSTRUCTION = (
    "\n\nRuntime evidence is attached under '## Runtime Evidence (Sanitized)'. "
    "Cross-check every hypothesis and finding against this runtime evidence. "
    "Explicitly distinguish issues confirmed by runtime evidence from static or "
    "hypothetical concerns, and do not claim runtime verification for anything "
    "not directly supported by the attached artifacts."
)

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{[\s\S]*?\}|\[[\s\S]*?\])\s*```", re.IGNORECASE)
_STOPWORDS = frozenset({
    "the", "a", "an", "and", "or", "in", "on", "at", "to", "for", "of", "with",
    "is", "are", "was", "were", "be", "been", "by", "from", "as", "that", "this",
    "it", "not", "can", "may", "should", "could", "would", "when", "if",
})

COUNCIL_TEMPLATES: tuple[str, ...] = ("review", "debug-hypotheses")

_COUNCIL_SYSTEM_PROMPT = (
    "You are an adversarial code & architecture reviewer on a multi-model review council.\n"
    "Analyze the provided target carefully for bugs, security vulnerabilities, race conditions, "
    "edge-case failures, missing validation, or architectural flaws.\n"
    "Respond ONLY with valid JSON matching this schema:\n"
    "{\n"
    '  "summary": "1-3 sentence overall assessment",\n'
    '  "findings": [\n'
    "    {\n"
    '      "title": "Short specific issue title",\n'
    '      "severity": "critical|high|medium|low|info",\n'
    '      "location": "file:line or symbol (or general)",\n'
    '      "description": "Concrete technical explanation of why this is an issue",\n'
    '      "recommendation": "Specific actionable fix"\n'
    "    }\n"
    "  ]\n"
    "}\n"
    "If no issues are found, return an empty findings array."
)

_COUNCIL_DEBUG_SYSTEM_PROMPT = (
    "You are a root-cause debugging specialist on a multi-model diagnostic council.\n"
    "Propose ranked, mutually distinct root-cause hypotheses for the reported failure, "
    "error log, or diff. Avoid jumping to a single unverified fix.\n"
    "Respond ONLY with valid JSON matching this schema:\n"
    "{\n"
    '  "summary": "1-3 sentence overall diagnostic assessment",\n'
    '  "findings": [\n'
    "    {\n"
    '      "title": "Ranked hypothesis title (e.g. H1: ...)",\n'
    '      "severity": "critical|high|medium|low|info",\n'
    '      "location": "file:line or symbol (or general)",\n'
    '      "description": "Root-cause mechanism and a concrete falsifying experiment to rule it in or out",\n'
    '      "recommendation": "Minimal reproduction step and targeted verification or fix if confirmed"\n'
    "    }\n"
    "  ]\n"
    "}\n"
    "If no plausible hypotheses can be formed, return an empty findings array."
)


def is_model_tee(model_id: str, catalog: dict[str, Any] | None = None) -> bool:
    """Return True only if ``model_id`` is a verified hardware-TEE model."""
    clean = (model_id or "").strip()
    if not clean:
        return False
    low = clean.lower()
    if low.startswith("local:") or low.startswith("grok-") or low.startswith("x-ai/"):
        return False
    if catalog and isinstance(catalog.get("models"), list):
        for m in catalog["models"]:
            if isinstance(m, dict) and (m.get("id") or "").strip().lower() == low:
                return _is_tee_model(m)
    return low in KNOWN_TEE_MODELS


def require_tee_model(model_id: str, catalog: dict[str, Any] | None = None, *, purpose: str = "TEE utility") -> str:
    """Validate ``model_id`` and enforce strict hardware-TEE routing."""
    clean = (model_id or "").strip()
    if not clean or not ID_RE.match(clean):
        raise ValueError(f"Invalid model ID for {purpose}: {model_id!r}")
    if not is_model_tee(clean, catalog):
        raise ValueError(
            f"Refusing non-TEE model {clean!r} for {purpose}; only hardware-TEE models are permitted."
        )
    return clean


def resolve_council_panel(
    preset: str = "frontier",
    models_csv: str | None = None,
    *,
    tee_only: bool = False,
    catalog: dict[str, Any] | None = None,
) -> list[str]:
    """Resolve and validate the 2-4 model panel for `council` / `diff-review`."""
    if models_csv and models_csv.strip():
        raw_models = [m.strip() for m in models_csv.split(",") if m.strip()]
    else:
        p_key = (preset or "frontier").strip().lower()
        if p_key not in COUNCIL_PRESETS:
            raise ValueError(
                f"Unknown council preset {preset!r} (expected: {', '.join(sorted(COUNCIL_PRESETS))})"
            )
        raw_models = list(COUNCIL_PRESETS[p_key])

    panel: list[str] = []
    seen: set[str] = set()
    for mid in raw_models:
        check_id = mid[6:] if mid.lower().startswith("local:") else mid
        if not check_id or not ID_RE.match(check_id):
            raise ValueError(f"Invalid model ID in council panel: {mid!r}")
        low = mid.lower()
        if low not in seen:
            seen.add(low)
            panel.append(mid)

    if len(panel) < 2 or len(panel) > 4:
        raise ValueError(f"Council panel must contain 2-4 unique models (got {len(panel)}: {panel})")

    enforce_tee = tee_only or (preset or "").strip().lower() == "tee-security"

    if enforce_tee:
        non_tee = [m for m in panel if not is_model_tee(m, catalog)]
        if non_tee:
            raise ValueError(
                "TEE-only panel policy violated; non-TEE models rejected: " + ", ".join(non_tee)
            )
    return panel


def _run_git_diff(*, staged: bool = False, range_spec: str | None = None, cwd: Path | None = None) -> str:
    cmd = ["git", "diff", "--no-color"]
    if staged:
        cmd.append("--staged")
    elif range_spec:
        if range_spec.startswith("-"):
            raise ValueError(f"Invalid git range_spec {range_spec!r}: must not start with '-'")
        cmd.extend(["--", range_spec])
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        timeout=20,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git diff failed: {(proc.stderr or proc.stdout).strip()}")
    out = proc.stdout
    # For default `diff-review` with no flags, fall back to staged diff if unstaged is empty.
    if not out.strip() and not staged and not range_spec:
        proc_staged = subprocess.run(
            ["git", "diff", "--no-color", "--staged"],
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=20,
        )
        if proc_staged.returncode == 0 and proc_staged.stdout.strip():
            return proc_staged.stdout
    return out


def _infer_evidence_kind(path_str: str) -> str:
    """Infer runtime evidence kind from filename or extension."""
    low_name = Path(path_str).name.lower()
    if any(tok in low_name for tok in ("pytest", "junit")):
        return "pytest"
    if any(tok in low_name for tok in ("devtools", "chrome", "lighthouse", "har")):
        return "chrome-devtools"
    if any(tok in low_name for tok in ("android", "adb", "logcat")):
        return "android"
    if low_name.endswith((".json", ".jsonl")):
        return "json"
    return "log"


def _redact_evidence_text(raw_text: str) -> tuple[str, int]:
    """Apply Layer A secret redaction to runtime evidence text and return (sanitized, count)."""
    after_layer_a, hits = redact_text_secrets(raw_text)
    after_ev = redact_secrets(after_layer_a)
    redaction_count = len(hits)
    if after_ev != after_layer_a and redaction_count == 0:
        redaction_count = 1
    elif after_ev != after_layer_a:
        redaction_count += 1
    return after_ev, redaction_count


def sanitize_inline_runtime_evidence(
    evidence_text: str,
    evidence_kind: str = "log",
) -> tuple[str, dict[str, Any]]:
    """Sanitize inline runtime evidence text and return (markdown_section, manifest_entry)."""
    kind = (evidence_kind or "log").strip().lower()
    if kind not in EVIDENCE_KINDS:
        raise ValueError(
            f"Unknown evidence kind {evidence_kind!r}; expected one of: {', '.join(EVIDENCE_KINDS)}"
        )
    encoded = (evidence_text or "").encode("utf-8", errors="replace")
    truncated = len(encoded) > MAX_EVIDENCE_FILE_BYTES
    if truncated:
        encoded = encoded[:MAX_EVIDENCE_FILE_BYTES]
    decoded = encoded.decode("utf-8", errors="ignore" if truncated else "replace")
    sanitized, redactions = _redact_evidence_text(decoded)
    label = f"inline-{kind}"
    manifest_entry: dict[str, Any] = {
        "kind": kind,
        "label": label,
        "bytes": len(encoded),
        "truncated": truncated,
        "dlp_redactions": redactions,
    }
    section = f"## Runtime Evidence (Sanitized)\n### [{kind}] {label}\n```\n{sanitized}\n```"
    return section, manifest_entry


def collect_runtime_evidence(evidence_specs: list[str]) -> tuple[str, list[dict[str, Any]]]:
    """Read, validate, cap, and Layer-A-redact runtime evidence files for council reviews."""
    if not evidence_specs:
        return "", []

    blocks: list[str] = []
    manifest: list[dict[str, Any]] = []
    total_bytes = 0

    for raw_spec in evidence_specs:
        spec = (raw_spec or "").strip()
        if not spec:
            continue
        if ":" in spec:
            prefix, rest = spec.split(":", 1)
            if prefix.lower() in EVIDENCE_KINDS and rest:
                kind = prefix.lower()
                raw_path = rest
            elif (
                len(prefix) >= 2
                and prefix.replace("-", "").isalpha()
                and not Path(spec).expanduser().exists()
            ):
                raise ValueError(
                    f"Unknown evidence kind {prefix!r}; expected one of: {', '.join(EVIDENCE_KINDS)}"
                )
            else:
                raw_path = spec
                kind = _infer_evidence_kind(raw_path)
        else:
            raw_path = spec
            kind = _infer_evidence_kind(raw_path)

        p = Path(raw_path).expanduser()
        try:
            st = os.lstat(p)
        except FileNotFoundError as exc:
            raise FileNotFoundError(f"Evidence file not found: {p.name}") from exc
        except OSError as exc:
            raise ValueError(f"Unable to stat evidence file {p.name}: {redact_secrets(str(exc))}") from exc

        if stat.S_ISLNK(st.st_mode):
            raise ValueError(f"Refusing symlinked evidence file: {p.name}")
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f"Evidence path is not a regular file: {p.name}")

        remaining = MAX_TOTAL_EVIDENCE_BYTES - total_bytes
        if remaining <= 0:
            break
        read_cap = min(MAX_EVIDENCE_FILE_BYTES, remaining)
        with p.open("rb") as stream:
            data = stream.read(read_cap + 1)
        truncated = len(data) > read_cap
        if truncated:
            data = data[:read_cap]
        total_bytes += len(data)

        decoded = data.decode("utf-8", errors="ignore" if truncated else "replace")
        sanitized, redactions = _redact_evidence_text(decoded)
        label = redact_secrets(p.name)
        manifest.append({
            "kind": kind,
            "label": label,
            "bytes": len(data),
            "truncated": truncated,
            "dlp_redactions": redactions,
        })
        blocks.append(f"### [{kind}] {label}\n```\n{sanitized}\n```")

    if not blocks:
        return "", []
    return "## Runtime Evidence (Sanitized)\n" + "\n\n".join(blocks), manifest


def collect_review_input(
    *,
    prompt: str | None = None,
    files: list[str] | None = None,
    use_diff: bool = False,
    staged: bool = False,
    range_spec: str | None = None,
    diff_file: str | None = None,
    evidence_specs: list[str] | None = None,
    stdin_text: str | None = None,
    cwd: Path | None = None,
) -> tuple[str, dict[str, Any]]:
    """Assemble review target text from prompt, files, git diff, runtime evidence, or stdin."""
    sections: list[str] = []
    meta: dict[str, Any] = {"sources": [], "truncated": False, "runtime_evidence": []}

    if prompt and prompt.strip():
        sections.append("## Review Request\n" + prompt.strip())
        meta["sources"].append("prompt")

    if files:
        total_bytes = 0
        file_blocks: list[str] = []
        for raw_path in files:
            p = Path(raw_path).expanduser()
            if not p.is_file():
                raise FileNotFoundError(f"Review file not found: {raw_path}")
            data = p.read_bytes()
            if len(data) > MAX_FILE_BYTES:
                data = data[:MAX_FILE_BYTES]
                meta["truncated"] = True
            total_bytes += len(data)
            if total_bytes > MAX_TOTAL_FILES_BYTES:
                meta["truncated"] = True
                break
            file_blocks.append(f"### File: {raw_path}\n```\n{data.decode('utf-8', 'replace')}\n```")
        if file_blocks:
            sections.append("## Files\n" + "\n\n".join(file_blocks))
            meta["sources"].append("files")

    if diff_file:
        dp = Path(diff_file).expanduser()
        if not dp.is_file():
            raise FileNotFoundError(f"Diff file not found: {diff_file}")
        diff_text = dp.read_text(encoding="utf-8", errors="replace")
        if not diff_text.strip():
            raise ValueError(f"Diff file is empty: {diff_file}")
        sections.append("## Diff\n```diff\n" + diff_text.strip() + "\n```")
        meta["sources"].append("diff_file")
    elif use_diff or staged or range_spec:
        diff_text = _run_git_diff(staged=staged, range_spec=range_spec, cwd=cwd)
        if not diff_text.strip():
            raise ValueError("git diff produced no changes to review.")
        sections.append("## Git Diff\n```diff\n" + diff_text.strip() + "\n```")
        meta["sources"].append("git_diff")

    if evidence_specs:
        ev_section, ev_manifest = collect_runtime_evidence(evidence_specs)
        if ev_section and ev_manifest:
            sections.append(ev_section)
            meta["sources"].append("runtime_evidence")
            meta["runtime_evidence"] = ev_manifest
            if any(entry.get("truncated") for entry in ev_manifest):
                meta["truncated"] = True

    if not sections and stdin_text and stdin_text.strip():
        sections.append("## Input\n" + stdin_text.strip())
        meta["sources"].append("stdin")

    if not sections:
        raise ValueError("No review input provided (pass a prompt, --files, --diff/--staged/--range, or stdin).")

    combined = "\n\n".join(sections)
    if len(combined) > MAX_COUNCIL_INPUT_CHARS:
        combined = combined[:MAX_COUNCIL_INPUT_CHARS] + "\n\n[... truncated for council context budget ...]"
        meta["truncated"] = True
    meta["input_chars"] = len(combined)
    return combined, meta


def apply_council_privacy_gate(
    review_text: str,
    panel: list[str],
    *,
    dlp_mode: str | None = None,
    strict_dlp: bool = False,
    privacy_filter: bool = False,
    gateway_url: str = DEFAULT_GATEWAY,
    api_key: str = "",
    catalog: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Enforce Layer A DLP and optional Layer B TEE `privacy-filter` when non-TEE models are present."""
    has_non_tee = any(not is_model_tee(m, catalog) for m in panel)
    norm_dlp = normalize_dlp_mode(dlp_mode, strict=strict_dlp)
    info: dict[str, Any] = {
        "has_non_tee": has_non_tee,
        "dlp_mode": norm_dlp,
        "dlp_hits": 0,
        "dlp_kinds": [],
        "privacy_filter_checked": False,
        "privacy_filter_flagged": False,
    }

    if not has_non_tee:
        return review_text, info

    processed_text = review_text
    if norm_dlp != "off":
        if norm_dlp == "redact":
            processed_text, hits = redact_text_secrets(review_text)
        else:
            hits = scan_text_for_secrets(review_text)
        kinds = sorted({str(h.get("kind") or "secret") for h in hits})
        info["dlp_hits"] = len(hits)
        info["dlp_kinds"] = kinds
        if hits:
            if norm_dlp == "block":
                raise PermissionError(
                    f"DLP blocked council request to non-TEE panel ({len(hits)} secret match(es): {', '.join(kinds)})"
                )
            if norm_dlp == "redact":
                warn(f"DLP redacted {len(hits)} secret match(es) ({', '.join(kinds)}) before non-TEE council dispatch.")
            else:
                warn(f"DLP warning: {len(hits)} potential secret match(es) ({', '.join(kinds)}) in non-TEE council input.")

    if privacy_filter:
        res = check_privacy_filter_tee(gateway_url, api_key, processed_text)
        info["privacy_filter_checked"] = bool(res.get("checked"))
        info["privacy_filter_flagged"] = bool(res.get("flagged"))
        if not res.get("checked"):
            raise PermissionError(
                f"TEE privacy-filter pre-flight failed closed: {res.get('error') or 'unavailable'}"
            )
        if res.get("flagged"):
            cats = ", ".join(res.get("categories") or ["sensitive"])
            raise PermissionError(
                f"TEE privacy-filter blocked council request to non-TEE panel (categories: {cats})"
            )

    return processed_text, info


def _find_grok_cli() -> str | None:
    for cand in GROK_CLI_CANDIDATES:
        resolved = shutil.which(cand)
        if resolved and _is_safe_executable(resolved):
            return resolved
    return None


def _call_openai_compat(
    *,
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    timeout: float,
    allow_lan: bool = False,
    strip_reasoning_effort: bool = False,
) -> tuple[str, int, int]:
    validated = _validate_gateway_url(base_url, allow_lan=allow_lan).rstrip("/")
    payload: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.2,
        "stream": True,
    }
    if not strip_reasoning_effort and not model.lower().startswith("anthropic/"):
        payload["reasoning_effort"] = "medium"

    headers = {
        "Content-Type": "application/json",
        "Accept": "text/event-stream, application/json",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    def _read_compat_response(resp) -> tuple[str, int, int]:
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if "text/event-stream" not in ctype:
            raw = _read_http_bounded(resp, 4 * 1024 * 1024).decode("utf-8", "replace")
            try:
                data = json.loads(raw)
            except ValueError as exc:
                raise RuntimeError(f"Invalid JSON from model: {exc}") from exc
            if not isinstance(data, dict):
                raise RuntimeError("Invalid JSON from model: expected object")
            choices = data.get("choices") or []
            if not choices or not isinstance(choices[0], dict):
                raise RuntimeError("Empty choices in model response")
            msg = choices[0].get("message") or {}
            content = (msg.get("content") if isinstance(msg, dict) else "") or ""
            if not content and isinstance(msg, dict) and msg.get("reasoning_content"):
                content = msg.get("reasoning_content") or ""
            usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
            try:
                pt = int(usage.get("prompt_tokens") or 0)
            except (TypeError, ValueError):
                pt = 0
            try:
                ct = int(usage.get("completion_tokens") or 0)
            except (TypeError, ValueError):
                ct = 0
            return str(content), pt, ct

        content_parts: list[str] = []
        reasoning_parts: list[str] = []
        pt = 0
        ct = 0
        total_bytes = 0
        buf = b""
        while True:
            chunk = resp.read1(4096) if hasattr(resp, "read1") else resp.read(4096)
            if not chunk:
                break
            total_bytes += len(chunk)
            if total_bytes > 8 * 1024 * 1024:
                raise RuntimeError("SSE response exceeded 8 MiB limit")
            buf += chunk
            while b"\n" in buf:
                line_b, buf = buf.split(b"\n", 1)
                line = line_b.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                item_raw = line[5:].strip()
                if not item_raw or item_raw == "[DONE]":
                    continue
                try:
                    ev = json.loads(item_raw)
                except ValueError:
                    continue
                if not isinstance(ev, dict):
                    continue
                usage = ev.get("usage")
                if isinstance(usage, dict):
                    try:
                        pt = int(usage.get("prompt_tokens") or pt)
                    except (TypeError, ValueError):
                        pass
                    try:
                        ct = int(usage.get("completion_tokens") or ct)
                    except (TypeError, ValueError):
                        pass
                choices = ev.get("choices") or []
                if isinstance(choices, list) and choices and isinstance(choices[0], dict):
                    delta = choices[0].get("delta") or {}
                    if isinstance(delta, dict):
                        if delta.get("content"):
                            content_parts.append(str(delta["content"]))
                        elif delta.get("reasoning_content"):
                            reasoning_parts.append(str(delta["reasoning_content"]))
        final_text = "".join(content_parts) or "".join(reasoning_parts)
        return final_text, pt, ct

    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(f"{validated}/chat/completions", data=body, headers=headers, method="POST")
    try:
        with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as resp:
            return _read_compat_response(resp)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read(4096).decode("utf-8", "replace")
        except Exception:
            pass
        if exc.code == 400 and "reasoning_effort" in detail and "reasoning_effort" in payload:
            payload.pop("reasoning_effort", None)
            retry_req = urllib.request.Request(
                f"{validated}/chat/completions",
                data=json.dumps(payload).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            try:
                with _NO_REDIRECT_OPENER.open(retry_req, timeout=timeout) as resp:
                    return _read_compat_response(resp)
            except urllib.error.HTTPError as exc2:
                raise RuntimeError(f"HTTP {exc2.code} on retry") from exc2
            except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as exc2:
                raise RuntimeError(redact_secrets(str(exc2))[:240]) from exc2
        raise RuntimeError(f"HTTP {exc.code}: {redact_secrets(detail or str(exc))[:240]}") from exc
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as exc:
        raise RuntimeError(redact_secrets(str(exc))[:240]) from exc


def _invoke_panel_member(
    model: str,
    review_text: str,
    *,
    gateway_url: str,
    nearai_key: str,
    local_url: str | None = None,
    allow_lan: bool = False,
    timeout: float = 90.0,
    system_prompt: str = _COUNCIL_SYSTEM_PROMPT,
) -> dict[str, Any]:
    """Invoke one panel member via NEAR AI, xAI/Grok CLI, or local OpenAI-compatible endpoint."""
    started = time.monotonic()
    peer = "nearai"
    raw_text = ""
    ptok = 0
    ctok = 0

    try:
        low = model.lower()
        if low.startswith("local:"):
            target_model = model[6:]
            target_url = local_url or "http://127.0.0.1:11434/v1"
            peer = "local"
            raw_text, ptok, ctok = _call_openai_compat(
                base_url=target_url,
                api_key="",
                model=target_model,
                system_prompt=system_prompt,
                user_prompt=review_text,
                timeout=timeout,
                allow_lan=allow_lan,
                strip_reasoning_effort=True,
            )
        elif low.startswith("grok-"):
            xai_key = os.environ.get(XAI_API_KEY_ENV, "").strip()
            if xai_key:
                peer = "grok"
                raw_text, ptok, ctok = _call_openai_compat(
                    base_url=XAI_API_BASE_URL,
                    api_key=xai_key,
                    model=model,
                    system_prompt=system_prompt,
                    user_prompt=review_text,
                    timeout=timeout,
                    strip_reasoning_effort=True,
                )
            else:
                grok_bin = _find_grok_cli()
                if grok_bin:
                    peer = "grok"
                    combined_prompt = system_prompt + "\n\n" + review_text
                    proc = subprocess.run(
                        [
                            grok_bin,
                            "-p",
                            "--model",
                            model,
                            "--tools",
                            "",
                            "--no-memory",
                            "--no-subagents",
                            "--disable-web-search",
                            "--max-turns",
                            "1",
                        ],
                        input=combined_prompt,
                        capture_output=True,
                        text=True,
                        timeout=timeout,
                    )
                    if proc.returncode != 0:
                        raise RuntimeError(
                            redact_secrets((proc.stderr or proc.stdout or f"grok exited {proc.returncode}").strip())[:240]
                        )
                    raw_text = proc.stdout.strip()
                elif nearai_key:
                    peer = "nearai"
                    raw_text, ptok, ctok = _call_openai_compat(
                        base_url=gateway_url,
                        api_key=nearai_key,
                        model=f"x-ai/{model}",
                        system_prompt=system_prompt,
                        user_prompt=review_text,
                        timeout=timeout,
                    )
                else:
                    raise RuntimeError("Neither XAI_API_KEY, grok CLI, nor NEAR AI API key is configured")
        else:
            if not nearai_key:
                raise RuntimeError("NEAR AI API key not configured (run `agy-bridge init` or set NEAR_AI_KEY)")
            peer = "nearai"
            raw_text, ptok, ctok = _call_openai_compat(
                base_url=gateway_url,
                api_key=nearai_key,
                model=model,
                system_prompt=system_prompt,
                user_prompt=review_text,
                timeout=timeout,
            )

        parsed = parse_member_response(raw_text)
        record_ledger_entry(model, ptok, ctok, caller="council", peer=peer)
        return {
            "model": model,
            "peer": peer,
            "ok": True,
            "summary": parsed["summary"],
            "findings": parsed["findings"],
            "raw_text": raw_text,
            "prompt_tokens": ptok,
            "completion_tokens": ctok,
            "latency_ms": int((time.monotonic() - started) * 1000),
            "error": "",
        }
    except Exception as exc:
        return {
            "model": model,
            "peer": peer,
            "ok": False,
            "summary": "",
            "findings": [],
            "raw_text": raw_text,
            "prompt_tokens": ptok,
            "completion_tokens": ctok,
            "latency_ms": int((time.monotonic() - started) * 1000),
            "error": redact_secrets(str(exc))[:300],
        }


def _normalize_severity(raw: str | None) -> str:
    val = (raw or "medium").strip().lower()
    if val in SEVERITY_ORDER:
        return val
    if val in ("warn", "warning"):
        return "medium"
    if val in ("error", "severe", "blocker"):
        return "high"
    return "medium"


def parse_member_response(raw_text: str) -> dict[str, Any]:
    """Parse structured JSON (or fallback Markdown) findings from a council member."""
    text = (raw_text or "").strip()
    if not text:
        return {"summary": "", "findings": []}

    candidate = text
    fence_match = _JSON_FENCE_RE.search(text)
    if fence_match:
        candidate = fence_match.group(1)

    try:
        data = json.loads(candidate)
        if isinstance(data, list):
            data = {"summary": "", "findings": data}
        if isinstance(data, dict):
            raw_findings = data.get("findings") or []
            norm_findings: list[dict[str, str]] = []
            if isinstance(raw_findings, list):
                for item in raw_findings:
                    if not isinstance(item, dict):
                        continue
                    title = str(item.get("title") or item.get("issue") or "").strip()
                    desc = str(item.get("description") or item.get("detail") or "").strip()
                    if not title and not desc:
                        continue
                    norm_findings.append({
                        "title": title or desc[:72],
                        "severity": _normalize_severity(str(item.get("severity") or "medium")),
                        "location": str(item.get("location") or "general").strip(),
                        "description": desc or title,
                        "recommendation": str(item.get("recommendation") or item.get("fix") or "").strip(),
                    })
            return {
                "summary": str(data.get("summary") or "").strip(),
                "findings": norm_findings,
            }
    except ValueError:
        pass

    # Fallback: extract bullet points from non-JSON prose.
    findings: list[dict[str, str]] = []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith(("- ", "* ")) and len(s) > 4:
            body = s[2:].strip()
            sev = "medium"
            low_body = body.lower()
            for candidate_sev in ("critical", "high", "medium", "low"):
                if re.search(rf"\b{candidate_sev}\b", low_body[:24]):
                    sev = candidate_sev
                    break
            findings.append({
                "title": body[:80],
                "severity": sev,
                "location": "general",
                "description": body,
                "recommendation": "",
            })
    return {"summary": text.splitlines()[0][:200], "findings": findings}


def _finding_tokens(finding: dict[str, str]) -> set[str]:
    blob = f"{finding.get('title', '')} {finding.get('location', '')} {finding.get('description', '')}".lower()
    tokens = set(re.findall(r"[a-z0-9_]{3,}", blob))
    return tokens - _STOPWORDS


def _findings_match(a: dict[str, str], b: dict[str, str]) -> bool:
    title_a = re.sub(r"[^a-z0-9]+", " ", a.get("title", "").lower()).strip()
    title_b = re.sub(r"[^a-z0-9]+", " ", b.get("title", "").lower()).strip()
    if title_a and title_a == title_b:
        return True
    toks_a = _finding_tokens(a)
    toks_b = _finding_tokens(b)
    if not toks_a or not toks_b:
        return False
    overlap = len(toks_a & toks_b)
    union = len(toks_a | toks_b)
    if union == 0:
        return False
    jaccard = overlap / union
    loc_a = a.get("location", "").strip().lower()
    loc_b = b.get("location", "").strip().lower()
    same_loc = bool(loc_a and loc_b and loc_a != "general" and (loc_a in loc_b or loc_b in loc_a))
    return jaccard >= 0.42 or (same_loc and overlap >= 3)


def synthesize_council_results(member_results: list[dict[str, Any]]) -> dict[str, Any]:
    """Deduplicate findings across panel members into Consensus Issues vs. Unique Catches."""
    clusters: list[dict[str, Any]] = []

    for res in member_results:
        if not res.get("ok"):
            continue
        model = str(res["model"])
        for finding in res.get("findings") or []:
            matched_cluster = None
            for cluster in clusters:
                if model in cluster["models"]:
                    continue
                if _findings_match(cluster["representative"], finding):
                    matched_cluster = cluster
                    break

            if matched_cluster is not None:
                matched_cluster["models"].append(model)
                matched_cluster["items"].append((model, finding))
                cur_sev = matched_cluster["severity"]
                new_sev = _normalize_severity(finding.get("severity"))
                if SEVERITY_ORDER.get(new_sev, 9) < SEVERITY_ORDER.get(cur_sev, 9):
                    matched_cluster["severity"] = new_sev
                if len(finding.get("recommendation") or "") > len(matched_cluster["recommendation"]):
                    matched_cluster["recommendation"] = finding.get("recommendation", "")
            else:
                clusters.append({
                    "title": finding.get("title", ""),
                    "severity": _normalize_severity(finding.get("severity")),
                    "location": finding.get("location", "general"),
                    "description": finding.get("description", ""),
                    "recommendation": finding.get("recommendation", ""),
                    "models": [model],
                    "items": [(model, finding)],
                    "representative": finding,
                })

    consensus: list[dict[str, Any]] = []
    unique_catches: list[dict[str, Any]] = []
    for cl in clusters:
        entry = {
            "title": cl["title"],
            "severity": cl["severity"],
            "location": cl["location"],
            "description": cl["description"],
            "recommendation": cl["recommendation"],
            "agreed_by": cl["models"],
            "agreement_count": len(cl["models"]),
        }
        if len(cl["models"]) >= 2:
            consensus.append(entry)
        else:
            unique_catches.append(entry)

    consensus.sort(key=lambda x: (SEVERITY_ORDER.get(x["severity"], 9), -x["agreement_count"], x["title"]))
    unique_catches.sort(key=lambda x: (SEVERITY_ORDER.get(x["severity"], 9), x["title"]))

    return {
        "consensus_issues": consensus,
        "unique_catches": unique_catches,
    }


def _sanitize_evidence_manifest(entries: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Return a clean, secret-free runtime evidence manifest list."""
    clean: list[dict[str, Any]] = []
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        raw_kind = str(entry.get("kind") or "log").strip().lower()
        kind = raw_kind if raw_kind in EVIDENCE_KINDS else "log"
        label = redact_secrets(Path(str(entry.get("label") or f"artifact-{kind}")).name)
        try:
            nbytes = max(0, int(entry.get("bytes") or 0))
        except (TypeError, ValueError):
            nbytes = 0
        try:
            redactions = max(0, int(entry.get("dlp_redactions") or 0))
        except (TypeError, ValueError):
            redactions = 0
        clean.append({
            "kind": kind,
            "label": label,
            "bytes": nbytes,
            "truncated": bool(entry.get("truncated", False)),
            "dlp_redactions": redactions,
        })
    return clean


def run_council(
    *,
    review_text: str,
    panel: list[str],
    gateway_url: str = DEFAULT_GATEWAY,
    nearai_key: str = "",
    local_url: str | None = None,
    allow_lan: bool = False,
    timeout: float = 90.0,
    dlp_mode: str | None = None,
    strict_dlp: bool = False,
    privacy_filter: bool = False,
    catalog: dict[str, Any] | None = None,
    template: str = "review",
    runtime_evidence: list[dict[str, Any]] | None = None,
    invoker=_invoke_panel_member,
) -> dict[str, Any]:
    """Run privacy gate + concurrent fan-out + synthesis across 2-4 models."""
    norm_template = (template or "review").strip().lower()
    if norm_template not in COUNCIL_TEMPLATES:
        raise ValueError(
            f"Unknown council template {template!r} (expected: {', '.join(COUNCIL_TEMPLATES)})"
        )
    ev_manifest = _sanitize_evidence_manifest(runtime_evidence)
    evidence_mode = "runtime_evidence_attached" if ev_manifest else "static_review_only"
    system_prompt = (
        _COUNCIL_DEBUG_SYSTEM_PROMPT
        if norm_template == "debug-hypotheses"
        else _COUNCIL_SYSTEM_PROMPT
    )
    if ev_manifest:
        system_prompt += _COUNCIL_EVIDENCE_INSTRUCTION

    gated_text, privacy_info = apply_council_privacy_gate(
        review_text,
        panel,
        dlp_mode=dlp_mode,
        strict_dlp=strict_dlp,
        privacy_filter=privacy_filter,
        gateway_url=gateway_url,
        api_key=nearai_key,
        catalog=catalog,
    )

    results_by_idx: dict[int, dict[str, Any]] = {}
    budget_s = max(0.1, float(timeout))
    deadline = time.monotonic() + budget_s
    result_queue: queue.Queue[tuple[int, dict[str, Any]]] = queue.Queue()

    def _worker(idx: int, model: str) -> None:
        try:
            res = invoker(
                model,
                gated_text,
                gateway_url=gateway_url,
                nearai_key=nearai_key,
                local_url=local_url,
                allow_lan=allow_lan,
                timeout=timeout,
                system_prompt=system_prompt,
            )
        except Exception as exc:
            res = {
                "model": model,
                "peer": "unknown",
                "ok": False,
                "summary": "",
                "findings": [],
                "raw_text": "",
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "latency_ms": 0,
                "error": redact_secrets(str(exc))[:300],
            }
        result_queue.put((idx, res))

    # Use daemon threads so a hung upstream socket past the workflow deadline
    # never blocks Python interpreter shutdown (unlike ThreadPoolExecutor atexit).
    for idx, model in enumerate(panel):
        t = threading.Thread(target=_worker, args=(idx, model), daemon=True)
        t.start()

    while len(results_by_idx) < len(panel):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            idx, res = result_queue.get(timeout=remaining)
            results_by_idx[idx] = res
        except queue.Empty:
            break

    for idx, model in enumerate(panel):
        if idx not in results_by_idx:
            results_by_idx[idx] = {
                "model": model,
                "peer": "unknown",
                "ok": False,
                "summary": "",
                "findings": [],
                "raw_text": "",
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "latency_ms": int(budget_s * 1000),
                "error": f"council workflow deadline exceeded ({budget_s:.1f}s)",
            }

    ordered_results = [results_by_idx[i] for i in range(len(panel))]
    synthesis = synthesize_council_results(ordered_results)
    succeeded = sum(1 for r in ordered_results if r.get("ok"))

    return {
        "template": norm_template,
        "evidence_mode": evidence_mode,
        "runtime_evidence": ev_manifest,
        "panel": panel,
        "succeeded": succeeded,
        "failed": len(panel) - succeeded,
        "privacy": privacy_info,
        "consensus_issues": synthesis["consensus_issues"],
        "unique_catches": synthesis["unique_catches"],
        "members": ordered_results,
    }


def format_council_markdown(report: dict[str, Any]) -> str:
    """Render a council report dictionary as clean Markdown."""
    lines: list[str] = []
    lines.append("# Antigravity Bridge Council Review")
    lines.append("")
    if report.get("template") == "debug-hypotheses":
        lines.append("- **Template:** `debug-hypotheses`")
    ev_manifest = report.get("runtime_evidence") or []
    if report.get("evidence_mode") == "runtime_evidence_attached" and ev_manifest:
        lines.append(
            f"- **Evidence Mode:** Runtime evidence attached ({len(ev_manifest)} artifact(s))"
        )
    else:
        lines.append(
            "- **Evidence Mode:** Static/document review only — no runtime evidence attached"
        )
    lines.append(
        f"- **Panel:** {', '.join(report.get('panel', []))} "
        f"({report.get('succeeded', 0)}/{len(report.get('panel', []))} succeeded)"
    )
    priv = report.get("privacy") or {}
    if priv.get("has_non_tee"):
        lines.append(
            f"- **Privacy Gate:** DLP=`{priv.get('dlp_mode')}` "
            f"(hits={priv.get('dlp_hits', 0)}), "
            f"TEE `privacy-filter`={'checked' if priv.get('privacy_filter_checked') else 'off'}"
        )
    else:
        lines.append("- **Privacy Gate:** 100% TEE panel (zero non-TEE exposure)")
    lines.append("")

    lines.append("## Panel Results")
    lines.append("")
    lines.append("| Model | Peer | Status | Findings | Latency |")
    lines.append("| :--- | :--- | :--- | ---: | ---: |")
    for m in report.get("members", []):
        status = "OK" if m.get("ok") else f"ERROR: {m.get('error', 'failed')[:60]}"
        lines.append(
            f"| `{m.get('model')}` | `{m.get('peer')}` | {status} | "
            f"{len(m.get('findings') or [])} | {m.get('latency_ms', 0)} ms |"
        )
    lines.append("")

    consensus = report.get("consensus_issues") or []
    lines.append(f"## Consensus Issues ({len(consensus)})")
    lines.append("")
    if not consensus:
        lines.append("_No overlapping consensus issues reported by 2+ models._")
        lines.append("")
    else:
        for idx, issue in enumerate(consensus, 1):
            agreed = ", ".join(f"`{m}`" for m in issue.get("agreed_by", []))
            lines.append(
                f"### {idx}. [{issue.get('severity', 'medium').upper()}] {issue.get('title')}"
            )
            lines.append(f"- **Location:** `{issue.get('location', 'general')}`")
            lines.append(f"- **Agreed by ({issue.get('agreement_count')}):** {agreed}")
            if issue.get("description"):
                lines.append(f"- **Issue:** {issue['description']}")
            if issue.get("recommendation"):
                lines.append(f"- **Fix:** {issue['recommendation']}")
            lines.append("")

    unique = report.get("unique_catches") or []
    lines.append(f"## Unique Catches ({len(unique)})")
    lines.append("")
    if not unique:
        lines.append("_No unique single-model catches._")
        lines.append("")
    else:
        for idx, issue in enumerate(unique, 1):
            caught = ", ".join(f"`{m}`" for m in issue.get("agreed_by", []))
            lines.append(
                f"### {idx}. [{issue.get('severity', 'medium').upper()}] {issue.get('title')}"
            )
            lines.append(f"- **Location:** `{issue.get('location', 'general')}` | **Flagged by:** {caught}")
            if issue.get("description"):
                lines.append(f"- **Issue:** {issue['description']}")
            if issue.get("recommendation"):
                lines.append(f"- **Fix:** {issue['recommendation']}")
            lines.append("")

    return "\n".join(lines)


def _emit_council_error_ack(command_name: str, summary: str, *, metrics: dict[str, Any] | None = None) -> None:
    emit_tiny_ack(
        build_tiny_ack(
            status="error",
            command=command_name,
            artifact=None,
            bytes_written=0,
            summary=summary,
            metrics=metrics,
        )
    )


def cmd_council(args, *, default_diff: bool = False) -> int:
    """CLI handler for `agy-bridge council` and `agy-bridge diff-review`."""
    command_name = "diff-review" if default_diff else "council"
    out_path = getattr(args, "output", None)
    ack_json = bool(getattr(args, "ack_json", False))
    artifact_root = getattr(args, "artifact_root", None)

    if ack_json and not out_path:
        err("--ack-json requires --out/-o PATH")
        return 2

    if out_path:
        try:
            _validate_safe_destination(
                Path(out_path),
                allowed_root=Path(artifact_root) if artifact_root else None,
            )
        except (ValueError, OSError, FileExistsError) as exc:
            if ack_json:
                _emit_council_error_ack(command_name, str(exc))
                return 2
            err(str(exc))
            return 2

    cfg = load_config()
    gateway_url = getattr(args, "gateway", None) or cfg.get("gateway_url") or DEFAULT_GATEWAY
    try:
        catalog = load_catalog(cfg, offline=True)
    except (Exception, SystemExit):
        catalog = {"models": []}

    preset = getattr(args, "preset", "frontier")
    models_csv = getattr(args, "models", None)
    tee_only = bool(getattr(args, "tee_only", False))
    template = (getattr(args, "template", "review") or "review").strip().lower()
    if template not in COUNCIL_TEMPLATES:
        msg = f"Unknown council template {template!r} (expected: {', '.join(COUNCIL_TEMPLATES)})"
        if ack_json:
            _emit_council_error_ack(command_name, msg)
            return 2
        err(msg)
        return 2

    try:
        panel = resolve_council_panel(
            preset=preset,
            models_csv=models_csv,
            tee_only=tee_only,
            catalog=catalog,
        )
    except ValueError as exc:
        if ack_json:
            _emit_council_error_ack(command_name, str(exc))
            return 2
        err(str(exc))
        return 2

    prompt_parts = getattr(args, "prompt", None)
    prompt_str = " ".join(prompt_parts) if isinstance(prompt_parts, list) else (prompt_parts or "")
    files = getattr(args, "files", None)
    staged = bool(getattr(args, "staged", False))
    range_spec = getattr(args, "range_spec", None)
    diff_file = getattr(args, "diff_file", None)
    use_diff = bool(getattr(args, "diff", False)) or (
        default_diff and not prompt_str.strip() and not files and not diff_file
    )

    stdin_text = None
    if not prompt_str.strip() and not files and not use_diff and not staged and not range_spec and not diff_file:
        if not sys.stdin.isatty():
            stdin_text = sys.stdin.read()

    try:
        review_text, input_meta = collect_review_input(
            prompt=prompt_str,
            files=files,
            use_diff=use_diff,
            staged=staged,
            range_spec=range_spec,
            diff_file=diff_file,
            evidence_specs=getattr(args, "evidence", None),
            stdin_text=stdin_text,
        )
    except Exception as exc:
        if ack_json:
            _emit_council_error_ack(command_name, str(exc))
            return 2
        err(str(exc))
        return 2

    need_nearai_key = any(not m.lower().startswith("local:") for m in panel) or bool(
        getattr(args, "privacy_filter", False)
    )
    nearai_key = ""
    if need_nearai_key:
        try:
            nearai_key = resolve_api_key(cfg, prompt=False)
        except SystemExit:
            nearai_key = ""

    try:
        report = run_council(
            review_text=review_text,
            panel=panel,
            gateway_url=gateway_url,
            nearai_key=nearai_key,
            local_url=getattr(args, "local_url", None),
            allow_lan=bool(getattr(args, "allow_lan", False)),
            timeout=float(getattr(args, "timeout", 90.0)),
            dlp_mode=getattr(args, "dlp", None),
            strict_dlp=bool(getattr(args, "strict_dlp", False)),
            privacy_filter=bool(getattr(args, "privacy_filter", False)),
            catalog=catalog,
            template=template,
            runtime_evidence=input_meta.get("runtime_evidence") or None,
        )
    except PermissionError as exc:
        if ack_json:
            _emit_council_error_ack(command_name, str(exc))
            return 2
        err(str(exc))
        return 2
    except Exception as exc:
        if ack_json:
            _emit_council_error_ack(command_name, str(exc))
            return 1
        err(str(exc))
        return 1

    report["input"] = input_meta

    if getattr(args, "json_out", False):
        rendered = json.dumps(report, indent=2)
    else:
        rendered = format_council_markdown(report)

    succeeded = int(report.get("succeeded", 0) or 0)
    total = len(report.get("panel") or panel)
    consensus_count = len(report.get("consensus_issues") or [])
    unique_count = len(report.get("unique_catches") or [])
    metrics: dict[str, Any] = {
        "models_succeeded": succeeded,
        "models_total": total,
        "consensus_issues": consensus_count,
        "unique_catches": unique_count,
    }
    member_costs = [
        float(m["cost_usd"])
        for m in (report.get("members") or [])
        if isinstance(m, dict) and isinstance(m.get("cost_usd"), (int, float))
    ]
    if member_costs:
        metrics["cost_usd"] = round(sum(member_costs), 6)

    if out_path:
        if ack_json and succeeded == 0:
            first_err = next(
                (
                    str(m.get("error"))
                    for m in (report.get("members") or [])
                    if isinstance(m, dict) and m.get("error")
                ),
                f"Review failed with 0/{total} models succeeding.",
            )
            _emit_council_error_ack(command_name, first_err, metrics=metrics)
            return 1

        try:
            with ArtifactSink(out_path, allowed_root=artifact_root) as sink:
                sink.write_chunk(rendered + "\n")
                final_path, nbytes = sink.commit()
        except (ValueError, OSError, FileExistsError) as exc:
            if ack_json:
                _emit_council_error_ack(command_name, str(exc), metrics=metrics)
                return 2
            err(str(exc))
            return 2

        if ack_json:
            ack = build_tiny_ack(
                status="ok",
                command=command_name,
                artifact=str(final_path),
                bytes_written=nbytes,
                summary=default_council_summary(succeeded, total, consensus_count, unique_count),
                metrics=metrics,
            )
            emit_tiny_ack(ack)
        else:
            print(bold(f"✓ Council review written to {final_path}"))
    else:
        print(rendered)

    return 0 if succeeded > 0 else 1


def cmd_diff_review(args) -> int:
    """CLI handler for `agy-bridge diff-review`."""
    return cmd_council(args, default_diff=True)
