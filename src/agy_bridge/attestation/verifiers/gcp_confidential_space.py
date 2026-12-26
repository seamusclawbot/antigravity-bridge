"""GCP Confidential Space (H100) OIDC/EAT attestation token verifier.

This module is strictly stdlib-only at import time so core ``agy_bridge``
keeps ``dependencies = []``. Cryptographic signature verification lazily
imports ``PyJWT`` (part of the optional ``[verifiers]`` extra).

Scope note:
    Verifying a GCP Confidential Space token proves workload identity
    (pinned ``submods.container.image_digest``) and CPU/GPU TEE state
    (``hwmodel``, ``dbgstat == "disabled-since-boot"``, ``secboot``,
    ``submods.nvidia_gpu.cc_mode == "ON"``, GPU ``hwmodel``). It does
    **not** prove per-invocation inference receipts unless the workload
    itself binds and signs request/response hashes.
"""
from __future__ import annotations

import hmac
import ipaddress
import json
import re
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Sequence, Set

DEFAULT_GCP_CS_ISSUER = "https://confidentialcomputing.googleapis.com"
DEFAULT_GCP_CS_OIDC_CONFIG_URL = (
    "https://confidentialcomputing.googleapis.com/.well-known/openid-configuration"
)
DEFAULT_GCP_CS_JWKS_URL = (
    "https://www.googleapis.com/service_accounts/v1/metadata/jwk/"
    "signer@confidentialspace-sign.iam.gserviceaccount.com"
)
ALLOWED_GCP_CS_ALGS: tuple[str, ...] = ("RS256",)
ALLOWED_GCP_CS_JWKS_HOSTS: frozenset[str] = frozenset(
    {"www.googleapis.com", "confidentialcomputing.googleapis.com"}
)
ALLOWED_GCP_CPU_HWMODELS: frozenset[str] = frozenset(
    {"GCP_INTEL_TDX", "GCP_AMD_SEV", "GCP_AMD_SEV_SNP"}
)
REQUIRED_GCP_DBGSTAT = "disabled-since-boot"
DEFAULT_GCP_GPU_HWMODEL = "GCP_NVIDIA_H100"
REQUIRED_GCP_GPU_CC_MODE = "ON"
MAX_GCP_HTTP_BYTES = 2 * 1024 * 1024  # 2 MiB
MAX_GCP_TOKEN_BYTES = 128 * 1024  # 128 KiB
MAX_LEEWAY_SECONDS = 60.0

_IMAGE_DIGEST_RE = re.compile(r"^sha256:[0-9a-fA-F]{64}$")

_SCOPE_NOTE = (
    "Verifies Confidential Space workload identity (container image_digest) "
    "and CPU/GPU TEE state only; does not prove per-invocation inference "
    "receipts unless the workload signs request/response hashes."
)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirectHandler())


def _is_blocked_ip_host(host: str) -> bool:
    h = (host or "").strip().lower()
    if not h:
        return True
    try:
        ip = ipaddress.ip_address(h)
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        return bool(ip.is_link_local or ip.is_unspecified or ip.is_multicast)
    except ValueError:
        return False


def _validate_gcp_jwks_url(
    url: str,
    *,
    allowed_hosts: Sequence[str] = tuple(sorted(ALLOWED_GCP_CS_JWKS_HOSTS)),
) -> str:
    """Enforce https://, no userinfo/fragment/control chars, and allowlisted host."""
    u = (url or "").strip()
    if not u or any(ord(c) <= 0x20 or ord(c) == 0x7F for c in u):
        raise ValueError("jwks_url must be non-empty without whitespace or control characters")
    p = urllib.parse.urlsplit(u)
    if p.scheme != "https" or not p.hostname:
        raise ValueError("jwks_url must use https:// with a valid hostname")
    if p.username is not None or p.password is not None or p.fragment:
        raise ValueError("jwks_url must not contain userinfo or fragment")
    host = p.hostname.strip().lower()
    if _is_blocked_ip_host(host):
        raise ValueError("jwks_url host is a blocked link-local, unspecified, or multicast address")
    allowset = {h.strip().lower() for h in allowed_hosts if isinstance(h, str) and h.strip()}
    if not allowset or host not in allowset:
        raise ValueError(f"jwks_url host {host!r} is not in allowed_jwks_hosts")
    return u


