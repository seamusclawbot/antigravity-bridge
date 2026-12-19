"""Trust-tier classification, trust-preserving fallback rules, and two-layer DLP guardrail.

Layer A (local, zero-latency): deterministic regex + Shannon-entropy secret scanner
supporting ``off | warn | redact | block`` modes on non-TEE outbound requests.
Layer B (TEE semantic gate): opt-in pre-flight check via NEAR AI's TEE
``openai/privacy-filter`` (``/v1/privacy/classify``) before forwarding prompts to
any non-TEE peer.
"""
from __future__ import annotations

import http.client
import json
import math
import re
import urllib.error
import urllib.request
from typing import Any

from agy_bridge.attestation.evidence import redact_secrets
from agy_bridge.core.config import (
    _NO_REDIRECT_OPENER,
    _read_http_bounded,
    _validate_gateway_url,
)

DLP_MODES = ("off", "warn", "redact", "block")
DEFAULT_DLP_MODE = "warn"
DEFAULT_PRIVACY_FILTER_MODEL = "openai/privacy-filter"
MAX_PRIVACY_FILTER_CHARS = 32768

_OUTBOUND_TEXT_KEYS = frozenset({
    "messages",
    "input",
    "prompt",
    "instructions",
    "system",
    "tools",
    "functions",
    "metadata",
    "extra_body",
})


def _mask_secret_preview(val: str) -> str:
    """Return a non-sensitive redacted preview for DLP finding metadata."""
    if not val:
        return "[REDACTED]"
    if len(val) <= 8:
        return "[REDACTED]"
    return val[:4] + "...[REDACTED]"


def normalize_dlp_mode(mode: str | None, *, strict: bool = False) -> str:
    """Validate and normalize a DLP mode string."""
    if mode is not None and str(mode).strip():
        cleaned = str(mode).strip().lower()
        if cleaned not in DLP_MODES:
            raise ValueError("Unsupported DLP mode %r (expected one of %s)" % (mode, ", ".join(DLP_MODES)))
    else:
        cleaned = DEFAULT_DLP_MODE
    if strict:
        return "block"
    return cleaned


def provider_trust_class(model: dict) -> str:
    """Classify provider conservatively for incident-aware filtering."""
    if not isinstance(model, dict):
        return "unknown"
    provider = (model.get("provider_type") or "").strip().lower()
    if provider in {"vllm", "chutes", "tinfoil"}:
        return "tee"
    if provider in {"", "unknown", "legacy", "sglang"}:
        return "unknown"
    return "external"


def _is_tee_model(model: dict) -> bool:
    """Canonical TEE eligibility predicate shared by filters, profiles, and pro subcommands."""
    if not isinstance(model, dict):
        return False
    return model.get("attestable") is True and provider_trust_class(model) == "tee"


def build_model_trust_map(models: list[dict]) -> dict[str, str]:
    """Build a lowercase model-id -> trust-tier ('tee' | 'external' | 'unknown') map."""
    out: dict[str, str] = {}
    for m in models or ():
        if not isinstance(m, dict):
            continue
        mid = (m.get("id") or "").strip().lower()
        if not mid:
            continue
        trust = m.get("provider_trust") or provider_trust_class(m)
        if trust not in ("tee", "external", "unknown"):
            trust = "unknown"
        out[mid] = trust
    return out


def is_fallback_allowed(primary_trust: str, candidate_trust: str) -> bool:
    """Enforce the hard trust-tier fallback invariant.

    - TEE models may ONLY fail over to another TEE model.
    - External models may fail over to external or TEE models.
    - Unknown models may fail over to external, TEE, or unknown models.
    """
    p = (primary_trust or "unknown").strip().lower()
    c = (candidate_trust or "unknown").strip().lower()
    if p == "tee":
        return c == "tee"
    if p == "external":
        return c in ("external", "tee")
    return c in ("external", "tee", "unknown")


def evaluate_router_fallback_allowed(
    original_trust: str,
    candidate_trust: str,
    *,
    allow_local_to_external: bool = False,
) -> bool:
    """Canonical fail-closed fallback trust policy for multi-upstream router mode.

    Evaluated against the *original* request's effective trust tier:
    - ``tee``      -> ``tee`` only
    - ``local``    -> ``local`` or ``tee`` (or ``external`` iff ``allow_local_to_external=True``)
    - ``external`` -> ``external``, ``tee``, or ``local``
    - ``unknown`` / anything else -> ``False`` (fail closed)
    """
    orig = (original_trust or "unknown").strip().lower()
    cand = (candidate_trust or "unknown").strip().lower()
    if orig == "tee":
        return cand == "tee"
    if orig == "local":
        if cand in ("local", "tee"):
            return True
        return bool(allow_local_to_external) and cand == "external"
    if orig == "external":
        return cand in ("external", "tee", "local")
    return False


