"""UC22 local held-out acceptance graduation harness for shrunk/fine-tuned open models.

Stdlib-only (Python 3.10+) module that validates held-out JSONL acceptance suites,
measures pass rate / TTFT / p95 latency / throughput against an OpenAI-compatible
endpoint, enforces prompt-profile equivalence checks against baselines, and emits
a deterministic ``GRADUATE`` / ``HOLD`` / ``REJECT`` verdict.
"""
from __future__ import annotations

import importlib.util
import json
import math
import os
import re
import shlex
import stat
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Optional

from agy_bridge.attestation.evidence import redact_secrets
from agy_bridge.core.ack import ArtifactSink
from agy_bridge.core.config import (
    _NO_REDIRECT_OPENER,
    _is_loopback_host,
    _read_http_bounded,
    _validate_gateway_url,
)
from agy_bridge.core.fs_safe import _validate_safe_destination, safe_atomic_write_text
from agy_bridge.core.privacy import redact_text_secrets, scan_text_for_secrets

MAX_SUITE_BYTES = 2 * 1024 * 1024  # 2 MiB safety cap
GRADUATE_SCHEMA_VERSION = 1
SDK_LIGHTWEIGHT_EQUIVALENCE_NOTE = (
    "LiteRTAgentConfig auto-applies .lightweight(), while LocalOpenAIAgentConfig "
    "requires an explicit .lightweight() call for equivalent prompt-trim behavior."
)


def _endpoint_is_loopback(url: str) -> bool:
    try:
        host = (urllib.parse.urlsplit(url).hostname or "").strip().lower()
    except ValueError:
        return False
    return _is_loopback_host(host)


