"""Cryptographic verifiers for resolved NEAR AI Gateway contracts."""
from __future__ import annotations

import sys as _sys

from .e2ee import (
    E2EETransport,
    E2EEUnavailableError,
    e2ee_sdk_version,
    is_e2ee_available,
    supports_e2ee_path,
)
from .gcp_confidential_space import verify_gcp_confidential_space_token
from .ita import validate_ita_jwks_url, verify_ita_jwt, verify_ita_response
from .nvidia import verify_chutes_gpu_evidence, verify_nvidia_gpu_evidence
from .ohttp import verify_compose_manager_actions
from .signatures import hash_exact_bytes, verify_response_signature
from .tdx import compute_mr_config_id, replay_rtmr3, verify_tdx_quote

# Ensure legacy `verifiers.*` imports resolve to the exact same module objects
# as `agy_bridge.attestation.verifiers.*` so mock.patch targets match.
for _sub in ("e2ee", "gcp_confidential_space", "ita", "nvidia", "ohttp", "signatures", "tdx"):
    _sys.modules.setdefault(f"verifiers.{_sub}", _sys.modules[f"{__name__}.{_sub}"])
_sys.modules.setdefault("verifiers", _sys.modules[__name__])

__all__ = [
    "E2EETransport",
    "E2EEUnavailableError",
    "compute_mr_config_id",
    "e2ee_sdk_version",
    "hash_exact_bytes",
    "is_e2ee_available",
    "replay_rtmr3",
    "supports_e2ee_path",
    "validate_ita_jwks_url",
    "verify_chutes_gpu_evidence",
    "verify_compose_manager_actions",
    "verify_gcp_confidential_space_token",
    "verify_ita_jwt",
    "verify_ita_response",
    "verify_nvidia_gpu_evidence",
    "verify_response_signature",
    "verify_tdx_quote",
]
