"""Optional caller-pinned Intel Trust Authority (ITA) JWT verifier.

This module is strictly stdlib-only at import time so core ``agy_bridge``
keeps ``dependencies = []``. Cryptographic signature verification lazily
imports ``PyJWT`` (part of the optional ``[verifiers]`` extra).

Note:
    Because vendor-published production ``ITA_POLICY_IDS`` and end-to-end
    chained model-to-Gateway proof remain open upstream, callers MUST supply
    explicit pinned ``expected_policy_ids``. A verified ITA token proves that
    Intel Trust Authority attested the referenced platform quote/policies, NOT
    an end-to-end chained model-to-Gateway-to-client execution proof.
"""
from __future__ import annotations

import hmac
import ipaddress
import json
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Sequence, Set

ALLOWED_ITA_HOSTS: frozenset[str] = frozenset(
    {"portal.trustauthority.intel.com", "portal.eu.trustauthority.intel.com"}
)
ALLOWED_ITA_ISSUERS: frozenset[str] = frozenset(
    {"https://portal.trustauthority.intel.com", "https://portal.eu.trustauthority.intel.com"}
)
DEFAULT_ITA_JWKS_URL = "https://portal.trustauthority.intel.com/certs"
ALLOWED_ITA_ALGS: tuple[str, ...] = ("PS384", "RS256")
MAX_ITA_POLICY_IDS = 10
MAX_ITA_HTTP_BYTES = 2 * 1024 * 1024  # 2 MiB
MAX_ITA_TOKEN_BYTES = 128 * 1024  # 128 KiB
MAX_LEEWAY_SECONDS = 60.0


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


def validate_ita_jwks_url(
    url: str,
    *,
    allowed_hosts: Sequence[str] = tuple(sorted(ALLOWED_ITA_HOSTS)),
) -> str:
    """Validate an Intel Trust Authority JWKS URL (strict HTTPS, host allowlist, ``/certs`` path)."""
    u = (url or "").strip()
    if not u or any(ord(c) <= 0x20 or ord(c) == 0x7F for c in u):
        raise ValueError("ITA jwks_url must be non-empty without whitespace or control characters")
    p = urllib.parse.urlsplit(u)
    if p.scheme != "https" or not p.hostname:
        raise ValueError("ITA jwks_url must use https:// with a valid hostname")
    if p.username is not None or p.password is not None or p.query or p.fragment:
        raise ValueError("ITA jwks_url must not contain userinfo, query, or fragment")
    host = p.hostname.strip().lower()
    if _is_blocked_ip_host(host):
        raise ValueError("ITA jwks_url host is a blocked link-local, unspecified, or multicast address")
    allowset = {h.strip().lower() for h in allowed_hosts if isinstance(h, str) and h.strip()}
    if not allowset or host not in allowset:
        raise ValueError(f"ITA jwks_url host {host!r} is not in allowed_jwks_hosts")
    if p.path != "/certs":
        raise ValueError(f"ITA jwks_url path must be '/certs', got {p.path!r}")
    return f"https://{host}/certs"


def _read_bounded(resp: Any, max_bytes: int = MAX_ITA_HTTP_BYTES) -> bytes:
    data = resp.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"ITA JWKS HTTP response exceeded {max_bytes} byte limit")
    return data


def _default_get_json(url: str, timeout: float = 15.0) -> Any:
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as resp:
        return json.loads(_read_bounded(resp).decode("utf-8"))


def _parse_hex_bytes(value: Any, expected_len: Optional[int] = None) -> Optional[bytes]:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if cleaned.lower().startswith("0x"):
        cleaned = cleaned[2:]
    if not cleaned or len(cleaned) % 2 != 0:
        return None
    try:
        raw = bytes.fromhex(cleaned)
    except ValueError:
        return None
    if expected_len is not None and len(raw) != expected_len:
        return None
    return raw


def _validate_leeway(leeway_seconds: float) -> Optional[float]:
    if isinstance(leeway_seconds, bool) or not isinstance(leeway_seconds, (int, float)):
        return None
    val = float(leeway_seconds)
    if val != val or val < 0.0 or val > MAX_LEEWAY_SECONDS:
        return None
    return val


def _is_real_number(val: Any) -> bool:
    return not isinstance(val, bool) and isinstance(val, (int, float))