def filter_fallback_chain(
    primary_model: str,
    candidates: list[str],
    model_trust_map: dict[str, str] | None = None,
    *,
    primary_trust: str | None = None,
) -> list[str]:
    """Return ordered fallback model IDs that satisfy the trust-tier invariant."""
    trust_map = model_trust_map or {}
    p_low = (primary_model or "").strip().lower()
    p_trust = (primary_trust or trust_map.get(p_low) or "unknown").strip().lower()

    out: list[str] = []
    seen = {p_low}
    for cand in candidates or ():
        if not isinstance(cand, str):
            continue
        c_clean = cand.strip()
        c_low = c_clean.lower()
        if not c_clean or c_low in seen:
            continue
        c_trust = trust_map.get(c_low, "unknown")
        if is_fallback_allowed(p_trust, c_trust):
            seen.add(c_low)
            out.append(c_clean)
    return out


# ---------------------------------------------------------------------------
# Layer A: Local deterministic secret scanner (regex + Shannon entropy)
# ---------------------------------------------------------------------------

_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "pem_private_key",
        re.compile(
            r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"
            r"(?:[\s\S]*?-----END (?:[A-Z0-9 ]+ )?PRIVATE KEY-----)?",
        ),
    ),
    ("anthropic_key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{16,}\b")),
    ("openai_key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}\b")),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("gcp_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
)

_ASSIGNMENT_RE = re.compile(
    r"(?i)\b(?:api[_-]?key|secret[_-]?key|access[_-]?token|auth[_-]?token|private[_-]?key|password|passwd|secret)\b"
    r"\s*[:=]\s*[\"']?([A-Za-z0-9+/=_-]{20,})[\"']?"
)


def shannon_entropy(value: str) -> float:
    """Compute Shannon entropy in bits per character."""
    if not value:
        return 0.0
    counts: dict[str, int] = {}
    for ch in value:
        counts[ch] = counts.get(ch, 0) + 1
    length = float(len(value))
    return -sum((c / length) * math.log2(c / length) for c in counts.values())


def _is_high_entropy_secret(token: str) -> bool:
    if len(token) < 20:
        return False
    has_alpha = any(c.isalpha() for c in token)
    has_digit_or_sym = any(c.isdigit() or c in "+/=_-" for c in token)
    if not (has_alpha and has_digit_or_sym):
        return False
    return shannon_entropy(token) >= 3.5


def scan_text_for_secrets(text: str) -> list[dict[str, Any]]:
    """Return non-overlapping secret matches in `text` as [{kind, start, end, match}]."""
    if not text:
        return []
    raw_hits: list[dict[str, Any]] = []
    for kind, pattern in _SECRET_PATTERNS:
        for m in pattern.finditer(text):
            raw_hits.append({
                "kind": kind,
                "start": m.start(),
                "end": m.end(),
                "match": _mask_secret_preview(m.group(0)),
            })
    for m in _ASSIGNMENT_RE.finditer(text):
        val = m.group(1)
        if _is_high_entropy_secret(val):
            raw_hits.append({
                "kind": "high_entropy_assignment",
                "start": m.start(1),
                "end": m.end(1),
                "match": _mask_secret_preview(val),
            })

    # Merge overlapping spans (earliest start, union of overlapping intervals)
    raw_hits.sort(key=lambda h: (h["start"], -(h["end"] - h["start"])))
    merged: list[dict[str, Any]] = []
    for hit in raw_hits:
        if not merged or hit["start"] >= merged[-1]["end"]:
            merged.append(hit)
        elif hit["end"] > merged[-1]["end"]:
            merged[-1]["end"] = hit["end"]
            merged[-1]["match"] = _mask_secret_preview(text[merged[-1]["start"]:merged[-1]["end"]])
    return merged


def redact_text_secrets(text: str) -> tuple[str, list[dict[str, Any]]]:
    """Redact all detected secret spans in `text` with `[REDACTED:<kind>]`."""
    hits = scan_text_for_secrets(text)
    if not hits:
        return text, []
    parts: list[str] = []
    cursor = 0
    for hit in hits:
        parts.append(text[cursor:hit["start"]])
        parts.append("[REDACTED:%s]" % hit["kind"])
        cursor = hit["end"]
    parts.append(text[cursor:])
    return "".join(parts), hits


