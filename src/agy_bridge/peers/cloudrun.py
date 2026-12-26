"""Google Cloud Run Serverless GPU vLLM peer lifecycle (`agy-bridge cloudrun`).

Zero runtime dependencies (Python 3.10+ stdlib only). Implements
``plan | deploy | status | probe | retire`` for deploying a validated
open-weight model on an IAM-authenticated, scale-to-zero Cloud Run GPU endpoint.

Security & billing invariants:
- Standard Cloud Run GPUs are **external / non-TEE** cloud infrastructure.
  ``--tee-only`` is always refused.
- Cloud Run pricing is ``unknown`` (``spend_fuse_enforced: False``);
  ``--max-instances`` can briefly spike and is **not** a hard USD cap.
- ``plan`` creates zero cloud resources and makes zero CLI/HTTP calls.
- ``deploy`` and ``retire`` require exact ``--confirm-service`` matching
  via constant-time comparison before invoking ``gcloud``.
- ``deploy`` reads plan JSON strictly, verifies ``plan_sha256`` and
  ``iam_auth_required is True``, and rebuilds argv from validated ``spec``.
- ``probe`` enforces fail-closed IAM negative-auth (unauthenticated
  ``GET /v1/models`` MUST return HTTP 401 or 403), measures cold-start/TTFT,
  checks tool-calling compatibility, and withholds route registration unless
  all checks pass.
- ``retire`` verifies deletion via a post-delete ``describe`` returning
  NOT_FOUND before marking retired or removing the registered route.
- Never persists or prints identity tokens; all local writes use mode ``0o600``
  via ``safe_atomic_write_text`` with symlink and size checks.
"""
from __future__ import annotations

import hashlib
import hmac
import http.client
import ipaddress
import json
import os
import re
import shutil
import stat
import subprocess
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
    CACHE_DIR,
    _NO_REDIRECT_OPENER,
    _read_http_bounded,
)
from agy_bridge.core.fs_safe import safe_atomic_write_text
from agy_bridge.core.privacy import redact_text_secrets, scan_text_for_secrets
from agy_bridge.core.trust import classify_route_trust
from agy_bridge.peers.colab import validate_hf_model_id

CLOUDRUN_SCHEMA_VERSION = 1
DEFAULT_CLOUDRUN_STATE_DIR: Path = CACHE_DIR / "cloudrun"
DEFAULT_CLOUDRUN_REGION = "us-central1"
DEFAULT_CLOUDRUN_GPU = "nvidia-l4"
DEFAULT_CLOUDRUN_IMAGE = "vllm/vllm-openai:latest"
DEFAULT_CLOUDRUN_PORT = 8000
DEFAULT_CLOUDRUN_CONCURRENCY = 16
DEFAULT_CLOUDRUN_TIMEOUT_SECONDS = 300
DEFAULT_CLOUDRUN_STARTUP_TIMEOUT_SECONDS = 600
MAX_PLAN_FILE_BYTES = 1 * 1024 * 1024  # 1 MiB
MAX_PROBE_RESPONSE_BYTES = 2 * 1024 * 1024  # 2 MiB

KNOWN_GPU_REGIONS: frozenset[str] = frozenset({
    "us-central1",
    "us-east4",
    "us-west1",
    "europe-west1",
    "europe-west4",
    "asia-southeast1",
    "asia-northeast1",
})

CLOUDRUN_GPU_CATALOG: dict[str, dict[str, Any]] = {
    "nvidia-l4": {
        "label": "NVIDIA L4 (24 GB)",
        "vram_gb": 24,
        "min_cpu": 4,
        "min_memory_gi": 16,
        "default_cpu": 4,
        "default_memory": "16Gi",
        "trust_tier": "external",
        "tee": False,
        "pricing_status": "unknown",
    },
    "nvidia-rtx-pro-6000": {
        "label": "NVIDIA RTX PRO 6000 (96 GB)",
        "vram_gb": 96,
        "min_cpu": 8,
        "min_memory_gi": 32,
        "default_cpu": 8,
        "default_memory": "32Gi",
        "trust_tier": "external",
        "tee": False,
        "pricing_status": "unknown",
    },
}

NON_TEE_CLOUDRUN_DISCLOSURE = (
    "NON-TEE EXTERNAL CLOUD RUN GPU: Standard Cloud Run GPUs are external/non-TEE "
    "cloud infrastructure. Never send secrets, private keys, or confidential/regulated "
    "code; use a hardware-attested TEE route instead."
)

MAX_INSTANCES_WARNING = (
    "BILLING WARNING: Cloud Run pricing is unknown to Bridge (spend_fuse_enforced=False). "
    "--max-instances can briefly be exceeded during scaling spikes and is NOT a hard USD cap."
)

_SERVICE_NAME_RE = re.compile(r"^[a-z](?:[a-z0-9-]{0,47}[a-z0-9])?$")
_PROJECT_ID_RE = re.compile(r"^[a-z][a-z0-9-]{4,28}[a-z0-9]$")
_REGION_RE = re.compile(r"^[a-z]{2,12}-[a-z0-9]{2,16}[0-9]$")
_IMAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/@:-]{1,255}$")
_MEMORY_RE = re.compile(r"^([0-9]+)(Gi|Mi)$")
_HF_SECRET_REF_RE = re.compile(r"^[A-Za-z0-9_-]{1,255}:(?:latest|[0-9]{1,10})$")
_TOOL_PARSER_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_GCP_ACCOUNT_RE = re.compile(r"^[A-Za-z0-9._%+-]{1,128}@[A-Za-z0-9.-]{1,128}\.[A-Za-z]{2,24}$")
_UNSAFE_CHARS_RE = re.compile(r"""["'`$;|\\]""")

_REGISTERED_ROUTES_FILENAME = "registered_routes.json"
_PING_TOOL_NAME = "get_bridge_ping"

CliRunner = Callable[[list[str], float], tuple[int, str, str]]
HttpTransport = Callable[[str, str, dict[str, str], bytes | None, float], tuple[int, bytes]]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _cloudrun_trust_dict(*, routing: str = "selected") -> dict[str, str]:
    return classify_route_trust(
        trust_tier="external",
        transport_class="remote_https",
        e2ee=False,
        attestation_state="unchecked",
        data_policy="sanitized",
        routing=routing,
    ).to_dict()


def _scrub_text(text: str, *, extra_secret: str | None = None, limit: int = 500) -> str:
    out = str(text or "")
    if extra_secret:
        out = out.replace(extra_secret, "[REDACTED]")
    out = str(redact_secrets(out))
    out, _hits = redact_text_secrets(out)
    return out[:limit]


def _canonical_json_sha256(obj: dict[str, Any]) -> str:
    payload = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _has_control_or_unsafe(value: str) -> bool:
    if any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in value):
        return True
    return bool(_UNSAFE_CHARS_RE.search(value))


def validate_service_name(name: str) -> str:
    cleaned = (name or "").strip()
    if not cleaned or not _SERVICE_NAME_RE.match(cleaned):
        raise ValueError(
            f"Invalid Cloud Run service name {name!r} "
            "(expected lowercase RFC 1035 label, 1-49 chars)"
        )
    return cleaned


def derive_service_name(model_id: str) -> str:
    validated_model = validate_hf_model_id(model_id)
    slug = re.sub(r"[^a-z0-9]+", "-", validated_model.lower()).strip("-")
    if not slug:
        slug = "model"
    candidate = f"agy-vllm-{slug}"[:49].rstrip("-")
    if len(candidate) < 2:
        candidate = "agy-vllm-model"
    return validate_service_name(candidate)


def validate_project_id(project: str) -> str:
    cleaned = (project or "").strip()
    if not cleaned or not _PROJECT_ID_RE.match(cleaned):
        raise ValueError(
            f"Invalid GCP project ID {project!r} "
            "(expected 6-30 lowercase chars, digits, or hyphens)"
        )
    return cleaned