def _read_bounded(resp: Any, max_bytes: int = MAX_GCP_HTTP_BYTES) -> bytes:
    data = resp.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"JWKS HTTP response exceeded {max_bytes} byte limit")
    return data


def _default_get_json(url: str, timeout: float = 15.0) -> Any:
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as resp:
        return json.loads(_read_bounded(resp).decode("utf-8"))


def _validate_leeway(leeway_seconds: float) -> Optional[float]:
    if isinstance(leeway_seconds, bool) or not isinstance(leeway_seconds, (int, float)):
        return None
    val = float(leeway_seconds)
    if val != val or val < 0.0 or val > MAX_LEEWAY_SECONDS:
        return None
    return val


def _is_real_number(val: Any) -> bool:
    return not isinstance(val, bool) and isinstance(val, (int, float))


def _check_eat_nonce(eat_nonce: Any, expected_nonce: str) -> bool:
    if isinstance(eat_nonce, str):
        return bool(eat_nonce) and hmac.compare_digest(eat_nonce, expected_nonce)
    if isinstance(eat_nonce, list) and eat_nonce:
        if not all(isinstance(item, str) and bool(item) for item in eat_nonce):
            return False
        return any(hmac.compare_digest(item, expected_nonce) for item in eat_nonce)
    return False


def verify_gcp_confidential_space_token(
    token: Any,
    *,
    expected_audience: str,
    expected_nonce: str,
    expected_image_digest: str,
    require_gpu: bool = True,
    expected_gpu_hwmodel: str = DEFAULT_GCP_GPU_HWMODEL,
    expected_hwmodels: Optional[Sequence[str] | Set[str]] = None,
    require_secboot: bool = True,
    expected_swname: Optional[str] = "CONFIDENTIAL_SPACE",
    expected_image_reference: Optional[str] = None,
    expected_service_accounts: Optional[Sequence[str]] = None,
    expected_issuer: str = DEFAULT_GCP_CS_ISSUER,
    jwks_url: str = DEFAULT_GCP_CS_JWKS_URL,
    allowed_jwks_hosts: Sequence[str] = tuple(sorted(ALLOWED_GCP_CS_JWKS_HOSTS)),
    allowed_algorithms: Sequence[str] = ALLOWED_GCP_CS_ALGS,
    leeway_seconds: float = 0.0,
    now_secs: Optional[int] = None,
    jwks_fetch_fn: Optional[Callable[[str], Any]] = None,
) -> Dict[str, Any]:
    """Verify a GCP Confidential Space OIDC/EAT JWT against pinned policy.

    Returns ``{"status": "unavailable"|"failed"|"verified", "verified": bool, ...}``.
    Always fails closed on missing/invalid inputs, untrusted JWKS hosts,
    disallowed algorithms, stale/future timestamps, debug mode, image digest
    mismatch, or missing/invalid H100 GPU Confidential Computing claims.
    """
    if not isinstance(token, str) or not token.strip():
        return {"status": "unavailable", "verified": False, "reason": "missing token"}
    token_str = token.strip()
    if len(token_str.encode("utf-8")) > MAX_GCP_TOKEN_BYTES:
        return {"status": "failed", "verified": False, "reason": "token exceeds maximum size limit"}

    if not isinstance(expected_audience, str) or not expected_audience.strip():
        return {"status": "failed", "verified": False, "reason": "missing expected_audience"}
    if not isinstance(expected_nonce, str) or not expected_nonce:
        return {"status": "failed", "verified": False, "reason": "missing expected_nonce"}
    if not isinstance(expected_image_digest, str) or not _IMAGE_DIGEST_RE.match(expected_image_digest.strip()):
        return {
            "status": "failed",
            "verified": False,
            "reason": "expected_image_digest must match sha256:<64 hex chars>",
        }
    pinned_digest = expected_image_digest.strip().lower()

    leeway = _validate_leeway(leeway_seconds)
    if leeway is None:
        return {
            "status": "failed",
            "verified": False,
            "reason": f"leeway_seconds must be a number in [0, {MAX_LEEWAY_SECONDS}]",
        }

    algs = [
        a
        for a in allowed_algorithms
        if isinstance(a, str) and a and a.lower() != "none" and not a.upper().startswith("HS")
    ]
    if not algs:
        return {"status": "failed", "verified": False, "reason": "invalid allowed_algorithms policy"}

    try:
        safe_jwks_url = _validate_gcp_jwks_url(jwks_url, allowed_hosts=allowed_jwks_hosts)
    except ValueError as exc:
        return {"status": "failed", "verified": False, "reason": str(exc)}

    try:
        import jwt
    except ImportError:
        return {"status": "unavailable", "verified": False, "reason": "PyJWT package unavailable"}

    try:
        header = jwt.get_unverified_header(token_str)
    except Exception as exc:
        return {"status": "failed", "verified": False, "reason": f"invalid JWT header: {type(exc).__name__}"}

    alg = header.get("alg")
    if alg not in algs:
        return {"status": "failed", "verified": False, "reason": f"disallowed JWT alg: {alg!r}"}
    kid = header.get("kid")
    if not isinstance(kid, str) or not kid.strip():
        return {"status": "failed", "verified": False, "reason": "missing JWT kid header"}

    fetch_jwks = jwks_fetch_fn or (lambda u: _default_get_json(u))
    try:
        jwks_data = fetch_jwks(safe_jwks_url)
    except Exception as exc:
        return {
            "status": "unavailable",
            "verified": False,
            "reason": f"JWKS fetch error: {type(exc).__name__}",
        }

    try:
        jwk_set = jwt.PyJWKSet.from_dict(jwks_data)
    except Exception as exc:
        return {"status": "failed", "verified": False, "reason": f"invalid JWKS: {type(exc).__name__}"}
    if not getattr(jwk_set, "keys", None):
        return {"status": "failed", "verified": False, "reason": "invalid JWKS: empty key set"}

    try:
        signing_key = jwk_set[kid]
    except Exception:
        return {"status": "failed", "verified": False, "reason": f"unknown JWKS kid: {kid}"}

    decode_opts: Dict[str, Any] = {
        "require": ["exp", "nbf", "iat", "iss", "aud", "eat_nonce"],
    }
    decode_kwargs: Dict[str, Any] = {
        "algorithms": algs,
        "issuer": expected_issuer,
        "audience": expected_audience,
    }
    if now_secs is not None:
        decode_opts["verify_exp"] = False
        decode_opts["verify_nbf"] = False
    else:
        decode_kwargs["leeway"] = leeway

    try:
        claims = jwt.decode(
            token_str,
            signing_key.key,
            options=decode_opts,
            **decode_kwargs,
        )
    except Exception as exc:
        return {"status": "failed", "verified": False, "reason": f"JWT verification failed: {type(exc).__name__}"}

    if now_secs is not None:
        if not _is_real_number(now_secs):
            return {"status": "failed", "verified": False, "reason": "invalid now_secs"}
        exp_val = claims.get("exp")
        nbf_val = claims.get("nbf")
        if not (_is_real_number(exp_val) and _is_real_number(nbf_val)):
            return {"status": "failed", "verified": False, "reason": "invalid exp/nbf claim type"}
        if nbf_val > now_secs + leeway:
            return {"status": "failed", "verified": False, "reason": "JWT not yet valid (nbf)"}
        if now_secs - leeway >= exp_val:
            return {"status": "failed", "verified": False, "reason": "JWT expired (exp)"}

    if not _check_eat_nonce(claims.get("eat_nonce"), expected_nonce):
        return {"status": "failed", "verified": False, "reason": "eat_nonce mismatch"}

    hw_allowset = (
        {str(h) for h in expected_hwmodels if isinstance(h, str) and h}
        if expected_hwmodels is not None
        else set(ALLOWED_GCP_CPU_HWMODELS)
    )
    hwmodel = claims.get("hwmodel")
    if not isinstance(hwmodel, str) or hwmodel not in hw_allowset:
        return {"status": "failed", "verified": False, "reason": f"unsupported or disallowed hwmodel: {hwmodel!r}"}

    dbgstat = claims.get("dbgstat")
    if dbgstat != REQUIRED_GCP_DBGSTAT:
        return {
            "status": "failed",
            "verified": False,
            "reason": f"dbgstat must be {REQUIRED_GCP_DBGSTAT!r}, got {dbgstat!r}",
        }

    secboot = claims.get("secboot")
    if require_secboot and secboot is not True:
        return {"status": "failed", "verified": False, "reason": "secboot must be true"}

    swname = claims.get("swname")
    if expected_swname is not None and swname != expected_swname:
        return {"status": "failed", "verified": False, "reason": f"swname mismatch: {swname!r}"}

    submods = claims.get("submods")
    if not isinstance(submods, dict):
        return {"status": "failed", "verified": False, "reason": "missing or invalid submods object"}

    container = submods.get("container")
    if not isinstance(container, dict):
        return {"status": "failed", "verified": False, "reason": "missing or invalid submods.container object"}

    image_digest = container.get("image_digest")
    if not isinstance(image_digest, str) or not _IMAGE_DIGEST_RE.match(image_digest.strip()):
        return {"status": "failed", "verified": False, "reason": "missing or invalid submods.container.image_digest"}
    if not hmac.compare_digest(image_digest.strip().lower(), pinned_digest):
        return {"status": "failed", "verified": False, "reason": "submods.container.image_digest mismatch"}

    if expected_image_reference is not None:
        if container.get("image_reference") != expected_image_reference:
            return {"status": "failed", "verified": False, "reason": "submods.container.image_reference mismatch"}

    if expected_service_accounts is not None:
        token_sas = claims.get("google_service_accounts")
        if not isinstance(token_sas, list) or not all(isinstance(s, str) for s in token_sas):
            return {"status": "failed", "verified": False, "reason": "missing or invalid google_service_accounts"}
        for expected_sa in expected_service_accounts:
            if expected_sa not in token_sas:
                return {"status": "failed", "verified": False, "reason": f"missing expected service account: {expected_sa}"}

    gpu_cc_mode: Optional[str] = None
    gpu_hwmodels: List[str] = []
    if require_gpu:
        nvidia_gpu = submods.get("nvidia_gpu")
        if not isinstance(nvidia_gpu, dict):
            return {"status": "failed", "verified": False, "reason": "missing or invalid submods.nvidia_gpu object"}
        gpu_cc_mode = nvidia_gpu.get("cc_mode")
        if gpu_cc_mode != REQUIRED_GCP_GPU_CC_MODE:
            return {
                "status": "failed",
                "verified": False,
                "reason": f"submods.nvidia_gpu.cc_mode must be {REQUIRED_GCP_GPU_CC_MODE!r}, got {gpu_cc_mode!r}",
            }
        gpus = nvidia_gpu.get("gpus")
        if not isinstance(gpus, list) or not gpus:
            return {"status": "failed", "verified": False, "reason": "submods.nvidia_gpu.gpus must be a non-empty list"}
        for idx, gpu in enumerate(gpus):
            if not isinstance(gpu, dict):
                return {"status": "failed", "verified": False, "reason": f"submods.nvidia_gpu.gpus[{idx}] must be an object"}
            g_hw = gpu.get("hwmodel")
            if not isinstance(g_hw, str) or g_hw != expected_gpu_hwmodel:
                return {
                    "status": "failed",
                    "verified": False,
                    "reason": f"submods.nvidia_gpu.gpus[{idx}].hwmodel must be {expected_gpu_hwmodel!r}, got {g_hw!r}",
                }
            gpu_hwmodels.append(g_hw)

    return {
        "status": "verified",
        "verified": True,
        "verification_scope": "workload_identity_and_tee_state",
        "inference_receipt_verified": False,
        "scope_note": _SCOPE_NOTE,
        "issuer": claims.get("iss"),
        "audience": claims.get("aud"),
        "alg": alg,
        "hwmodel": hwmodel,
        "dbgstat": dbgstat,
        "secboot": secboot,
        "swname": swname,
        "image_digest": image_digest.strip().lower(),
        "gpu_cc_mode": gpu_cc_mode,
        "gpu_hwmodels": gpu_hwmodels,
        "gpu_count": len(gpu_hwmodels),
        "exp": claims.get("exp"),
        "nbf": claims.get("nbf"),
        "iat": claims.get("iat"),
        "jti": claims.get("jti"),
    }
