"""Trust-tier classification and privacy / DLP policy scaffolding.

Phase V2.0 establishes the trust-tier primitives lifted from v1.3.2.
Phase V2.1 adds the deterministic local secret scanner and TEE privacy-filter
guardrail on top of this module.
"""
from __future__ import annotations

DLP_MODES = ("off", "warn", "redact", "block")
DEFAULT_DLP_MODE = "warn"


def provider_trust_class(model: dict) -> str:
    """Classify provider conservatively for incident-aware filtering."""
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
    return bool(model.get("attestable") and provider_trust_class(model) == "tee")