def validate_region(region: str) -> str:
    cleaned = (region or "").strip().lower()
    if not cleaned or not _REGION_RE.match(cleaned):
        raise ValueError(f"Invalid GCP region {region!r}")
    return cleaned


def validate_gpu_type(gpu: str) -> tuple[str, dict[str, Any]]:
    key = (gpu or "").strip().lower()
    spec = CLOUDRUN_GPU_CATALOG.get(key)
    if spec is None:
        supported = ", ".join(sorted(CLOUDRUN_GPU_CATALOG))
        raise ValueError(
            f"Unsupported Cloud Run GPU type {gpu!r} (expected one of: {supported})"
        )
    return key, dict(spec)


def validate_container_image(image: str) -> str:
    cleaned = (image or "").strip()
    if (
        not cleaned
        or ".." in cleaned
        or _has_control_or_unsafe(cleaned)
        or not _IMAGE_RE.match(cleaned)
    ):
        raise ValueError(f"Invalid container image reference: {image!r}")
    return cleaned


def validate_memory_spec(memory: str, *, min_gi: int) -> str:
    cleaned = (memory or "").strip()
    match = _MEMORY_RE.match(cleaned)
    if not match:
        raise ValueError(
            f"Invalid memory specification {memory!r} (expected e.g. '16Gi' or '32768Mi')"
        )
    qty = int(match.group(1))
    unit = match.group(2)
    effective_gi = qty if unit == "Gi" else qty / 1024.0
    if effective_gi < float(min_gi):
        raise ValueError(
            f"Memory {cleaned!r} is below GPU minimum ({min_gi}Gi)"
        )
    if effective_gi > 256.0:
        raise ValueError(f"Memory {cleaned!r} exceeds maximum allowed (256Gi)")
    return cleaned


def validate_hf_secret_ref(secret_ref: str | None) -> str | None:
    if secret_ref is None:
        return None
    cleaned = str(secret_ref).strip()
    if not cleaned:
        return None
    if cleaned.lower().startswith("hf_") or scan_text_for_secrets(cleaned):
        raise ValueError(
            "Refusing raw token in --hf-secret; pass a GCP Secret Manager reference "
            "like 'hf-token:latest' instead."
        )
    if _has_control_or_unsafe(cleaned) or not _HF_SECRET_REF_RE.match(cleaned):
        raise ValueError(
            f"Invalid Secret Manager reference {secret_ref!r} "
            "(expected '<secret-name>:latest' or '<secret-name>:<version>')"
        )
    return cleaned


def validate_cloudrun_url(url: str) -> str:
    raw = (url or "").strip()
    if not raw or _has_control_or_unsafe(raw):
        raise ValueError("Cloud Run URL must be non-empty without whitespace, control, or shell-unsafe characters")
    parsed = urllib.parse.urlsplit(raw)
    if parsed.scheme.lower() != "https":
        raise ValueError("Cloud Run URL must use https://")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Cloud Run URL must not contain embedded userinfo")
    if parsed.fragment:
        raise ValueError("Cloud Run URL must not contain a fragment")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise ValueError("Cloud Run URL must include a hostname")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError(f"Cloud Run URL must not use an IP literal host: {host}")
    if len(host) <= len(".run.app") or not host.endswith(".run.app"):
        raise ValueError(
            f"Cloud Run URL host {host!r} must be a valid '*.run.app' hostname"
        )
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Cloud Run URL contains an invalid port") from exc
    if port is not None and not (1 <= port <= 65535):
        raise ValueError("Cloud Run URL port out of range")
    return urllib.parse.urlunsplit(("https", parsed.netloc, parsed.path.rstrip("/"), parsed.query, ""))


def _validate_positive_int(val: Any, name: str, *, min_value: int, max_value: int) -> int:
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(f"{name} must be an integer, got {type(val).__name__}")
    if val < min_value or val > max_value:
        raise ValueError(f"{name} must be between {min_value} and {max_value}, got {val}")
    return val


def _validate_tool_call_parser(parser: str | None) -> str | None:
    if parser is None:
        return None
    cleaned = str(parser).strip()
    if not cleaned:
        return None
    if _has_control_or_unsafe(cleaned) or not _TOOL_PARSER_RE.match(cleaned):
        raise ValueError(f"Invalid --tool-call-parser value: {parser!r}")
    return cleaned


def validate_gcp_account(account: str | None) -> str | None:
    if account is None:
        return None
    cleaned = str(account).strip()
    if not cleaned:
        return None
    if _has_control_or_unsafe(cleaned) or not _GCP_ACCOUNT_RE.match(cleaned):
        raise ValueError(f"Invalid GCP --account value: {account!r}")
    return cleaned


def _default_cli_runner(argv: list[str], timeout: float) -> tuple[int, str, str]:
    if not argv or not isinstance(argv, list):
        raise ValueError("CLI command must be a non-empty argument list")
    if argv[0] == "gcloud" and shutil.which("gcloud") is None:
        raise RuntimeError(
            "gcloud CLI not found on PATH. Install the Google Cloud SDK and authenticate first."
        )
    proc = subprocess.run(
        argv,
        shell=False,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return int(proc.returncode), proc.stdout or "", proc.stderr or ""


def _default_http_transport(
    method: str,
    url: str,
    headers: dict[str, str],
    body: bytes | None,
    timeout: float,
) -> tuple[int, bytes]:
    parsed = urllib.parse.urlsplit(url)
    base_origin = urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, "", "", ""))
    validate_cloudrun_url(base_origin)
    if parsed.username is not None or parsed.password is not None or parsed.fragment:
        raise ValueError("Refusing HTTP request to unsafe Cloud Run URL")
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as resp:
            status = int(getattr(resp, "status", 200))
            data = _read_http_bounded(resp, MAX_PROBE_RESPONSE_BYTES)
            return status, data
    except urllib.error.HTTPError as exc:
        err_body = _read_http_bounded(exc, 256 * 1024)
        return int(exc.code), err_body
    except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
        raise ValueError(
            f"Cloud Run HTTP transport error: {_scrub_text(str(exc), limit=300)}"
        ) from exc


def _resolve_state_dir(state_dir: str | Path | None) -> Path:
    path = Path(state_dir).expanduser() if state_dir is not None else DEFAULT_CLOUDRUN_STATE_DIR
    if path.is_symlink():
        raise ValueError(f"Refusing to use symlinked Cloud Run state directory: {path}")
    return path


def _read_regular_json(path: Path, *, max_bytes: int, label: str) -> dict[str, Any]:
    try:
        st = os.lstat(path)
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"{label} not found: {path}") from exc
    if stat.S_ISLNK(st.st_mode):
        raise ValueError(f"Refusing to read symlinked {label}: {path}")
    if not stat.S_ISREG(st.st_mode):
        raise ValueError(f"{label} is not a regular file: {path}")
    if st.st_size > max_bytes:
        raise ValueError(f"{label} exceeds maximum size ({max_bytes} bytes): {path}")
    raw = path.read_text(encoding="utf-8")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f"{label} must contain a JSON object: {path}")
    return data


def _manifest_path(state_dir: Path, service_name: str) -> Path:
    return state_dir / f"{validate_service_name(service_name)}.json"


def _load_manifest(state_dir: Path, service_name: str) -> dict[str, Any] | None:
    path = _manifest_path(state_dir, service_name)
    if path.is_symlink():
        raise ValueError(f"Refusing to read symlinked manifest: {path}")
    if not path.exists():
        return None
    return _read_regular_json(path, max_bytes=MAX_PLAN_FILE_BYTES, label="Cloud Run manifest")


