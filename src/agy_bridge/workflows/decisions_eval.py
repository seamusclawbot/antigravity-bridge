"""Sanitized Gemini Decisions API evaluation gate (`Watch` status, non-TEE).

Zero runtime dependencies (Python 3.10+ stdlib only). Evaluates
``gemini-decision-1`` / ``gemini-decision-2`` strictly for sanitized
``council_clustering`` and ``sanitized_triage`` tasks. Explicitly refuses
security-sensitive uses (Layer-B privacy filtering, authorization, DLP, TEE
gating) and preserves honest ``pricing_status: "unknown"`` accounting.
"""
from __future__ import annotations

import http.client
import json
import math
import os
import re
import stat
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from agy_bridge.attestation.evidence import redact_secrets
from agy_bridge.core.config import (
    _NO_REDIRECT_OPENER,
    _read_http_bounded,
    _validate_api_key,
    _validate_gateway_url,
)
from agy_bridge.core.fs_safe import safe_atomic_write_text
from agy_bridge.core.privacy import redact_text_secrets, scan_text_for_secrets
from agy_bridge.core.providers import get_provider
from agy_bridge.core.trust import classify_route_trust

DECISIONS_EVAL_SCHEMA_VERSION = 1
ALLOWED_DECISION_MODELS: tuple[str, ...] = ("gemini-decision-1", "gemini-decision-2")
_MODEL_ALIASES: dict[str, str] = {
    "decision-1": "gemini-decision-1",
    "decision-2": "gemini-decision-2",
}
ALLOWED_DECISION_TASKS: frozenset[str] = frozenset({
    "council_clustering",
    "sanitized_triage",
})
PROHIBITED_DECISION_TASKS: frozenset[str] = frozenset({
    "privacy_filter",
    "authorization",
    "authz",
    "access_control",
    "dlp",
    "tee_gate",
    "security_policy",
})
ALLOWED_DECISION_DLP_MODES: tuple[str, ...] = ("block", "redact")
DECISIONS_API_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/decisions"
WATCH_STATUS = "watch_non_tee_eval_only"
MAX_DECISIONS_INPUT_BYTES = 8 * 1024 * 1024  # 8 MiB

_BINARY_MEDIA_KEYS = frozenset({
    "inline_data",
    "inlineData",
    "file_data",
    "fileData",
    "image_url",
    "audio",
    "input_audio",
    "video",
    "bytesBase64Encoded",
})
_DATA_URI_BASE64_RE = re.compile(
    r"data:[a-zA-Z0-9.+_-]+/[a-zA-Z0-9.+_-]+;base64,",
    re.IGNORECASE,
)
_OPAQUE_BASE64_RE = re.compile(r"^[A-Za-z0-9+/=_-]{512,}$")

DecisionsHttpTransport = Callable[
    [str, str, dict[str, str], bytes | None, float],
    tuple[int, bytes],
]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalize_decision_model(model: str) -> str:
    raw = (model or "").strip().lower()
    normalized = _MODEL_ALIASES.get(raw, raw)
    if normalized not in ALLOWED_DECISION_MODELS:
        raise ValueError(
            f"Unsupported Decisions API model {model!r} "
            f"(expected one of {', '.join(ALLOWED_DECISION_MODELS)})"
        )
    return normalized


def _validate_decision_task(task: str) -> str:
    raw = (task or "").strip().lower()
    if raw in PROHIBITED_DECISION_TASKS:
        raise ValueError(
            f"Task {task!r} is prohibited on Gemini Decisions API: Decisions API "
            "is non-TEE and must NEVER replace Layer-B TEE privacy-filter or govern "
            "authorization/access-control decisions."
        )
    if raw not in ALLOWED_DECISION_TASKS:
        raise ValueError(
            f"Unsupported Decisions API eval task {task!r} "
            f"(allowed: {', '.join(sorted(ALLOWED_DECISION_TASKS))})"
        )
    return raw