def _normalize_policy_ids(policy_ids: Any) -> tuple[Optional[List[str]], Optional[str]]:
    if isinstance(policy_ids, (str, bytes)) or not isinstance(policy_ids, Sequence):
        return None, "expected_policy_ids must be a non-empty sequence of strings"
    deduped: List[str] = []
    seen: Set[str] = set()
    for item in policy_ids:
        if not isinstance(item, str) or not item.strip():
            return None, "expected_policy_ids entries must be non-empty strings"
        cleaned = item.strip()
        if cleaned not in seen:
            seen.add(cleaned)
            deduped.append(cleaned)
    if not deduped:
        return None, "expected_policy_ids must not be empty"
    if len(deduped) > MAX_ITA_POLICY_IDS:
        return None, f"expected_policy_ids exceeds maximum of {MAX_ITA_POLICY_IDS}"
    return deduped, None


def _extract_matched_policy_ids(raw: Any) -> tuple[Optional[List[str]], Optional[str]]:
    if raw is None:
        return [], None
    if not isinstance(raw, list):
        return None, "policy_ids_matched must be a list"
    ids: List[str] = []
    for entry in raw:
        if isinstance(entry, str) and entry.strip():
            ids.append(entry.strip())
        elif isinstance(entry, dict) and isinstance(entry.get("id"), str) and entry["id"].strip():
            ids.append(entry["id"].strip())
        else:
            return None, "policy_ids_matched contains malformed entry"
    return ids, None


def _extract_ita_measurements(claims: Dict[str, Any]) -> Dict[str, Optional[str]]:
    tdx_nested = claims.get("tdx") if isinstance(claims.get("tdx"), dict) else {}
    return {
        "mr_td": claims.get("tdx_mrtd") if claims.get("tdx_mrtd") is not None else tdx_nested.get("mrtd"),
        "mr_config_id": (
            claims.get("tdx_mrconfigid")
            if claims.get("tdx_mrconfigid") is not None
            else tdx_nested.get("mrconfigid")
        ),
        "rt_mr3": claims.get("tdx_rtmr3") if claims.get("tdx_rtmr3") is not None else tdx_nested.get("rtmr3"),
    }


def _check_ita_nonce(claims: Dict[str, Any], expected_nonce: str) -> bool:
    eat_nonce = claims.get("eat_nonce")
    if eat_nonce is not None:
        if isinstance(eat_nonce, str):
            return bool(eat_nonce) and hmac.compare_digest(eat_nonce, expected_nonce)
        if isinstance(eat_nonce, list) and eat_nonce:
            if not all(isinstance(item, str) and bool(item) for item in eat_nonce):
                return False
            return any(hmac.compare_digest(item, expected_nonce) for item in eat_nonce)
        return False
    vn = claims.get("verifier_nonce")
    if isinstance(vn, dict) and isinstance(vn.get("val"), str) and vn["val"]:
        return hmac.compare_digest(vn["val"], expected_nonce)
    return False