def _walk_outbound(value: Any, *, redact: bool, findings: list[dict[str, Any]], depth: int = 0) -> Any:
    if depth > 32:
        return value
    if isinstance(value, str):
        if redact:
            cleaned, hits = redact_text_secrets(value)
            findings.extend(hits)
            return cleaned
        findings.extend(scan_text_for_secrets(value))
        return value
    if isinstance(value, list):
        return [_walk_outbound(item, redact=redact, findings=findings, depth=depth + 1) for item in value]
    if isinstance(value, dict):
        return {k: _walk_outbound(v, redact=redact, findings=findings, depth=depth + 1) for k, v in value.items()}
    return value


def scan_and_redact_payload(payload: dict, mode: str) -> tuple[dict, list[dict[str, Any]]]:
    """Scan (and optionally redact) outbound prompt fields of a JSON chat payload."""
    norm_mode = normalize_dlp_mode(mode)
    if norm_mode == "off" or not isinstance(payload, dict):
        return payload, []

    do_redact = norm_mode == "redact"
    findings: list[dict[str, Any]] = []
    out = dict(payload)
    for key in _OUTBOUND_TEXT_KEYS:
        if key in out:
            out[key] = _walk_outbound(out[key], redact=do_redact, findings=findings)
    return out, findings


def extract_outbound_text(payload: dict, max_chars: int = MAX_PRIVACY_FILTER_CHARS) -> str:
    """Extract concatenated outbound text from `messages`/`input`/`prompt` for TEE screening."""
    if not isinstance(payload, dict):
        return ""
    chunks: list[str] = []

    def _collect(val: Any) -> None:
        if isinstance(val, str):
            if val:
                chunks.append(val)
        elif isinstance(val, list):
            for item in val:
                _collect(item)
        elif isinstance(val, dict):
            for k, v in val.items():
                if k in ("content", "text", "prompt", "input", "arguments", "system", "instructions"):
                    _collect(v)

    for key in _OUTBOUND_TEXT_KEYS:
        if key in payload:
            _collect(payload[key])
    joined = "\n".join(chunks)
    if len(joined) > max_chars:
        return joined[:max_chars]
    return joined


# ---------------------------------------------------------------------------
# Layer B: TEE semantic gate (openai/privacy-filter via /v1/privacy/classify)
# ---------------------------------------------------------------------------


def check_privacy_filter_tee(
    gateway_url: str,
    api_key: str,
    text: str,
    *,
    model: str = DEFAULT_PRIVACY_FILTER_MODEL,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """Run NEAR AI's TEE `openai/privacy-filter` pre-flight check.

    Returns ``{"checked": bool, "flagged": bool, "categories": list[str], "error": str}``.
    """
    if not text or not text.strip():
        return {"checked": True, "flagged": False, "categories": [], "error": ""}
    try:
        base = _validate_gateway_url(gateway_url).rstrip("/")
    except ValueError as exc:
        return {"checked": False, "flagged": False, "categories": [], "error": str(exc)}

    body = json.dumps({"model": model, "text": text}).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    req = urllib.request.Request(base + "/privacy/classify", data=body, headers=headers, method="POST")
    try:
        with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as resp:
            raw = _read_http_bounded(resp, 512 * 1024).decode("utf-8", "replace")
    except (urllib.error.URLError, urllib.error.HTTPError, http.client.HTTPException, OSError, ValueError) as exc:
        return {
            "checked": False,
            "flagged": False,
            "categories": [],
            "error": redact_secrets(str(exc))[:200],
        }

    try:
        data = json.loads(raw)
    except ValueError as exc:
        return {"checked": False, "flagged": False, "categories": [], "error": "invalid JSON: %s" % exc}

    if not isinstance(data, dict):
        return {"checked": False, "flagged": False, "categories": [], "error": "non-object response"}

    def _strict_bool(val: Any) -> bool | None:
        if isinstance(val, bool):
            return val
        if isinstance(val, (int, float)):
            return bool(val)
        if isinstance(val, str):
            low = val.strip().lower()
            if low in ("true", "1", "yes"):
                return True
            if low in ("false", "0", "no", ""):
                return False
        return None

    cats_raw = data.get("categories") or data.get("labels") or data.get("entities") or []
    categories: list[str] = []
    if isinstance(cats_raw, list):
        for c in cats_raw:
            if isinstance(c, str) and c.strip():
                categories.append(c.strip())
            elif isinstance(c, dict) and c.get("label"):
                categories.append(str(c["label"]))
    elif isinstance(cats_raw, dict):
        categories = [str(k) for k, v in cats_raw.items() if v]

    explicit_flags = [_strict_bool(data.get(k)) for k in ("flagged", "sensitive", "is_sensitive", "has_pii")]
    label_flagged = str(data.get("label") or "").strip().lower() in ("sensitive", "pii", "secret", "block", "unsafe")
    flagged = any(f is True for f in explicit_flags) or label_flagged or bool(categories)
    return {"checked": True, "flagged": flagged, "categories": categories, "error": ""}