def _save_manifest(state_dir: Path, service_name: str, manifest: dict[str, Any]) -> Path:
    path = _manifest_path(state_dir, service_name)
    content = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    return safe_atomic_write_text(path, content, mode=0o600, overwrite=True)


def _routes_path(state_dir: Path) -> Path:
    return state_dir / _REGISTERED_ROUTES_FILENAME


def _load_registered_routes(state_dir: Path) -> dict[str, Any]:
    path = _routes_path(state_dir)
    if path.is_symlink():
        raise ValueError(f"Refusing to read symlinked registered routes file: {path}")
    if not path.exists():
        return {"schema_version": CLOUDRUN_SCHEMA_VERSION, "routes": {}}
    data = _read_regular_json(path, max_bytes=MAX_PLAN_FILE_BYTES, label="registered routes file")
    routes = data.get("routes")
    if not isinstance(routes, dict):
        raise ValueError("registered_routes.json 'routes' must be a JSON object")
    return {"schema_version": CLOUDRUN_SCHEMA_VERSION, "routes": dict(routes)}


def _save_registered_routes(state_dir: Path, doc: dict[str, Any]) -> Path:
    path = _routes_path(state_dir)
    content = json.dumps(doc, indent=2, sort_keys=True) + "\n"
    return safe_atomic_write_text(path, content, mode=0o600, overwrite=True)


def _is_not_found_output(stdout: str, stderr: str) -> bool:
    combined = f"{stdout}\n{stderr}".lower()
    return any(
        needle in combined
        for needle in (
            "not_found",
            "not found",
            "cannot be found",
            "cannot find service",
            "could not be found",
            "404",
        )
    )


def _extract_service_url(payload: dict[str, Any]) -> str:
    status_obj = payload.get("status")
    raw_url = ""
    if isinstance(status_obj, dict):
        raw_url = str(status_obj.get("url") or "").strip()
        if not raw_url:
            addr = status_obj.get("address")
            if isinstance(addr, dict):
                raw_url = str(addr.get("url") or "").strip()
    if not raw_url:
        raw_url = str(payload.get("url") or "").strip()
    return raw_url


def _extract_ready_condition(payload: dict[str, Any]) -> tuple[bool | None, str]:
    status_obj = payload.get("status")
    if not isinstance(status_obj, dict):
        return None, ""
    conds = status_obj.get("conditions")
    if not isinstance(conds, list):
        return None, ""
    for cond in conds:
        if not isinstance(cond, dict):
            continue
        if cond.get("type") == "Ready":
            state = str(cond.get("status") or "").strip()
            msg = _scrub_text(str(cond.get("message") or ""), limit=240)
            if state == "True":
                return True, msg
            if state == "False":
                return False, msg
            return None, msg
    return None, ""


# ---------------------------------------------------------------------------
# Core lifecycle operations
# ---------------------------------------------------------------------------