def _validate_decision_dlp_mode(mode: str | None) -> str:
    cleaned = (mode or "block").strip().lower()
    if cleaned not in ALLOWED_DECISION_DLP_MODES:
        raise ValueError(
            f"Unsupported DLP mode {mode!r} for Decisions API eval "
            f"(mandatory pre-flight scan requires one of {', '.join(ALLOWED_DECISION_DLP_MODES)})"
        )
    return cleaned


def _contains_binary_or_media(value: Any, *, depth: int = 0) -> str | None:
    if depth > 32:
        return "nesting depth exceeded"
    if isinstance(value, str):
        if _DATA_URI_BASE64_RE.search(value):
            return "inline base64 data URI detected"
        stripped = value.strip()
        if len(stripped) >= 512 and _OPAQUE_BASE64_RE.match(stripped):
            return "large opaque base64 payload detected"
        return None
    if isinstance(value, list):
        for item in value:
            reason = _contains_binary_or_media(item, depth=depth + 1)
            if reason:
                return reason
        return None
    if isinstance(value, dict):
        for k, v in value.items():
            if str(k) in _BINARY_MEDIA_KEYS:
                return f"prohibited binary/media field {k!r}"
            reason = _contains_binary_or_media(v, depth=depth + 1)
            if reason:
                return reason
        return None
    return None


def _sanitize_value(
    value: Any,
    *,
    dlp_mode: str,
    findings: list[dict[str, Any]],
    case_index: int,
    depth: int = 0,
) -> Any:
    if depth > 32:
        return value
    if isinstance(value, str):
        if dlp_mode == "redact":
            cleaned, hits = redact_text_secrets(value)
            for hit in hits:
                findings.append({
                    "case_index": case_index,
                    "kind": hit["kind"],
                    "match": hit["match"],
                })
            return cleaned
        hits = scan_text_for_secrets(value)
        for hit in hits:
            findings.append({
                "case_index": case_index,
                "kind": hit["kind"],
                "match": hit["match"],
            })
        return value
    if isinstance(value, list):
        return [
            _sanitize_value(item, dlp_mode=dlp_mode, findings=findings, case_index=case_index, depth=depth + 1)
            for item in value
        ]
    if isinstance(value, dict):
        return {
            k: _sanitize_value(v, dlp_mode=dlp_mode, findings=findings, case_index=case_index, depth=depth + 1)
            for k, v in value.items()
        }
    return value


def _read_safe_dataset(path: Path) -> list[dict[str, Any]]:
    raw_path = Path(path).expanduser()
    try:
        st = os.lstat(raw_path)
    except OSError as exc:
        raise ValueError(f"Cannot inspect dataset file {raw_path}: {exc}") from exc
    if stat.S_ISLNK(st.st_mode):
        raise ValueError(f"Refusing to read symlink dataset file: {raw_path}")
    if not stat.S_ISREG(st.st_mode):
        raise ValueError(f"Dataset path is not a regular file: {raw_path}")
    if st.st_size > MAX_DECISIONS_INPUT_BYTES:
        raise ValueError(
            f"Dataset file exceeds {MAX_DECISIONS_INPUT_BYTES} byte limit"
        )
    raw_bytes = raw_path.read_bytes()
    if len(raw_bytes) > MAX_DECISIONS_INPUT_BYTES:
        raise ValueError(
            f"Dataset file exceeds {MAX_DECISIONS_INPUT_BYTES} byte limit"
        )
    if b"\x00" in raw_bytes:
        raise ValueError("Dataset rejected: binary NUL byte detected")
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("Dataset rejected: file is not valid UTF-8 text") from exc

    stripped = text.strip()
    if not stripped:
        raise ValueError("Dataset file is empty")

    cases: list[Any]
    if stripped.startswith("["):
        data = json.loads(stripped)
        if not isinstance(data, list):
            raise ValueError("JSON dataset must be a list of case objects")
        cases = data
    elif stripped.startswith("{") and "\n" not in stripped:
        obj = json.loads(stripped)
        if isinstance(obj, dict) and isinstance(obj.get("cases"), list):
            cases = obj["cases"]
        elif isinstance(obj, dict):
            cases = [obj]
        else:
            raise ValueError("JSON dataset must be an object or list of cases")
    else:
        # Try full JSON object first (e.g. {"cases": [...]})
        try:
            obj = json.loads(stripped)
        except ValueError:
            cases = []
            for lineno, line in enumerate(text.splitlines(), start=1):
                s = line.strip()
                if not s:
                    continue
                try:
                    parsed = json.loads(s)
                except ValueError as exc:
                    raise ValueError(f"Invalid JSONL at line {lineno}: {exc}") from exc
                cases.append(parsed)
        else:
            if isinstance(obj, dict) and isinstance(obj.get("cases"), list):
                cases = obj["cases"]
            elif isinstance(obj, dict):
                cases = [obj]
            else:
                raise ValueError("JSON dataset must be a list or object with 'cases'")

    if not cases:
        raise ValueError("Dataset contains no evaluation cases")
    out: list[dict[str, Any]] = []
    for idx, item in enumerate(cases):
        if not isinstance(item, dict):
            raise ValueError(f"Dataset case #{idx} must be a JSON object")
        out.append(item)
    return out


