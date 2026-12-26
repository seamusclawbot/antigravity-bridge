"""Minimal immutable stdlib registry of built-in LLM provider descriptors.

Zero runtime dependencies (Python 3.10+ stdlib only). Single source of truth for
provider metadata shared by ``core/router.py``, ``core/ledger.py``, and
``peers/local.py``.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ProviderDescriptor:
    """Immutable metadata describing a built-in cloud or local provider."""

    provider_id: str
    display_name: str
    peer: str
    kind: str  # "cloud" | "local"
    default_url: str
    trusted_origin: tuple[str, str, int] | None
    api_key_env: str
    default_context: int
    discovery_mode: str  # "openai" | "ollama" | "catalog"
    force_strip_effort: bool
    tee_capable: bool
    pricing_source: str  # "catalog" | "free_local" | "unknown"
    connect_preset: bool
    description: str
    batch_api_base: str = ""
    batch_protocol: str = ""


PROVIDERS: dict[str, ProviderDescriptor] = {
    "nearai": ProviderDescriptor(
        provider_id="nearai",
        display_name="NEAR AI",
        peer="nearai",
        kind="cloud",
        default_url="https://cloud-api.near.ai/v1",
        trusted_origin=("https", "cloud-api.near.ai", 443),
        api_key_env="NEAR_AI_KEY",
        default_context=131072,
        discovery_mode="catalog",
        force_strip_effort=False,
        tee_capable=True,
        pricing_source="catalog",
        connect_preset=False,
        description="NEAR AI Cloud inference gateway (NEAR_AI_KEY)",
    ),
    "ollama": ProviderDescriptor(
        provider_id="ollama",
        display_name="Ollama",
        peer="local",
        kind="local",
        default_url="http://127.0.0.1:11434/v1",
        trusted_origin=None,
        api_key_env="",
        default_context=32768,
        discovery_mode="ollama",
        force_strip_effort=False,
        tee_capable=False,
        pricing_source="free_local",
        connect_preset=True,
        description="Local Ollama server (auto-discovers via /api/tags)",
    ),
    "mlx": ProviderDescriptor(
        provider_id="mlx",
        display_name="MLX",
        peer="local",
        kind="local",
        default_url="http://127.0.0.1:8080/v1",
        trusted_origin=None,
        api_key_env="",
        default_context=32768,
        discovery_mode="openai",
        force_strip_effort=False,
        tee_capable=False,
        pricing_source="free_local",
        connect_preset=True,
        description="Apple Silicon mlx_lm.server OpenAI-compatible endpoint",
    ),
    "lmstudio": ProviderDescriptor(
        provider_id="lmstudio",
        display_name="LM Studio",
        peer="local",
        kind="local",
        default_url="http://127.0.0.1:1234/v1",
        trusted_origin=None,
        api_key_env="",
        default_context=32768,
        discovery_mode="openai",
        force_strip_effort=False,
        tee_capable=False,
        pricing_source="free_local",
        connect_preset=True,
        description="LM Studio local OpenAI-compatible server",
    ),
    "llama-server": ProviderDescriptor(
        provider_id="llama-server",
        display_name="llama-server",
        peer="local",
        kind="local",
        default_url="http://127.0.0.1:8080/v1",
        trusted_origin=None,
        api_key_env="",
        default_context=4096,
        discovery_mode="openai",
        force_strip_effort=False,
        tee_capable=False,
        pricing_source="free_local",
        connect_preset=True,
        description="llama.cpp llama-server (local or LAN with --allow-lan, e.g. lobster)",
    ),
    "litert": ProviderDescriptor(
        provider_id="litert",
        display_name="LiteRT-LM",
        peer="local",
        kind="local",
        default_url="http://127.0.0.1:8090/v1",
        trusted_origin=None,
        api_key_env="",
        default_context=32768,
        discovery_mode="openai",
        force_strip_effort=False,
        tee_capable=False,
        pricing_source="free_local",
        connect_preset=True,
        description="Local LiteRT-LM (.litertlm / Gemma 4) OpenAI-compatible server",
    ),
    "openrouter": ProviderDescriptor(
        provider_id="openrouter",
        display_name="OpenRouter",
        peer="openrouter",
        kind="cloud",
        default_url="https://openrouter.ai/api/v1",
        trusted_origin=("https", "openrouter.ai", 443),
        api_key_env="OPENROUTER_API_KEY",
        default_context=131072,
        discovery_mode="openai",
        force_strip_effort=False,
        tee_capable=False,
        pricing_source="unknown",
        connect_preset=True,
        description="OpenRouter unified cloud gateway (OPENROUTER_API_KEY)",
    ),
    "openai": ProviderDescriptor(
        provider_id="openai",
        display_name="OpenAI",
        peer="openai",
        kind="cloud",
        default_url="https://api.openai.com/v1",
        trusted_origin=("https", "api.openai.com", 443),
        api_key_env="OPENAI_API_KEY",
        default_context=131072,
        discovery_mode="openai",
        force_strip_effort=False,
        tee_capable=False,
        pricing_source="unknown",
        connect_preset=True,
        description="OpenAI API platform (OPENAI_API_KEY)",
    ),
    "anthropic": ProviderDescriptor(
        provider_id="anthropic",
        display_name="Anthropic",
        peer="anthropic",
        kind="cloud",
        default_url="https://api.anthropic.com/v1",
        trusted_origin=("https", "api.anthropic.com", 443),
        api_key_env="ANTHROPIC_API_KEY",
        default_context=200000,
        discovery_mode="openai",
        force_strip_effort=True,
        tee_capable=False,
        pricing_source="unknown",
        connect_preset=True,
        description="Anthropic API / compatible gateway (ANTHROPIC_API_KEY)",
    ),
    "grok": ProviderDescriptor(
        provider_id="grok",
        display_name="Grok (xAI)",
        peer="grok",
        kind="cloud",
        default_url="https://api.x.ai/v1",
        trusted_origin=("https", "api.x.ai", 443),
        api_key_env="XAI_API_KEY",
        default_context=131072,
        discovery_mode="openai",
        force_strip_effort=False,
        tee_capable=False,
        pricing_source="unknown",
        connect_preset=True,
        description="Grok / xAI API platform (XAI_API_KEY, non-TEE)",
    ),
    "gemini": ProviderDescriptor(
        provider_id="gemini",
        display_name="Google Gemini",
        peer="gemini",
        kind="cloud",
        default_url="https://generativelanguage.googleapis.com/v1beta/openai",
        trusted_origin=("https", "generativelanguage.googleapis.com", 443),
        api_key_env="GEMINI_API_KEY",
        default_context=1048576,
        discovery_mode="openai",
        force_strip_effort=False,
        tee_capable=False,
        pricing_source="unknown",
        connect_preset=True,
        description="Google AI / Gemini OpenAI-compatible API (GEMINI_API_KEY, non-TEE)",
        batch_api_base="https://generativelanguage.googleapis.com/v1beta",
        batch_protocol="gemini",
    ),
    "nim": ProviderDescriptor(
        provider_id="nim",
        display_name="NVIDIA NIM (Prototyping)",
        peer="nim",
        kind="cloud",
        default_url="https://integrate.api.nvidia.com/v1",
        trusted_origin=("https", "integrate.api.nvidia.com", 443),
        api_key_env="NVIDIA_API_KEY",
        default_context=131072,
        discovery_mode="openai",
        force_strip_effort=False,
        tee_capable=False,
        pricing_source="unknown",
        connect_preset=True,
        description="NVIDIA NIM prototyping API (NVIDIA_API_KEY, non-TEE, ~40 RPM, unknown trial pricing)",
    ),
}


def get_provider(provider_id: str) -> ProviderDescriptor | None:
    """Return the descriptor for ``provider_id`` (case-insensitive), or ``None``."""
    if not isinstance(provider_id, str):
        return None
    return PROVIDERS.get(provider_id.strip().lower())


def connect_presets() -> dict[str, dict[str, object]]:
    """Return ``PROVIDER_PRESETS`` mapping for providers exposed via ``connect``."""
    return {
        pid: {
            "default_url": p.default_url,
            "api_key_env": p.api_key_env,
            "default_context": p.default_context,
            "peer": p.peer,
            "discovery": p.discovery_mode,
            "force_strip_effort": p.force_strip_effort,
            "description": p.description,
        }
        for pid, p in PROVIDERS.items()
        if p.connect_preset
    }


def trusted_cloud_origins() -> dict[str, tuple[tuple[str, str, int], str, str]]:
    """Return ``(origin, api_key_env, default_url)`` bindings for non-NEAR AI cloud presets."""
    return {
        pid: (p.trusted_origin, p.api_key_env, p.default_url)
        for pid, p in PROVIDERS.items()
        if pid != "nearai"
        and p.kind == "cloud"
        and p.trusted_origin is not None
        and bool(p.api_key_env)
    }


def known_peers() -> tuple[str, ...]:
    """Return unique ledger peer bucket names derived from ``PROVIDERS``."""
    seen: list[str] = []
    for p in PROVIDERS.values():
        if p.peer not in seen:
            seen.append(p.peer)
    return tuple(seen)


def batch_capable_providers() -> dict[str, ProviderDescriptor]:
    """Return built-in providers exposing asynchronous batch API metadata."""
    return {
        pid: p
        for pid, p in PROVIDERS.items()
        if bool(p.batch_protocol and p.batch_api_base)
    }