def build_cloudrun_plan(
    *,
    project: str,
    model_id: str,
    service_name: str | None = None,
    region: str = DEFAULT_CLOUDRUN_REGION,
    gpu_type: str = DEFAULT_CLOUDRUN_GPU,
    image: str = DEFAULT_CLOUDRUN_IMAGE,
    cpu: int | None = None,
    memory: str | None = None,
    min_instances: int = 0,
    max_instances: int = 1,
    concurrency: int = DEFAULT_CLOUDRUN_CONCURRENCY,
    port: int = DEFAULT_CLOUDRUN_PORT,
    timeout_seconds: int = DEFAULT_CLOUDRUN_TIMEOUT_SECONDS,
    hf_secret: str | None = None,
    tool_call_parser: str | None = None,
    gpu_zonal_redundancy: bool = False,
    max_model_len: int | None = None,
    startup_timeout_seconds: int = DEFAULT_CLOUDRUN_STARTUP_TIMEOUT_SECONDS,
    enforce_eager: bool = False,
    tee_only: bool = False,
    out_path: str | Path | None = None,
) -> dict[str, Any]:
    """Generate a reviewable, dry-run Cloud Run GPU deployment plan (zero cloud calls)."""
    if tee_only:
        raise ValueError(
            "Refusing Cloud Run GPU plan with --tee-only: standard Cloud Run GPUs are "
            "external / non-TEE cloud infrastructure."
        )
    if not isinstance(gpu_zonal_redundancy, bool):
        raise ValueError(
            f"gpu_zonal_redundancy must be a boolean, got {type(gpu_zonal_redundancy).__name__}"
        )
    if not isinstance(enforce_eager, bool):
        raise ValueError(
            f"enforce_eager must be a boolean, got {type(enforce_eager).__name__}"
        )

    v_project = validate_project_id(project)
    v_model = validate_hf_model_id(model_id)
    v_service = validate_service_name(service_name) if service_name else derive_service_name(v_model)
    v_region = validate_region(region)
    v_gpu, gpu_spec = validate_gpu_type(gpu_type)
    v_image = validate_container_image(image)
    v_cpu = _validate_positive_int(
        gpu_spec["default_cpu"] if cpu is None else cpu,
        "cpu",
        min_value=int(gpu_spec["min_cpu"]),
        max_value=32,
    )
    v_memory = validate_memory_spec(
        gpu_spec["default_memory"] if memory is None else memory,
        min_gi=int(gpu_spec["min_memory_gi"]),
    )
    v_min_inst = _validate_positive_int(min_instances, "min_instances", min_value=0, max_value=20)
    v_max_inst = _validate_positive_int(max_instances, "max_instances", min_value=1, max_value=20)
    if v_min_inst > v_max_inst:
        raise ValueError(
            f"min_instances ({v_min_inst}) cannot exceed max_instances ({v_max_inst})"
        )
    v_concurrency = _validate_positive_int(concurrency, "concurrency", min_value=1, max_value=1000)
    v_port = _validate_positive_int(port, "port", min_value=1, max_value=65535)
    v_timeout = _validate_positive_int(timeout_seconds, "timeout_seconds", min_value=10, max_value=3600)
    v_startup_timeout = _validate_positive_int(
        startup_timeout_seconds, "startup_timeout_seconds", min_value=60, max_value=1800
    )
    failure_threshold = max(1, (v_startup_timeout - 15) // 10)
    startup_probe_spec = (
        f"tcpSocket.port={v_port},initialDelaySeconds=15,"
        f"periodSeconds=10,timeoutSeconds=5,failureThreshold={failure_threshold}"
    )
    v_hf_secret = validate_hf_secret_ref(hf_secret)
    v_parser = _validate_tool_call_parser(tool_call_parser)
    v_max_model_len = (
        _validate_positive_int(max_model_len, "max_model_len", min_value=256, max_value=131072)
        if max_model_len is not None
        else None
    )

    vllm_args = [
        "--model",
        v_model,
        "--port",
        str(v_port),
        "--enable-auto-tool-choice",
    ]
    if v_parser:
        vllm_args.extend(["--tool-call-parser", v_parser])
    if v_max_model_len is not None:
        vllm_args.extend(["--max-model-len", str(v_max_model_len)])
    if enforce_eager:
        vllm_args.append("--enforce-eager")

    gcloud_deploy_argv = [
        "gcloud",
        "run",
        "deploy",
        v_service,
        f"--project={v_project}",
        f"--region={v_region}",
        f"--image={v_image}",
        "--no-allow-unauthenticated",
        "--gpu=1",
        f"--gpu-type={v_gpu}",
        "--gpu-zonal-redundancy" if gpu_zonal_redundancy else "--no-gpu-zonal-redundancy",
        "--no-cpu-throttling",
        f"--min-instances={v_min_inst}",
        f"--max-instances={v_max_inst}",
        f"--concurrency={v_concurrency}",
        f"--port={v_port}",
        f"--timeout={v_timeout}s",
        f"--startup-probe={startup_probe_spec}",
        f"--cpu={v_cpu}",
        f"--memory={v_memory}",
        "--labels=managed-by=agy-bridge,agy-bridge-trust=external-non-tee",
        f"--args={','.join(vllm_args)}",
        "--format=json",
        "--quiet",
    ]
    if v_hf_secret:
        gcloud_deploy_argv.append(f"--set-secrets=HF_TOKEN={v_hf_secret}")

    gcloud_status_argv = [
        "gcloud",
        "run",
        "services",
        "describe",
        v_service,
        f"--project={v_project}",
        f"--region={v_region}",
        "--format=json",
        "--quiet",
    ]
    gcloud_retire_argv = [
        "gcloud",
        "run",
        "services",
        "delete",
        v_service,
        f"--project={v_project}",
        f"--region={v_region}",
        "--quiet",
    ]

    warnings = [NON_TEE_CLOUDRUN_DISCLOSURE, MAX_INSTANCES_WARNING]
    if v_min_inst > 0:
        warnings.append(
            f"CONTINUOUS BILLING WARNING: min_instances={v_min_inst} disables scale-to-zero "
            "and incurs continuous GPU charges."
        )
    if v_region not in KNOWN_GPU_REGIONS:
        warnings.append(
            f"REGION ADVISORY: {v_region!r} is not in the known Cloud Run GPU region list "
            f"({', '.join(sorted(KNOWN_GPU_REGIONS))}); verify GPU availability before deploying."
        )

    spec: dict[str, Any] = {
        "project": v_project,
        "service_name": v_service,
        "model_id": v_model,
        "region": v_region,
        "gpu_type": v_gpu,
        "gpu_zonal_redundancy": gpu_zonal_redundancy,
        "image": v_image,
        "cpu": v_cpu,
        "memory": v_memory,
        "min_instances": v_min_inst,
        "max_instances": v_max_inst,
        "concurrency": v_concurrency,
        "port": v_port,
        "timeout_seconds": v_timeout,
        "startup_timeout_seconds": v_startup_timeout,
        "enforce_eager": enforce_eager,
        "hf_secret": v_hf_secret,
        "tool_call_parser": v_parser,
        "max_model_len": v_max_model_len,
    }
    plan_sha256 = _canonical_json_sha256(spec)

    plan: dict[str, Any] = {
        "schema_version": CLOUDRUN_SCHEMA_VERSION,
        "kind": "cloudrun_gpu_plan",
        "dry_run": True,
        "resources_created": 0,
        "iam_auth_required": True,
        "scale_to_zero": v_min_inst == 0,
        "project": v_project,
        "service_name": v_service,
        "model_id": v_model,
        "region": v_region,
        "gpu_type": v_gpu,
        "gpu_spec": gpu_spec,
        "trust": _cloudrun_trust_dict(),
        "pricing_status": "unknown",
        "spend_fuse_enforced": False,
        "spec": spec,
        "plan_sha256": plan_sha256,
        "gcloud_deploy_argv": gcloud_deploy_argv,
        "gcloud_status_argv": gcloud_status_argv,
        "gcloud_retire_argv": gcloud_retire_argv,
        "warnings": warnings,
        "hosting_comparison": [
            {
                "option": "cloudrun-gpu-vllm",
                "auth": "GCP IAM identity token (--no-allow-unauthenticated)",
                "scaling": "Scale-to-zero when min_instances=0",
                "trust_tier": "external (non-TEE)",
                "pricing_status": "unknown",
            },
            {
                "option": "local-or-lan-server",
                "auth": "Localhost loopback or authorized LAN (--allow-lan)",
                "scaling": "Always-on local hardware",
                "trust_tier": "local / lan (non-TEE)",
                "pricing_status": "free_local",
            },
        ],
        "teardown_procedure": (
            f"Run: agy-bridge cloudrun retire --service {v_service} "
            f"--project {v_project} --region {v_region} --confirm-service {v_service}"
        ),
        "generated_at": _utc_now_iso(),
    }

    if out_path is not None:
        dest = safe_atomic_write_text(
            Path(out_path).expanduser(),
            json.dumps(plan, indent=2, sort_keys=True) + "\n",
            mode=0o600,
            overwrite=True,
        )
        plan["plan_path"] = str(dest)

    return plan


def deploy_cloudrun(
    *,
    plan_path: str | Path | None = None,
    confirm_service: str | None = None,
    project: str | None = None,
    model_id: str | None = None,
    service_name: str | None = None,
    region: str = DEFAULT_CLOUDRUN_REGION,
    gpu_type: str = DEFAULT_CLOUDRUN_GPU,
    image: str = DEFAULT_CLOUDRUN_IMAGE,
    cpu: int | None = None,
    memory: str | None = None,
    min_instances: int = 0,
    max_instances: int = 1,
    concurrency: int = DEFAULT_CLOUDRUN_CONCURRENCY,
    port: int = DEFAULT_CLOUDRUN_PORT,
    timeout_seconds: int = DEFAULT_CLOUDRUN_TIMEOUT_SECONDS,
    hf_secret: str | None = None,
    tool_call_parser: str | None = None,
    gpu_zonal_redundancy: bool = False,
    max_model_len: int | None = None,
    startup_timeout_seconds: int = DEFAULT_CLOUDRUN_STARTUP_TIMEOUT_SECONDS,
    enforce_eager: bool = False,
    account: str | None = None,
    tee_only: bool = False,
    state_dir: str | Path | None = None,
    timeout: float = 600.0,
    cli_runner: CliRunner | None = None,
) -> dict[str, Any]:
    """Deploy a Cloud Run GPU vLLM service after explicit confirmation and plan integrity checks."""
    if tee_only:
        raise ValueError(
            "Refusing Cloud Run GPU deploy with --tee-only: standard Cloud Run GPUs are "
            "external / non-TEE cloud infrastructure."
        )
    v_account = validate_gcp_account(account)

    if plan_path is not None:
        loaded = _read_regular_json(
            Path(plan_path).expanduser(),
            max_bytes=MAX_PLAN_FILE_BYTES,
            label="Cloud Run plan",
        )
        if loaded.get("iam_auth_required") is not True:
            raise ValueError("Refusing to deploy plan: iam_auth_required must be true")
        spec = loaded.get("spec")
        if not isinstance(spec, dict):
            raise ValueError("Invalid Cloud Run plan: missing 'spec' object")
        expected_hash = str(loaded.get("plan_sha256") or "").strip().lower()
        actual_hash = _canonical_json_sha256(spec)
        if not expected_hash or not hmac.compare_digest(actual_hash, expected_hash):
            raise ValueError(
                "Cloud Run plan integrity check failed: plan_sha256 does not match spec"
            )
        # Rebuild from validated spec so tampered gcloud_deploy_argv is never executed.
        plan = build_cloudrun_plan(
            project=str(spec.get("project") or ""),
            model_id=str(spec.get("model_id") or ""),
            service_name=str(spec.get("service_name") or ""),
            region=str(spec.get("region") or DEFAULT_CLOUDRUN_REGION),
            gpu_type=str(spec.get("gpu_type") or DEFAULT_CLOUDRUN_GPU),
            image=str(spec.get("image") or DEFAULT_CLOUDRUN_IMAGE),
            cpu=spec.get("cpu"),
            memory=spec.get("memory"),
            min_instances=spec.get("min_instances", 0),
            max_instances=spec.get("max_instances", 1),
            concurrency=spec.get("concurrency", DEFAULT_CLOUDRUN_CONCURRENCY),
            port=spec.get("port", DEFAULT_CLOUDRUN_PORT),
            timeout_seconds=spec.get("timeout_seconds", DEFAULT_CLOUDRUN_TIMEOUT_SECONDS),
            hf_secret=spec.get("hf_secret"),
            tool_call_parser=spec.get("tool_call_parser"),
            gpu_zonal_redundancy=spec.get("gpu_zonal_redundancy", False),
            max_model_len=spec.get("max_model_len"),
            startup_timeout_seconds=spec.get("startup_timeout_seconds", DEFAULT_CLOUDRUN_STARTUP_TIMEOUT_SECONDS),
            enforce_eager=spec.get("enforce_eager", False),
            tee_only=False,
        )
    else:
        if not project or not model_id:
            raise ValueError("deploy requires either --plan or both --project and --model")
        plan = build_cloudrun_plan(
            project=project,
            model_id=model_id,
            service_name=service_name,
            region=region,
            gpu_type=gpu_type,
            image=image,
            cpu=cpu,
            memory=memory,
            min_instances=min_instances,
            max_instances=max_instances,
            concurrency=concurrency,
            port=port,
            timeout_seconds=timeout_seconds,
            hf_secret=hf_secret,
            tool_call_parser=tool_call_parser,
            gpu_zonal_redundancy=gpu_zonal_redundancy,
            max_model_len=max_model_len,
            startup_timeout_seconds=startup_timeout_seconds,
            enforce_eager=enforce_eager,
            tee_only=False,
        )

    target_service = plan["service_name"]
    confirm = (confirm_service or "").strip()
    if not confirm or not hmac.compare_digest(confirm, target_service):
        raise ValueError(
            f"Confirmation required: pass --confirm-service {target_service} "
            "before provisioning live Cloud Run GPU resources."
        )

    sdir = _resolve_state_dir(state_dir)
    deploy_argv = list(plan["gcloud_deploy_argv"])
    if v_account:
        deploy_argv.append(f"--account={v_account}")
    runner = cli_runner or _default_cli_runner
    rc, stdout, stderr = runner(deploy_argv, float(timeout))
    if rc != 0:
        detail = _scrub_text(stderr or stdout, limit=400)
        raise RuntimeError(f"gcloud run deploy failed (exit {rc}): {detail}")

    try:
        payload = json.loads(stdout)
    except (ValueError, TypeError) as exc:
        raise RuntimeError(
            f"gcloud run deploy returned invalid JSON: {_scrub_text(stdout, limit=240)}"
        ) from exc
    if not isinstance(payload, dict):
        raise RuntimeError("gcloud run deploy returned non-object JSON")

    raw_url = _extract_service_url(payload)
    service_url = validate_cloudrun_url(raw_url)
    status_obj = payload.get("status") if isinstance(payload.get("status"), dict) else {}
    revision = str(
        status_obj.get("latestReadyRevisionName")
        or status_obj.get("latestCreatedRevisionName")
        or ""
    ).strip()

    manifest: dict[str, Any] = {
        "schema_version": CLOUDRUN_SCHEMA_VERSION,
        "status": "deployed",
        "registered": False,
        "project": plan["project"],
        "service_name": target_service,
        "region": plan["region"],
        "model_id": plan["model_id"],
        "gpu_type": plan["gpu_type"],
        "min_instances": plan["spec"]["min_instances"],
        "max_instances": plan["spec"]["max_instances"],
        "iam_auth_required": True,
        "service_url": service_url,
        "latest_revision": revision,
        "trust": _cloudrun_trust_dict(),
        "pricing_status": "unknown",
        "spend_fuse_enforced": False,
        "plan_sha256": plan["plan_sha256"],
        "deployed_at": _utc_now_iso(),
        "updated_at": _utc_now_iso(),
        "last_probe": None,
        "verified_deleted": False,
    }
    mpath = _save_manifest(sdir, target_service, manifest)

    return {
        **manifest,
        "manifest_path": str(mpath),
        "warnings": plan["warnings"],
        "next_step": (
            f"agy-bridge cloudrun probe --service {target_service} "
            f"--url {service_url} --model {plan['model_id']} --register"
        ),
    }


def status_cloudrun(
    *,
    service_name: str | None = None,
    project: str | None = None,
    region: str | None = None,
    account: str | None = None,
    offline: bool = False,
    state_dir: str | Path | None = None,
    timeout: float = 30.0,
    cli_runner: CliRunner | None = None,
) -> dict[str, Any]:
    """Inspect local Cloud Run manifests and optionally query live ``gcloud run services describe``."""
    v_account = validate_gcp_account(account)
    sdir = _resolve_state_dir(state_dir)

    if service_name is None:
        services: list[dict[str, Any]] = []
        if sdir.exists():
            if not sdir.is_dir():
                raise ValueError(f"Cloud Run state path is not a directory: {sdir}")
            for entry in sorted(sdir.glob("*.json")):
                if entry.name == _REGISTERED_ROUTES_FILENAME:
                    continue
                if entry.is_symlink():
                    continue
                try:
                    data = _read_regular_json(entry, max_bytes=MAX_PLAN_FILE_BYTES, label="Cloud Run manifest")
                except (OSError, ValueError):
                    continue
                services.append(data)
        return {
            "schema_version": CLOUDRUN_SCHEMA_VERSION,
            "offline": True,
            "state_dir": str(sdir),
            "count": len(services),
            "services": services,
        }

    v_service = validate_service_name(service_name)
    manifest = _load_manifest(sdir, v_service)

    if offline:
        if manifest is None:
            raise FileNotFoundError(
                f"No local Cloud Run manifest found for service {v_service!r} in {sdir}"
            )
        return {
            **manifest,
            "offline": True,
            "exists": manifest.get("status") != "retired",
        }

    eff_project = validate_project_id(project or (manifest.get("project") if manifest else "") or "")
    eff_region = validate_region(region or (manifest.get("region") if manifest else "") or DEFAULT_CLOUDRUN_REGION)
    argv = [
        "gcloud",
        "run",
        "services",
        "describe",
        v_service,
        f"--project={eff_project}",
        f"--region={eff_region}",
        "--format=json",
        "--quiet",
    ]
    if v_account:
        argv.append(f"--account={v_account}")
    runner = cli_runner or _default_cli_runner
    rc, stdout, stderr = runner(argv, float(timeout))
    if rc != 0:
        if _is_not_found_output(stdout, stderr):
            return {
                "schema_version": CLOUDRUN_SCHEMA_VERSION,
                "service_name": v_service,
                "project": eff_project,
                "region": eff_region,
                "offline": False,
                "exists": False,
                "status": "not_found",
                "registered": bool(manifest.get("registered")) if manifest else False,
                "trust": _cloudrun_trust_dict(),
                "pricing_status": "unknown",
                "spend_fuse_enforced": False,
            }
        raise RuntimeError(
            f"gcloud run services describe failed (exit {rc}): {_scrub_text(stderr or stdout, limit=400)}"
        )

    try:
        payload = json.loads(stdout)
    except (ValueError, TypeError) as exc:
        raise RuntimeError(
            f"gcloud describe returned invalid JSON: {_scrub_text(stdout, limit=240)}"
        ) from exc
    if not isinstance(payload, dict):
        raise RuntimeError("gcloud describe returned non-object JSON")

    raw_url = _extract_service_url(payload)
    service_url = validate_cloudrun_url(raw_url) if raw_url else ""
    ready, ready_msg = _extract_ready_condition(payload)
    status_obj = payload.get("status") if isinstance(payload.get("status"), dict) else {}
    latest_rev = str(
        status_obj.get("latestReadyRevisionName")
        or status_obj.get("latestCreatedRevisionName")
        or ""
    ).strip()

    result: dict[str, Any] = {
        "schema_version": CLOUDRUN_SCHEMA_VERSION,
        "service_name": v_service,
        "project": eff_project,
        "region": eff_region,
        "offline": False,
        "exists": True,
        "ready": ready,
        "ready_message": ready_msg,
        "service_url": service_url,
        "latest_revision": latest_rev,
        "status": (manifest.get("status") if manifest else "deployed"),
        "registered": bool(manifest.get("registered")) if manifest else False,
        "last_probe": manifest.get("last_probe") if manifest else None,
        "trust": _cloudrun_trust_dict(),
        "pricing_status": "unknown",
        "spend_fuse_enforced": False,
    }
    if manifest is not None:
        manifest["service_url"] = service_url or manifest.get("service_url", "")
        manifest["latest_revision"] = latest_rev or manifest.get("latest_revision", "")
        manifest["updated_at"] = _utc_now_iso()
        _save_manifest(sdir, v_service, manifest)
    return result


def _get_identity_token(
    *,
    identity_token: str | None,
    account: str | None = None,
    cli_runner: CliRunner,
    timeout: float,
) -> str:
    if identity_token is not None:
        token = str(identity_token).strip()
        if not token:
            raise ValueError("identity_token must be non-empty")
        return token
    argv = ["gcloud", "auth", "print-identity-token"]
    if account:
        argv.append(f"--account={account}")
    rc, stdout, stderr = cli_runner(argv, float(timeout))
    if rc != 0:
        raise RuntimeError(
            f"Failed to obtain gcloud identity token (exit {rc}): {_scrub_text(stderr or stdout, limit=300)}"
        )
    token = stdout.strip()
    if not token:
        raise RuntimeError("gcloud auth print-identity-token returned empty output")
    return token


def _has_matching_tool_call(payload: dict[str, Any], tool_name: str) -> bool:
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        return False
    first = choices[0]
    if not isinstance(first, dict):
        return False
    msg = first.get("message")
    if not isinstance(msg, dict):
        return False
    tool_calls = msg.get("tool_calls")
    if not isinstance(tool_calls, list):
        return False
    for tc in tool_calls:
        if not isinstance(tc, dict):
            continue
        fn = tc.get("function")
        if isinstance(fn, dict) and str(fn.get("name") or "").strip() == tool_name:
            return True
    return False


def probe_cloudrun(
    *,
    service_name: str,
    service_url: str | None = None,
    model_id: str | None = None,
    project: str | None = None,
    region: str | None = None,
    account: str | None = None,
    register: bool = False,
    require_tool_calls: bool = True,
    profile_out: str | Path | None = None,
    state_dir: str | Path | None = None,
    timeout: float = 120.0,
    identity_token: str | None = None,
    cli_runner: CliRunner | None = None,
    http_transport: HttpTransport | None = None,
) -> dict[str, Any]:
    """Run IAM negative-auth, cold-start/TTFT, and tool-calling probes before registration."""
    v_account = validate_gcp_account(account)
    v_service = validate_service_name(service_name)
    sdir = _resolve_state_dir(state_dir)
    manifest = _load_manifest(sdir, v_service)

    eff_url = validate_cloudrun_url(
        service_url or (manifest.get("service_url") if manifest else "") or ""
    )
    eff_model = validate_hf_model_id(
        model_id or (manifest.get("model_id") if manifest else "") or ""
    )
    eff_project = project or (manifest.get("project") if manifest else "")
    eff_region = region or (manifest.get("region") if manifest else DEFAULT_CLOUDRUN_REGION)
    runner = cli_runner or _default_cli_runner
    transport = http_transport or _default_http_transport

    models_url = f"{eff_url}/v1/models"
    chat_url = f"{eff_url}/v1/chat/completions"

    # Stage 1: Fail-closed IAM negative-auth gate (NO Authorization header).
    neg_status, _neg_body = transport(
        "GET",
        models_url,
        {"Accept": "application/json"},
        None,
        float(timeout),
    )
    iam_negative_auth_ok = neg_status in (401, 403)
    if not iam_negative_auth_ok:
        result: dict[str, Any] = {
            "schema_version": CLOUDRUN_SCHEMA_VERSION,
            "service_name": v_service,
            "service_url": eff_url,
            "model_id": eff_model,
            "trust": _cloudrun_trust_dict(),
            "pricing_status": "unknown",
            "spend_fuse_enforced": False,
            "iam_negative_auth_status": neg_status,
            "iam_negative_auth_ok": False,
            "models_ok": False,
            "models_latency_ms": None,
            "chat_ok": False,
            "cold_start_ttft_ms": None,
            "tool_calling_ok": None,
            "passed": False,
            "registered": False,
            "error": (
                f"IAM negative-auth check FAILED: unauthenticated GET /v1/models returned "
                f"HTTP {neg_status} (expected 401 or 403). Withholding registration."
            ),
            "probed_at": _utc_now_iso(),
        }
        if manifest is not None:
            manifest["status"] = "probed_failed"
            manifest["registered"] = False
            manifest["last_probe"] = dict(result)
            manifest["updated_at"] = result["probed_at"]
            _save_manifest(sdir, v_service, manifest)
        return result

    # Stage 2: Authenticated /v1/models + cold-start/TTFT /v1/chat/completions.
    token = _get_identity_token(
        identity_token=identity_token,
        account=v_account,
        cli_runner=runner,
        timeout=min(float(timeout), 30.0),
    )
    auth_headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}",
    }

    errors: list[str] = []
    t0 = time.monotonic()
    models_status, models_body = transport(
        "GET",
        models_url,
        {"Accept": "application/json", "Authorization": f"Bearer {token}"},
        None,
        float(timeout),
    )
    models_latency_ms = round((time.monotonic() - t0) * 1000.0, 2)
    models_ok = models_status == 200
    if not models_ok:
        errors.append(
            f"Authenticated GET /v1/models returned HTTP {models_status}: "
            f"{_scrub_text(models_body.decode('utf-8', 'replace'), extra_secret=token, limit=200)}"
        )

    chat_payload = json.dumps({
        "model": eff_model,
        "messages": [{"role": "user", "content": "Reply with OK."}],
        "max_tokens": 8,
        "temperature": 0,
    }).encode("utf-8")
    t1 = time.monotonic()
    chat_status, chat_body = transport("POST", chat_url, auth_headers, chat_payload, float(timeout))
    cold_start_ttft_ms = round((time.monotonic() - t1) * 1000.0, 2)
    chat_ok = False
    if chat_status == 200:
        try:
            chat_json = json.loads(chat_body.decode("utf-8"))
            chat_ok = isinstance(chat_json, dict) and bool(chat_json.get("choices"))
        except (ValueError, TypeError, UnicodeDecodeError):
            chat_ok = False
    if not chat_ok:
        errors.append(
            f"Authenticated chat probe failed (HTTP {chat_status}): "
            f"{_scrub_text(chat_body.decode('utf-8', 'replace'), extra_secret=token, limit=200)}"
        )

    # Stage 3: Tool-calling compatibility check.
    tool_calling_ok: bool | None = None
    if require_tool_calls:
        tool_payload = json.dumps({
            "model": eff_model,
            "messages": [{"role": "user", "content": "Call get_bridge_ping now."}],
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": _PING_TOOL_NAME,
                        "description": "Synthetic compatibility probe tool.",
                        "parameters": {"type": "object", "properties": {}},
                    },
                }
            ],
            "tool_choice": "auto",
            "max_tokens": 64,
            "temperature": 0,
        }).encode("utf-8")
        tool_status, tool_body = transport("POST", chat_url, auth_headers, tool_payload, float(timeout))
        tool_calling_ok = False
        if tool_status == 200:
            try:
                tool_json = json.loads(tool_body.decode("utf-8"))
                if isinstance(tool_json, dict):
                    tool_calling_ok = _has_matching_tool_call(tool_json, _PING_TOOL_NAME)
            except (ValueError, TypeError, UnicodeDecodeError):
                tool_calling_ok = False
        if not tool_calling_ok:
            errors.append(
                f"Tool-calling compatibility probe failed (HTTP {tool_status}): "
                "response did not contain expected get_bridge_ping tool call."
            )

    passed = bool(
        iam_negative_auth_ok
        and models_ok
        and chat_ok
        and (tool_calling_ok is True if require_tool_calls else True)
    )
    probed_at = _utc_now_iso()

    result = {
        "schema_version": CLOUDRUN_SCHEMA_VERSION,
        "service_name": v_service,
        "service_url": eff_url,
        "model_id": eff_model,
        "trust": _cloudrun_trust_dict(),
        "pricing_status": "unknown",
        "spend_fuse_enforced": False,
        "iam_negative_auth_status": neg_status,
        "iam_negative_auth_ok": True,
        "models_ok": models_ok,
        "models_latency_ms": models_latency_ms,
        "chat_ok": chat_ok,
        "cold_start_ttft_ms": cold_start_ttft_ms,
        "tool_calling_ok": tool_calling_ok,
        "passed": passed,
        "registered": False,
        "error": _scrub_text("; ".join(errors), extra_secret=token, limit=400) if errors else None,
        "probed_at": probed_at,
    }

    if passed and register:
        route_entry: dict[str, Any] = {
            "service_name": v_service,
            "project": eff_project,
            "region": eff_region,
            "service_url": eff_url,
            "openai_base_url": f"{eff_url}/v1",
            "model_id": eff_model,
            "trust": _cloudrun_trust_dict(),
            "auth_mode": "gcloud_identity_token",
            "pricing_status": "unknown",
            "spend_fuse_enforced": False,
            "iam_negative_auth_ok": True,
            "tool_calling_ok": tool_calling_ok,
            "cold_start_ttft_ms": cold_start_ttft_ms,
            "registered_at": probed_at,
            "connect_hint": (
                f"TOKEN=$(gcloud auth print-identity-token) && "
                f"agy-bridge local-model run --url {eff_url}/v1 "
                f"--model {eff_model} --api-key-env CLOUDRUN_ID_TOKEN"
            ),
        }
        routes_doc = _load_registered_routes(sdir)
        routes_doc["routes"][v_service] = route_entry
        rpath = _save_registered_routes(sdir, routes_doc)
        result["registered"] = True
        result["registered_routes_path"] = str(rpath)

        if profile_out is not None:
            ppath = safe_atomic_write_text(
                Path(profile_out).expanduser(),
                json.dumps(route_entry, indent=2, sort_keys=True) + "\n",
                mode=0o600,
                overwrite=True,
            )
            result["profile_out_path"] = str(ppath)
    elif passed and profile_out is not None:
        route_entry = {
            "service_name": v_service,
            "project": eff_project,
            "region": eff_region,
            "service_url": eff_url,
            "openai_base_url": f"{eff_url}/v1",
            "model_id": eff_model,
            "trust": _cloudrun_trust_dict(),
            "auth_mode": "gcloud_identity_token",
            "pricing_status": "unknown",
            "spend_fuse_enforced": False,
            "iam_negative_auth_ok": True,
            "tool_calling_ok": tool_calling_ok,
            "cold_start_ttft_ms": cold_start_ttft_ms,
            "registered_at": probed_at,
            "connect_hint": (
                f"TOKEN=$(gcloud auth print-identity-token) && "
                f"agy-bridge local-model run --url {eff_url}/v1 "
                f"--model {eff_model} --api-key-env CLOUDRUN_ID_TOKEN"
            ),
        }
        ppath = safe_atomic_write_text(
            Path(profile_out).expanduser(),
            json.dumps(route_entry, indent=2, sort_keys=True) + "\n",
            mode=0o600,
            overwrite=True,
        )
        result["profile_out_path"] = str(ppath)

    if manifest is not None:
        manifest["status"] = (
            "registered" if result["registered"] else ("probed_ok" if passed else "probed_failed")
        )
        manifest["registered"] = bool(result["registered"])
        manifest["last_probe"] = dict(result)
        manifest["updated_at"] = probed_at
        _save_manifest(sdir, v_service, manifest)

    return result