def load_acceptance_suite(
    suite_path: Path,
    *,
    endpoint_is_loopback: bool = True,
    allow_local_secrets: bool = False,
) -> list[dict[str, Any]]:
    """Load and validate a held-out JSONL acceptance suite with secret hygiene checks."""
    target = Path(suite_path).expanduser()
    try:
        st = os.lstat(target)
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"Acceptance suite not found: {target}") from exc
    if stat.S_ISLNK(st.st_mode):
        raise ValueError(f"Refusing to load symlinked acceptance suite: {target}")
    if not stat.S_ISREG(st.st_mode):
        raise ValueError(f"Acceptance suite is not a regular file: {target}")
    if st.st_size > MAX_SUITE_BYTES:
        raise ValueError(
            f"Acceptance suite size ({st.st_size} bytes) exceeds {MAX_SUITE_BYTES}-byte limit"
        )

    raw_text = target.read_text(encoding="utf-8")
    cases: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    permit_secrets = bool(allow_local_secrets and endpoint_is_loopback)

    for lineno, line in enumerate(raw_text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            row = json.loads(stripped)
        except ValueError as exc:
            raise ValueError(f"Invalid JSON on line {lineno} of {target}: {exc}") from exc
        if not isinstance(row, dict):
            raise ValueError(f"Line {lineno} of {target} must be a JSON object")

        case_id = row.get("id")
        prompt = row.get("prompt")
        if not isinstance(case_id, str) or not case_id.strip():
            raise ValueError(f"Line {lineno} of {target} requires non-empty string 'id'")
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError(f"Line {lineno} of {target} requires non-empty string 'prompt'")
        cid = case_id.strip()
        if cid in seen_ids:
            raise ValueError(f"Duplicate test case id {cid!r} on line {lineno}")
        seen_ids.add(cid)

        hits = scan_text_for_secrets(prompt)
        if hits and not permit_secrets:
            kinds = sorted({h["kind"] for h in hits})
            scope = "non-loopback endpoint" if not endpoint_is_loopback else "suite"
            raise ValueError(
                f"Detected secret(s) ({', '.join(kinds)}) in case {cid!r} (line {lineno}) for {scope}."
            )

        case: dict[str, Any] = {"id": cid, "prompt": prompt}

        if "expected_contains" in row and row["expected_contains"] is not None:
            ec = row["expected_contains"]
            if isinstance(ec, str):
                case["expected_contains"] = [ec]
            elif isinstance(ec, list) and all(isinstance(x, str) for x in ec):
                case["expected_contains"] = list(ec)
            else:
                raise ValueError(f"Line {lineno}: 'expected_contains' must be a string or list of strings")

        if "expected_regex" in row and row["expected_regex"] is not None:
            er = row["expected_regex"]
            if not isinstance(er, str):
                raise ValueError(f"Line {lineno}: 'expected_regex' must be a string")
            try:
                re.compile(er)
            except re.error as exc:
                raise ValueError(f"Line {lineno}: invalid 'expected_regex': {exc}") from exc
            case["expected_regex"] = er

        if "json_keys" in row and row["json_keys"] is not None:
            jk = row["json_keys"]
            if not isinstance(jk, list) or not all(isinstance(x, str) and x.strip() for x in jk):
                raise ValueError(f"Line {lineno}: 'json_keys' must be a list of non-empty strings")
            case["json_keys"] = [x.strip() for x in jk]

        if "max_latency_s" in row and row["max_latency_s"] is not None:
            ml = row["max_latency_s"]
            if isinstance(ml, bool) or not isinstance(ml, (int, float)) or not math.isfinite(float(ml)) or float(ml) <= 0:
                raise ValueError(f"Line {lineno}: 'max_latency_s' must be a positive number")
            case["max_latency_s"] = float(ml)

        cases.append(case)

    if not cases:
        raise ValueError(f"Acceptance suite {target} contains zero test cases")
    return cases


def probe_antigravity_sdk_adapter() -> dict[str, Any]:
    """Detect optional ``google_antigravity`` Python SDK without importing it."""
    spec = importlib.util.find_spec("google_antigravity")
    installed = spec is not None
    return {
        "installed": installed,
        "module": "google_antigravity",
        "supports_lightweight_profile": installed,
        "equivalence_note": SDK_LIGHTWEIGHT_EQUIVALENCE_NOTE,
    }


def _percentile(values: list[float], pct: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 4)
    idx = (pct / 100.0) * (len(ordered) - 1)
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return round(ordered[lo], 4)
    frac = idx - lo
    return round(ordered[lo] * (1.0 - frac) + ordered[hi] * frac, 4)


def _default_invoke(
    *,
    endpoint_url: str,
    model_id: str,
    prompt: str,
    timeout: float,
    api_key: Optional[str] = None,
) -> dict[str, Any]:
    url = endpoint_url.rstrip("/") + "/chat/completions"
    body = json.dumps({
        "model": model_id,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.0,
    }).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    t0 = time.monotonic()
    with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as resp:
        raw = _read_http_bounded(resp, 4 * 1024 * 1024)
    latency_s = max(0.0, time.monotonic() - t0)
    data = json.loads(raw.decode("utf-8"))
    text = ""
    choices = data.get("choices") or []
    if choices and isinstance(choices[0], dict):
        msg = choices[0].get("message") or {}
        text = str(msg.get("content") or "")
    usage = data.get("usage") or {}
    comp_tokens = int(usage.get("completion_tokens") or max(1, len(text.split())))
    return {
        "text": text,
        "latency_s": latency_s,
        "ttft_ms": round(latency_s * 1000.0, 2),
        "completion_tokens": comp_tokens,
    }


def _evaluate_case(case: dict[str, Any], resp: dict[str, Any]) -> tuple[bool, list[str]]:
    text = str(resp.get("text") or "")
    latency_s = float(resp.get("latency_s") or 0.0)
    reasons: list[str] = []

    for needle in case.get("expected_contains") or []:
        if needle not in text:
            reasons.append(f"missing substring {needle!r}")

    pattern = case.get("expected_regex")
    if pattern and re.search(pattern, text) is None:
        reasons.append(f"regex mismatch {pattern!r}")

    req_keys = case.get("json_keys") or []
    if req_keys:
        parsed: Any = None
        try:
            parsed = json.loads(text)
        except ValueError:
            reasons.append("output is not valid JSON")
        else:
            if not isinstance(parsed, dict):
                reasons.append("JSON output is not an object")
            else:
                for k in req_keys:
                    if k not in parsed:
                        reasons.append(f"missing JSON key {k!r}")

    max_lat = case.get("max_latency_s")
    if max_lat is not None and latency_s > float(max_lat):
        reasons.append(f"latency {latency_s:.3f}s > max_latency_s {float(max_lat):.3f}s")

    return (len(reasons) == 0, reasons)


def _redact_report_text(text: str) -> str:
    redacted = str(redact_secrets(str(text or "")))
    redacted, _hits = redact_text_secrets(redacted)
    return redacted


def run_graduation_harness(
    *,
    model_id: str,
    endpoint_url: str,
    suite: list[dict[str, Any]],
    baseline_report: Optional[dict[str, Any]] = None,
    prompt_profile: str = "full",
    min_pass_rate: float = 0.85,
    max_p95_s: Optional[float] = None,
    allow_lan: bool = False,
    preset: str = "litert",
    invoker: Optional[Callable[..., dict[str, Any]]] = None,
    out_path: Optional[str] = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Run held-out acceptance evaluation and return a deterministic graduation report."""
    if not model_id or not str(model_id).strip():
        raise ValueError("model_id must be non-empty")
    if not suite:
        raise ValueError("suite must contain at least one test case")
    if isinstance(min_pass_rate, bool) or not (0.0 <= float(min_pass_rate) <= 1.0):
        raise ValueError("min_pass_rate must be between 0.0 and 1.0")
    if max_p95_s is not None and (isinstance(max_p95_s, bool) or float(max_p95_s) <= 0.0):
        raise ValueError("max_p95_s must be positive when provided")

    clean_url = _validate_gateway_url(endpoint_url, allow_lan=allow_lan)
    clean_model = str(model_id).strip()
    clean_preset = str(preset or "litert").strip()
    clean_profile = str(prompt_profile or "full").strip()

    results: list[dict[str, Any]] = []
    latencies: list[float] = []
    ttfts: list[float] = []
    tps_samples: list[float] = []
    passed = 0

    for case in suite:
        t0 = time.monotonic()
        error_msg: Optional[str] = None
        if invoker is not None:
            try:
                resp = invoker(
                    endpoint_url=clean_url,
                    model_id=clean_model,
                    prompt=case["prompt"],
                    case=case,
                )
            except Exception as exc:
                resp = {"text": "", "latency_s": max(0.0, time.monotonic() - t0), "ttft_ms": 0.0, "completion_tokens": 0}
                error_msg = _redact_report_text(str(exc))
        else:
            try:
                resp = _default_invoke(
                    endpoint_url=clean_url,
                    model_id=clean_model,
                    prompt=case["prompt"],
                    timeout=timeout,
                )
            except Exception as exc:
                resp = {"text": "", "latency_s": max(0.0, time.monotonic() - t0), "ttft_ms": 0.0, "completion_tokens": 0}
                error_msg = _redact_report_text(str(exc))

        lat_s = max(0.0, float(resp.get("latency_s") or 0.0))
        ttft_ms = max(0.0, float(resp.get("ttft_ms") or lat_s * 1000.0))
        comp_tokens = max(0, int(resp.get("completion_tokens") or 0))
        latencies.append(lat_s)
        ttfts.append(ttft_ms)
        if lat_s > 0 and comp_tokens > 0:
            tps_samples.append(comp_tokens / lat_s)

        if error_msg:
            ok = False
            reasons = [f"invocation error: {error_msg}"]
        else:
            ok, reasons = _evaluate_case(case, resp)
        if ok:
            passed += 1
        results.append(
            {
                "id": case["id"],
                "passed": ok,
                "latency_s": round(lat_s, 4),
                "ttft_ms": round(ttft_ms, 2),
                "completion_tokens": comp_tokens,
                "reasons": reasons,
            }
        )

    total = len(suite)
    pass_rate = round(passed / total, 4)
    ttft_ms_p50 = _percentile(ttfts, 50.0)
    p95_latency_s = _percentile(latencies, 95.0)
    avg_tokens_per_sec = round(sum(tps_samples) / len(tps_samples), 2) if tps_samples else 0.0

    non_equivalent_prompt_trim = False
    baseline_delta: Optional[dict[str, Any]] = None
    if isinstance(baseline_report, dict):
        base_profile = baseline_report.get("prompt_profile")
        if base_profile != clean_profile:
            non_equivalent_prompt_trim = True
        base_pr = baseline_report.get("pass_rate")
        base_p95 = baseline_report.get("p95_latency_s")
        baseline_delta = {
            "baseline_prompt_profile": base_profile,
            "current_prompt_profile": clean_profile,
            "pass_rate_delta": (
                round(pass_rate - float(base_pr), 4)
                if isinstance(base_pr, (int, float)) and not isinstance(base_pr, bool)
                else None
            ),
            "p95_latency_delta_s": (
                round((p95_latency_s or 0.0) - float(base_p95), 4)
                if isinstance(base_p95, (int, float)) and not isinstance(base_p95, bool) and p95_latency_s is not None
                else None
            ),
        }

    latency_ok = (max_p95_s is None) or (p95_latency_s is not None and p95_latency_s <= float(max_p95_s))
    if pass_rate >= float(min_pass_rate) and latency_ok and not non_equivalent_prompt_trim:
        verdict = "GRADUATE"
    elif non_equivalent_prompt_trim or pass_rate >= (float(min_pass_rate) - 0.15):
        verdict = "HOLD"
    else:
        verdict = "REJECT"

    register_cmd = (
        f"agy-bridge connect {shlex.quote(clean_preset)} "
        f"--url {shlex.quote(clean_url)} --model {shlex.quote(clean_model)}"
    )
    if allow_lan:
        register_cmd += " --allow-lan"

    report: dict[str, Any] = {
        "schema_version": GRADUATE_SCHEMA_VERSION,
        "model_id": clean_model,
        "endpoint_url": clean_url,
        "preset": clean_preset,
        "allow_lan": bool(allow_lan),
        "prompt_profile": clean_profile,
        "non_equivalent_prompt_trim": non_equivalent_prompt_trim,
        "verdict": verdict,
        "passed": passed,
        "total": total,
        "pass_rate": pass_rate,
        "min_pass_rate": float(min_pass_rate),
        "max_p95_s": float(max_p95_s) if max_p95_s is not None else None,
        "latency_ok": latency_ok,
        "ttft_ms_p50": ttft_ms_p50,
        "p95_latency_s": p95_latency_s,
        "avg_tokens_per_sec": avg_tokens_per_sec,
        "baseline_delta": baseline_delta,
        "register_command": register_cmd,
        "sdk_adapter": probe_antigravity_sdk_adapter(),
        "cases": results,
    }

    if out_path:
        dest = Path(out_path)
        _validate_safe_destination(dest)
        redacted_json = _redact_report_text(json.dumps(report, indent=2) + "\n")
        with ArtifactSink(dest, mode=0o600) as sink:
            sink.write_chunk(redacted_json)
            final_path, nbytes = sink.commit()
            sha256_hex = sink.sha256_hex
        report["artifact"] = str(final_path)
        report["artifact_bytes"] = nbytes
        report["artifact_sha256"] = sha256_hex

    return report


def render_starter_acceptance_suite() -> str:
    """Return a clean, secret-free starter JSONL acceptance suite for ``graduate init-suite``."""
    starter_rows = [
        {
            "id": "json_status",
            "prompt": "Return a JSON object with keys 'status' (set to 'ok') and 'summary'.",
            "json_keys": ["status", "summary"],
            "max_latency_s": 15.0,
        },
        {
            "id": "explain_kv_cache",
            "prompt": "In two sentences, explain why KV cache memory grows with context length.",
            "expected_contains": ["KV"],
            "max_latency_s": 15.0,
        },
        {
            "id": "strict_yes_no",
            "prompt": "Is a Google Colab GPU a hardware-attested TEE? Answer strictly YES or NO.",
            "expected_regex": r"\bNO\b",
            "max_latency_s": 10.0,
        },
    ]
    return "\n".join(json.dumps(row) for row in starter_rows) + "\n"


def cmd_graduate(args) -> int:
    """CLI handler for ``agy-bridge graduate {run,init-suite}``."""
    subcmd = getattr(args, "graduate_command", None)
    json_out = bool(getattr(args, "json_out", False))

    if subcmd == "init-suite":
        out_path = getattr(args, "out", None)
        content = render_starter_acceptance_suite()
        try:
            if out_path:
                dest = Path(out_path).expanduser()
                safe_atomic_write_text(dest, content, mode=0o600, overwrite=True)
                if json_out:
                    print(json.dumps({"status": "ok", "path": str(dest), "cases": 3}))
                else:
                    print(f"Wrote starter UC22 acceptance suite (chmod 600): {dest}")
            else:
                sys.stdout.write(content)
        except (OSError, ValueError) as exc:
            msg = _redact_report_text(str(exc))
            if json_out:
                print(json.dumps({"status": "error", "error": msg}))
            else:
                print(f"error: {msg}", file=sys.stderr)
            return 1
        return 0

    if subcmd == "run":
        model_id = getattr(args, "model", "")
        endpoint_url = getattr(args, "url", "")
        suite_path = getattr(args, "suite", "")
        allow_lan = bool(getattr(args, "allow_lan", False))
        allow_local_secrets = bool(getattr(args, "allow_local_secrets", False))
        baseline_path = getattr(args, "baseline", None)
        prompt_profile = getattr(args, "prompt_profile", "full") or "full"
        min_pass_rate = float(getattr(args, "min_pass_rate", 0.85))
        max_p95_s = getattr(args, "max_p95_s", None)
        preset = getattr(args, "preset", "litert") or "litert"
        out_path = getattr(args, "out", None)
        timeout = float(getattr(args, "timeout", 60.0))

        try:
            _validate_gateway_url(endpoint_url, allow_lan=allow_lan)
            suite = load_acceptance_suite(
                Path(suite_path),
                endpoint_is_loopback=_endpoint_is_loopback(endpoint_url),
                allow_local_secrets=allow_local_secrets,
            )
            baseline_report = None
            if baseline_path:
                bp = Path(baseline_path).expanduser()
                if bp.is_symlink() or not bp.is_file():
                    raise ValueError(f"Invalid baseline report path: {bp}")
                baseline_report = json.loads(bp.read_text(encoding="utf-8"))
            report = run_graduation_harness(
                model_id=model_id,
                endpoint_url=endpoint_url,
                suite=suite,
                baseline_report=baseline_report,
                prompt_profile=prompt_profile,
                min_pass_rate=min_pass_rate,
                max_p95_s=max_p95_s,
                allow_lan=allow_lan,
                preset=preset,
                out_path=out_path,
                timeout=timeout,
            )
        except (OSError, ValueError, FileExistsError) as exc:
            msg = _redact_report_text(str(exc))
            if json_out:
                print(json.dumps({"status": "error", "error": msg}))
            else:
                print(f"error: {msg}", file=sys.stderr)
            return 2

        if json_out:
            print(json.dumps(report, indent=2))
        else:
            print(
                f"UC22 Graduation Verdict: {report['verdict']} "
                f"({report['passed']}/{report['total']} = {report['pass_rate'] * 100:.1f}%, "
                f"p50 TTFT={report['ttft_ms_p50']} ms, p95={report['p95_latency_s']} s)"
            )
            if report["non_equivalent_prompt_trim"]:
                print("  warning: non_equivalent_prompt_trim=True (baseline prompt_profile mismatch)")
            print(f"  register: {report['register_command']}")
        return 0 if report["verdict"] == "GRADUATE" else 1

    print("error: expected graduate {run,init-suite}", file=sys.stderr)
    return 2
