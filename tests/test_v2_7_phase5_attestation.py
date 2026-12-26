"""Tests for v2.7.1 Track 5 (`B-04`): GCP Confidential Space H100 & ITA verifiers.

Stdlib-only tests run unconditionally without ``[verifiers]`` installed.
Cryptographic JWT tests are guarded by ``_HAS_JWT_CRYPTO`` so CI Step 1
(stdlib-only) passes cleanly while verifier runs execute the full matrix.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import time
import unittest
import urllib.parse
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10 stdlib lacks tomllib
    tomllib = None  # type: ignore[assignment]

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from agy_bridge.attestation import evidence, verifiers
from agy_bridge.attestation.verifiers import (
    gcp_confidential_space as gcp_cs,
    ita as ita_mod,
)
from agy_bridge.cli import main as cli_main
from agy_bridge.peers import nearai as nearai_peer

try:
    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa

    _HAS_JWT_CRYPTO = True
except ImportError:
    jwt = None  # type: ignore[assignment]
    rsa = None  # type: ignore[assignment]
    _HAS_JWT_CRYPTO = False

_SYNTH_DIGEST = "sha256:" + ("a1" * 32)
_OTHER_DIGEST = "sha256:" + ("b2" * 32)
_MR_TD = "11" * 48
_MR_CONFIG = "22" * 48
_RT_MR3 = "33" * 48
_OTHER_MR = "99" * 48
_POL_1 = "11111111-1111-1111-1111-111111111111"
_POL_2 = "22222222-2222-2222-2222-222222222222"


def _make_rsa_key_and_jwks(kid: str = "test-kid-1", key_size: int = 2048):
    priv = rsa.generate_private_key(public_exponent=65537, key_size=key_size)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(priv.public_key()))
    jwk["kid"] = kid
    jwk["use"] = "sig"
    return priv, {"keys": [jwk]}


def _build_gcp_claims(now: int, **overrides):
    claims = {
        "iss": gcp_cs.DEFAULT_GCP_CS_ISSUER,
        "aud": "https://service.example.test",
        "iat": now - 10,
        "nbf": now - 10,
        "exp": now + 300,
        "jti": "jti-synth-001",
        "eat_nonce": "nonce-synth-001",
        "hwmodel": "GCP_INTEL_TDX",
        "dbgstat": "disabled-since-boot",
        "secboot": True,
        "swname": "CONFIDENTIAL_SPACE",
        "google_service_accounts": ["workload@example-proj.iam.gserviceaccount.com"],
        "submods": {
            "container": {
                "image_digest": _SYNTH_DIGEST,
                "image_reference": "us-docker.pkg.dev/example-proj/repo/vllm@latest",
            },
            "nvidia_gpu": {
                "cc_mode": "ON",
                "gpus": [{"hwmodel": "GCP_NVIDIA_H100"}],
            },
        },
    }
    for key, val in overrides.items():
        if val is _DELETE:
            claims.pop(key, None)
        else:
            claims[key] = val
    return claims


def _build_ita_claims(now: int, issuer: str = "https://portal.trustauthority.intel.com", **overrides):
    claims = {
        "iss": issuer,
        "iat": now - 10,
        "nbf": now - 10,
        "exp": now + 300,
        "eat_nonce": "aa" * 32,
        "tdx_is_debuggable": False,
        "dbgstat": "disabled",
        "attester_tcb_status": "UpToDate",
        "policy_ids_matched": [_POL_1],
        "policy_ids_unmatched": [],
        "tdx_mrtd": _MR_TD,
        "tdx_mrconfigid": _MR_CONFIG,
        "tdx_rtmr3": _RT_MR3,
    }
    for key, val in overrides.items():
        if val is _DELETE:
            claims.pop(key, None)
        else:
            claims[key] = val
    return claims


_DELETE = object()


def _tamper_jwt_signature(token: str) -> str:
    header, payload, sig = token.split(".")
    pad = "=" * (-len(sig) % 4)
    raw = bytearray(base64.urlsafe_b64decode(sig + pad))
    raw[0] ^= 0xFF
    bad_sig = base64.urlsafe_b64encode(bytes(raw)).rstrip(b"=").decode("ascii")
    return f"{header}.{payload}.{bad_sig}"


class _FakeResp:
    def __init__(self, body: bytes, status: int = 200):
        self._buf = io.BytesIO(body)
        self.status = status

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None


class TestStdlibIsolationAndValidation(unittest.TestCase):
    def test_pyproject_keeps_zero_core_dependencies(self) -> None:
        raw = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        if tomllib is not None:
            parsed = tomllib.loads(raw)
            deps = parsed["project"]["dependencies"]
            self.assertEqual(deps, [])
            extras = parsed["project"]["optional-dependencies"]
            self.assertIn("verifiers", extras)
            self.assertIn("PyJWT>=2.8.0", extras["verifiers"])
        else:
            match = re.search(r"(?m)^dependencies\s*=\s*\[(.*?)\]", raw, re.DOTALL)
            self.assertIsNotNone(match)
            self.assertEqual(match.group(1).strip(), "")

    def test_exports_and_legacy_shims_share_module_objects(self) -> None:
        import verifiers.gcp_confidential_space as shim_gcp
        import verifiers.ita as shim_ita

        self.assertIs(shim_gcp, gcp_cs)
        self.assertIs(shim_ita, ita_mod)
        for name in (
            "verify_gcp_confidential_space_token",
            "verify_ita_jwt",
            "verify_ita_response",
            "validate_ita_jwks_url",
        ):
            self.assertIn(name, verifiers.__all__)
            self.assertTrue(callable(getattr(verifiers, name)))

    def test_unavailable_when_pyjwt_missing(self) -> None:
        with mock.patch.dict(sys.modules, {"jwt": None}):
            res_gcp = gcp_cs.verify_gcp_confidential_space_token(
                "a.b.c",
                expected_audience="https://aud.example.test",
                expected_nonce="n1",
                expected_image_digest=_SYNTH_DIGEST,
            )
            self.assertEqual(res_gcp["status"], "unavailable")
            self.assertFalse(res_gcp["verified"])

            res_ita = ita_mod.verify_ita_jwt(
                "a.b.c",
                expected_policy_ids=[_POL_1],
            )
            self.assertEqual(res_ita["status"], "unavailable")
            self.assertFalse(res_ita["verified"])

    def test_gcp_stdlib_fail_closed_inputs(self) -> None:
        # Missing/empty/oversized token
        self.assertEqual(
            gcp_cs.verify_gcp_confidential_space_token(
                "", expected_audience="a", expected_nonce="n", expected_image_digest=_SYNTH_DIGEST
            )["status"],
            "unavailable",
        )
        self.assertEqual(
            gcp_cs.verify_gcp_confidential_space_token(
                "x" * (gcp_cs.MAX_GCP_TOKEN_BYTES + 1),
                expected_audience="a",
                expected_nonce="n",
                expected_image_digest=_SYNTH_DIGEST,
            )["status"],
            "failed",
        )
        # Missing audience / nonce / invalid digest
        self.assertEqual(
            gcp_cs.verify_gcp_confidential_space_token(
                "a.b.c", expected_audience="", expected_nonce="n", expected_image_digest=_SYNTH_DIGEST
            )["status"],
            "failed",
        )
        self.assertEqual(
            gcp_cs.verify_gcp_confidential_space_token(
                "a.b.c", expected_audience="a", expected_nonce="", expected_image_digest=_SYNTH_DIGEST
            )["status"],
            "failed",
        )
        self.assertEqual(
            gcp_cs.verify_gcp_confidential_space_token(
                "a.b.c", expected_audience="a", expected_nonce="n", expected_image_digest="sha256:bad"
            )["status"],
            "failed",
        )
        # Disallowed algorithms, bad leeway, untrusted/non-HTTPS JWKS
        for bad_kwargs in (
            {"allowed_algorithms": ("none", "HS256")},
            {"leeway_seconds": -1.0},
            {"leeway_seconds": 61.0},
            {"leeway_seconds": True},
            {"jwks_url": "http://www.googleapis.com/service_accounts/v1/metadata/jwk/x"},
            {"jwks_url": "https://evil.example.test/jwks"},
            {"jwks_url": "https://user:pass@www.googleapis.com/jwks"},
        ):
            res = gcp_cs.verify_gcp_confidential_space_token(
                "a.b.c",
                expected_audience="a",
                expected_nonce="n",
                expected_image_digest=_SYNTH_DIGEST,
                **bad_kwargs,
            )
            self.assertEqual(res["status"], "failed", f"expected failure for {bad_kwargs}")
            self.assertFalse(res["verified"])

    def test_ita_stdlib_fail_closed_inputs(self) -> None:
        self.assertEqual(
            ita_mod.verify_ita_jwt("", expected_policy_ids=[_POL_1])["status"],
            "unavailable",
        )
        self.assertEqual(
            ita_mod.verify_ita_jwt(
                "x" * (ita_mod.MAX_ITA_TOKEN_BYTES + 1), expected_policy_ids=[_POL_1]
            )["status"],
            "failed",
        )
        # Empty or > 10 policy_ids
        self.assertEqual(ita_mod.verify_ita_jwt("a.b.c", expected_policy_ids=[])["status"], "failed")
        self.assertEqual(
            ita_mod.verify_ita_jwt(
                "a.b.c", expected_policy_ids=[f"p-{i}" for i in range(11)]
            )["status"],
            "failed",
        )
        # Disallowed algorithms & leeway
        self.assertEqual(
            ita_mod.verify_ita_jwt("a.b.c", expected_policy_ids=[_POL_1], allowed_algorithms=("none", "HS256"))["status"],
            "failed",
        )
        self.assertEqual(
            ita_mod.verify_ita_jwt("a.b.c", expected_policy_ids=[_POL_1], leeway_seconds=99)["status"],
            "failed",
        )
        # Strict ITA JWKS URL checks
        for bad_url in (
            "http://portal.trustauthority.intel.com/certs",
            "https://evil.example.test/certs",
            "https://portal.trustauthority.intel.com/other",
            "https://portal.trustauthority.intel.com/certs?x=1",
            "https://u@portal.trustauthority.intel.com/certs",
        ):
            with self.assertRaises(ValueError):
                ita_mod.validate_ita_jwks_url(bad_url)
        self.assertEqual(
            ita_mod.validate_ita_jwks_url("https://portal.eu.trustauthority.intel.com/certs"),
            "https://portal.eu.trustauthority.intel.com/certs",
        )


class TestCLISurfaceAndGuards(unittest.TestCase):
    def test_help_and_missing_subcommand_exit_zero(self) -> None:
        buf = StringIO()
        with redirect_stdout(buf):
            rc = cli_main.main(["attest"])
        self.assertEqual(rc, 0)
        self.assertIn("gcp-cs", buf.getvalue())
        self.assertIn("ita", buf.getvalue())

    def test_pins_and_ita_require_verify_crypto(self) -> None:
        with mock.patch.object(nearai_peer, "load_config", return_value={"gateway_url": "https://example.test"}):
            # attest-evidence without --verify-crypto
            err_buf = StringIO()
            with redirect_stderr(err_buf):
                rc = cli_main.main(["attest-evidence", "--pin-mr-td", _MR_TD])
            self.assertEqual(rc, 1)
            self.assertIn("--verify-crypto", err_buf.getvalue())

            # attest-route-check without --verify-crypto
            err_buf = StringIO()
            with redirect_stderr(err_buf):
                rc = cli_main.main(["attest-route-check", "--ita-policy-id", _POL_1])
            self.assertEqual(rc, 1)
            self.assertIn("--verify-crypto", err_buf.getvalue())

            # verify-chat with --no-verify-crypto + pin
            with mock.patch.object(nearai_peer, "resolve_api_key", return_value="sk-fake-example.invalid"):
                err_buf = StringIO()
                with redirect_stderr(err_buf):
                    rc = cli_main.main(["verify-chat", "m1", "--no-verify-crypto", "--pin-mr-td", _MR_TD])
                self.assertEqual(rc, 1)
                self.assertIn("--no-verify-crypto", err_buf.getvalue())

            # Malformed hex pin
            err_buf = StringIO()
            with redirect_stderr(err_buf):
                rc = cli_main.main(["attest-evidence", "--verify-crypto", "--pin-mr-td", "deadbeef"])
            self.assertEqual(rc, 1)
            self.assertIn("96 hex chars", err_buf.getvalue())

    def test_attest_evidence_forwards_pins_and_ita_preserves_overall_unverified(self) -> None:
        fake_res = {
            "label": "evidence",
            "status": "unverified",
            "errors": [],
            "validation": {"valid": True, "checks": {"request_nonce": True, "report_data": True, "tls_fingerprint": True}},
            "ita_verification": {"status": "verified", "verified": True},
            "gateway_quote_verification": {"status": "verified", "verified": True, "measurements_pinned": True},
            "verification_summary": {
                "request_binding": "consistent",
                "tls_binding": "pinned",
                "ohttp_signature": "verified",
                "ita_tokens": "verified",
                "gateway_quote": "verified",
                "model_execution": "unverified",
                "overall": "unverified",
                "measurements_pinned": True,
            },
        }
        out_buf = StringIO()
        with mock.patch.object(nearai_peer, "load_config", return_value={"gateway_url": "https://example.test"}), \
             mock.patch.object(nearai_peer, "collect_evidence", return_value=fake_res) as mock_collect, \
             redirect_stdout(out_buf):
            rc = cli_main.main([
                "attest-evidence",
                "Qwen/Qwen3.8-27B",
                "--verify-crypto",
                "--pin-mr-td", "0x" + _MR_TD.upper(),
                "--pin-model-rt-mr3", _RT_MR3,
                "--ita-policy-id", _POL_1,
                "--ita-jwks-url", "https://portal.eu.trustauthority.intel.com/certs",
                "--pccs-url", "https://pccs.example.test",
                "--json",
            ])
        self.assertEqual(rc, 0)
        kw = mock_collect.call_args.kwargs
        self.assertEqual(kw["expected_measurements"], {"mr_td": _MR_TD})
        self.assertEqual(kw["expected_model_measurements"], {"rt_mr3": _RT_MR3})
        self.assertEqual(kw["ita_policy_ids"], [_POL_1])
        self.assertEqual(kw["ita_jwks_url"], "https://portal.eu.trustauthority.intel.com/certs")
        self.assertEqual(kw["pccs_url"], "https://pccs.example.test")
        parsed = json.loads(out_buf.getvalue())
        self.assertEqual(parsed["verification_summary"]["overall"], "unverified")

    def test_token_file_rejects_symlink_and_oversized(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            real_file = Path(tmp) / "tok.jwt"
            real_file.write_text("a.b.c", encoding="utf-8")
            link_path = Path(tmp) / "link.jwt"
            link_path.symlink_to(real_file)

            with self.assertRaisesRegex(ValueError, "symlink"):
                nearai_peer._read_token_input(str(link_path), False)

            big_file = Path(tmp) / "big.jwt"
            big_file.write_bytes(b"a" * (nearai_peer._MAX_ATTEST_TOKEN_BYTES + 1))
            with self.assertRaisesRegex(ValueError, "limit"):
                nearai_peer._read_token_input(str(big_file), False)

            with self.assertRaisesRegex(ValueError, "exactly one"):
                nearai_peer._read_token_input(str(real_file), True)
            with self.assertRaisesRegex(ValueError, "exactly one"):
                nearai_peer._read_token_input(None, False)

    def test_evaluate_attestation_route_requires_ita_when_policies_pinned(self) -> None:
        fake = {
            "label": "evidence",
            "errors": [],
            "freshness": {"fresh": True},
            "verification_summary": {
                "request_binding": "consistent",
                "tls_binding": "pinned",
                "ohttp_signature": "verified",
                "gateway_quote": "verified",
                "model_execution": "verified",
                "ita_tokens": "failed",
                "overall": "unverified",
            },
        }
        with mock.patch.object(nearai_peer, "collect_evidence", return_value=fake):
            out = nearai_peer._evaluate_attestation_route(
                gateway="https://example.test",
                model="m1",
                verify_crypto=True,
                ita_policy_ids=[_POL_1],
            )
        self.assertEqual(out["status"], "fail_closed")
        self.assertIn("ita_tokens", out["required"])
        self.assertIn("ita_tokens", out["failed"])


@unittest.skipUnless(_HAS_JWT_CRYPTO, "optional PyJWT/cryptography verifier deps not installed")
class TestGCPConfidentialSpaceCryptoMatrix(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.priv, cls.jwks = _make_rsa_key_and_jwks("gcp-k1", 2048)
        cls.other_priv, _ = _make_rsa_key_and_jwks("gcp-k2", 2048)
        cls.now = int(time.time())

    def _sign(self, claims, *, priv=None, alg="RS256", kid="gcp-k1"):
        headers = {} if kid is None else {"kid": kid}
        return jwt.encode(claims, priv or self.priv, algorithm=alg, headers=headers)

    def _verify(self, token, **overrides):
        kwargs = dict(
            expected_audience="https://service.example.test",
            expected_nonce="nonce-synth-001",
            expected_image_digest=_SYNTH_DIGEST,
            now_secs=self.now,
            jwks_fetch_fn=lambda _u: self.jwks,
        )
        kwargs.update(overrides)
        return gcp_cs.verify_gcp_confidential_space_token(token, **kwargs)

    def test_positive_h100_tdx_sev_snp_and_list_nonce(self) -> None:
        for hw in ("GCP_INTEL_TDX", "GCP_AMD_SEV", "GCP_AMD_SEV_SNP"):
            tok = self._sign(_build_gcp_claims(self.now, hwmodel=hw))
            res = self._verify(tok)
            self.assertTrue(res["verified"], res)
            self.assertEqual(res["status"], "verified")
            self.assertEqual(res["hwmodel"], hw)
            self.assertEqual(res["gpu_cc_mode"], "ON")
            self.assertEqual(res["gpu_hwmodels"], ["GCP_NVIDIA_H100"])
            self.assertEqual(res["verification_scope"], "workload_identity_and_tee_state")
            self.assertFalse(res["inference_receipt_verified"])

        # List eat_nonce containing expected nonce
        tok_list = self._sign(_build_gcp_claims(self.now, eat_nonce=["other", "nonce-synth-001"]))
        self.assertTrue(self._verify(tok_list)["verified"])

        # CPU-only opt-out
        cpu_claims = _build_gcp_claims(self.now)
        cpu_claims["submods"].pop("nvidia_gpu")
        res_cpu = self._verify(self._sign(cpu_claims), require_gpu=False)
        self.assertTrue(res_cpu["verified"])
        self.assertEqual(res_cpu["gpu_count"], 0)

        # Optional image_reference & service_account positive check
        res_extra = self._verify(
            self._sign(_build_gcp_claims(self.now)),
            expected_image_reference="us-docker.pkg.dev/example-proj/repo/vllm@latest",
            expected_service_accounts=["workload@example-proj.iam.gserviceaccount.com"],
        )
        self.assertTrue(res_extra["verified"])

    def test_negative_matrix_fails_closed(self) -> None:
        valid_tok = self._sign(_build_gcp_claims(self.now))

        cases = [
            ("tampered_sig", _tamper_jwt_signature(valid_tok), {}),
            ("wrong_key", self._sign(_build_gcp_claims(self.now), priv=self.other_priv), {}),
            ("missing_kid", self._sign(_build_gcp_claims(self.now), kid=None), {}),
            ("unknown_kid", self._sign(_build_gcp_claims(self.now), kid="unknown-kid"), {}),
            ("alg_rs384", self._sign(_build_gcp_claims(self.now), alg="RS384"), {}),
            ("expired_exp", self._sign(_build_gcp_claims(self.now, exp=self.now - 1)), {}),
            ("future_nbf", self._sign(_build_gcp_claims(self.now, nbf=self.now + 10)), {}),
            ("wrong_iss", self._sign(_build_gcp_claims(self.now, iss="https://evil.example.test")), {}),
            ("wrong_aud", self._sign(_build_gcp_claims(self.now, aud="https://other.example.test")), {}),
            ("missing_nonce", self._sign(_build_gcp_claims(self.now, eat_nonce=_DELETE)), {}),
            ("mismatch_nonce_str", self._sign(_build_gcp_claims(self.now, eat_nonce="wrong")), {}),
            ("mismatch_nonce_list", self._sign(_build_gcp_claims(self.now, eat_nonce=["a", "b"])), {}),
            ("non_str_nonce_list", self._sign(_build_gcp_claims(self.now, eat_nonce=["nonce-synth-001", 123])), {}),
            ("dbgstat_enabled", self._sign(_build_gcp_claims(self.now, dbgstat="enabled")), {}),
            ("dbgstat_disabled_not_boot", self._sign(_build_gcp_claims(self.now, dbgstat="disabled")), {}),
            ("dbgstat_missing", self._sign(_build_gcp_claims(self.now, dbgstat=_DELETE)), {}),
            ("unsupported_hwmodel", self._sign(_build_gcp_claims(self.now, hwmodel="GCP_SHIELDED_VM")), {}),
            ("secboot_false", self._sign(_build_gcp_claims(self.now, secboot=False)), {}),
            ("wrong_swname", self._sign(_build_gcp_claims(self.now, swname="DEBUG")), {}),
            ("untrusted_jwks_host", valid_tok, {"jwks_url": "https://evil.example.test/jwks"}),
            ("image_ref_mismatch", valid_tok, {"expected_image_reference": "wrong/ref"}),
            ("sa_mismatch", valid_tok, {"expected_service_accounts": ["other@example.test"]}),
        ]

        # Image digest & GPU submodule negative cases
        for label, mut in (
            ("missing_submods", lambda c: c.pop("submods")),
            ("missing_container", lambda c: c["submods"].pop("container")),
            ("wrong_image_digest", lambda c: c["submods"]["container"].update({"image_digest": _OTHER_DIGEST})),
            ("missing_nvidia_gpu", lambda c: c["submods"].pop("nvidia_gpu")),
            ("gpu_cc_mode_off", lambda c: c["submods"]["nvidia_gpu"].update({"cc_mode": "OFF"})),
            ("gpu_cc_mode_devtools", lambda c: c["submods"]["nvidia_gpu"].update({"cc_mode": "DEVTOOLS"})),
            ("gpu_empty_list", lambda c: c["submods"]["nvidia_gpu"].update({"gpus": []})),
            ("gpu_wrong_hwmodel", lambda c: c["submods"]["nvidia_gpu"].update({"gpus": [{"hwmodel": "GCP_NVIDIA_L4"}]})),
            (
                "gpu_mixed_hwmodels",
                lambda c: c["submods"]["nvidia_gpu"].update(
                    {"gpus": [{"hwmodel": "GCP_NVIDIA_H100"}, {"hwmodel": "GCP_NVIDIA_L4"}]}
                ),
            ),
        ):
            cl = _build_gcp_claims(self.now)
            mut(cl)
            cases.append((label, self._sign(cl), {}))

        # alg=none unsigned token
        none_hdr = base64.urlsafe_b64encode(b'{"alg":"none","typ":"JWT","kid":"gcp-k1"}').rstrip(b"=").decode()
        none_pay = base64.urlsafe_b64encode(json.dumps(_build_gcp_claims(self.now)).encode()).rstrip(b"=").decode()
        cases.append(("alg_none", f"{none_hdr}.{none_pay}.", {}))

        # HS256 token
        hs_tok = jwt.encode(_build_gcp_claims(self.now), "k" * 32, algorithm="HS256", headers={"kid": "gcp-k1"})
        cases.append(("alg_hs256", hs_tok, {}))

        for name, tok, kw in cases:
            with self.subTest(case=name):
                res = self._verify(tok, **kw)
                self.assertFalse(res["verified"], f"{name} unexpectedly verified: {res}")
                self.assertEqual(res["status"], "failed", f"{name} returned {res}")

    def test_cli_gcp_cs_end_to_end(self) -> None:
        tok = self._sign(_build_gcp_claims(self.now))
        bad_tok = _tamper_jwt_signature(tok)
        with tempfile.TemporaryDirectory() as tmp:
            good_path = Path(tmp) / "good.jwt"
            bad_path = Path(tmp) / "bad.jwt"
            good_path.write_text(tok, encoding="utf-8")
            bad_path.write_text(bad_tok, encoding="utf-8")

            with mock.patch.object(gcp_cs, "_default_get_json", return_value=self.jwks):
                out = StringIO()
                with redirect_stdout(out):
                    rc = cli_main.main([
                        "attest", "gcp-cs",
                        "--token-file", str(good_path),
                        "--audience", "https://service.example.test",
                        "--nonce", "nonce-synth-001",
                        "--image-digest", _SYNTH_DIGEST,
                        "--json",
                    ])
                self.assertEqual(rc, 0, out.getvalue())
                parsed = json.loads(out.getvalue())
                self.assertTrue(parsed["verified"])
                self.assertFalse(parsed["inference_receipt_verified"])

                out_bad = StringIO()
                with redirect_stdout(out_bad):
                    rc_bad = cli_main.main([
                        "attest", "gcp-cs",
                        "--token-file", str(bad_path),
                        "--audience", "https://service.example.test",
                        "--nonce", "nonce-synth-001",
                        "--image-digest", _SYNTH_DIGEST,
                        "--json",
                    ])
                self.assertEqual(rc_bad, 1)


@unittest.skipUnless(_HAS_JWT_CRYPTO, "optional PyJWT/cryptography verifier deps not installed")
class TestITACallerPinnedCryptoMatrix(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.priv, cls.jwks = _make_rsa_key_and_jwks("ita-k1", 2048)
        cls.other_priv, _ = _make_rsa_key_and_jwks("ita-k2", 2048)
        cls.now = int(time.time())

    def _sign(self, claims, *, priv=None, alg="PS384", kid="ita-k1", jku=None):
        headers = {}
        if kid is not None:
            headers["kid"] = kid
        if jku is not None:
            headers["jku"] = jku
        return jwt.encode(claims, priv or self.priv, algorithm=alg, headers=headers)

    def _verify(self, token, **overrides):
        kwargs = dict(
            expected_policy_ids=[_POL_1],
            jwks_url="https://portal.trustauthority.intel.com/certs",
            now_secs=self.now,
            jwks_fetch_fn=lambda _u: self.jwks,
        )
        kwargs.update(overrides)
        return ita_mod.verify_ita_jwt(token, **kwargs)

    def test_positive_us_ps384_eu_rs256_nested_and_verifier_nonce(self) -> None:
        # US PS384 with flat claims & pinned measurements
        tok_us = self._sign(_build_ita_claims(self.now), alg="PS384")
        res_us = self._verify(
            tok_us,
            expected_nonce="aa" * 32,
            expected_mr_td=_MR_TD,
            expected_mr_config_id=_MR_CONFIG,
            expected_rt_mr3=_RT_MR3,
        )
        self.assertTrue(res_us["verified"], res_us)
        self.assertTrue(res_us["measurements_pinned"])
        self.assertEqual(res_us["alg"], "PS384")

        # EU RS256 with dict policy_ids_matched, nested tdx, and verifier_nonce.val
        eu_claims = _build_ita_claims(
            self.now,
            issuer="https://portal.eu.trustauthority.intel.com",
            eat_nonce=_DELETE,
            verifier_nonce={"val": "eu-nonce-1", "iat": "t", "signature": "s"},
            tdx_is_debuggable=_DELETE,
            dbgstat="disabled-since-boot",
            policy_ids_matched=[{"id": _POL_1}, {"id": _POL_2}],
            tdx_mrtd=_DELETE,
            tdx_mrconfigid=_DELETE,
            tdx_rtmr3=_DELETE,
            tdx={"mrtd": _MR_TD, "mrconfigid": _MR_CONFIG, "rtmr3": _RT_MR3},
        )
        tok_eu = self._sign(eu_claims, alg="RS256", jku="https://portal.eu.trustauthority.intel.com/certs")
        res_eu = self._verify(
            tok_eu,
            expected_policy_ids=[_POL_1, _POL_2],
            jwks_url="https://portal.eu.trustauthority.intel.com/certs",
            expected_nonce="eu-nonce-1",
            expected_mr_td=_MR_TD,
        )
        self.assertTrue(res_eu["verified"], res_eu)
        self.assertEqual(res_eu["alg"], "RS256")

    def test_negative_matrix_fails_closed(self) -> None:
        valid_tok = self._sign(_build_ita_claims(self.now))
        cases = [
            ("tampered_sig", _tamper_jwt_signature(valid_tok), {}),
            ("wrong_key", self._sign(_build_ita_claims(self.now), priv=self.other_priv), {}),
            ("unknown_kid", self._sign(_build_ita_claims(self.now), kid="unknown"), {}),
            ("cross_region_iss", valid_tok, {"jwks_url": "https://portal.eu.trustauthority.intel.com/certs"}),
            ("untrusted_jku", self._sign(_build_ita_claims(self.now), jku="https://evil.example.test/certs"), {}),
            ("mismatched_jku", self._sign(_build_ita_claims(self.now), jku="https://portal.eu.trustauthority.intel.com/certs"), {}),
            ("disallowed_alg_es256", valid_tok, {"allowed_algorithms": ("RS256",)}),
            ("expired_exp", self._sign(_build_ita_claims(self.now, exp=self.now - 1)), {}),
            ("future_nbf", self._sign(_build_ita_claims(self.now, nbf=self.now + 10)), {}),
            ("missing_pinned_policy", valid_tok, {"expected_policy_ids": [_POL_2]}),
            ("unmatched_non_empty", self._sign(_build_ita_claims(self.now, policy_ids_unmatched=[_POL_2])), {}),
            ("debuggable_true", self._sign(_build_ita_claims(self.now, tdx_is_debuggable=True)), {}),
            ("dbgstat_enabled", self._sign(_build_ita_claims(self.now, tdx_is_debuggable=False, dbgstat="enabled")), {}),
            ("missing_debug_claims", self._sign(_build_ita_claims(self.now, tdx_is_debuggable=_DELETE, dbgstat=_DELETE)), {}),
            ("bad_tcb_status", self._sign(_build_ita_claims(self.now, attester_tcb_status="Revoked")), {}),
            ("out_of_date_default_reject", self._sign(_build_ita_claims(self.now, attester_tcb_status="OutOfDate")), {}),
            ("mr_td_mismatch", valid_tok, {"expected_mr_td": _OTHER_MR}),
            ("mr_config_mismatch", valid_tok, {"expected_mr_config_id": _OTHER_MR}),
            ("rt_mr3_mismatch", valid_tok, {"expected_rt_mr3": _OTHER_MR}),
            ("nonce_mismatch", valid_tok, {"expected_nonce": "ff" * 32}),
            ("untrusted_jwks_host", valid_tok, {"jwks_url": "https://evil.example.test/certs"}),
            ("bad_jwks_path", valid_tok, {"jwks_url": "https://portal.trustauthority.intel.com/jwks"}),
        ]
        for name, tok, kw in cases:
            with self.subTest(case=name):
                res = self._verify(tok, **kw)
                self.assertFalse(res["verified"], f"{name} unexpectedly verified: {res}")
                self.assertEqual(res["status"], "failed", f"{name} returned {res}")

    def test_verify_ita_response_mixed_and_collect_evidence_overall_unverified(self) -> None:
        good_gw = self._sign(_build_ita_claims(self.now))
        bad_model = self._sign(_build_ita_claims(self.now, policy_ids_matched=[]))
        payload_mixed = {
            "jwks_url": "https://portal.trustauthority.intel.com/certs",
            "gateway_token": good_gw,
            "models": [{"model": "m1", "token": bad_model}],
        }
        mixed_res = ita_mod.verify_ita_response(
            payload_mixed,
            expected_policy_ids=[_POL_1],
            now_secs=self.now,
            jwks_fetch_fn=lambda _u: self.jwks,
        )
        self.assertFalse(mixed_res["verified"])
        self.assertEqual(mixed_res["status"], "failed")
        self.assertEqual(mixed_res["verified_count"], 1)

        # Full collect_evidence + verify_chat_completion integration: overall stays unverified
        address = "0x" + "12" * 20
        prefix = bytes.fromhex("12" * 20).ljust(32, b"\x00")
        chat_called = {"count": 0}

        def make_opener(ita_tok_factory):
            def opener(req, timeout=20):
                url = req.full_url
                if "/attestation/report" in url:
                    qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
                    nonce = qs["nonce"][0]
                    rd_hex = (prefix + bytes.fromhex(nonce)).hex()
                    return _FakeResp(json.dumps({
                        "request_nonce": nonce,
                        "gateway_attestation": {
                            "request_nonce": nonce,
                            "report_data": rd_hex,
                            "signing_address": address,
                            "signing_algo": "ecdsa",
                        },
                    }).encode("utf-8"))
                if "/attestation/pins" in url:
                    return _FakeResp(b"{}")
                if "/attestation/ita-token" in url:
                    qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
                    nonce = qs["nonce"][0]
                    return _FakeResp(json.dumps({
                        "jwks_url": "https://portal.trustauthority.intel.com/certs",
                        "nonce": nonce,
                        "gateway_token": ita_tok_factory(nonce),
                    }).encode("utf-8"))
                if url.endswith("/chat/completions"):
                    chat_called["count"] += 1
                    return _FakeResp(b'{"id":"chat-1"}')
                raise AssertionError(f"unexpected url: {url}")
            return opener

        # Positive collect_evidence -> ita_tokens=verified, overall=unverified
        good_ev = evidence.collect_evidence(
            "https://example.test/v1",
            model="m1",
            include_tls_fingerprint=False,
            verify_crypto=True,
            ita_policy_ids=[_POL_1],
            ita_jwks_fetch_fn=lambda _u: self.jwks,
            opener=make_opener(lambda n: self._sign(_build_ita_claims(int(time.time()), eat_nonce=n))),
        )
        self.assertEqual(good_ev["verification_summary"]["ita_tokens"], "verified")
        self.assertEqual(good_ev["verification_summary"]["overall"], "unverified")

        # Negative verify_chat_completion -> aborts BEFORE POSTing /chat/completions
        bad_vc = evidence.verify_chat_completion(
            "https://example.test/v1",
            "sk-fake-example.invalid",
            "m1",
            include_tls_fingerprint=False,
            verify_crypto=True,
            ita_policy_ids=[_POL_1],
            ita_jwks_fetch_fn=lambda _u: self.jwks,
            opener=make_opener(lambda n: self._sign(_build_ita_claims(int(time.time()), eat_nonce=n, policy_ids_matched=[]))),
        )
        self.assertEqual(chat_called["count"], 0)
        self.assertEqual(bad_vc["status"], "unverified")
        self.assertEqual(bad_vc["verification_summary"]["ita_tokens"], "failed")

    def test_cli_ita_end_to_end(self) -> None:
        tok = self._sign(_build_ita_claims(self.now))
        bad_tok = _tamper_jwt_signature(tok)
        with tempfile.TemporaryDirectory() as tmp:
            good_path = Path(tmp) / "good.jwt"
            bad_path = Path(tmp) / "bad.jwt"
            good_path.write_text(tok, encoding="utf-8")
            bad_path.write_text(bad_tok, encoding="utf-8")

            with mock.patch.object(ita_mod, "_default_get_json", return_value=self.jwks):
                out = StringIO()
                with redirect_stdout(out):
                    rc = cli_main.main([
                        "attest", "ita",
                        "--token-file", str(good_path),
                        "--policy-id", _POL_1,
                        "--pin-mr-td", _MR_TD,
                        "--json",
                    ])
                self.assertEqual(rc, 0, out.getvalue())
                parsed = json.loads(out.getvalue())
                self.assertTrue(parsed["verified"])
                self.assertIn("overall: unverified", parsed["overall_note"])

                out_bad = StringIO()
                with redirect_stdout(out_bad):
                    rc_bad = cli_main.main([
                        "attest", "ita",
                        "--token-file", str(bad_path),
                        "--policy-id", _POL_1,
                        "--json",
                    ])
                self.assertEqual(rc_bad, 1)


if __name__ == "__main__":
    unittest.main()