def retire_cloudrun(
    *,
    service_name: str,
    confirm_service: str | None = None,
    project: str | None = None,
    region: str | None = None,
    account: str | None = None,
    state_dir: str | Path | None = None,
    timeout: float = 120.0,
    cli_runner: CliRunner | None = None,
) -> dict[str, Any]:
    """Delete a Cloud Run GPU service after explicit confirmation and verify NOT_FOUND."""
    v_account = validate_gcp_account(account)
    v_service = validate_service_name(service_name)
    confirm = (confirm_service or "").strip()
    if not confirm or not hmac.compare_digest(confirm, v_service):
        raise ValueError(
            f"Confirmation required: pass --confirm-service {v_service} "
            "before retiring the Cloud Run GPU service."
        )

    sdir = _resolve_state_dir(state_dir)
    manifest = _load_manifest(sdir, v_service)
    eff_project = validate_project_id(project or (manifest.get("project") if manifest else "") or "")
    eff_region = validate_region(region or (manifest.get("region") if manifest else "") or DEFAULT_CLOUDRUN_REGION)

    runner = cli_runner or _default_cli_runner
    delete_argv = [
        "gcloud",
        "run",
        "services",
        "delete",
        v_service,
        f"--project={eff_project}",
        f"--region={eff_region}",
        "--quiet",
    ]
    if v_account:
        delete_argv.append(f"--account={v_account}")
    del_rc, del_out, del_err = runner(delete_argv, float(timeout))
    if del_rc != 0:
        raise RuntimeError(
            f"gcloud run services delete failed (exit {del_rc}): "
            f"{_scrub_text(del_err or del_out, limit=400)}"
        )

    describe_argv = [
        "gcloud",
        "run",
        "services",
        "describe",
        v_service,
        f"--project={eff_project}",
        f"--region={eff_region}",
        "--format=json",
        "--quiet",
    ]
    if v_account:
        describe_argv.append(f"--account={v_account}")
    chk_rc, chk_out, chk_err = runner(describe_argv, min(float(timeout), 30.0))
    verified_deleted = chk_rc != 0 and _is_not_found_output(chk_out, chk_err)

    now_iso = _utc_now_iso()
    if not verified_deleted:
        result = {
            "schema_version": CLOUDRUN_SCHEMA_VERSION,
            "service_name": v_service,
            "project": eff_project,
            "region": eff_region,
            "status": "delete_unverified",
            "verified_deleted": False,
            "registered": bool(manifest.get("registered")) if manifest else False,
            "warning": (
                "Post-delete describe did not confirm NOT_FOUND; service may still exist "
                "or incur charges. Check Cloud Run console/CLI immediately."
            ),
            "checked_at": now_iso,
        }
        if manifest is not None:
            manifest["status"] = "delete_unverified"
            manifest["verified_deleted"] = False
            manifest["updated_at"] = now_iso
            _save_manifest(sdir, v_service, manifest)
        return result

    routes_removed = False
    rpath = _routes_path(sdir)
    if rpath.exists() and not rpath.is_symlink():
        routes_doc = _load_registered_routes(sdir)
        if v_service in routes_doc["routes"]:
            del routes_doc["routes"][v_service]
            _save_registered_routes(sdir, routes_doc)
            routes_removed = True

    if manifest is not None:
        manifest["status"] = "retired"
        manifest["verified_deleted"] = True
        manifest["registered"] = False
        manifest["retired_at"] = now_iso
        manifest["updated_at"] = now_iso
        _save_manifest(sdir, v_service, manifest)

    return {
        "schema_version": CLOUDRUN_SCHEMA_VERSION,
        "service_name": v_service,
        "project": eff_project,
        "region": eff_region,
        "status": "retired",
        "verified_deleted": True,
        "registered": False,
        "route_removed": routes_removed,
        "retired_at": now_iso,
    }