def verify_ita_jwt(
    token: Any,
    *,
    expected_policy_ids: Sequence[str],
    jwks_url: Optional[str] = None,
    expected_nonce: Optional[str] = None,
    expected_mr_td: Optional[str] = None,
    expected_mr_config_id: Optional[str] = None,
    expected_rt_mr3: Optional[str] = None,
    accepted_tcb_statuses: Optional[Set[str]] = None,
    require_policy_must_match: bool = True,
    allowed_algorithms: Sequence[str] = ALLOWED_ITA_ALGS,
    allowed_issuers: Sequence[str] = tuple(sorted(ALLOWED_ITA_ISSUERS)),
    allowed_jwks_hosts: Sequence[str] = tuple(sorted(ALLOWED_ITA_HOSTS)),
    leeway_seconds: float = 0.0,
    now_secs: Optional[int] = None,
    jwks_fetch_fn: Optional[Callable[[str], Any]] = None,
) -> Dict[str, Any]:
    """Verify a single Intel Trust Authority JWT against caller-pinned policies and measurements."""
    if not isinstance(token, str) or not token.strip():
        return {"status": "unavailable", "verified": False, "reason": "missing ITA JWT"}
    token_str = token.strip()
    if len(token_str.encode("utf-8")) > MAX_ITA_TOKEN_BYTES:
        return {"status": "failed", "verified": False, "reason": "ITA JWT exceeds maximum size limit"}

    pinned_policies, pol_err = _normalize_policy_ids(expected_policy_ids)
    if pol_err or not pinned_policies:
        return {"status": "failed", "verified": False, "reason": pol_err or "invalid expected_policy_ids"}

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
        effective_jwks_url = validate_ita_jwks_url(
            jwks_url or DEFAULT_ITA_JWKS_URL,
            allowed_hosts=allowed_jwks_hosts,
        )
    except ValueError as exc:
        return {"status": "failed", "verified": False, "reason": str(exc)}

    host = urllib.parse.urlsplit(effective_jwks_url).hostname or ""
    expected_origin = f"https://{host.lower()}"
    issuer_allowset = {i.strip().rstrip("/").lower() for i in allowed_issuers if isinstance(i, str) and i.strip()}
    if expected_origin.lower() not in issuer_allowset:
        return {"status": "failed", "verified": False, "reason": f"derived issuer {expected_origin!r} not in allowed_issuers"}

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
        return {"status": "failed", "verified": False, "reason": f"disallowed ITA JWT alg: {alg!r}"}
    kid = header.get("kid")
    if not isinstance(kid, str) or not kid.strip():
        return {"status": "failed", "verified": False, "reason": "missing ITA JWT kid header"}

    header_jku = header.get("jku")
    if header_jku is not None:
        if not isinstance(header_jku, str):
            return {"status": "failed", "verified": False, "reason": "invalid ITA JWT jku header"}
        try:
            validated_jku = validate_ita_jwks_url(header_jku, allowed_hosts=allowed_jwks_hosts)
        except ValueError as exc:
            return {"status": "failed", "verified": False, "reason": f"untrusted ITA JWT jku: {exc}"}
        if validated_jku != effective_jwks_url:
            return {"status": "failed", "verified": False, "reason": "ITA JWT jku does not match expected jwks_url"}

    fetch_jwks = jwks_fetch_fn or (lambda u: _default_get_json(u))
    try:
        jwks_data = fetch_jwks(effective_jwks_url)
    except Exception as exc:
        return {
            "status": "unavailable",
            "verified": False,
            "reason": f"ITA JWKS fetch error: {type(exc).__name__}",
        }

    try:
        jwk_set = jwt.PyJWKSet.from_dict(jwks_data)
    except Exception as exc:
        return {"status": "failed", "verified": False, "reason": f"invalid ITA JWKS: {type(exc).__name__}"}
    if not getattr(jwk_set, "keys", None):
        return {"status": "failed", "verified": False, "reason": "invalid ITA JWKS: empty key set"}

    try:
        signing_key = jwk_set[kid]
    except Exception:
        return {"status": "failed", "verified": False, "reason": f"unknown ITA JWKS kid: {kid}"}

    decode_opts: Dict[str, Any] = {
        "require": ["exp", "nbf", "iat", "iss"],
        "verify_aud": False,  # Per nearai/cloud-api ItaAttestationConfig (no custom aud override)
    }
    decode_kwargs: Dict[str, Any] = {
        "algorithms": algs,
        "issuer": expected_origin,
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
        return {"status": "failed", "verified": False, "reason": f"ITA JWT verification failed: {type(exc).__name__}"}

    if now_secs is not None:
        if not _is_real_number(now_secs):
            return {"status": "failed", "verified": False, "reason": "invalid now_secs"}
        exp_val = claims.get("exp")
        nbf_val = claims.get("nbf")
        if not (_is_real_number(exp_val) and _is_real_number(nbf_val)):
            return {"status": "failed", "verified": False, "reason": "invalid exp/nbf claim type"}
        if nbf_val > now_secs + leeway:
            return {"status": "failed", "verified": False, "reason": "ITA JWT not yet valid (nbf)"}
        if now_secs - leeway >= exp_val:
            return {"status": "failed", "verified": False, "reason": "ITA JWT expired (exp)"}

    # Debug checks: fail closed if debuggable OR if neither explicit non-debug claim is present.
    tdx_dbg = claims.get("tdx_is_debuggable")
    dbgstat = claims.get("dbgstat")
    if tdx_dbg is True:
        return {"status": "failed", "verified": False, "reason": "TDX debug mode enabled (tdx_is_debuggable=true)"}
    if dbgstat is not None and dbgstat not in ("disabled", "disabled-since-boot"):
        return {"status": "failed", "verified": False, "reason": f"debug mode enabled or invalid dbgstat: {dbgstat!r}"}
    if not (tdx_dbg is False or dbgstat in ("disabled", "disabled-since-boot")):
        return {
            "status": "failed",
            "verified": False,
            "reason": "missing explicit non-debug claim (tdx_is_debuggable=false or dbgstat=disabled)",
        }

    # TCB status check
    allowed_tcb = accepted_tcb_statuses if accepted_tcb_statuses is not None else {"UpToDate"}
    tcb_status = claims.get("attester_tcb_status")
    if not isinstance(tcb_status, str) or tcb_status not in allowed_tcb:
        return {
            "status": "failed",
            "verified": False,
            "reason": f"unacceptable attester_tcb_status: {tcb_status!r}",
            "tcb_status": tcb_status,
        }

    # Caller-pinned policy checks
    matched_ids, match_err = _extract_matched_policy_ids(claims.get("policy_ids_matched"))
    if match_err or matched_ids is None:
        return {"status": "failed", "verified": False, "reason": match_err or "invalid policy_ids_matched"}
    matched_set = set(matched_ids)
    missing_policies = [pid for pid in pinned_policies if pid not in matched_set]
    if missing_policies:
        return {
            "status": "failed",
            "verified": False,
            "reason": f"missing caller-pinned ITA policy_ids: {', '.join(missing_policies)}",
            "matched_policy_ids": matched_ids,
        }

    unmatched_raw = claims.get("policy_ids_unmatched")
    if require_policy_must_match and unmatched_raw:
        if not isinstance(unmatched_raw, list) or len(unmatched_raw) > 0:
            return {
                "status": "failed",
                "verified": False,
                "reason": "policy_ids_unmatched is non-empty",
                "matched_policy_ids": matched_ids,
            }

    # TDX measurement pins
    measurements = _extract_ita_measurements(claims)
    measurements_pinned = False
    for reg_name, expected_hex in (
        ("mr_td", expected_mr_td),
        ("mr_config_id", expected_mr_config_id),
        ("rt_mr3", expected_rt_mr3),
    ):
        if expected_hex is not None:
            measurements_pinned = True
            exp_bytes = _parse_hex_bytes(expected_hex, expected_len=48)
            act_bytes = _parse_hex_bytes(measurements.get(reg_name), expected_len=48)
            if exp_bytes is None:
                return {"status": "failed", "verified": False, "reason": f"invalid expected {reg_name} pin"}
            if act_bytes is None or not hmac.compare_digest(act_bytes, exp_bytes):
                return {
                    "status": "failed",
                    "verified": False,
                    "reason": f"pinned {reg_name} mismatch",
                    "measurements": measurements,
                }

    if expected_nonce is not None:
        if not isinstance(expected_nonce, str) or not expected_nonce:
            return {"status": "failed", "verified": False, "reason": "invalid expected_nonce"}
        if not _check_ita_nonce(claims, expected_nonce):
            return {"status": "failed", "verified": False, "reason": "ITA JWT nonce mismatch"}

    return {
        "status": "verified",
        "verified": True,
        "issuer": claims.get("iss"),
        "alg": alg,
        "matched_policy_ids": matched_ids,
        "tcb_status": tcb_status,
        "measurements": measurements,
        "measurements_pinned": measurements_pinned,
        "exp": claims.get("exp"),
        "nbf": claims.get("nbf"),
        "iat": claims.get("iat"),
    }


def verify_ita_response(
    ita_payload: Any,
    *,
    expected_policy_ids: Sequence[str],
    jwks_url: Optional[str] = None,
    expected_nonce: Optional[str] = None,
    expected_measurements: Optional[Dict[str, str]] = None,
    expected_model_measurements: Optional[Dict[str, str]] = None,
    accepted_tcb_statuses: Optional[Set[str]] = None,
    require_policy_must_match: bool = True,
    allowed_algorithms: Sequence[str] = ALLOWED_ITA_ALGS,
    allowed_issuers: Sequence[str] = tuple(sorted(ALLOWED_ITA_ISSUERS)),
    allowed_jwks_hosts: Sequence[str] = tuple(sorted(ALLOWED_ITA_HOSTS)),
    leeway_seconds: float = 0.0,
    now_secs: Optional[int] = None,
    jwks_fetch_fn: Optional[Callable[[str], Any]] = None,
) -> Dict[str, Any]:
    """Verify gateway and model ITA JWTs in a ``/attestation/ita-token`` payload."""
    if not isinstance(ita_payload, dict):
        return {"status": "unavailable", "verified": False, "reason": "missing ITA payload"}

    payload_jwks = ita_payload.get("jwks_url")
    if jwks_url and payload_jwks:
        try:
            caller_norm = validate_ita_jwks_url(jwks_url, allowed_hosts=allowed_jwks_hosts)
            payload_norm = validate_ita_jwks_url(str(payload_jwks), allowed_hosts=allowed_jwks_hosts)
        except ValueError as exc:
            return {"status": "failed", "verified": False, "reason": str(exc)}
        if caller_norm != payload_norm:
            return {
                "status": "failed",
                "verified": False,
                "reason": "payload jwks_url does not match caller-pinned jwks_url",
            }
        effective_jwks_url = caller_norm
    else:
        raw_url = jwks_url or (str(payload_jwks) if payload_jwks else DEFAULT_ITA_JWKS_URL)
        try:
            effective_jwks_url = validate_ita_jwks_url(raw_url, allowed_hosts=allowed_jwks_hosts)
        except ValueError as exc:
            return {"status": "failed", "verified": False, "reason": str(exc)}

    if expected_nonce is not None and ita_payload.get("nonce") is not None:
        payload_nonce = ita_payload.get("nonce")
        if not isinstance(payload_nonce, str) or not hmac.compare_digest(payload_nonce, expected_nonce):
            return {"status": "failed", "verified": False, "reason": "ITA payload nonce mismatch"}

    gw_token: Optional[str] = None
    for key in ("gateway_token", "ita_token", "token"):
        val = ita_payload.get(key)
        if isinstance(val, str) and val.strip():
            gw_token = val.strip()
            break
    if gw_token is None and isinstance(ita_payload.get("gateway"), dict):
        gw_obj = ita_payload["gateway"]
        for key in ("token", "ita_token"):
            val = gw_obj.get(key)
            if isinstance(val, str) and val.strip():
                gw_token = val.strip()
                break

    model_entries: List[tuple[Optional[str], str]] = []
    if "models" in ita_payload and ita_payload["models"] is not None:
        raw_models = ita_payload["models"]
        if not isinstance(raw_models, list):
            return {"status": "failed", "verified": False, "reason": "ITA payload models must be a list"}
        for idx, item in enumerate(raw_models):
            if not isinstance(item, dict) or not isinstance(item.get("token"), str) or not item["token"].strip():
                return {"status": "failed", "verified": False, "reason": f"ITA models[{idx}] missing valid token"}
            model_entries.append((item.get("model"), item["token"].strip()))

    if gw_token is None and not model_entries:
        return {"status": "unavailable", "verified": False, "reason": "no ITA tokens present in payload"}

    gw_pins = expected_measurements or {}
    model_pins = expected_model_measurements or {}

    gw_result: Optional[Dict[str, Any]] = None
    verified_count = 0
    all_ok = True
    any_unavailable = False

    if gw_token is not None:
        gw_result = verify_ita_jwt(
            gw_token,
            expected_policy_ids=expected_policy_ids,
            jwks_url=effective_jwks_url,
            expected_nonce=expected_nonce,
            expected_mr_td=gw_pins.get("mr_td"),
            expected_mr_config_id=gw_pins.get("mr_config_id"),
            expected_rt_mr3=gw_pins.get("rt_mr3"),
            accepted_tcb_statuses=accepted_tcb_statuses,
            require_policy_must_match=require_policy_must_match,
            allowed_algorithms=allowed_algorithms,
            allowed_issuers=allowed_issuers,
            allowed_jwks_hosts=allowed_jwks_hosts,
            leeway_seconds=leeway_seconds,
            now_secs=now_secs,
            jwks_fetch_fn=jwks_fetch_fn,
        )
        if gw_result.get("verified") is True:
            verified_count += 1
        else:
            all_ok = False
            if gw_result.get("status") == "unavailable":
                any_unavailable = True

    model_results: List[Dict[str, Any]] = []
    for model_name, m_tok in model_entries:
        m_res = verify_ita_jwt(
            m_tok,
            expected_policy_ids=expected_policy_ids,
            jwks_url=effective_jwks_url,
            expected_nonce=expected_nonce,
            expected_mr_td=model_pins.get("mr_td"),
            expected_mr_config_id=model_pins.get("mr_config_id"),
            expected_rt_mr3=model_pins.get("rt_mr3"),
            accepted_tcb_statuses=accepted_tcb_statuses,
            require_policy_must_match=require_policy_must_match,
            allowed_algorithms=allowed_algorithms,
            allowed_issuers=allowed_issuers,
            allowed_jwks_hosts=allowed_jwks_hosts,
            leeway_seconds=leeway_seconds,
            now_secs=now_secs,
            jwks_fetch_fn=jwks_fetch_fn,
        )
        model_results.append({"model": model_name, "result": m_res})
        if m_res.get("verified") is True:
            verified_count += 1
        else:
            all_ok = False
            if m_res.get("status") == "unavailable":
                any_unavailable = True

    status = "verified" if all_ok else ("unavailable" if any_unavailable and verified_count == 0 else "failed")
    return {
        "status": status,
        "verified": all_ok,
        "jwks_url": effective_jwks_url,
        "gateway": gw_result,
        "models": model_results,
        "verified_count": verified_count,
    }