def _assert_trusted_gemini_origin(url: str) -> str:
    validated = _validate_gateway_url(url)
    desc = get_provider("gemini")
    if desc is None or desc.trusted_origin is None:
        raise ValueError("Gemini provider descriptor is missing trusted_origin")
    parsed = urllib.parse.urlsplit(validated)
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    actual = (parsed.scheme.lower(), (parsed.hostname or "").lower(), port)
    if actual != desc.trusted_origin:
        raise ValueError(
            f"Refusing to send Gemini API key to untrusted origin {actual!r} "
            f"(expected {desc.trusted_origin!r})"
        )
    return validated


def _default_decisions_transport(
    method: str,
    url: str,
    headers: dict[str, str],
    body: bytes | None,
    timeout: float,
) -> tuple[int, bytes]:
    safe_url = _assert_trusted_gemini_origin(url)
    req = urllib.request.Request(safe_url, data=body, headers=headers, method=method)
    try:
        with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as resp:
            status = int(getattr(resp, "status", 200))
            data = _read_http_bounded(resp, MAX_DECISIONS_INPUT_BYTES)
            return status, data
    except urllib.error.HTTPError as exc:
        err_body = _read_http_bounded(exc, 256 * 1024)
        detail = redact_secrets(err_body.decode("utf-8", "replace"))[:400]
        raise ValueError(f"Decisions API HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
        raise ValueError(f"Decisions API transport error: {redact_secrets(str(exc))[:300]}") from exc


def _extract_decision_answer(raw_answer: Any, question_spec: dict[str, Any]) -> Any:
    """Normalize a Decisions API per-question response value for comparison."""
    if not isinstance(raw_answer, dict):
        return raw_answer
    qtype = str(question_spec.get("type") or "").strip().lower()
    if qtype == "noul":
        if "value" in raw_answer:
            return bool(raw_answer["value"])
        if "decision" in raw_answer:
            return bool(raw_answer["decision"])
        if "probability" in raw_answer and isinstance(raw_answer["probability"], (int, float)):
            return float(raw_answer["probability"]) >= 0.5
        if "yes" in raw_answer and isinstance(raw_answer["yes"], (int, float)):
            return float(raw_answer["yes"]) >= 0.5
    if qtype == "choice":
        for key in ("choice", "selected", "value", "label"):
            if key in raw_answer:
                return raw_answer[key]
        probs = raw_answer.get("probabilities")
        if isinstance(probs, dict) and probs:
            return max(probs.items(), key=lambda kv: float(kv[1] or 0.0))[0]
    if qtype == "score":
        for key in ("score", "value", "level"):
            if key in raw_answer:
                return raw_answer[key]
    for key in ("value", "choice", "selected", "score", "decision"):
        if key in raw_answer:
            return raw_answer[key]
    return raw_answer


def _deterministic_baseline_answer(
    input_text: str,
    question_spec: dict[str, Any],
    task: str,
) -> Any:
    """Deterministic local keyword baseline for apples-to-apples sanitized eval."""
    low = input_text.lower()
    qtype = str(question_spec.get("type") or "").strip().lower()
    if qtype == "noul":
        if task == "council_clustering":
            return any(tok in low for tok in ("duplicate", "same root cause", "regression", "crash"))
        return any(tok in low for tok in ("urgent", "blocker", "broken", "fail", "error", "outage"))
    if qtype == "choice":
        criteria = question_spec.get("criteria")
        if isinstance(criteria, dict) and criteria:
            best_key = next(iter(criteria.keys()))
            best_score = -1
            for key, desc in criteria.items():
                tokens = set(re.findall(r"[a-z0-9_]{3,}", f"{key} {desc}".lower()))
                score = sum(1 for tok in tokens if tok in low)
                if score > best_score:
                    best_score = score
                    best_key = key
            return best_key
        return None
    if qtype == "score":
        legend = question_spec.get("legend")
        n = len(legend) if isinstance(legend, list) and legend else 3
        if any(tok in low for tok in ("critical", "blocked", "outage", "data loss", "panic")):
            return n - 1
        if any(tok in low for tok in ("error", "fail", "regression", "broken")):
            return min(n - 1, max(1, n // 2))
        return 0
    return None


def _answers_match(predicted: Any, expected: Any) -> bool:
    if isinstance(expected, bool):
        return bool(predicted) is expected if isinstance(predicted, (bool, int)) else str(predicted).strip().lower() in ("true", "yes", "1")
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        try:
            pred_num = float(predicted)
        except (TypeError, ValueError):
            return False
        if not math.isfinite(pred_num):
            return False
        return abs(pred_num - float(expected)) <= 0.5
    return str(predicted).strip().lower() == str(expected).strip().lower()


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 3)
    idx = (pct / 100.0) * (len(ordered) - 1)
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return round(ordered[lo], 3)
    frac = idx - lo
    return round(ordered[lo] * (1.0 - frac) + ordered[hi] * frac, 3)


def evaluate_decisions_dataset(
    dataset_path: Path,
    *,
    task: str,
    model: str = "gemini-decision-1",
    dlp_mode: str = "block",
    live: bool = False,
    api_key: str | None = None,
    transport: DecisionsHttpTransport | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Evaluate a sanitized dataset against Gemini Decisions API (offline or mockable live)."""
    norm_task = _validate_decision_task(task)
    norm_model = _normalize_decision_model(model)
    norm_dlp = _validate_decision_dlp_mode(dlp_mode)
    raw_cases = _read_safe_dataset(Path(dataset_path))

    findings: list[dict[str, Any]] = []
    sanitized_cases: list[dict[str, Any]] = []
    for idx, case in enumerate(raw_cases):
        media_reason = _contains_binary_or_media(case)
        if media_reason:
            raise ValueError(f"Dataset case #{idx} rejected: {media_reason}")
        clean_case = _sanitize_value(case, dlp_mode=norm_dlp, findings=findings, case_index=idx)
        sanitized_cases.append(clean_case)

    if norm_dlp == "block" and findings:
        kinds = sorted({f["kind"] for f in findings})
        raise ValueError(
            f"Layer-A DLP blocked Decisions API eval: {len(findings)} secret finding(s) "
            f"(kinds: {', '.join(kinds)}). Remove secrets or pass --dlp redact."
        )

    resolved_key = ""
    if live:
        desc = get_provider("gemini")
        key_env = desc.api_key_env if desc else "GEMINI_API_KEY"
        raw_key = api_key if api_key is not None else os.environ.get(key_env, "")
        resolved_key = _validate_api_key(raw_key)
        if not resolved_key:
            raise ValueError(
                f"Live Decisions API eval requires {key_env} to be set (not stored in manifests)."
            )

    active_transport = transport or _default_decisions_transport
    trust = classify_route_trust(
        trust_tier="external",
        transport_class="remote_https",
        data_policy="sanitized",
    ).to_dict()

    total_questions = 0
    model_correct = 0
    baseline_correct = 0
    baseline_agreement = 0
    durations_ms: list[float] = []
    case_results: list[dict[str, Any]] = []

    for idx, case in enumerate(sanitized_cases):
        case_id = str(case.get("id") or f"case-{idx}")
        case_input = case.get("input")
        questions = case.get("questions")
        expected = case.get("expected")
        if case_input is None or not isinstance(questions, dict) or not questions:
            raise ValueError(f"Dataset case {case_id!r} must include 'input' and non-empty 'questions' map")
        if not isinstance(expected, dict) or not expected:
            raise ValueError(f"Dataset case {case_id!r} must include non-empty 'expected' map")

        input_text = case_input if isinstance(case_input, str) else json.dumps(case_input, sort_keys=True)
        model_preds: dict[str, Any] = {}
        duration_ms = 0.0

        if live:
            payload = {
                "model": norm_model,
                "input": case_input,
                "questions": questions,
            }
            headers = {
                "Content-Type": "application/json",
                "Accept": "application/json",
                "x-goog-api-key": resolved_key,
            }
            t0 = time.monotonic()
            status_code, resp_bytes = active_transport(
                "POST",
                DECISIONS_API_ENDPOINT,
                headers,
                json.dumps(payload).encode("utf-8"),
                float(timeout),
            )
            duration_ms = (time.monotonic() - t0) * 1000.0
            if status_code >= 400:
                detail = redact_secrets(resp_bytes.decode("utf-8", "replace"))[:400]
                raise ValueError(f"Decisions API HTTP {status_code}: {detail}")
            try:
                resp_json = json.loads(resp_bytes.decode("utf-8"))
            except ValueError as exc:
                raise ValueError(f"Decisions API returned invalid JSON: {exc}") from exc
            if not isinstance(resp_json, dict):
                raise ValueError("Decisions API returned non-object JSON payload")
            answers_map = resp_json.get("decisions") or resp_json.get("answers") or resp_json.get("results") or resp_json
            if not isinstance(answers_map, dict):
                raise ValueError("Decisions API response missing decisions/answers map")
            for qid, qspec in questions.items():
                if qid in answers_map:
                    model_preds[qid] = _extract_decision_answer(
                        answers_map[qid],
                        qspec if isinstance(qspec, dict) else {},
                    )
        else:
            raw_pred = case.get("model_pred")
            if isinstance(raw_pred, dict):
                for qid, qspec in questions.items():
                    if qid in raw_pred:
                        model_preds[qid] = _extract_decision_answer(
                            raw_pred[qid],
                            qspec if isinstance(qspec, dict) else {},
                        )

        raw_baseline = case.get("baseline_pred")
        baseline_preds: dict[str, Any] = raw_baseline if isinstance(raw_baseline, dict) else {}

        case_q_results: dict[str, dict[str, Any]] = {}
        for qid, exp_val in expected.items():
            qspec = questions.get(qid) if isinstance(questions.get(qid), dict) else {}
            m_val = model_preds.get(qid)
            b_val = (
                baseline_preds[qid]
                if qid in baseline_preds
                else _deterministic_baseline_answer(input_text, qspec, norm_task)
            )
            m_ok = m_val is not None and _answers_match(m_val, exp_val)
            b_ok = b_val is not None and _answers_match(b_val, exp_val)
            agree = m_val is not None and b_val is not None and _answers_match(m_val, b_val)

            total_questions += 1
            if m_ok:
                model_correct += 1
            if b_ok:
                baseline_correct += 1
            if agree:
                baseline_agreement += 1

            case_q_results[qid] = {
                "expected": exp_val,
                "model": m_val,
                "baseline": b_val,
                "model_ok": m_ok,
                "baseline_ok": b_ok,
                "agrees_with_baseline": agree,
            }

        durations_ms.append(round(duration_ms, 3))
        case_results.append({
            "id": case_id,
            "duration_ms": round(duration_ms, 3),
            "questions": case_q_results,
        })

    model_acc = round(model_correct / total_questions, 4) if total_questions else 0.0
    base_acc = round(baseline_correct / total_questions, 4) if total_questions else 0.0
    agreement = round(baseline_agreement / total_questions, 4) if total_questions else 0.0
    dur_avg = round(sum(durations_ms) / len(durations_ms), 3) if durations_ms else 0.0
    recommendation = (
        "candidate_for_sanitized_only"
        if model_acc >= base_acc and total_questions > 0
        else "stay_watch"
    )

    return {
        "schema_version": DECISIONS_EVAL_SCHEMA_VERSION,
        "recorded_at": _utc_now_iso(),
        "mode": "live" if live else "offline",
        "provider": "gemini",
        "endpoint": DECISIONS_API_ENDPOINT,
        "model": norm_model,
        "task": norm_task,
        "dlp_mode": norm_dlp,
        "dlp_findings_redacted": len(findings) if norm_dlp == "redact" else 0,
        "total_cases": len(sanitized_cases),
        "evaluated_questions": total_questions,
        "model_accuracy": model_acc,
        "baseline_accuracy": base_acc,
        "agreement_with_baseline": agreement,
        "duration_ms_avg": dur_avg,
        "p50_ms": _percentile(durations_ms, 50.0) or 0.0,
        "pricing_status": "unknown",
        "trust": trust,
        "watch_status": WATCH_STATUS,
        "prohibited_uses": [
            "layer_b_privacy_filter",
            "authorization_decisions",
            "confidential_or_tee_workloads",
        ],
        "recommendation": recommendation,
        "cases": case_results,
    }


def cmd_eval_decisions(args) -> int:
    """CLI handler for ``agy-bridge eval decisions``."""
    json_out = bool(getattr(args, "json_out", False))
    try:
        report = evaluate_decisions_dataset(
            Path(args.input),
            task=args.task,
            model=getattr(args, "model", "gemini-decision-1"),
            dlp_mode=getattr(args, "dlp", "block"),
            live=bool(getattr(args, "live", False)),
            timeout=float(getattr(args, "timeout", 30.0)),
        )
        out_path = getattr(args, "out", None)
        if out_path:
            safe_atomic_write_text(
                Path(out_path),
                json.dumps(report, indent=2, sort_keys=True) + "\n",
                mode=0o600,
            )
            report["output_path"] = str(Path(out_path))
    except (OSError, ValueError) as exc:
        msg = redact_secrets(str(exc))
        if json_out:
            print(json.dumps({"error": msg}))
        else:
            sys.stderr.write(f"agy-bridge eval decisions: {msg}\n")
        return 2

    if json_out:
        print(json.dumps(report, indent=2))
    else:
        print(
            f"NON-TEE WATCH EVAL ({report['watch_status']}): "
            f"model={report['model']} task={report['task']} mode={report['mode']}"
        )
        print(
            f"  cases={report['total_cases']} questions={report['evaluated_questions']} "
            f"model_acc={report['model_accuracy']:.2%} baseline_acc={report['baseline_accuracy']:.2%} "
            f"agreement={report['agreement_with_baseline']:.2%}"
        )
        print(
            f"  pricing_status={report['pricing_status']} "
            f"trust={report['trust']['execution_location']}/{report['trust']['eligibility']} "
            f"recommendation={report['recommendation']}"
        )
        print("  prohibited: never replaces Layer-B TEE privacy-filter or authorization decisions")
    return 0