def cmd_cloudrun(args) -> int:
    """CLI handler for ``agy-bridge cloudrun {plan,deploy,status,probe,retire}``."""
    subcmd = getattr(args, "cloudrun_command", None)
    json_out = bool(getattr(args, "json_out", False))

    try:
        if subcmd == "plan":
            res = build_cloudrun_plan(
                project=args.project,
                model_id=args.model,
                service_name=getattr(args, "service", None),
                region=getattr(args, "region", DEFAULT_CLOUDRUN_REGION),
                gpu_type=getattr(args, "gpu", DEFAULT_CLOUDRUN_GPU),
                image=getattr(args, "image", DEFAULT_CLOUDRUN_IMAGE),
                cpu=getattr(args, "cpu", None),
                memory=getattr(args, "memory", None),
                min_instances=getattr(args, "min_instances", 0),
                max_instances=getattr(args, "max_instances", 1),
                concurrency=getattr(args, "concurrency", DEFAULT_CLOUDRUN_CONCURRENCY),
                port=getattr(args, "port", DEFAULT_CLOUDRUN_PORT),
                timeout_seconds=getattr(args, "request_timeout", DEFAULT_CLOUDRUN_TIMEOUT_SECONDS),
                hf_secret=getattr(args, "hf_secret", None),
                tool_call_parser=getattr(args, "tool_call_parser", None),
                gpu_zonal_redundancy=bool(getattr(args, "gpu_zonal_redundancy", False)),
                max_model_len=getattr(args, "max_model_len", None),
                startup_timeout_seconds=getattr(args, "startup_timeout", DEFAULT_CLOUDRUN_STARTUP_TIMEOUT_SECONDS),
                enforce_eager=bool(getattr(args, "enforce_eager", False)),
                tee_only=bool(getattr(args, "tee_only", False)),
                out_path=getattr(args, "out", None),
            )
            if json_out:
                print(json.dumps(res, indent=2))
            else:
                print(f"Cloud Run GPU Plan (dry_run=True, resources_created=0): {res['service_name']}")
                print(f"  project={res['project']} region={res['region']} gpu={res['gpu_type']} model={res['model_id']}")
                print(f"  iam_auth_required={res['iam_auth_required']} scale_to_zero={res['scale_to_zero']} pricing_status={res['pricing_status']}")
                print(f"  plan_sha256={res['plan_sha256']}")
                if res.get("plan_path"):
                    print(f"  wrote: {res['plan_path']} (mode 0600)")
                for w in res.get("warnings") or []:
                    print(f"  WARNING: {w}")
            return 0

        if subcmd == "deploy":
            res = deploy_cloudrun(
                plan_path=getattr(args, "plan", None),
                confirm_service=getattr(args, "confirm_service", None),
                project=getattr(args, "project", None),
                model_id=getattr(args, "model", None),
                service_name=getattr(args, "service", None),
                region=getattr(args, "region", DEFAULT_CLOUDRUN_REGION),
                gpu_type=getattr(args, "gpu", DEFAULT_CLOUDRUN_GPU),
                image=getattr(args, "image", DEFAULT_CLOUDRUN_IMAGE),
                cpu=getattr(args, "cpu", None),
                memory=getattr(args, "memory", None),
                min_instances=getattr(args, "min_instances", 0),
                max_instances=getattr(args, "max_instances", 1),
                concurrency=getattr(args, "concurrency", DEFAULT_CLOUDRUN_CONCURRENCY),
                port=getattr(args, "port", DEFAULT_CLOUDRUN_PORT),
                timeout_seconds=getattr(args, "request_timeout", DEFAULT_CLOUDRUN_TIMEOUT_SECONDS),
                hf_secret=getattr(args, "hf_secret", None),
                tool_call_parser=getattr(args, "tool_call_parser", None),
                gpu_zonal_redundancy=bool(getattr(args, "gpu_zonal_redundancy", False)),
                max_model_len=getattr(args, "max_model_len", None),
                startup_timeout_seconds=getattr(args, "startup_timeout", DEFAULT_CLOUDRUN_STARTUP_TIMEOUT_SECONDS),
                enforce_eager=bool(getattr(args, "enforce_eager", False)),
                account=getattr(args, "account", None),
                tee_only=bool(getattr(args, "tee_only", False)),
                state_dir=getattr(args, "state_dir", None),
                timeout=float(getattr(args, "timeout", 600.0)),
            )
            if json_out:
                print(json.dumps(res, indent=2))
            else:
                print(f"Deployed Cloud Run GPU service: {res['service_name']} ({res['service_url']})")
                print(f"  status={res['status']} registered={res['registered']} pricing_status={res['pricing_status']}")
                print(f"  next: {res['next_step']}")
            return 0

        if subcmd == "status":
            res = status_cloudrun(
                service_name=getattr(args, "service", None),
                project=getattr(args, "project", None),
                region=getattr(args, "region", None),
                account=getattr(args, "account", None),
                offline=bool(getattr(args, "offline", False)),
                state_dir=getattr(args, "state_dir", None),
                timeout=float(getattr(args, "timeout", 30.0)),
            )
            if json_out:
                print(json.dumps(res, indent=2))
            else:
                if "services" in res:
                    print(f"Local Cloud Run GPU manifests ({res['count']}) in {res['state_dir']}")
                    for s in res["services"]:
                        print(f"  - {s.get('service_name')}: status={s.get('status')} registered={s.get('registered')} url={s.get('service_url', '')}")
                else:
                    print(
                        f"Cloud Run GPU status: {res.get('service_name')} "
                        f"exists={res.get('exists')} status={res.get('status')} "
                        f"registered={res.get('registered')}"
                    )
            return 0

        if subcmd == "probe":
            res = probe_cloudrun(
                service_name=args.service,
                service_url=getattr(args, "url", None),
                model_id=getattr(args, "model", None),
                project=getattr(args, "project", None),
                region=getattr(args, "region", None),
                account=getattr(args, "account", None),
                register=bool(getattr(args, "register", False)),
                require_tool_calls=bool(getattr(args, "require_tool_calls", True)),
                profile_out=getattr(args, "profile_out", None),
                state_dir=getattr(args, "state_dir", None),
                timeout=float(getattr(args, "timeout", 120.0)),
            )
            if json_out:
                print(json.dumps(res, indent=2))
            else:
                print(
                    f"Cloud Run GPU probe: {res['service_name']} passed={res['passed']} "
                    f"iam_neg_auth={res['iam_negative_auth_ok']} "
                    f"tool_calling={res['tool_calling_ok']} "
                    f"registered={res['registered']}"
                )
                if res.get("error"):
                    print(f"  error: {res['error']}")
            return 0 if res.get("passed") else 1

        if subcmd == "retire":
            res = retire_cloudrun(
                service_name=args.service,
                confirm_service=getattr(args, "confirm_service", None),
                project=getattr(args, "project", None),
                region=getattr(args, "region", None),
                account=getattr(args, "account", None),
                state_dir=getattr(args, "state_dir", None),
                timeout=float(getattr(args, "timeout", 120.0)),
            )
            if json_out:
                print(json.dumps(res, indent=2))
            else:
                print(
                    f"Cloud Run GPU retire: {res['service_name']} "
                    f"status={res['status']} verified_deleted={res['verified_deleted']}"
                )
                if res.get("warning"):
                    print(f"  WARNING: {res['warning']}")
            return 0 if res.get("verified_deleted") else 1

        raise ValueError(f"Unsupported cloudrun subcommand: {subcmd!r}")
    except (ValueError, OSError, RuntimeError, FileNotFoundError) as exc:
        msg = _scrub_text(str(exc), limit=400)
        if json_out:
            print(json.dumps({"error": msg}))
        else:
            sys.stderr.write(f"agy-bridge cloudrun: {msg}\n")
        return 2
