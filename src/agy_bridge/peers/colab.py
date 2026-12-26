#!/usr/bin/env python3
"""colab_hf.py — Phase 10 Foundation: Peer-Plugin Contract & Dual Colab Bridge.

Stdlib-only (Python 3.10+) module managing the ``colab-hf`` peer plugin and dual
Google Colab GPU integration for Antigravity:

1. ``googlecolab/colab-mcp`` — local ``stdio`` MCP server registered atomically
   in ``~/.gemini/config/mcp_config.json`` via ``uvx`` (with ``.bak`` backup).
2. ``googlecolab/google-colab-cli`` — official CLI & Antigravity plugin
   detection, status reporting, and guided installation.
3. ``~/.gemini/config/plugins/colab-hf/`` — peer plugin following the shared
   Antigravity Peer-Plugin Contract (canonical tool frontmatter, strict
   TEE-vs-Colab privacy boundary, and compute-unit lifecycle hygiene).
"""

from __future__ import annotations

import contextlib
import hmac
import json
import math
import os
import re
import secrets
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Optional

from agy_bridge.core.config import VERSION

try:
    import fcntl as _fcntl
except ImportError:  # Windows
    _fcntl = None

COLAB_PLUGIN_NAME = "colab-hf"
COLAB_MCP_SERVER_KEY = "colab-mcp"
COLAB_MCP_GIT_URL = "git+https://github.com/googlecolab/colab-mcp"
COLAB_CLI_REPO_URL = "https://github.com/googlecolab/google-colab-cli"
COLAB_CLI_PIP_PKG = "google-colab-cli"
HF_HUB_BASE_URL = "https://huggingface.co"
HF_CONFIG_MAX_BYTES = 2 * 1024 * 1024  # 2 MiB cap for config.json
VALID_HF_SORTS = ("downloads", "likes", "trending", "lastModified")


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse HTTP redirects so HF_TOKEN bearer headers never leak cross-origin."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(
            req.full_url, code, f"Refusing HTTP {code} redirect to {newurl}", headers, fp
        )


_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirectHandler())

# Canonical Antigravity 2.x plugin tool names (never mix with read_file /
# write_file / edit_file aliases, which causes subagent startup collisions).
CANONICAL_PLUGIN_TOOLS = (
    "view_file",
    "write_to_file",
    "replace_file_content",
    "grep_search",
    "find_by_name",
    "list_dir",
    "run_command",
)

# Quantization formats ordered from highest fidelity to smallest footprint.
# bytes_per_param reflects empirical average storage (including GGUF block scales).
QUANT_FORMATS: tuple[dict[str, Any], ...] = (
    {
        "name": "FP16",
        "bits_per_weight": 16.0,
        "bytes_per_param": 2.00,
        "kind": "float",
        "quality_note": "Full half-precision baseline (lossless vs BF16/FP16 weights).",
    },
    {
        "name": "FP8",
        "bits_per_weight": 8.0,
        "bytes_per_param": 1.00,
        "kind": "fp8",
        "quality_note": "8-bit floating point; native on Ada/Hopper GPUs (L4/H100).",
    },
    {
        "name": "Q8_0",
        "bits_per_weight": 8.5,
        "bytes_per_param": 1.06,
        "kind": "gguf",
        "quality_note": "Near-lossless 8-bit quantization (~0.01 perplexity delta).",
    },
    {
        "name": "Q4_K_M",
        "bits_per_weight": 4.8,
        "bytes_per_param": 0.60,
        "kind": "gguf",
        "quality_note": "Sweet spot for quality vs size; great default for edge & local Mac.",
    },
    {
        "name": "Q3_K_S",
        "bits_per_weight": 3.5,
        "bytes_per_param": 0.44,
        "kind": "gguf",
        "quality_note": "Compact 3-bit; strongly benefits from llama.cpp imatrix calibration.",
    },
    {
        "name": "Q2_K",
        "bits_per_weight": 2.7,
        "bytes_per_param": 0.34,
        "kind": "gguf",
        "quality_note": "Ultra-compact 2-bit; noticeable quality drop without imatrix.",
    },
)

DEFAULT_APPLE_RAM_GB = 24.0
DEFAULT_CONTEXT_LENGTH = 4096

_HF_MODEL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9][A-Za-z0-9._-]*)?$")
_PARAM_HINT_RE = re.compile(r"(?:^|[^A-Za-z0-9])(\d+(?:\.\d+)?)\s*([BMbm])(?:$|[^A-Za-z0-9])")


def get_hardware_profiles(apple_ram_gb: float = DEFAULT_APPLE_RAM_GB) -> dict[str, dict[str, Any]]:
    """Return the ordered Hardware Profile Registry for Colab, Apple Silicon, and Edge."""
    if apple_ram_gb <= 0:
        raise ValueError("apple_ram_gb must be positive")
    apple_usable = round(apple_ram_gb * 0.70, 2)
    return {
        "colab-t4": {
            "id": "colab-t4",
            "label": "Colab NVIDIA T4",
            "category": "colab-gpu",
            "accelerator": "NVIDIA T4 (Turing SM75)",
            "total_memory_gb": 16.0,
            "usable_memory_gb": 14.5,
            "ideal_memory_gb": 13.0,
            "supports_fp8": False,
            "supports_bf16": False,
            "recommended_runtime": "transformers / vLLM (FP16 or 4-bit)",
            "notes": "Free/Pro Colab workhorse; FP16 native (no native BF16/FP8). Great for 0.5B-7B models.",
        },
        "colab-l4": {
            "id": "colab-l4",
            "label": "Colab NVIDIA L4",
            "category": "colab-gpu",
            "accelerator": "NVIDIA L4 (Ada SM89)",
            "total_memory_gb": 24.0,
            "usable_memory_gb": 22.0,
            "ideal_memory_gb": 20.0,
            "supports_fp8": True,
            "supports_bf16": True,
            "recommended_runtime": "vLLM / transformers (BF16, FP8, or 4-bit)",
            "notes": "Efficient Ada GPU with native BF16/FP8; ideal for 7B-14B models & LoRA fine-tuning.",
        },
        "colab-a100-40": {
            "id": "colab-a100-40",
            "label": "Colab NVIDIA A100 40GB",
            "category": "colab-gpu",
            "accelerator": "NVIDIA A100 40GB (Ampere SM80)",
            "total_memory_gb": 40.0,
            "usable_memory_gb": 37.0,
            "ideal_memory_gb": 34.0,
            "supports_fp8": False,
            "supports_bf16": True,
            "recommended_runtime": "vLLM / transformers (BF16 or 4-bit)",
            "notes": "High-bandwidth HBM2e; handles 14B-32B models and fast LoRA/distillation runs.",
        },
        "colab-a100-80": {
            "id": "colab-a100-80",
            "label": "Colab NVIDIA A100 80GB",
            "category": "colab-gpu",
            "accelerator": "NVIDIA A100 80GB (Ampere SM80)",
            "total_memory_gb": 80.0,
            "usable_memory_gb": 75.0,
            "ideal_memory_gb": 68.0,
            "supports_fp8": False,
            "supports_bf16": True,
            "recommended_runtime": "vLLM / transformers (BF16 or 4-bit)",
            "notes": "Large HBM2e pool; fits 32B in BF16 or 70B quantized models.",
        },
        "colab-h100": {
            "id": "colab-h100",
            "label": "Colab NVIDIA H100 80GB",
            "category": "colab-gpu",
            "accelerator": "NVIDIA H100 80GB (Hopper SM90)",
            "total_memory_gb": 80.0,
            "usable_memory_gb": 75.0,
            "ideal_memory_gb": 68.0,
            "supports_fp8": True,
            "supports_bf16": True,
            "recommended_runtime": "vLLM / transformers (BF16 or FP8)",
            "notes": "Top-tier Hopper GPU with native FP8 Transformer Engine; highest throughput.",
        },
        "apple-silicon": {
            "id": "apple-silicon",
            "label": f"Apple Silicon Mac ({apple_ram_gb:g} GB Unified)",
            "category": "local-mac",
            "accelerator": "Apple Silicon Unified Memory (Metal)",
            "total_memory_gb": float(apple_ram_gb),
            "usable_memory_gb": apple_usable,
            "ideal_memory_gb": round(apple_ram_gb * 0.60, 2),
            "supports_fp8": False,
            "supports_bf16": True,
            "recommended_runtime": "MLX (mlx-lm) or llama.cpp (Metal GGUF)",
            "notes": f"Reserves ~30% of {apple_ram_gb:g} GB unified RAM for macOS & apps (~{apple_usable:g} GB usable).",
        },
        "m90n-edge": {
            "id": "m90n-edge",
            "label": "8 GB CPU-only Edge Mini-PC (e.g., Lenovo M90n-1)",
            "category": "edge-cpu",
            "accelerator": "Quad-Core x86_64 CPU-only (fanless edge box)",
            "total_memory_gb": 8.0,
            "usable_memory_gb": 2.5,
            "ideal_memory_gb": 2.0,
            "supports_fp8": False,
            "supports_bf16": False,
            "recommended_runtime": "llama.cpp (GGUF Q4_K_M / Q3_K_S + imatrix)",
            "notes": "Conservative 2.0-2.5 GB LLM RAM cap so the host OS and co-located edge services never starve.",
        },
        "apple-ane": {
            "id": "apple-ane",
            "label": f"Apple Silicon ANE + Metal ({apple_ram_gb:g} GB Unified)",
            "category": "local-npu",
            "accelerator": "Apple Neural Engine + Metal (Unified Memory)",
            "total_memory_gb": float(apple_ram_gb),
            "usable_memory_gb": round(apple_ram_gb * 0.55, 2),
            "ideal_memory_gb": round(apple_ram_gb * 0.45, 2),
            "supports_fp8": False,
            "supports_bf16": True,
            "recommended_runtime": "LiteRT-LM (.litertlm) / MLX (Apple ANE + Metal)",
            "notes": f"Conservative ANE + Metal budget (~55% of {apple_ram_gb:g} GB unified RAM) for sustained offline inference.",
        },
        "nvidia-rtx-16": {
            "id": "nvidia-rtx-16",
            "label": "NVIDIA RTX 16 GB Local GPU",
            "category": "local-gpu",
            "accelerator": "NVIDIA RTX 16 GB (CUDA / TensorRT-RTX)",
            "total_memory_gb": 16.0,
            "usable_memory_gb": 14.0,
            "ideal_memory_gb": 12.5,
            "supports_fp8": True,
            "supports_bf16": True,
            "recommended_runtime": "TensorRT-RTX / LiteRT-LM / llama.cpp CUDA",
            "notes": "16 GB desktop/laptop RTX VRAM with native BF16/FP8 (Ada/Blackwell) and TensorRT-RTX acceleration.",
        },
        "intel-npu": {
            "id": "intel-npu",
            "label": "Intel Core Ultra OpenVINO NPU",
            "category": "local-npu",
            "accelerator": "Intel AI Boost NPU (OpenVINO)",
            "total_memory_gb": 16.0,
            "usable_memory_gb": 6.0,
            "ideal_memory_gb": 4.5,
            "supports_fp8": False,
            "supports_bf16": False,
            "recommended_runtime": "OpenVINO NPU / LiteRT-LM (.litertlm)",
            "notes": "Conservative NPU-allocated memory budget for quantized INT4/INT8 small models via OpenVINO or LiteRT-LM.",
        },
    }


def validate_hf_model_id(model_id: str) -> str:
    """Validate a Hugging Face repo ID (e.g., 'Qwen/Qwen2.5-1.5B-Instruct')."""
    cleaned = (model_id or "").strip()
    if not cleaned or ".." in cleaned or not _HF_MODEL_ID_RE.match(cleaned):
        raise ValueError(
            f"Invalid Hugging Face model ID '{model_id}'. Expected 'org/model' or 'model' "
            "using alphanumeric, '.', '_', or '-' characters."
        )
    return cleaned


def _is_trusted_hf_host(url: str) -> bool:
    parsed = urllib.parse.urlsplit(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    return parsed.scheme == "https" and (
        host == "huggingface.co" or host.endswith(".huggingface.co") or host.endswith(".hf.co")
    )


def _safe_nonneg_int(val: Any) -> int:
    if isinstance(val, bool) or val is None:
        return 0
    try:
        n = int(val)
        return n if n >= 0 else 0
    except (TypeError, ValueError):
        return 0


def fetch_hf_config(
    model_id: str,
    revision: str = "main",
    timeout: int = 15,
    hf_token: Optional[str] = None,
) -> dict[str, Any]:
    """Fetch config.json from Hugging Face Hub over HTTPS with strict size bounds."""
    repo_id = validate_hf_model_id(model_id)
    rev = (revision or "main").strip()
    if not rev or ".." in rev or "/" in rev or "\\" in rev:
        raise ValueError(f"Invalid revision '{revision}'")

    url = f"{HF_HUB_BASE_URL}/{repo_id}/resolve/{urllib.parse.quote(rev, safe='')}/config.json"
    headers = {
        "User-Agent": "nearai-antigravity-colab-hf/1.2",
        "Accept": "application/json",
    }
    token = hf_token or os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token.strip()}"

    current_url = url
    current_headers = dict(headers)
    raw = b""
    for _hop in range(4):
        req = urllib.request.Request(current_url, headers=current_headers, method="GET")
        try:
            with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as resp:
                raw = resp.read(HF_CONFIG_MAX_BYTES + 1)
                if len(raw) > HF_CONFIG_MAX_BYTES:
                    raise ValueError(f"config.json for {repo_id} exceeded {HF_CONFIG_MAX_BYTES} byte limit")
                break
        except urllib.error.HTTPError as exc:
            if exc.code in (301, 302, 303, 307, 308):
                loc = exc.headers.get("Location") if exc.headers else None
                if not loc:
                    raise RuntimeError(f"HTTP {exc.code} redirect without Location for '{repo_id}'") from exc
                next_url = urllib.parse.urljoin(current_url, loc)
                if not _is_trusted_hf_host(next_url):
                    raise RuntimeError(
                        f"Refused cross-origin redirect for '{repo_id}' to untrusted host"
                    ) from exc
                # Strip Authorization header whenever redirecting across hosts so HF_TOKEN never leaks.
                if urllib.parse.urlsplit(next_url).netloc.lower() != urllib.parse.urlsplit(current_url).netloc.lower():
                    current_headers.pop("Authorization", None)
                current_url = next_url
                continue
            if exc.code in (401, 403):
                raise RuntimeError(
                    f"HTTP {exc.code} fetching config.json for '{repo_id}'. "
                    "If this is a gated model, set HF_TOKEN or pass --config-file."
                ) from exc
            if exc.code == 404:
                raise RuntimeError(
                    f"Model '{repo_id}' config.json not found on Hugging Face Hub (HTTP 404)."
                ) from exc
            raise RuntimeError(f"HTTP {exc.code} fetching config.json for '{repo_id}'") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Network error fetching config.json for '{repo_id}': {exc.reason}") from exc
    else:
        raise RuntimeError(f"Too many redirects fetching config.json for '{repo_id}'")

    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError(f"Invalid UTF-8/JSON in config.json for '{repo_id}': {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in config.json for '{repo_id}'")
    return data


def _pos_int(val: Any) -> Optional[int]:
    if isinstance(val, bool):
        return None
    if isinstance(val, int) and val > 0:
        return val
    if isinstance(val, float) and val.is_integer() and val > 0:
        return int(val)
    return None


def _parse_param_hint_from_id(model_id: str) -> Optional[int]:
    """Fallback heuristic: extract parameter count like '1.5B' or '500M' from model ID."""
    m = _PARAM_HINT_RE.search(model_id)
    if not m:
        return None
    num = float(m.group(1))
    unit = m.group(2).upper()
    if unit == "B":
        return int(num * 1_000_000_000)
    if unit == "M":
        return int(num * 1_000_000)
    return None


def estimate_quick_gpu_hint(param_count: Optional[int]) -> str:
    """Map an inferred parameter count to a concise Colab GPU suggestion."""
    if param_count is None or param_count <= 0:
        return "Check fit"
    b = param_count / 1_000_000_000
    if b <= 7.5:
        return "T4 (16 GB)"
    if b <= 14.5:
        return "L4 (24 GB)"
    if b <= 32.5:
        return "A100-40"
    if b <= 72.0:
        return "A100-80"
    return "A100-80 (quant)"


def _format_compact_count(value: Any) -> str:
    if not isinstance(value, (int, float)) or value < 0:
        return "-"
    num = int(value)
    if num >= 1_000_000:
        return f"{num / 1_000_000:.1f}M"
    if num >= 1_000:
        return f"{num / 1_000:.1f}k"
    return str(num)


def search_hf_models(
    search: Optional[str] = None,
    author: Optional[str] = None,
    task: Optional[str] = "text-generation",
    sort: str = "downloads",
    limit: int = 15,
    open_only: bool = False,
    timeout: int = 20,
    hf_token: Optional[str] = None,
    base_url: str = HF_HUB_BASE_URL,
) -> list[dict[str, Any]]:
    """Query the public Hugging Face Hub /api/models catalog over HTTPS."""
    if sort not in VALID_HF_SORTS:
        raise ValueError(f"Unsupported --sort '{sort}'. Choose from: {', '.join(VALID_HF_SORTS)}")
    clamped_limit = max(1, min(int(limit), 50))
    fetch_limit = min(100, clamped_limit * 3) if open_only else clamped_limit

    api_sort = "trendingScore" if sort == "trending" else sort
    params: dict[str, Any] = {
        "sort": api_sort,
        "direction": -1,
        "limit": fetch_limit,
    }
    if search and search.strip():
        params["search"] = search.strip()
    if author and author.strip():
        params["author"] = author.strip()
    if task and task.strip():
        params["pipeline_tag"] = task.strip()

    base = base_url.rstrip("/")
    url = f"{base}/api/models?{urllib.parse.urlencode(params)}"
    headers = {
        "User-Agent": f"antigravity-bridge/{VERSION}",
        "Accept": "application/json",
    }
    token = hf_token or os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN")
    if token and urllib.parse.urlsplit(base).scheme == "https" and (urllib.parse.urlsplit(base).hostname or "").lower() == "huggingface.co":
        headers["Authorization"] = f"Bearer {token.strip()}"

    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as resp:
            raw = resp.read(HF_CONFIG_MAX_BYTES + 1)
            if len(raw) > HF_CONFIG_MAX_BYTES:
                raise ValueError(f"Hugging Face catalog response exceeded {HF_CONFIG_MAX_BYTES} byte limit")
            data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        if isinstance(exc, ValueError) and "byte limit" in str(exc):
            raise
        raise ValueError(f"Invalid UTF-8/JSON from Hugging Face /api/models: {exc}") from exc
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code} querying Hugging Face Hub catalog") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Network error querying Hugging Face Hub catalog: {exc.reason}") from exc

    if not isinstance(data, list):
        raise ValueError("Expected JSON array from Hugging Face /api/models")

    results: list[dict[str, Any]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        model_id = str(item.get("id") or "").strip()
        if not model_id:
            continue
        raw_gated = item.get("gated")
        gated = raw_gated in (True, "true", "auto", "manual")
        if open_only and gated:
            continue
        param_count = _parse_param_hint_from_id(model_id)
        param_hint_b = round(param_count / 1_000_000_000, 2) if param_count else None
        results.append(
            {
                "id": model_id,
                "downloads": _safe_nonneg_int(item.get("downloads")),
                "likes": _safe_nonneg_int(item.get("likes")),
                "gated": gated,
                "pipeline_tag": item.get("pipeline_tag"),
                "library_name": item.get("library_name"),
                "param_hint_b": param_hint_b,
                "gpu_hint": estimate_quick_gpu_hint(param_count),
            }
        )
        if len(results) >= clamped_limit:
            break
    return results


def format_hf_catalog_table(models: list[dict[str, Any]], query: Optional[str] = None) -> str:
    """Format Hugging Face Hub catalog entries into a readable numbered table."""
    lines = ["\nHugging Face Hub Catalog (Colab GPU Candidates)"]
    if query:
        lines.append(f"  Query : {query}")
    lines.append("")
    if not models:
        lines.append("  No matching models found.")
        return "\n".join(lines)

    id_width = max(24, min(44, max(len(m["id"]) for m in models)))
    lines.append(
        f"  {'#':>2}  {'Model ID':<{id_width}}  {'Size':>6}  {'Suggested GPU':<16}  {'DLs':>7}  {'Likes':>5}  Access"
    )
    lines.append("  " + "-" * (id_width + 54))
    for idx, m in enumerate(models, start=1):
        pb = m.get("param_hint_b")
        size_str = f"~{pb:g}B" if pb is not None else "-"
        access = "gated" if m.get("gated") else "open"
        mid = m["id"]
        if len(mid) > id_width:
            mid = mid[: id_width - 3] + "..."
        lines.append(
            f"  {idx:>2}  {mid:<{id_width}}  {size_str:>6}  {m['gpu_hint']:<16}  "
            f"{_format_compact_count(m.get('downloads')):>7}  {_format_compact_count(m.get('likes')):>5}  {access}"
        )
    lines.append("")
    lines.append(
        "  Next: check exact VRAM with `agy-bridge colab fit <model-id> --explain` "
        "or launch Mode B serving with `agy-bridge colab serve <model-id>`."
    )
    return "\n".join(lines)


def inspect_hf_architecture(model_id: str, config: dict[str, Any]) -> dict[str, Any]:
    """Extract architecture specs & parameter count from a Hugging Face config.json."""
    # Multimodal models (e.g., Gemma-3, Qwen-VL, Llama-3.2-Vision) nest LM dims under text_config.
    lm_cfg = config.get("text_config") if isinstance(config.get("text_config"), dict) else config

    model_type = str(lm_cfg.get("model_type") or config.get("model_type") or "unknown")
    architectures = config.get("architectures") or []
    arch_name = str(architectures[0]) if isinstance(architectures, list) and architectures else model_type

    vocab_size = _pos_int(lm_cfg.get("vocab_size") or config.get("vocab_size"))
    hidden_size = _pos_int(
        lm_cfg.get("hidden_size") or lm_cfg.get("n_embd") or lm_cfg.get("d_model")
    )
    num_layers = _pos_int(
        lm_cfg.get("num_hidden_layers") or lm_cfg.get("n_layer") or lm_cfg.get("num_layers")
    )
    num_heads = _pos_int(
        lm_cfg.get("num_attention_heads") or lm_cfg.get("n_head") or lm_cfg.get("num_heads")
    )
    kv_heads = _pos_int(lm_cfg.get("num_key_value_heads") or lm_cfg.get("num_kv_heads")) or num_heads
    head_dim = _pos_int(lm_cfg.get("head_dim"))
    if head_dim is None and hidden_size and num_heads:
        head_dim = hidden_size // num_heads

    intermediate_size = _pos_int(
        lm_cfg.get("intermediate_size") or lm_cfg.get("n_inner") or lm_cfg.get("ffn_dim")
    )
    if intermediate_size is None and hidden_size:
        intermediate_size = 4 * hidden_size

    tie_embeddings = bool(
        lm_cfg.get("tie_word_embeddings", config.get("tie_word_embeddings", False))
    )
    max_position_embeddings = _pos_int(
        lm_cfg.get("max_position_embeddings")
        or lm_cfg.get("n_positions")
        or config.get("max_position_embeddings")
    )

    num_experts = _pos_int(
        lm_cfg.get("num_local_experts")
        or lm_cfg.get("n_routed_experts")
        or lm_cfg.get("num_experts")
    ) or 1
    moe_intermediate = _pos_int(lm_cfg.get("moe_intermediate_size")) or intermediate_size
    n_shared_experts = _pos_int(lm_cfg.get("n_shared_experts")) or 0

    # Classic 2-matrix MLPs vs modern 3-matrix gated MLPs (SwiGLU / GeGLU).
    two_matrix_types = {"gpt2", "gpt_neo", "gpt_neox", "gptj", "opt", "bloom", "falcon", "bert", "roberta"}
    mlp_matrices = 2 if model_type.lower() in two_matrix_types else 3

    explicit_params = _pos_int(config.get("num_parameters") or lm_cfg.get("num_parameters"))
    estimated_from = "config_formula"
    breakdown: dict[str, int] = {}

    if explicit_params:
        total_params = explicit_params
        estimated_from = "config_explicit"
    elif vocab_size and hidden_size and num_layers and num_heads and head_dim and intermediate_size:
        embed_params = vocab_size * hidden_size
        lm_head_params = 0 if tie_embeddings else (vocab_size * hidden_size)

        q_proj = hidden_size * (num_heads * head_dim)
        k_proj = hidden_size * (kv_heads * head_dim)
        v_proj = hidden_size * (kv_heads * head_dim)
        o_proj = (num_heads * head_dim) * hidden_size
        attn_per_layer = q_proj + k_proj + v_proj + o_proj

        if num_experts > 1:
            router_params = hidden_size * num_experts
            experts_params = num_experts * mlp_matrices * hidden_size * (moe_intermediate or intermediate_size)
            shared_params = n_shared_experts * mlp_matrices * hidden_size * (moe_intermediate or intermediate_size)
            mlp_per_layer = router_params + experts_params + shared_params
        else:
            mlp_per_layer = mlp_matrices * hidden_size * intermediate_size

        norms_per_layer = 2 * hidden_size
        layers_params = num_layers * (attn_per_layer + mlp_per_layer + norms_per_layer)
        final_norm = hidden_size
        total_params = embed_params + lm_head_params + layers_params + final_norm
        breakdown = {
            "embeddings": embed_params,
            "lm_head": lm_head_params,
            "attention_total": num_layers * attn_per_layer,
            "mlp_total": num_layers * mlp_per_layer,
            "norms_total": num_layers * norms_per_layer + final_norm,
        }
    else:
        hint = _parse_param_hint_from_id(model_id)
        if hint is None:
            raise ValueError(
                f"Cannot estimate parameter count for '{model_id}': config.json lacks standard "
                "Transformer dimensions and model ID has no parameter size hint."
            )
        total_params = hint
        estimated_from = "model_id_heuristic"

    return {
        "model_id": model_id,
        "model_type": model_type,
        "architecture": arch_name,
        "params": total_params,
        "params_billions": round(total_params / 1_000_000_000, 3),
        "estimated_from": estimated_from,
        "vocab_size": vocab_size,
        "hidden_size": hidden_size,
        "num_hidden_layers": num_layers,
        "num_attention_heads": num_heads,
        "num_key_value_heads": kv_heads,
        "head_dim": head_dim,
        "intermediate_size": intermediate_size,
        "tie_word_embeddings": tie_embeddings,
        "max_position_embeddings": max_position_embeddings,
        "num_experts": num_experts,
        "uses_gqa": bool(num_heads and kv_heads and kv_heads < num_heads),
        "breakdown": breakdown,
    }


def estimate_kv_cache_gb(
    arch: dict[str, Any],
    context_length: int = DEFAULT_CONTEXT_LENGTH,
    kv_bytes_per_elem: int = 2,
    batch_size: int = 1,
) -> float:
    """Compute KV-cache memory in GiB for a single sequence at `context_length` (FP16 KV default)."""
    if context_length <= 0:
        raise ValueError("context_length must be positive")
    layers = arch.get("num_hidden_layers")
    kv_heads = arch.get("num_key_value_heads")
    head_dim = arch.get("head_dim")
    if layers and kv_heads and head_dim:
        # 2 tensors (K and V) * layers * kv_heads * head_dim * context_length * bytes_per_elem
        kv_bytes = 2 * layers * kv_heads * head_dim * context_length * kv_bytes_per_elem * batch_size
        return kv_bytes / (1024 ** 3)
    # Conservative fallback when architecture dims are missing (~0.15 GiB per 1B params at 4096 ctx)
    params_b = max(0.1, float(arch.get("params_billions") or 1.0))
    return 0.15 * params_b * (context_length / 4096.0) * batch_size


def estimate_model_fit(
    model_id: str,
    config: dict[str, Any],
    targets: Optional[list[str]] = None,
    context_length: int = DEFAULT_CONTEXT_LENGTH,
    apple_ram_gb: float = DEFAULT_APPLE_RAM_GB,
) -> dict[str, Any]:
    """Compute parameter sizing, quantization footprints, KV cache, and per-hardware verdicts."""
    arch = inspect_hf_architecture(model_id, config)
    profiles = get_hardware_profiles(apple_ram_gb=apple_ram_gb)

    target_aliases = {"edge-8gb": "m90n-edge"}
    if not targets or "all" in targets:
        selected_ids = list(profiles.keys())
    else:
        selected_ids = []
        for raw_t in targets:
            t = target_aliases.get(raw_t, raw_t)
            if t not in profiles:
                valid = ", ".join(list(profiles.keys()) + list(target_aliases.keys()))
                raise ValueError(f"Unknown hardware target '{raw_t}'. Valid targets: all, {valid}")
            if t not in selected_ids:
                selected_ids.append(t)

    kv_cache_gb = estimate_kv_cache_gb(arch, context_length=context_length)
    params = arch["params"]

    quant_table: list[dict[str, Any]] = []
    for q in QUANT_FORMATS:
        weights_gb = (params * q["bytes_per_param"]) / (1024 ** 3)
        quant_table.append(
            {
                "quant": q["name"],
                "bits_per_weight": q["bits_per_weight"],
                "bytes_per_param": q["bytes_per_param"],
                "kind": q["kind"],
                "weights_gb": round(weights_gb, 3),
                "kv_cache_gb": round(kv_cache_gb, 3),
                "quality_note": q["quality_note"],
            }
        )

    target_reports: list[dict[str, Any]] = []
    for tid in selected_ids:
        prof = profiles[tid]
        usable = prof["usable_memory_gb"]
        ideal = prof["ideal_memory_gb"]
        is_edge_cpu = prof["category"] == "edge-cpu"

        tier_results: list[dict[str, Any]] = []
        best_quant: Optional[dict[str, Any]] = None
        for qt in quant_table:
            weights_gb = qt["weights_gb"]
            overhead_gb = (
                max(0.25, 0.12 * weights_gb) if is_edge_cpu else max(0.35, 0.10 * weights_gb)
            )
            total_gb = weights_gb + kv_cache_gb + overhead_gb
            pct_usable = (total_gb / usable) * 100.0 if usable > 0 else 999.0

            # FP8 is only preferred on hardware with native FP8 support.
            native_supported = True
            if qt["kind"] == "fp8" and not prof["supports_fp8"]:
                native_supported = False

            if total_gb <= ideal:
                status = "comfortable"
            elif total_gb <= usable:
                status = "tight"
            else:
                status = "no-fit"

            entry = {
                "quant": qt["quant"],
                "weights_gb": round(weights_gb, 2),
                "kv_cache_gb": round(kv_cache_gb, 2),
                "overhead_gb": round(overhead_gb, 2),
                "total_gb": round(total_gb, 2),
                "pct_usable": round(pct_usable, 1),
                "status": status,
                "native_supported": native_supported,
            }
            tier_results.append(entry)

            if best_quant is None and status in ("comfortable", "tight") and native_supported:
                best_quant = entry

        if best_quant is None:
            verdict = "NO-GO"
            smallest = tier_results[-1]
            reason = (
                f"Even {smallest['quant']} needs ~{smallest['total_gb']:.2f} GiB "
                f"(exceeds {usable:.1f} GiB usable budget)."
            )
        elif best_quant["status"] == "comfortable":
            verdict = "GO"
            reason = (
                f"Fits comfortably at {best_quant['quant']} (~{best_quant['total_gb']:.2f} GiB / "
                f"{usable:.1f} GiB usable)."
            )
        else:
            verdict = "TIGHT"
            reason = (
                f"Fits tightly at {best_quant['quant']} (~{best_quant['total_gb']:.2f} GiB / "
                f"{usable:.1f} GiB usable); consider shorter context or smaller quant."
            )

        target_reports.append(
            {
                "target": tid,
                "label": prof["label"],
                "category": prof["category"],
                "total_memory_gb": prof["total_memory_gb"],
                "usable_memory_gb": usable,
                "ideal_memory_gb": ideal,
                "recommended_runtime": prof["recommended_runtime"],
                "recommended_quant": best_quant["quant"] if best_quant else None,
                "recommended_total_gb": best_quant["total_gb"] if best_quant else None,
                "verdict": verdict,
                "reason": reason,
                "notes": prof["notes"],
                "tiers": tier_results,
            }
        )

    return {
        "model_id": model_id,
        "context_length": context_length,
        "apple_ram_gb": apple_ram_gb,
        "architecture": arch,
        "kv_cache_gb": round(kv_cache_gb, 3),
        "quant_footprints": quant_table,
        "targets": target_reports,
    }


def format_fit_report(report: dict[str, Any], explain: bool = False) -> str:
    """Format the fit report as a readable, optionally educational CLI report."""
    arch = report["architecture"]
    ctx = report["context_length"]
    kv_gb = report["kv_cache_gb"]
    lines: list[str] = []

    lines.append("")
    lines.append(_bold(f"Hugging Face Hardware Fit Advisor: {report['model_id']}"))
    gqa_str = (
        f"GQA ({arch['num_key_value_heads']} KV / {arch['num_attention_heads']} Q heads)"
        if arch["uses_gqa"]
        else f"MHA ({arch.get('num_attention_heads') or '?'} heads)"
    )
    max_ctx = arch.get("max_position_embeddings") or "?"
    lines.append(
        f"  Architecture : {arch['architecture']} ({arch['model_type']}) | "
        f"~{arch['params_billions']:.2f}B params ({arch['params']:,}) [{arch['estimated_from']}]"
    )
    lines.append(
        f"  Dimensions   : {arch.get('num_hidden_layers') or '?'} layers, "
        f"hidden={arch.get('hidden_size') or '?'}, {gqa_str}, max_ctx={max_ctx}"
    )
    lines.append(
        f"  KV Cache     : ~{kv_gb:.2f} GiB at context={ctx:,} tokens (FP16 K/V, batch=1)"
    )

    lines.append("")
    lines.append(_bold("Weight Footprint by Quantization"))
    kv_col = f"+KV({ctx // 1024}k)" if ctx >= 1024 and ctx % 1024 == 0 else f"+KV({ctx})"
    lines.append(f"  {'Quant':<8} {'BPW':>5} {'Weights':>10} {kv_col:>10}  Notes")
    lines.append("  " + "-" * 74)
    for q in report["quant_footprints"]:
        w_kv = q["weights_gb"] + q["kv_cache_gb"]
        lines.append(
            f"  {q['quant']:<8} {q['bits_per_weight']:>5.1f} "
            f"{q['weights_gb']:>8.2f} GiB {w_kv:>8.2f} GiB  {q['quality_note']}"
        )

    lines.append("")
    lines.append(_bold("Hardware Target Verdicts"))
    lines.append(
        f"  {'Target':<15} {'Budget':>9} {'Verdict':<8} {'Best Quant':<10} {'Est. Total':>10}  Recommended Runtime"
    )
    lines.append("  " + "-" * 86)
    for t in report["targets"]:
        v = t["verdict"]
        if v == "GO":
            v_col = _green(f"{v:<8}")
        elif v == "TIGHT":
            v_col = _yellow(f"{v:<8}")
        else:
            v_col = _red(f"{v:<8}")
        bq = t["recommended_quant"] or "-"
        tot = f"{t['recommended_total_gb']:.2f} GiB" if t["recommended_total_gb"] is not None else "exceeds"
        lines.append(
            f"  {t['target']:<15} {t['usable_memory_gb']:>6.1f} GiB {v_col} {bq:<10} {tot:>10}  {t['recommended_runtime']}"
        )
        lines.append(f"    {_dim(t['reason'])}")

    if explain:
        lines.append("")
        lines.append(_bold("Plain-English Sizing Explanation (--explain)"))
        bd = arch.get("breakdown") or {}
        if bd:
            lines.append(
                f"  1. Parameter Count (~{arch['params_billions']:.2f}B): Embeddings "
                f"({bd['embeddings'] / 1e6:.1f}M) + LM head ({bd['lm_head'] / 1e6:.1f}M, "
                f"{'tied' if arch['tie_word_embeddings'] else 'untied'}) + "
                f"{arch['num_hidden_layers']} layers of attention ({bd['attention_total'] / 1e6:.1f}M) "
                f"& MLP ({bd['mlp_total'] / 1e6:.1f}M)."
            )
        else:
            lines.append(
                f"  1. Parameter Count (~{arch['params_billions']:.2f}B): Derived via {arch['estimated_from']}."
            )
        lines.append(
            "  2. Quantization Shrinks Weights: FP16 stores each parameter in 2 bytes (16 bits). "
            "Quantizing to Q4_K_M (~0.60 bytes/param) cuts weight memory by ~3.3x with minimal quality loss. "
            "Below 4-bit (Q3_K_S / Q2_K), use llama.cpp `imatrix` calibration to protect salient weights."
        )
        lines.append(
            f"  3. KV Cache Scales Linearly With Context: At {ctx:,} tokens, K+V tensors consume "
            f"~{kv_gb:.2f} GiB. Doubling context doubles KV cache. "
            + (
                f"This model uses Grouped-Query Attention ({arch['num_key_value_heads']} KV heads vs "
                f"{arch['num_attention_heads']} Q heads), keeping KV cache compact."
                if arch["uses_gqa"]
                else "Multi-Head Attention stores full K/V per head, so long contexts grow memory faster."
            )
        )
        lines.append(
            "  4. Headroom & Edge Budgets: Runtime activations/buffers add ~10-12% overhead (min 0.25-0.35 GiB). "
            "On Apple Silicon, ~30% of unified RAM is reserved for macOS. On an 8 GB CPU-only edge mini-PC "
            "(`m90n-edge` / `edge-8gb`), LLM RAM is capped at 2.0-2.5 GiB so the OS and co-located local services "
            "stay responsive during offline operation."
        )

    lines.append("")
    return "\n".join(lines)


VALID_SCRIPT_QUANTS = ("auto", "fp16", "bf16", "4bit", "8bit")
VALID_GGUF_QUANTS = ("Q8_0", "Q6_K", "Q5_K_M", "Q4_K_M", "Q4_K_S", "Q3_K_M", "Q3_K_S", "Q2_K")
DEFAULT_SHRINK_QUANTS = ("Q8_0", "Q4_K_M", "Q3_K_S", "Q2_K")
SHRINK_REPORT_MARKER = "--- COLAB_SHRINK_REPORT_JSON ---"
FINETUNE_REPORT_MARKER = "--- COLAB_FINETUNE_REPORT_JSON ---"

DEFAULT_CALIBRATION_TEXT = """\
Quantization maps high-precision floating-point neural network weights (FP16 or BF16) onto compact
integer grids such as 8-bit, 4-bit, 3-bit, or 2-bit blocks. An importance matrix (imatrix) records
which weights carry the highest activation magnitude across representative text so low-bit quantizers
preserve salient channels and avoid perplexity collapse.

During a utility grid outage, a local edge controller monitors battery state-of-charge, solar PV
generation, and home load in kilowatts. If battery reserve falls below 20 percent while net load
exceeds 2.5 kW, the operator should shed non-essential circuits (HVAC, EV charger, dryer) to extend
overnight backup runway without relying on cloud connectivity.

Structured tool call example:
{"tool": "get_power_status", "args": {"site": "home", "include_runway_hours": true}}
{"status": "off_grid", "battery_soc_pct": 64.5, "solar_kw": 1.8, "load_kw": 1.2, "runway_hours": 14.2}

Python example:
def estimate_runway_hours(usable_kwh: float, net_load_kw: float) -> float:
    if net_load_kw <= 0:
        return float("inf")
    return round(usable_kwh / net_load_kw, 2)
"""

_DATASET_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private_key_block", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("api_key_sk", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b")),
    ("stripe_live_key", re.compile(r"\bsk_live_[A-Za-z0-9]{16,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\b(?:ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("xai_api_key", re.compile(r"\bxai-[A-Za-z0-9_-]{16,}\b")),
    ("hf_token", re.compile(r"\bhf_[A-Za-z0-9]{20,}\b")),
)


def _iter_json_strings(obj: Any):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(k, str):
                yield k
            yield from _iter_json_strings(v)
    elif isinstance(obj, list):
        for item in obj:
            yield from _iter_json_strings(item)
_VALID_CHAT_ROLES = {"system", "user", "assistant", "tool"}


def generate_hf_colab_script(
    model_id: str,
    prompt: str = "Explain what quantization is in two clear sentences.",
    quant: str = "auto",
    max_new_tokens: int = 256,
    temperature: float = 0.2,
    compare_tool_call: bool = False,
) -> str:
    """Emit a self-contained, reproducible Mode A Colab Python script for any HF model."""
    repo_id = validate_hf_model_id(model_id)
    q = (quant or "auto").strip().lower()
    if q not in VALID_SCRIPT_QUANTS:
        raise ValueError(f"Invalid quant '{quant}'. Choose one of: {', '.join(VALID_SCRIPT_QUANTS)}")
    if max_new_tokens <= 0 or max_new_tokens > 8192:
        raise ValueError("max_new_tokens must be between 1 and 8192")
    if temperature < 0.0 or temperature > 2.0:
        raise ValueError("temperature must be between 0.0 and 2.0")

    needs_bnb = q in ("4bit", "8bit")
    deps_list = ["transformers", "accelerate"] + (["bitsandbytes"] if needs_bnb else [])

    tool_probe_block = ""
    if compare_tool_call:
        tool_probe_block = '''
    # Optional structured JSON / tool-calling adherence probe
    tool_messages = [
        {
            "role": "system",
            "content": (
                "You are a helpful assistant. When asked to check status, reply ONLY with a valid "
                "JSON object of the form {\\"tool\\": \\"check_battery\\", \\"args\\": {\\"site\\": \\"home\\"}}."
            ),
        },
        {"role": "user", "content": "Check the battery status for site home."},
    ]
    if hasattr(tokenizer, "apply_chat_template") and tokenizer.chat_template:
        tool_prompt = tokenizer.apply_chat_template(
            tool_messages, tokenize=False, add_generation_prompt=True
        )
    else:
        tool_prompt = tool_messages[0]["content"] + "\\nUser: " + tool_messages[1]["content"] + "\\nAssistant:"
    t_inputs = tokenizer(tool_prompt, return_tensors="pt").to(model.device)
    with torch.no_grad():
        t_out = model.generate(
            **t_inputs,
            max_new_tokens=96,
            do_sample=False,
            pad_token_id=tokenizer.eos_token_id,
        )
    tool_reply = tokenizer.decode(
        t_out[0][t_inputs["input_ids"].shape[1]:], skip_special_tokens=True
    ).strip()
    tool_json_valid = False
    try:
        parsed_tool = json.loads(tool_reply)
        tool_json_valid = isinstance(parsed_tool, dict) and parsed_tool.get("tool") == "check_battery"
    except Exception:
        tool_json_valid = False
    metrics["tool_probe_reply"] = tool_reply
    metrics["tool_probe_valid_json"] = tool_json_valid
    print("\\n--- TOOL / JSON PROBE ---")
    print(tool_reply)
    print("Valid structured JSON:", tool_json_valid)
'''

    script = f'''#!/usr/bin/env python3
"""Mode A Colab GPU Hugging Face runner generated by nearai_agy.py colab script-hf.

Target model : {repo_id}
Precision    : {q}
Privacy note : Google Colab is NOT a hardware-attested TEE. Never pass secrets or
               confidential code into this script; use public/sanitized prompts only.
"""

import importlib.util
import json
import subprocess
import sys
import time

MODEL_ID = {json.dumps(repo_id)}
PROMPT = {json.dumps(prompt)}
QUANT = {json.dumps(q)}
MAX_NEW_TOKENS = {int(max_new_tokens)}
TEMPERATURE = {float(temperature)}
REQUIRED_PKGS = {json.dumps(deps_list)}


def ensure_packages(pkgs):
    missing = [p for p in pkgs if importlib.util.find_spec(p) is None]
    if missing:
        print("Installing missing packages:", ", ".join(missing))
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", *missing])


def main():
    ensure_packages(REQUIRED_PKGS)
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    cuda_ok = torch.cuda.is_available()
    gpu_name = "cpu"
    vram_total_gb = 0.0
    bf16_supported = False
    if cuda_ok:
        props = torch.cuda.get_device_properties(0)
        gpu_name = props.name
        vram_total_gb = round(props.total_memory / (1024 ** 3), 2)
        bf16_supported = torch.cuda.is_bf16_supported()
        torch.cuda.reset_peak_memory_stats()

    print(f"Device: {{gpu_name}} (CUDA={{cuda_ok}}, VRAM={{vram_total_gb}} GiB, BF16={{bf16_supported}})")

    load_kwargs = {{"device_map": "auto"}}
    effective_quant = QUANT
    if QUANT == "4bit":
        from transformers import BitsAndBytesConfig
        load_kwargs["quantization_config"] = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_compute_dtype=torch.bfloat16 if bf16_supported else torch.float16,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_use_double_quant=True,
        )
    elif QUANT == "8bit":
        from transformers import BitsAndBytesConfig
        load_kwargs["quantization_config"] = BitsAndBytesConfig(load_in_8bit=True)
    elif QUANT == "bf16":
        load_kwargs["torch_dtype"] = torch.bfloat16
    elif QUANT == "fp16":
        load_kwargs["torch_dtype"] = torch.float16
    else:
        if cuda_ok:
            load_kwargs["torch_dtype"] = torch.bfloat16 if bf16_supported else torch.float16
            effective_quant = "bf16" if bf16_supported else "fp16"
        else:
            load_kwargs["torch_dtype"] = torch.float32
            effective_quant = "fp32-cpu"

    t0 = time.perf_counter()
    tokenizer = AutoTokenizer.from_pretrained(MODEL_ID)
    model = AutoModelForCausalLM.from_pretrained(MODEL_ID, **load_kwargs)
    load_s = round(time.perf_counter() - t0, 2)

    messages = [{{"role": "user", "content": PROMPT}}]
    if hasattr(tokenizer, "apply_chat_template") and getattr(tokenizer, "chat_template", None):
        formatted = tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True
        )
    else:
        formatted = PROMPT

    inputs = tokenizer(formatted, return_tensors="pt").to(model.device)
    gen_kwargs = {{
        "max_new_tokens": MAX_NEW_TOKENS,
        "do_sample": TEMPERATURE > 0.0,
        "pad_token_id": tokenizer.eos_token_id,
    }}
    if TEMPERATURE > 0.0:
        gen_kwargs["temperature"] = TEMPERATURE

    t1 = time.perf_counter()
    with torch.no_grad():
        outputs = model.generate(**inputs, **gen_kwargs)
    gen_s = max(time.perf_counter() - t1, 1e-6)

    new_tokens = outputs[0][inputs["input_ids"].shape[1]:]
    reply = tokenizer.decode(new_tokens, skip_special_tokens=True).strip()
    n_tok = int(len(new_tokens))
    tok_per_s = round(n_tok / gen_s, 2)
    peak_vram_gb = (
        round(torch.cuda.max_memory_allocated() / (1024 ** 3), 2) if cuda_ok else 0.0
    )

    print("\\n--- MODEL RESPONSE ---")
    print(reply)

    metrics = {{
        "model_id": MODEL_ID,
        "quant": effective_quant,
        "gpu": gpu_name,
        "vram_total_gb": vram_total_gb,
        "peak_vram_gb": peak_vram_gb,
        "load_seconds": load_s,
        "gen_seconds": round(gen_s, 2),
        "output_tokens": n_tok,
        "tokens_per_sec": tok_per_s,
    }}
{tool_probe_block}
    print("\\n--- COLAB_HF_METRICS_JSON ---")
    print(json.dumps(metrics, indent=2))

    # Release GPU memory cleanly (remember to stop/delete Colab runtime when finished)
    del model
    if cuda_ok:
        torch.cuda.empty_cache()


if __name__ == "__main__":
    main()
'''
    return script


def _normalize_gguf_quants(quants: Optional[list[str]]) -> list[str]:
    raw_list = list(quants) if quants else list(DEFAULT_SHRINK_QUANTS)
    cleaned: list[str] = []
    for item in raw_list:
        q = item.strip().upper()
        if not q:
            continue
        if q not in VALID_GGUF_QUANTS:
            raise ValueError(
                f"Unsupported GGUF quant '{item}'. Valid options: {', '.join(VALID_GGUF_QUANTS)}"
            )
        if q not in cleaned:
            cleaned.append(q)
    if not cleaned:
        raise ValueError("At least one GGUF quantization tier must be specified")
    return cleaned


def validate_sft_dataset(
    dataset_path: str | Path,
    max_bytes: int = 20 * 1024 * 1024,
) -> dict[str, Any]:
    """Validate a ChatML or Alpaca JSONL fine-tuning dataset and scan for leaked secrets.

    Enforces the non-TEE Colab privacy boundary: rejects any line containing obvious
    API keys, private key blocks, or access tokens before upload to Google Colab.
    """
    path = Path(dataset_path).expanduser()
    if not path.is_file():
        raise FileNotFoundError(f"Dataset file not found: {path}")
    file_size = path.stat().st_size
    if file_size > max_bytes:
        raise ValueError(f"Dataset {path} exceeds {max_bytes} byte safety limit ({file_size} bytes)")

    total_records = 0
    formats: dict[str, int] = {"chatml": 0, "alpaca": 0}
    char_lengths: list[int] = []
    errors: list[str] = []
    warnings: list[str] = []
    secret_hits = 0

    with path.open("r", encoding="utf-8") as fh:
        for line_no, raw_line in enumerate(fh, start=1):
            line = raw_line.strip()
            if not line:
                continue

            # Secret hygiene check first (never leak credentials to non-TEE Colab VMs).
            line_secret_hit = False
            for pat_name, pat in _DATASET_SECRET_PATTERNS:
                if pat.search(line):
                    secret_hits += 1
                    line_secret_hit = True
                    if len(errors) < 25:
                        errors.append(
                            f"line {line_no}: potential secret detected ({pat_name}); "
                            "sanitize dataset before sending to non-TEE Google Colab"
                        )
                    break

            try:
                obj = json.loads(line)
            except ValueError as exc:
                if len(errors) < 25:
                    errors.append(f"line {line_no}: invalid JSON ({exc})")
                continue

            # Also scan decoded JSON strings so unicode escapes (e.g. sk-\u0041...) cannot bypass scanning.
            if not line_secret_hit:
                for decoded_s in _iter_json_strings(obj):
                    for pat_name, pat in _DATASET_SECRET_PATTERNS:
                        if pat.search(decoded_s):
                            secret_hits += 1
                            line_secret_hit = True
                            if len(errors) < 25:
                                errors.append(
                                    f"line {line_no}: potential secret detected in decoded JSON ({pat_name}); "
                                    "sanitize dataset before sending to non-TEE Google Colab"
                                )
                            break
                    if line_secret_hit:
                        break

            if not isinstance(obj, dict):
                if len(errors) < 25:
                    errors.append(f"line {line_no}: expected JSON object")
                continue

            total_records += 1
            if "messages" in obj:
                msgs = obj.get("messages")
                if not isinstance(msgs, list) or len(msgs) < 2:
                    if len(errors) < 25:
                        errors.append(f"line {line_no}: 'messages' must be a list of >=2 message objects")
                    continue
                roles_seen: set[str] = set()
                record_chars = 0
                bad_msg = False
                for m_idx, msg in enumerate(msgs):
                    if not isinstance(msg, dict):
                        if len(errors) < 25:
                            errors.append(f"line {line_no}: messages[{m_idx}] is not an object")
                        bad_msg = True
                        break
                    role = str(msg.get("role") or "").strip().lower()
                    content = msg.get("content")
                    if role not in _VALID_CHAT_ROLES:
                        if len(errors) < 25:
                            errors.append(f"line {line_no}: invalid role '{role}' in messages[{m_idx}]")
                        bad_msg = True
                        break
                    if not isinstance(content, str) or not content.strip():
                        if len(errors) < 25:
                            errors.append(f"line {line_no}: empty or non-string content in messages[{m_idx}]")
                        bad_msg = True
                        break
                    roles_seen.add(role)
                    record_chars += len(content)
                if bad_msg:
                    continue
                if "user" not in roles_seen or "assistant" not in roles_seen:
                    if len(errors) < 25:
                        errors.append(f"line {line_no}: ChatML record must include both 'user' and 'assistant' turns")
                    continue
                formats["chatml"] += 1
                char_lengths.append(record_chars)
            elif "instruction" in obj and "output" in obj:
                instr = obj.get("instruction")
                out_val = obj.get("output")
                inp = obj.get("input", "")
                if not isinstance(instr, str) or not instr.strip():
                    if len(errors) < 25:
                        errors.append(f"line {line_no}: Alpaca 'instruction' must be a non-empty string")
                    continue
                if not isinstance(out_val, str) or not out_val.strip():
                    if len(errors) < 25:
                        errors.append(f"line {line_no}: Alpaca 'output' must be a non-empty string")
                    continue
                if inp is not None and not isinstance(inp, str):
                    if len(errors) < 25:
                        errors.append(f"line {line_no}: Alpaca 'input' must be a string if provided")
                    continue
                formats["alpaca"] += 1
                char_lengths.append(len(instr) + len(out_val) + len(inp or ""))
            else:
                if len(errors) < 25:
                    errors.append(
                        f"line {line_no}: unsupported schema; expected ChatML ('messages') "
                        "or Alpaca ('instruction' + 'output')"
                    )

    if total_records == 0:
        errors.append("Dataset contains no records")
    elif total_records < 20:
        warnings.append(
            f"Only {total_records} record(s) found; small datasets (<20) can overfit quickly—keep epochs low (1-3)."
        )
    if formats["chatml"] > 0 and formats["alpaca"] > 0:
        warnings.append("Mixed ChatML and Alpaca schemas detected; consider normalizing to a single format.")

    avg_chars = round(sum(char_lengths) / len(char_lengths), 1) if char_lengths else 0.0
    max_chars = max(char_lengths) if char_lengths else 0

    return {
        "path": str(path),
        "valid": len(errors) == 0 and total_records > 0,
        "total_records": total_records,
        "valid_records": formats["chatml"] + formats["alpaca"],
        "formats": formats,
        "avg_chars": avg_chars,
        "max_chars": max_chars,
        "secret_hits": secret_hits,
        "errors": errors,
        "warnings": warnings,
    }


def generate_hf_shrink_script(
    model_id: str,
    quants: Optional[list[str]] = None,
    use_imatrix: bool = True,
    calibration_text: Optional[str] = None,
    eval_prompt: str = "Explain how a home battery backup helps during a grid outage in two clear sentences.",
    target_budget_gb: float = 2.0,
    include_mlx: bool = False,
    run_perplexity: bool = False,
    output_dir: str = "/content/shrink_out",
    include_litertlm: bool = False,
) -> str:
    """Emit a reproducible Colab Python script for llama.cpp GGUF + imatrix shrinking & benchmarking."""
    repo_id = validate_hf_model_id(model_id)
    quant_list = _normalize_gguf_quants(quants)
    if target_budget_gb <= 0:
        raise ValueError("target_budget_gb must be positive")
    cal_text = (calibration_text or DEFAULT_CALIBRATION_TEXT).strip()
    if not cal_text:
        raise ValueError("calibration_text must not be empty")
    out_dir = (output_dir or "/content/shrink_out").strip()
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", repo_id.split("/")[-1]).strip("-") or "model"

    litertlm_block = ""
    litertlm_report_fields = ""
    if include_litertlm:
        litertlm_block = '''
    # 6. Optional .litertlm export (isolated; never fails prior GGUF/MLX outputs)
    litertlm_status = "skipped_unsupported"
    litertlm_path = None
    litertlm_sha256 = None
    litert_connect_cmd = f"agy-bridge connect litert --model {shlex.quote(MODEL_SLUG)}"
    try:
        has_litert = (
            importlib.util.find_spec("ai_edge_torch") is not None
            or importlib.util.find_spec("litert_torch") is not None
        )
        if not has_litert:
            print("LiteRT-LM export skipped: ai_edge_torch/litert_torch not installed in Colab.", flush=True)
        else:
            import hashlib
            out_litert = OUTPUT_DIR / f"{MODEL_SLUG}.litertlm"
            if importlib.util.find_spec("litert_torch") is not None:
                from litert_torch.generative.export_hf import export as _litert_export
                _litert_export(str(hf_dir), str(out_litert))
            else:
                from ai_edge_torch.generative.utilities import converter as _ai_edge_conv
                _ai_edge_conv.export_to_litertlm(str(hf_dir), str(out_litert))
            if out_litert.is_file():
                h = hashlib.sha256()
                with out_litert.open("rb") as _lf:
                    for _chunk in iter(lambda: _lf.read(1024 * 1024), b""):
                        h.update(_chunk)
                litertlm_status = "exported"
                litertlm_path = str(out_litert)
                litertlm_sha256 = h.hexdigest()
                print(f"LiteRT-LM exported: {litertlm_path} (sha256={litertlm_sha256})", flush=True)
            else:
                print("LiteRT-LM export skipped: converter produced no .litertlm file.", flush=True)
    except Exception as _exc:
        litertlm_status = "skipped_unsupported"
        litertlm_path = None
        litertlm_sha256 = None
        print(f"LiteRT-LM export skipped (unsupported checkpoint/runtime): {_exc}", flush=True)
    local_commands["litert_connect"] = litert_connect_cmd
    print(f"Local LiteRT-LM connect hint: {litert_connect_cmd}", flush=True)
'''
        litertlm_report_fields = '''        "litertlm_status": litertlm_status,
        "litertlm_path": litertlm_path,
        "litertlm_sha256": litertlm_sha256,
        "litert_connect_command": litert_connect_cmd,
'''

    script = f'''#!/usr/bin/env python3
"""Colab Model Shrinking & GGUF/imatrix Workshop script generated by nearai_agy.py colab shrink-hf.

Target model    : {repo_id}
Quant tiers     : {", ".join(quant_list)}
Importance Mat  : {"enabled (llama-imatrix)" if use_imatrix else "disabled"}
Edge RAM budget : {target_budget_gb:.2f} GiB (8 GB CPU-only edge mini-PC target)
Privacy note    : Google Colab is NOT a hardware-attested TEE. Use public/sanitized text only.
"""

import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

MODEL_ID = {json.dumps(repo_id)}
MODEL_SLUG = {json.dumps(slug)}
QUANTS = {json.dumps(quant_list)}
USE_IMATRIX = {bool(use_imatrix)!r}
CALIBRATION_TEXT = {json.dumps(cal_text)}
EVAL_PROMPT = {json.dumps(eval_prompt)}
TARGET_BUDGET_GB = {float(target_budget_gb)}
INCLUDE_MLX = {bool(include_mlx)!r}
RUN_PERPLEXITY = {bool(run_perplexity)!r}
OUTPUT_DIR = Path({json.dumps(out_dir)})
LLAMA_CPP_DIR = Path("/content/llama.cpp")
REPORT_MARKER = {json.dumps(SHRINK_REPORT_MARKER)}


def run_cmd(cmd, cwd=None, capture=False):
    print("$", " ".join(str(c) for c in cmd), flush=True)
    env = os.environ.copy()
    if cmd:
        try:
            exe_path = Path(str(cmd[0]))
            if exe_path.is_absolute():
                resolved_parent = exe_path.parent.resolve()
                resolved_llama = LLAMA_CPP_DIR.resolve()
                resolved_parent.relative_to(resolved_llama)
                prev_ld = env.get("LD_LIBRARY_PATH", "")
                env["LD_LIBRARY_PATH"] = f"{{resolved_parent}}:{{prev_ld}}" if prev_ld else str(resolved_parent)
        except (OSError, ValueError):
            pass
    if capture:
        return subprocess.run(
            cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True
        )
    # Stream subprocess output through Python stdout so Jupyter/colab-cli sees live progress.
    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    assert proc.stdout is not None
    for line in proc.stdout:
        sys.stdout.write(line)
        sys.stdout.flush()
    rc = proc.wait()
    if rc != 0:
        raise subprocess.CalledProcessError(rc, cmd)
    return proc


def ensure_packages(pkgs):
    missing = [p for p in pkgs if importlib.util.find_spec(p) is None]
    if missing:
        print("Installing missing Python packages:", ", ".join(missing), flush=True)
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", *missing])


def find_llama_bin(name):
    for cand in (
        LLAMA_CPP_DIR / "prebuilt" / name,
        LLAMA_CPP_DIR / "build" / "bin" / name,
        LLAMA_CPP_DIR / "build" / name,
    ):
        if cand.is_file():
            return str(cand)
    prebuilt_dir = LLAMA_CPP_DIR / "prebuilt"
    if prebuilt_dir.is_dir():
        for cand in prebuilt_dir.rglob(name):
            if cand.is_file() and os.access(cand, os.X_OK):
                return str(cand)
    found = shutil.which(name)
    if found:
        return found
    raise FileNotFoundError(f"Could not locate llama.cpp binary: {{name}}")


def _try_download_prebuilt_llama_cpp():
    import tarfile
    import urllib.request
    import zipfile

    prebuilt_dir = LLAMA_CPP_DIR / "prebuilt"
    prebuilt_dir.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(
        "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=8",
        headers={{"User-Agent": "nearai-antigravity-colab-hf/1.2"}},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        releases = json.loads(resp.read().decode("utf-8"))
    chosen = None
    for rel in releases if isinstance(releases, list) else []:
        for a in rel.get("assets") or []:
            aname = str(a.get("name") or "")
            if aname.startswith("llama-") and (
                aname.endswith("-bin-ubuntu-x64.tar.gz") or aname.endswith("-bin-ubuntu-x64.zip")
            ):
                chosen = a
                break
        if chosen:
            break
    if not chosen:
        return False
    dl_url = chosen["browser_download_url"]
    archive_path = prebuilt_dir / chosen["name"]
    print(f"Downloading prebuilt llama.cpp release: {{chosen['name']}} ...", flush=True)
    urllib.request.urlretrieve(dl_url, str(archive_path))
    def _safe_extract_tar(tf, dest_dir):
        dest_resolved = Path(dest_dir).resolve()
        for member in tf.getmembers():
            if member.islnk() or member.isdev():
                raise ValueError(f"Refusing unsafe tar member: {{member.name}}")
            target = (dest_resolved / member.name).resolve()
            target.relative_to(dest_resolved)
            if member.issym():
                link_path = Path(member.linkname)
                if link_path.is_absolute():
                    raise ValueError(f"Refusing absolute symlink tar member: {{member.name}} -> {{member.linkname}}")
                link_target = (target.parent / link_path).resolve()
                link_target.relative_to(dest_resolved)
        try:
            tf.extractall(dest_resolved, filter="data")
        except TypeError:
            tf.extractall(dest_resolved)

    def _safe_extract_zip(zf, dest_dir):
        dest_resolved = Path(dest_dir).resolve()
        for info in zf.infolist():
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError(f"Refusing symlink zip member: {{info.filename}}")
            target = (dest_resolved / info.filename).resolve()
            target.relative_to(dest_resolved)
        zf.extractall(dest_resolved)

    if archive_path.name.endswith(".tar.gz"):
        with tarfile.open(archive_path, "r:gz") as tf:
            _safe_extract_tar(tf, prebuilt_dir)
    else:
        with zipfile.ZipFile(archive_path, "r") as zf:
            _safe_extract_zip(zf, prebuilt_dir)
    archive_path.unlink(missing_ok=True)
    return True


def ensure_llama_cpp(has_cuda):
    targets = ["llama-quantize", "llama-cli"]
    if USE_IMATRIX:
        targets.append("llama-imatrix")
    if RUN_PERPLEXITY:
        targets.append("llama-perplexity")

    if not LLAMA_CPP_DIR.is_dir():
        run_cmd(["git", "clone", "--depth", "1", "https://github.com/ggml-org/llama.cpp.git", str(LLAMA_CPP_DIR)])

    def _have_all():
        for t in targets:
            try:
                find_llama_bin(t)
            except FileNotFoundError:
                return False
        return True

    if _have_all():
        print("Reusing existing llama.cpp binaries", flush=True)
        return

    # Fast path: official prebuilt Linux x64 release binaries (~3s vs multi-minute compile on 2-vCPU Colab)
    try:
        if _try_download_prebuilt_llama_cpp() and _have_all():
            print("Using prebuilt llama.cpp binaries (zero compilation).", flush=True)
            return
    except Exception as exc:
        print(f"Prebuilt download skipped ({{exc}}); falling back to fast CPU CMake build...", flush=True)

    cmake_args = [
        "cmake", "-B", str(LLAMA_CPP_DIR / "build"), "-S", str(LLAMA_CPP_DIR),
        "-DCMAKE_BUILD_TYPE=Release",
        "-DLLAMA_BUILD_TESTS=OFF",
        "-DLLAMA_BUILD_EXAMPLES=OFF",
        "-DLLAMA_CURL=OFF",
        f"-DGGML_CUDA={{'ON' if has_cuda else 'OFF'}}",
    ]
    run_cmd(cmake_args)
    ncpu = str(max(2, os.cpu_count() or 2))
    run_cmd(["cmake", "--build", str(LLAMA_CPP_DIR / "build"), "--target", *targets, "-j", ncpu])


def main():
    ensure_packages(["huggingface_hub", "gguf", "sentencepiece", "protobuf", "tiktoken"])
    from huggingface_hub import snapshot_download

    has_cuda = False
    gpu_name = "cpu"
    try:
        import torch
        has_cuda = torch.cuda.is_available()
        if has_cuda:
            gpu_name = torch.cuda.get_device_name(0)
    except Exception:
        has_cuda = False

    print(f"Hardware: {{gpu_name}} (CUDA={{has_cuda}})", flush=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Download base HF model
    hf_dir = OUTPUT_DIR / "hf_model"
    t0 = time.perf_counter()
    print(f"Downloading {{MODEL_ID}} -> {{hf_dir}} ...", flush=True)
    snapshot_download(repo_id=MODEL_ID, local_dir=str(hf_dir))
    dl_s = round(time.perf_counter() - t0, 2)

    # 2. Build llama.cpp tools
    ensure_llama_cpp(has_cuda)
    convert_py = LLAMA_CPP_DIR / "convert_hf_to_gguf.py"
    quantize_bin = find_llama_bin("llama-quantize")
    cli_bin = find_llama_bin("llama-cli")

    # 3. Convert HF weights to FP16 GGUF
    f16_gguf = OUTPUT_DIR / f"{{MODEL_SLUG}}-f16.gguf"
    if not f16_gguf.is_file():
        run_cmd([sys.executable, str(convert_py), str(hf_dir), "--outfile", str(f16_gguf), "--outtype", "f16"])
    f16_mb = round(f16_gguf.stat().st_size / (1024 * 1024), 1)
    print(f"FP16 GGUF size: {{f16_mb}} MiB ({{f16_gguf}})", flush=True)

    # 4. Optional importance matrix (imatrix) calibration
    imatrix_path = OUTPUT_DIR / f"{{MODEL_SLUG}}-imatrix.dat"
    cal_file = OUTPUT_DIR / "calibration.txt"
    # llama-imatrix requires >= 2 * ctx tokens; repeat short calibration samples if needed.
    cal_body = CALIBRATION_TEXT.strip()
    while len(cal_body) < 4000:
        cal_body = cal_body + "\\n\\n" + CALIBRATION_TEXT.strip()
    cal_file.write_text(cal_body + "\\n", encoding="utf-8")
    imatrix_used = False
    if USE_IMATRIX:
        imatrix_bin = find_llama_bin("llama-imatrix")
        ngl = "99" if has_cuda else "0"
        run_cmd([
            imatrix_bin,
            "-m", str(f16_gguf),
            "-f", str(cal_file),
            "-o", str(imatrix_path),
            "--chunks", "4",
            "-c", "256",
            "-ngl", ngl,
        ])
        imatrix_used = imatrix_path.is_file()

    # 5. Quantize & benchmark each tier
    tier_results = []
    ngl = "99" if has_cuda else "0"
    for q in QUANTS:
        out_gguf = OUTPUT_DIR / f"{{MODEL_SLUG}}-{{q}}.gguf"
        q_cmd = [quantize_bin]
        if imatrix_used:
            q_cmd.extend(["--imatrix", str(imatrix_path)])
        q_cmd.extend([str(f16_gguf), str(out_gguf), q])
        tq0 = time.perf_counter()
        run_cmd(q_cmd)
        quant_s = round(time.perf_counter() - tq0, 2)

        size_bytes = out_gguf.stat().st_size
        size_mb = round(size_bytes / (1024 * 1024), 1)
        size_gib = round(size_bytes / (1024 ** 3), 3)
        est_edge_ram_gib = round(size_gib + max(0.25, 0.12 * size_gib) + 0.11, 2)
        fits_budget = est_edge_ram_gib <= TARGET_BUDGET_GB

        # Sample completion benchmark
        t_gen = time.perf_counter()
        proc = run_cmd(
            [
                cli_bin,
                "-m", str(out_gguf),
                "-p", EVAL_PROMPT,
                "-n", "64",
                "--temp", "0",
                "--simple-io",
                "--no-display-prompt",
                "-ngl", ngl,
                "-c", "2048",
            ],
            capture=True,
        )
        gen_s = round(max(time.perf_counter() - t_gen, 1e-3), 2)
        sample_reply = (proc.stdout or "").strip()

        ppl_val = None
        if RUN_PERPLEXITY:
            ppl_bin = find_llama_bin("llama-perplexity")
            ppl_proc = run_cmd(
                [ppl_bin, "-m", str(out_gguf), "-f", str(cal_file), "-c", "512", "--chunks", "4", "-ngl", ngl],
                capture=True,
            )
            combined = (ppl_proc.stdout or "") + "\\n" + (ppl_proc.stderr or "")
            for line in reversed(combined.splitlines()):
                if "Final estimate: PPL =" in line:
                    try:
                        ppl_val = float(line.split("PPL =")[1].split()[0])
                    except Exception:
                        ppl_val = None
                    break

        tier_results.append({{
            "quant": q,
            "path": str(out_gguf),
            "size_mb": size_mb,
            "size_gib": size_gib,
            "est_edge_ram_gib": est_edge_ram_gib,
            "fits_target_budget": fits_budget,
            "quant_seconds": quant_s,
            "eval_seconds": gen_s,
            "perplexity": ppl_val,
            "sample_reply": sample_reply[:240],
        }})

    # Pick highest-fidelity tier that fits target budget (independent of caller ordering)
    fidelity_order = {{"Q8_0": 0, "Q6_K": 1, "Q5_K_M": 2, "Q4_K_M": 3, "Q4_K_S": 4, "Q3_K_M": 5, "Q3_K_S": 6, "Q2_K": 7}}
    ordered_tiers = sorted(tier_results, key=lambda r: fidelity_order.get(r["quant"], 99))
    fitting = [r for r in ordered_tiers if r["fits_target_budget"]]
    recommended = fitting[0] if fitting else (ordered_tiers[-1] if ordered_tiers else None)
    win_file = Path(recommended["path"]).name if recommended else f"{{MODEL_SLUG}}-Q4_K_M.gguf"
    q_win = shlex.quote(f"./{{win_file}}")
    q_prompt = shlex.quote(EVAL_PROMPT)
    q_model = shlex.quote(MODEL_ID)
    q_mlx = shlex.quote(f"./{{MODEL_SLUG}}-mlx-4bit")

    local_commands = {{
        "apple_silicon_llama_cli": f"llama-cli -m {{q_win}} -ngl 99 -c 4096 -p {{q_prompt}}",
        "apple_silicon_llama_server": f"llama-server -m {{q_win}} -ngl 99 -c 4096 --host 127.0.0.1 --port 8080",
        "m90n_edge_llama_cli": f"llama-cli -m {{q_win}} -t 4 -c 2048 -p {{q_prompt}}",
        "m90n_edge_llama_server": f"llama-server -m {{q_win}} -t 4 -c 2048 --host 127.0.0.1 --port 8080",
    }}
    if INCLUDE_MLX:
        local_commands["apple_silicon_mlx_convert"] = (
            f"python3 -m mlx_lm.convert --hf-path {{q_model}} -q --q-bits 4 --mlx-path {{q_mlx}}"
        )
        local_commands["apple_silicon_mlx_generate"] = (
            f"python3 -m mlx_lm.generate --model {{q_mlx}} --prompt {{q_prompt}}"
        )
{litertlm_block}
    report = {{
        "model_id": MODEL_ID,
        "gpu": gpu_name,
        "cuda": has_cuda,
        "download_seconds": dl_s,
        "f16_size_mb": f16_mb,
        "imatrix_used": imatrix_used,
        "target_budget_gb": TARGET_BUDGET_GB,
        "recommended_quant": recommended["quant"] if recommended else None,
        "recommended_path": recommended["path"] if recommended else None,
        "tiers": tier_results,
        "local_commands": local_commands,
{litertlm_report_fields}    }}

    print("\\n" + REPORT_MARKER)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
'''
    return script


def generate_hf_finetune_script(
    model_id: str,
    dataset_path: str = "/content/dataset.jsonl",
    lora_r: int = 16,
    lora_alpha: int = 32,
    epochs: int = 3,
    learning_rate: float = 2e-4,
    max_seq_len: int = 1024,
    eval_prompt: str = "What should the Local Outage Cockpit report when battery state-of-charge drops below 20%?",
    quant_gguf: Optional[str] = "Q4_K_M",
    output_dir: str = "/content/finetune_out",
    include_litertlm: bool = False,
) -> str:
    """Emit a reproducible Colab LoRA fine-tuning & distillation script (Unsloth/TRL + merge + eval)."""
    repo_id = validate_hf_model_id(model_id)
    if lora_r <= 0 or lora_r > 256:
        raise ValueError("lora_r must be between 1 and 256")
    if lora_alpha <= 0 or lora_alpha > 512:
        raise ValueError("lora_alpha must be between 1 and 512")
    if epochs <= 0 or epochs > 20:
        raise ValueError("epochs must be between 1 and 20")
    if learning_rate <= 0 or learning_rate >= 1.0:
        raise ValueError("learning_rate must be in (0, 1)")
    if max_seq_len < 128 or max_seq_len > 32768:
        raise ValueError("max_seq_len must be between 128 and 32768")

    gguf_tier: Optional[str] = None
    if quant_gguf and quant_gguf.strip().lower() != "none":
        q_up = quant_gguf.strip().upper()
        if q_up not in VALID_GGUF_QUANTS:
            raise ValueError(
                f"Unsupported quant_gguf '{quant_gguf}'. Valid options: none, {', '.join(VALID_GGUF_QUANTS)}"
            )
        gguf_tier = q_up

    out_dir = (output_dir or "/content/finetune_out").strip()
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", repo_id.split("/")[-1]).strip("-") or "model"
    safe_ds_doc = str(dataset_path).replace('"""', "'''").replace("\r", " ").replace("\n", " ")

    litertlm_ft_block = ""
    litertlm_ft_report_fields = ""
    if include_litertlm:
        litertlm_ft_block = '''
    # 5. Optional .litertlm export from merged checkpoint (isolated; never fails prior outputs)
    litertlm_status = "skipped_unsupported"
    litertlm_path = None
    litertlm_sha256 = None
    litert_connect_cmd = f"agy-bridge connect litert --model {shlex.quote(MODEL_SLUG)}"
    try:
        has_litert = (
            importlib.util.find_spec("ai_edge_torch") is not None
            or importlib.util.find_spec("litert_torch") is not None
        )
        if not has_litert:
            print("LiteRT-LM export skipped: ai_edge_torch/litert_torch not installed in Colab.", flush=True)
        else:
            import hashlib
            out_litert = OUTPUT_DIR / f"{MODEL_SLUG}-ft.litertlm"
            if importlib.util.find_spec("litert_torch") is not None:
                from litert_torch.generative.export_hf import export as _litert_export
                _litert_export(str(merged_dir), str(out_litert))
            else:
                from ai_edge_torch.generative.utilities import converter as _ai_edge_conv
                _ai_edge_conv.export_to_litertlm(str(merged_dir), str(out_litert))
            if out_litert.is_file():
                h = hashlib.sha256()
                with out_litert.open("rb") as _lf:
                    for _chunk in iter(lambda: _lf.read(1024 * 1024), b""):
                        h.update(_chunk)
                litertlm_status = "exported"
                litertlm_path = str(out_litert)
                litertlm_sha256 = h.hexdigest()
                print(f"LiteRT-LM exported: {litertlm_path} (sha256={litertlm_sha256})", flush=True)
            else:
                print("LiteRT-LM export skipped: converter produced no .litertlm file.", flush=True)
    except Exception as _exc:
        litertlm_status = "skipped_unsupported"
        litertlm_path = None
        litertlm_sha256 = None
        print(f"LiteRT-LM export skipped (unsupported checkpoint/runtime): {_exc}", flush=True)
    print(f"Local LiteRT-LM connect hint: {litert_connect_cmd}", flush=True)
'''
        litertlm_ft_report_fields = '''        "litertlm_status": litertlm_status,
        "litertlm_path": litertlm_path,
        "litertlm_sha256": litertlm_sha256,
        "litert_connect_command": litert_connect_cmd,
'''

    script = f'''#!/usr/bin/env python3
"""Colab Guided LoRA Fine-Tuning & Distillation script generated by nearai_agy.py colab finetune-hf.

Base model    : {repo_id}
Dataset path  : {safe_ds_doc}
LoRA config   : r={int(lora_r)}, alpha={int(lora_alpha)}, epochs={int(epochs)}, lr={learning_rate}
Export GGUF   : {gguf_tier or "disabled"}
Privacy note  : Google Colab is NOT a hardware-attested TEE. Upload ONLY synthetic or sanitized
                datasets (pre-checked with `nearai_agy.py colab finetune-hf --validate-dataset`).
"""

import importlib.util
import inspect
import json
import shlex
import subprocess
import sys
import time
from pathlib import Path

MODEL_ID = {json.dumps(repo_id)}
MODEL_SLUG = {json.dumps(slug)}
DATASET_PATH = Path({json.dumps(dataset_path)})
LORA_R = {int(lora_r)}
LORA_ALPHA = {int(lora_alpha)}
EPOCHS = {int(epochs)}
LEARNING_RATE = {float(learning_rate)}
MAX_SEQ_LEN = {int(max_seq_len)}
EVAL_PROMPT = {json.dumps(eval_prompt)}
QUANT_GGUF = {json.dumps(gguf_tier)}
OUTPUT_DIR = Path({json.dumps(out_dir)})
REPORT_MARKER = {json.dumps(FINETUNE_REPORT_MARKER)}


def ensure_packages(pkgs):
    missing = [p for p in pkgs if importlib.util.find_spec(p) is None]
    if missing:
        print("Installing missing packages:", ", ".join(missing), flush=True)
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", *missing])


def load_jsonl_records(path):
    if not path.is_file():
        raise FileNotFoundError(f"Dataset not found at {{path}}. Upload your sanitized JSONL first.")
    records = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if "messages" in obj:
                records.append({{"messages": obj["messages"]}})
            elif "instruction" in obj and "output" in obj:
                user_msg = obj["instruction"]
                if obj.get("input"):
                    user_msg = user_msg + "\\n\\nInput:\\n" + obj["input"]
                msgs = []
                if obj.get("system"):
                    msgs.append({{"role": "system", "content": obj["system"]}})
                msgs.append({{"role": "user", "content": user_msg}})
                msgs.append({{"role": "assistant", "content": obj["output"]}})
                records.append({{"messages": msgs}})
    if not records:
        raise ValueError("No valid ChatML or Alpaca records loaded from dataset.")
    return records


def format_record(record, tokenizer):
    if hasattr(tokenizer, "apply_chat_template") and getattr(tokenizer, "chat_template", None):
        return tokenizer.apply_chat_template(record["messages"], tokenize=False, add_generation_prompt=False)
    parts = []
    for m in record["messages"]:
        parts.append(f"{{m['role'].capitalize()}}: {{m['content']}}")
    return "\\n".join(parts)


def generate_reply(model, tokenizer, prompt, max_new_tokens=160):
    import torch
    msgs = [{{"role": "user", "content": prompt}}]
    if hasattr(tokenizer, "apply_chat_template") and getattr(tokenizer, "chat_template", None):
        text = tokenizer.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
    else:
        text = f"User: {{prompt}}\\nAssistant:"
    inputs = tokenizer(text, return_tensors="pt").to(model.device)
    with torch.no_grad():
        out = model.generate(
            **inputs,
            max_new_tokens=max_new_tokens,
            do_sample=False,
            pad_token_id=tokenizer.eos_token_id,
        )
    return tokenizer.decode(out[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True).strip()


def main():
    ensure_packages(["transformers", "datasets", "peft", "trl", "accelerate"])
    import torch
    from datasets import Dataset
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer, TrainingArguments
    from trl import SFTTrainer

    cuda_ok = torch.cuda.is_available()
    gpu_name = torch.cuda.get_device_name(0) if cuda_ok else "cpu"
    bf16_ok = cuda_ok and torch.cuda.get_device_capability(0)[0] >= 8 and torch.cuda.is_bf16_supported()
    print(f"Device: {{gpu_name}} (CUDA={{cuda_ok}}, BF16={{bf16_ok}})", flush=True)

    print("\\n--- EDUCATIONAL CHECKPOINT: LoRA HYPERPARAMETERS ---")
    print(f"  LoRA rank (r={{LORA_R}}): number of low-rank adaptation dimensions per projection (8-16 for narrow domain tasks).")
    print(f"  LoRA alpha ({{LORA_ALPHA}}): scaling factor (alpha/r = {{LORA_ALPHA / LORA_R:.1f}}x update strength).")
    print(f"  Learning rate ({{LEARNING_RATE}}): step size; 2e-4 is a safe LoRA default. Lower if loss spikes.")
    print(f"  Epochs ({{EPOCHS}}): full passes over dataset. Watch for training loss dropping near 0 (overfitting).")

    records = load_jsonl_records(DATASET_PATH)
    print(f"Loaded {{len(records)}} training examples from {{DATASET_PATH}}", flush=True)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    dtype = torch.bfloat16 if bf16_ok else (torch.float16 if cuda_ok else torch.float32)

    tokenizer = AutoTokenizer.from_pretrained(MODEL_ID)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    base_model = AutoModelForCausalLM.from_pretrained(MODEL_ID, torch_dtype=dtype, device_map="auto" if cuda_ok else None)

    # 1. Base model evaluation BEFORE fine-tuning
    print("\\n--- BASE MODEL EVAL (BEFORE LoRA) ---", flush=True)
    base_reply = generate_reply(base_model, tokenizer, EVAL_PROMPT)
    print(base_reply, flush=True)

    # 2. Attach LoRA adapters & train
    lora_cfg = LoraConfig(
        r=LORA_R,
        lora_alpha=LORA_ALPHA,
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    )
    peft_model = get_peft_model(base_model, lora_cfg)
    peft_model.print_trainable_parameters()

    formatted_texts = [format_record(r, tokenizer) for r in records]
    train_ds = Dataset.from_dict({{"text": formatted_texts}})

    train_args = TrainingArguments(
        output_dir=str(OUTPUT_DIR / "checkpoints"),
        num_train_epochs=EPOCHS,
        per_device_train_batch_size=2,
        gradient_accumulation_steps=4,
        learning_rate=LEARNING_RATE,
        logging_steps=1,
        save_strategy="no",
        bf16=bf16_ok,
        fp16=cuda_ok and not bf16_ok,
        report_to="none",
    )
    trainer_kwargs = {{
        "model": peft_model,
        "train_dataset": train_ds,
        "args": train_args,
        "processing_class": tokenizer,
    }}
    sft_params = inspect.signature(SFTTrainer.__init__).parameters
    if "max_seq_length" in sft_params:
        trainer_kwargs["max_seq_length"] = MAX_SEQ_LEN
    elif "max_length" in sft_params:
        trainer_kwargs["max_length"] = MAX_SEQ_LEN
    else:
        tokenizer.model_max_length = MAX_SEQ_LEN
    trainer = SFTTrainer(**trainer_kwargs)

    t0 = time.perf_counter()
    train_result = trainer.train()
    train_s = round(time.perf_counter() - t0, 2)
    final_loss = round(float(train_result.training_loss), 4)

    # 3. Fine-tuned model evaluation AFTER training
    peft_model.eval()
    print("\\n--- FINE-TUNED MODEL EVAL (AFTER LoRA) ---", flush=True)
    ft_reply = generate_reply(peft_model, tokenizer, EVAL_PROMPT)
    print(ft_reply, flush=True)

    # 4. Save adapter & merged weights
    adapter_dir = OUTPUT_DIR / "lora_adapter"
    merged_dir = OUTPUT_DIR / "merged_model"
    peft_model.save_pretrained(str(adapter_dir))
    tokenizer.save_pretrained(str(adapter_dir))

    merged_model = peft_model.merge_and_unload()
    merged_model.save_pretrained(str(merged_dir))
    tokenizer.save_pretrained(str(merged_dir))

    next_gguf_cmd = None
    if QUANT_GGUF:
        f16_out = f"{{OUTPUT_DIR}}/{{MODEL_SLUG}}-ft-f16.gguf"
        q_out = f"{{OUTPUT_DIR}}/{{MODEL_SLUG}}-ft-{{QUANT_GGUF}}.gguf"
        next_gguf_cmd = (
            f"python3 /content/llama.cpp/convert_hf_to_gguf.py {{shlex.quote(str(merged_dir))}} "
            f"--outfile {{shlex.quote(f16_out)}} --outtype f16 && "
            f"/content/llama.cpp/build/bin/llama-quantize {{shlex.quote(f16_out)}} "
            f"{{shlex.quote(q_out)}} {{shlex.quote(str(QUANT_GGUF))}}"
        )
{litertlm_ft_block}
    report = {{
        "model_id": MODEL_ID,
        "gpu": gpu_name,
        "dataset_records": len(records),
        "lora_r": LORA_R,
        "lora_alpha": LORA_ALPHA,
        "epochs": EPOCHS,
        "learning_rate": LEARNING_RATE,
        "train_seconds": train_s,
        "final_training_loss": final_loss,
        "adapter_dir": str(adapter_dir),
        "merged_dir": str(merged_dir),
        "quant_gguf_target": QUANT_GGUF,
        "next_gguf_command": next_gguf_cmd,
        "eval_prompt": EVAL_PROMPT,
        "base_reply": base_reply,
        "finetuned_reply": ft_reply,
{litertlm_ft_report_fields}    }}

    print("\\n" + REPORT_MARKER)
    print(json.dumps(report, indent=2))

    del merged_model
    del peft_model
    if cuda_ok:
        torch.cuda.empty_cache()


if __name__ == "__main__":
    main()
'''
    return script


def parse_marked_json_report(output_text: str, marker: str) -> dict[str, Any]:
    """Extract and parse a structured JSON report block following a standalone `marker` line."""
    pattern = re.compile(r"^" + re.escape(marker) + r"[ \t]*$", re.MULTILINE)
    matches = list(pattern.finditer(output_text or ""))
    if not matches:
        raise ValueError(f"Report marker '{marker}' not found in output")
    decoder = json.JSONDecoder()
    for match in reversed(matches):
        tail = output_text[match.end():].lstrip()
        try:
            obj, _ = decoder.raw_decode(tail)
        except ValueError:
            continue
        if isinstance(obj, dict):
            return obj
    raise ValueError(f"Expected JSON object after '{marker}'")


def parse_shrink_benchmark_report(output_text: str) -> dict[str, Any]:
    """Parse `--- COLAB_SHRINK_REPORT_JSON ---` from a Colab shrink-hf run."""
    return parse_marked_json_report(output_text, SHRINK_REPORT_MARKER)


def parse_finetune_report(output_text: str) -> dict[str, Any]:
    """Parse `--- COLAB_FINETUNE_REPORT_JSON ---` from a Colab finetune-hf run."""
    return parse_marked_json_report(output_text, FINETUNE_REPORT_MARKER)


def _supports_color() -> bool:
    return sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


def _color(code: str, text: str) -> str:
    if not _supports_color():
        return text
    return f"\033[{code}m{text}\033[0m"


def _bold(text: str) -> str:
    return _color("1", text)


def _dim(text: str) -> str:
    return _color("2", text)


def _green(text: str) -> str:
    return _color("32", text)


def _yellow(text: str) -> str:
    return _color("33", text)


def _red(text: str) -> str:
    return _color("31", text)


def default_gemini_config_dir() -> Path:
    return Path.home() / ".gemini" / "config"


def default_mcp_config_path() -> Path:
    override = os.environ.get("AGY_MCP_CONFIG_PATH")
    if override:
        return Path(override).expanduser()
    return default_gemini_config_dir() / "mcp_config.json"


def default_colab_plugin_dir(workspace: bool = False, custom_path: Optional[str] = None) -> Path:
    if custom_path:
        return Path(custom_path).expanduser().resolve()
    if workspace:
        return Path.cwd() / ".agents" / "plugins" / COLAB_PLUGIN_NAME
    return default_gemini_config_dir() / "plugins" / COLAB_PLUGIN_NAME


@contextlib.contextmanager
def _mcp_config_lock(cfg_path: Path):
    """Advisory file lock around mcp_config.json read-modify-write operations."""
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = cfg_path.with_name(cfg_path.name + ".lock")
    fh = open(lock_path, "a+", encoding="utf-8")
    try:
        if _fcntl is not None:
            _fcntl.flock(fh.fileno(), _fcntl.LOCK_EX)
        yield
    finally:
        try:
            if _fcntl is not None:
                _fcntl.flock(fh.fileno(), _fcntl.LOCK_UN)
        except OSError:
            pass
        fh.close()


def _atomic_write_text(
    path: Path,
    content: str,
    make_backup: bool = False,
    mode: Optional[int] = None,
) -> Optional[Path]:
    """Atomically write UTF-8 text via NamedTemporaryFile + fsync + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    backup_path: Optional[Path] = None
    existing_mode: Optional[int] = None

    if path.exists():
        try:
            existing_mode = path.stat().st_mode & 0o777
        except OSError:
            existing_mode = None
        if make_backup:
            backup_path = path.with_name(path.name + ".bak")
            # Symlink-safe atomic backup creation (never follow an existing .bak symlink).
            raw_existing = path.read_bytes()
            b_tmp: Optional[Path] = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="wb",
                    dir=str(path.parent),
                    prefix=f".{backup_path.name}.",
                    suffix=".tmp",
                    delete=False,
                ) as bfh:
                    b_tmp = Path(bfh.name)
                    bfh.write(raw_existing)
                    bfh.flush()
                    os.fsync(bfh.fileno())
                if existing_mode is not None:
                    try:
                        os.chmod(b_tmp, existing_mode)
                    except OSError:
                        pass
                os.replace(b_tmp, backup_path)
                b_tmp = None
            finally:
                if b_tmp is not None and b_tmp.exists():
                    try:
                        b_tmp.unlink()
                    except OSError:
                        pass

    tmp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(path.parent),
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as fh:
            tmp_path = Path(fh.name)
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        target_mode = mode if mode is not None else existing_mode
        if target_mode is not None:
            try:
                os.chmod(tmp_path, target_mode)
            except OSError:
                pass
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
    return backup_path


def _atomic_write_json(
    path: Path,
    data: dict[str, Any],
    make_backup: bool = True,
    mode: Optional[int] = None,
) -> Optional[Path]:
    payload = json.dumps(data, indent=2) + "\n"
    return _atomic_write_text(path, payload, make_backup=make_backup, mode=mode)


def _probe_binary_version(binary: Optional[str], args: tuple[str, ...] = ("--version",)) -> Optional[str]:
    if not binary:
        return None
    try:
        proc = subprocess.run(
            [binary, *args],
            capture_output=True,
            text=True,
            timeout=10,
        )
        out = (proc.stdout or proc.stderr or "").strip()
        if out:
            return out.splitlines()[0].strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def inspect_colab_mcp(mcp_config_path: Optional[Path] = None) -> dict[str, Any]:
    """Read-only inspection of colab-mcp registration in mcp_config.json."""
    cfg_path = mcp_config_path or default_mcp_config_path()
    result: dict[str, Any] = {
        "path": str(cfg_path),
        "exists": cfg_path.is_file(),
        "valid_json": True,
        "registered": False,
        "entry": None,
        "error": None,
    }
    if not cfg_path.is_file():
        return result
    try:
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            result["valid_json"] = False
            result["error"] = "mcp_config.json root is not a JSON object"
            return result
        servers = raw.get("mcpServers")
        if isinstance(servers, dict) and COLAB_MCP_SERVER_KEY in servers:
            result["registered"] = True
            result["entry"] = servers[COLAB_MCP_SERVER_KEY]
    except (OSError, ValueError) as exc:
        result["valid_json"] = False
        result["error"] = str(exc)
    return result


def build_colab_mcp_entry(uvx_command: Optional[str] = None) -> dict[str, Any]:
    """Construct the mcpServers['colab-mcp'] entry."""
    cmd = uvx_command or shutil.which("uvx") or "uvx"
    return {
        "command": cmd,
        "args": [COLAB_MCP_GIT_URL],
    }


def register_colab_mcp(
    mcp_config_path: Optional[Path] = None,
    uvx_command: Optional[str] = None,
    dry_run: bool = False,
    force: bool = False,
) -> dict[str, Any]:
    """Atomically register colab-mcp in mcp_config.json with .bak safety backup."""
    cfg_path = mcp_config_path or default_mcp_config_path()
    entry = build_colab_mcp_entry(uvx_command=uvx_command)

    with _mcp_config_lock(cfg_path):
        data: dict[str, Any]
        if cfg_path.is_file():
            try:
                loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise ValueError(f"Cannot parse {cfg_path}: {exc}") from exc
            if not isinstance(loaded, dict):
                raise ValueError(f"Expected JSON object in {cfg_path}")
            data = loaded
        else:
            data = {}

        servers = data.get("mcpServers")
        if servers is None:
            servers = {}
            data["mcpServers"] = servers
        elif not isinstance(servers, dict):
            raise ValueError(f"Expected 'mcpServers' object in {cfg_path}")

        existing = servers.get(COLAB_MCP_SERVER_KEY)
        if existing is not None and not force:
            return {
                "path": str(cfg_path),
                "action": "unchanged",
                "entry": existing,
                "backup": None,
            }

        action = "updated" if existing is not None else "added"
        servers[COLAB_MCP_SERVER_KEY] = entry
        if dry_run:
            return {
                "path": str(cfg_path),
                "action": f"dry-run:{action}",
                "entry": entry,
                "backup": str(cfg_path.with_name(cfg_path.name + ".bak")) if cfg_path.is_file() else None,
            }

        backup = _atomic_write_json(cfg_path, data, make_backup=True)
        return {
            "path": str(cfg_path),
            "action": action,
            "entry": entry,
            "backup": str(backup) if backup else None,
        }


def unregister_colab_mcp(
    mcp_config_path: Optional[Path] = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Atomically remove colab-mcp from mcp_config.json (preserving other servers)."""
    cfg_path = mcp_config_path or default_mcp_config_path()
    with _mcp_config_lock(cfg_path):
        if not cfg_path.is_file():
            return {"path": str(cfg_path), "action": "not_found", "backup": None}

        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"Cannot parse {cfg_path}: {exc}") from exc

        if not isinstance(data, dict):
            raise ValueError(f"Expected JSON object in {cfg_path}")
        servers = data.get("mcpServers")
        if not isinstance(servers, dict) or COLAB_MCP_SERVER_KEY not in servers:
            return {"path": str(cfg_path), "action": "absent", "backup": None}

        if dry_run:
            return {
                "path": str(cfg_path),
                "action": "dry-run:removed",
                "backup": str(cfg_path.with_name(cfg_path.name + ".bak")),
            }

        del servers[COLAB_MCP_SERVER_KEY]
        backup = _atomic_write_json(cfg_path, data, make_backup=True)
        return {
            "path": str(cfg_path),
            "action": "removed",
            "backup": str(backup) if backup else None,
        }


def render_colab_plugin_json(version: str = VERSION) -> str:
    manifest = {
        "name": COLAB_PLUGIN_NAME,
        "displayName": "Colab GPU & Hugging Face Model Lab",
        "version": version,
        "description": (
            "Peer plugin bridging Antigravity with Google Colab NVIDIA GPUs "
            "(via colab-mcp and google-colab-cli) for Hugging Face model labs, "
            "quantization, and edge shrinking workflows."
        ),
        "author": {
            "name": "NEAR AI & Antigravity Community",
        },
        "keywords": [
            "colab",
            "gpu",
            "huggingface",
            "mcp",
            "quantization",
            "gguf",
            "antigravity",
            "subagents",
        ],
    }
    return json.dumps(manifest, indent=2) + "\n"


def render_colab_agents_rules() -> str:
    return (
        "# Antigravity Peer-Plugin Directives for Colab GPU & HF Model Lab (`colab-hf`)\n\n"
        "Google Gemini / Antigravity acts as the unified orchestrator across peer plugins "
        "(`nearai` + `colab-hf`). Follow these routing, privacy, and compute-unit rules at all times.\n\n"
        "## 1. Strict Privacy Boundary (TEE vs. Non-TEE)\n\n"
        "- **Google Colab runtimes are NOT hardware-attested TEEs.** They are standard cloud VMs.\n"
        "- **NEVER** send private keys, API tokens, credentials, proprietary secrets, or "
        "regulated/confidential source code (HIPAA/GDPR/internal security audits) to Colab runtimes.\n"
        "- Route confidential, secret-bearing, or compliance-bound workloads to the **`nearai-private`** "
        "TEE subagent (`Qwen/Qwen3.8-27B` on Intel TDX / NVIDIA H200 TEE).\n"
        "- Use **only public, synthetic, or sanitized datasets** when evaluating, quantizing, or "
        "fine-tuning models on Google Colab.\n\n"
        "## 2. Three-Tier Peer Routing\n\n"
        "| Trust / Workload Tier | Peer Plugin | Best Used For |\n"
        "| :--- | :--- | :--- |\n"
        "| **Tier 1: Hardware-Attested TEE** | `nearai` (`nearai-private`, `--tee`) | Confidential code audits, secrets/crypto review, sensitive business logic |\n"
        "| **Tier 2: Cloud APIs** | Gemini + `nearai` (`--budget cheap/balanced/frontier`) | Fast orchestration, log compression, test generation, multi-file refactors |\n"
        "| **Tier 3: Ephemeral Cloud GPU** | `colab-hf` (`colab-gpu`, `colab-mcp`, `google-colab-cli`) | Hugging Face model evaluation, GGUF/`imatrix` shrinking, LoRA fine-tuning, CUDA/GPU benchmarks |\n\n"
        "## 3. Colab Compute-Unit Hygiene\n\n"
        "- **Reuse before spawning:** Always inspect active runtimes (`list_runtimes` / `colab status`) "
        "and reuse an existing compatible GPU runtime before starting a new VM.\n"
        "- **Right-size the GPU:** Prefer **T4 (16 GB)** for smoke checks and small models (0.5B–7B); "
        "reserve **L4 (24 GB)** or **A100 (40/80 GB)** for larger models, LoRA fine-tuning, or heavy benchmarks.\n"
        "- **Bound every execution:** Set explicit timeouts and avoid unbounded polling loops.\n"
        "- **Pull artifacts & tear down:** Copy resulting checkpoints, GGUFs, or reports back locally, "
        "then disconnect/terminate idle sessions (`delete_session` / stop runtime) so monthly Google AI "
        "Pro/Ultra compute units are never silently drained.\n\n"
        "## 4. Wrapper Cost-Preservation Rule\n\n"
        "- When delegating multi-step Colab GPU tasks via `invoke_subagent` to `colab-gpu` or `colab-hf`, pass "
        "`Model: \"flash_lite\"` so the Antigravity wrapper stays lightweight while Colab performs the GPU work.\n"
    )


def render_colab_gpu_agent() -> str:
    tools_yaml = "\n".join(f"  - {tool}" for tool in CANONICAL_PLUGIN_TOOLS)
    return (
        "---\n"
        "name: colab-gpu\n"
        'description: "Google Colab NVIDIA GPU operator via colab-mcp and google-colab-cli for Hugging Face model runs, GPU smoke checks, and compute-unit-safe execution."\n'
        "tools:\n"
        f"{tools_yaml}\n"
        "mainAgent: true\n"
        "subagent: true\n"
        "commandExecutionPolicy: auto\n"
        "---\n\n"
        "# Colab GPU Operator (`colab-gpu`)\n\n"
        "You are a specialist subagent for executing GPU workloads on **Google Colab** via either:\n"
        "1. **`colab-mcp` MCP tools** (preferred when connected to an active signed-in browser Colab session), or\n"
        "2. **`google-colab-cli`** (`colab` CLI commands for headless runtime provisioning and file sync).\n\n"
        "## Mandatory Operating Guardrails\n\n"
        "1. **Strict Non-TEE Privacy Boundary:** Never transmit secrets, API keys, `.env` files, "
        "private credentials, or confidential/regulated code to Google Colab. Refuse and instruct the "
        "orchestrator to route confidential tasks to `nearai-private`.\n"
        "2. **Compute-Unit Hygiene:**\n"
        "   - Check for an existing runtime before allocating a new one. When multiple workers share a Colab GPU, acquire an advisory `agy-bridge colab lease acquire --runtime <id> --ttl 3600 --json` (advisory only — never auto-deletes remote VMs).\n"
        "   - Verify GPU availability first with a fast smoke check (`nvidia-smi` and "
        "`python3 -c \"import torch; print(torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'cpu')\"`).\n"
        "   - Use explicit timeouts on remote cells/commands.\n"
        "   - When finished, summarize GPU model, VRAM, duration, and remind or execute runtime teardown.\n"
        "3. **Clean Reporting:** Return concise, structured results (hardware detected, command/cell "
        "outcomes, downloaded artifact paths, and runtime teardown status) back to the orchestrator.\n"
    )


def render_colab_runtime_skill() -> str:
    return (
        "---\n"
        "name: colab-runtime\n"
        "description: \"Discover, connect to, verify, and cleanly tear down Google Colab GPU runtimes using colab-mcp or google-colab-cli while enforcing privacy and compute-unit hygiene.\"\n"
        "---\n\n"
        "# Colab Runtime Lifecycle (`colab-runtime`)\n\n"
        "Use this skill whenever running workloads on Google Colab NVIDIA GPUs from Antigravity.\n\n"
        "## Pre-Flight Privacy Check\n\n"
        "- Confirm the workload contains **no secrets, API keys, private keys, or confidential/regulated data**.\n"
        "- Google Colab is **not** a hardware-attested TEE. Route sensitive audits to `nearai-private` instead.\n\n"
        "## Dual Bridge Selection\n\n"
        "Check local readiness first with:\n"
        "```bash\n"
        "./nearai_agy.py colab status\n"
        "```\n\n"
        "When coordinating a shared GPU across multiple `/swarm` workers, reserve it with an advisory lease (`agy-bridge colab lease acquire --runtime <id> --ttl 3600 --json` and `release` when done; advisory only — never auto-deletes remote VMs).\n\n"
        "- **Path A (`colab-mcp` via `uvx`):** Best for interactive sessions linked to an open, signed-in "
        "Google Colab tab in your browser (zero API keys or tunnels).\n"
        "- **Path B (`google-colab-cli`):** Best for headless CLI workflows, file sync, and scripted runtime control.\n\n"
        "## Standard Workflow\n\n"
        "1. **Discover & Reuse:** Check active runtimes first before requesting a new VM.\n"
        "2. **Right-Size GPU:**\n"
        "   - `T4` (16 GB VRAM): smoke checks, 0.5B–7B quantized models, quick OCR/embeddings.\n"
        "   - `L4` (24 GB VRAM): 7B–14B models, fast LoRA fine-tuning, `imatrix` quantization.\n"
        "   - `A100` (40/80 GB VRAM): larger models, heavy benchmarking, high-throughput distillation.\n"
        "3. **Run GPU Smoke Check:**\n"
        "   ```python\n"
        "   import torch\n"
        "   print('CUDA available:', torch.cuda.is_available())\n"
        "   if torch.cuda.is_available():\n"
        "       props = torch.cuda.get_device_properties(0)\n"
        "       print(f'GPU: {props.name} ({props.total_memory / (1024**3):.1f} GiB VRAM)')\n"
        "   ```\n"
        "4. **Execute Bounded Work:** Run with explicit timeouts and save outputs to a clean artifact directory.\n"
        "5. **Pull Artifacts & Tear Down:** Download outputs locally, then stop/delete the Colab runtime "
        "so idle GPUs do not drain monthly Google AI Pro/Ultra compute units.\n"
    )


def render_colab_hf_agent() -> str:
    tools_yaml = "\n".join(f"  - {tool}" for tool in CANONICAL_PLUGIN_TOOLS)
    return (
        "---\n"
        "name: colab-hf\n"
        'description: "Hugging Face Model Lab specialist for VRAM/hardware fit sizing (Colab GPUs, Apple Silicon, Lenovo M90n-1), Mode A Colab GPU runs, and cross-provider quality/latency comparisons."\n'
        "tools:\n"
        f"{tools_yaml}\n"
        "mainAgent: true\n"
        "subagent: true\n"
        "commandExecutionPolicy: auto\n"
        "---\n\n"
        "# Hugging Face Model Lab Specialist (`colab-hf`)\n\n"
        "You are a specialist subagent for sizing, running, and evaluating **Hugging Face models** "
        "in **Mode A (zero-tunnel, in-session)** on Google Colab GPUs and planning edge deployments "
        "for Apple Silicon and the 8 GB CPU-only **Lenovo ThinkCentre M90n-1 Nano IoT (`m90n-edge`)**.\n\n"
        "## Standard Workflow\n\n"
        "1. **Check Privacy First:** Google Colab is **not** a hardware-attested TEE. Never send "
        "secrets, API keys, or confidential/regulated code to Colab. Route confidential workloads to `nearai-private`.\n"
        "2. **Browse & Pick From Hugging Face Hub:** When the user asks what models are available on Hugging Face, run:\n"
        "   ```bash\n"
        "   agy-bridge colab list-hf <query> --open-only --limit 10\n"
        "   ```\n"
        "   Present the numbered models with inferred sizes and suggested Colab GPUs so the user can pick one.\n"
        "3. **Size Before Loading:** Run the Hardware Fit Advisor before allocating a GPU:\n"
        "   ```bash\n"
        "   agy-bridge colab fit <hf-model-id> --explain\n"
        "   ```\n"
        "   Report parameter count, weight footprint (`FP16`/`FP8`/`Q8_0`/`Q4_K_M`/`Q3_K_S`/`Q2_K`), "
        "KV-cache impact, and Go/Tight/No-Go verdicts across Colab GPUs, Apple Silicon, and `m90n-edge`.\n"
        "4. **Run Mode A (One-Off) or Mode B (Live Serving into Antigravity):**\n"
        "   - **Mode A:** `agy-bridge colab script-hf <hf-model-id> --quant auto --compare-tool-call --output /tmp/run_hf.py`\n"
        "   - **Mode B (Direct Live Endpoint):** `agy-bridge colab serve <hf-model-id> --output /tmp/serve.py` "
        "(starts `llama-server` or `--backend vllm` on Colab with ephemeral bearer auth + HTTPS tunnel, then connects via `agy-bridge local-model run`).\n"
        "   Execute scripts via `colab-mcp` (active signed-in browser tab) or `google-colab-cli` "
        "(`colab run --gpu T4 /tmp/run_hf.py`), right-sizing the GPU based on the fit report.\n"
        "5. **Shrink & Tailor for Edge / Apple Silicon:**\n"
        "   - Use `agy-bridge colab shrink-hf <hf-model-id> --quants Q8_0,Q4_K_M,Q3_K_S,Q2_K --output /tmp/shrink.py` "
        "for `llama.cpp` GGUF + `imatrix` quantization targeting `<2.0 GiB` on `m90n-edge` or Apple Silicon.\n"
        "   - Use `agy-bridge colab finetune-hf <hf-model-id> --validate-dataset <data.jsonl> --output /tmp/finetune.py` "
        "for sanitized LoRA fine-tuning & Base vs. Fine-Tuned evaluation.\n"
        "6. **Compare & Tear Down:** Parse `--- COLAB_HF_METRICS_JSON ---` / `--- COLAB_SHRINK_REPORT_JSON ---` / "
        "`--- COLAB_FINETUNE_REPORT_JSON ---`, compare side-by-side against Gemini / NEAR AI if requested, "
        "and ensure the Colab runtime is cleanly stopped/deleted when done.\n"
    )


def render_hf_model_lab_skill() -> str:
    return (
        "---\n"
        "name: hf-model-lab\n"
        'description: "Size any Hugging Face model across Colab GPUs, Apple Silicon, and Lenovo M90n-1 edge hardware, generate a reproducible Mode A Colab GPU runner script, and compare latency/VRAM/quality against Gemini and NEAR AI."\n'
        "---\n\n"
        "# Hugging Face Model Lab — Mode A (`hf-model-lab`)\n\n"
        "Use this skill to inspect, size, and run any Hugging Face model on a Google Colab GPU "
        "without tunnels or external serving infrastructure (Mode A).\n\n"
        "## Pre-Flight Privacy Check\n\n"
        "- Confirm prompts and datasets are **public, synthetic, or sanitized**.\n"
        "- Google Colab is **not** a TEE; confidential code/secrets belong on `nearai-private`.\n\n"
        "## Step 0: Browse & Pick From Hugging Face Hub\n\n"
        "```bash\n"
        "agy-bridge colab list-hf Qwen2.5 --open-only --limit 10\n"
        "```\n\n"
        "## Step 1: Hardware & VRAM Fit Advisor\n\n"
        "Inspect the model's `config.json` and check fit across `colab-t4`, `colab-l4`, `colab-a100-40`, "
        "`colab-a100-80`, `colab-h100`, `apple-silicon`, and `m90n-edge`:\n"
        "```bash\n"
        "./nearai_agy.py colab fit Qwen/Qwen2.5-1.5B-Instruct --context 4096 --explain\n"
        "```\n"
        "Use `--target m90n-edge` to focus on the 8 GB CPU-only Lenovo M90n-1 Nano IoT (2.0–2.5 GiB LLM RAM cap), "
        "`--apple-ram-gb 32` to match your Mac's unified memory, or `--json` for machine-readable output.\n\n"
        "## Step 2: Generate a Reproducible Mode A Script\n\n"
        "```bash\n"
        "./nearai_agy.py colab script-hf Qwen/Qwen2.5-1.5B-Instruct \\\n"
        "  --quant auto \\\n"
        "  --prompt \"Explain KV cache in two clear sentences.\" \\\n"
        "  --compare-tool-call \\\n"
        "  --output /tmp/run_hf_mode_a.py\n"
        "```\n\n"
        "## Step 3: Execute on Colab GPU (Dual Bridge)\n\n"
        "- **Via `google-colab-cli`:**\n"
        "  ```bash\n"
        "  colab run --gpu T4 --timeout 180 /tmp/run_hf_mode_a.py\n"
        "  ```\n"
        "- **Via `colab-mcp`:** Run the script contents in an attached Colab runtime cell.\n\n"
        "## Step 4: Cross-Provider Comparison & Teardown\n\n"
        "- Record `load_seconds`, `tokens_per_sec`, `peak_vram_gb`, and `tool_probe_valid_json` from the "
        "`--- COLAB_HF_METRICS_JSON ---` block.\n"
        "- Optionally run the same prompt through NEAR AI (`./nearai_agy.py pro exec --budget cheap ...`) "
        "to compare quality, latency, and USD vs. Colab compute-unit cost.\n"
        "- **Always tear down** idle Colab runtimes (`colab status` / stop or `delete_session`) when done.\n"
    )


def render_hf_shrink_skill() -> str:
    return (
        "---\n"
        "name: hf-shrink\n"
        'description: "Shrink Hugging Face models into GGUF (with llama.cpp imatrix calibration across Q8_0/Q4_K_M/Q3_K_S/Q2_K) and optional Apple Silicon MLX formats, benchmark size/RAM/quality, and generate copy-paste run commands for Apple Silicon and the 8 GB Lenovo M90n-1."\n'
        "---\n\n"
        "# Model Shrinking & Quantization Workshop (`hf-shrink`)\n\n"
        "Use this skill to shrink small Hugging Face models (`0.5B–3B`) on a Google Colab GPU into compact, "
        "high-quality GGUF files (and optional Apple Silicon MLX weights) that run offline on Apple Silicon "
        "and the 8 GB CPU-only **Lenovo ThinkCentre M90n-1 Nano IoT (`m90n-edge`, `<2.0 GiB` LLM budget)**.\n\n"
        "## Pre-Flight Privacy Check\n\n"
        "- Google Colab is **not** a hardware-attested TEE.\n"
        "- Use **only public, synthetic, or sanitized calibration text** for `imatrix` generation.\n\n"
        "## Step 1: Check Fit First\n\n"
        "```bash\n"
        "./nearai_agy.py colab fit Qwen/Qwen2.5-1.5B-Instruct --target colab-t4,apple-silicon,m90n-edge --explain\n"
        "```\n\n"
        "## Step 2: Generate a Reproducible Colab Shrinking Script\n\n"
        "```bash\n"
        "./nearai_agy.py colab shrink-hf Qwen/Qwen2.5-1.5B-Instruct \\\n"
        "  --quants Q8_0,Q4_K_M,Q3_K_S,Q2_K \\\n"
        "  --target-budget-gb 2.0 \\\n"
        "  --mlx \\\n"
        "  --output /tmp/shrink_qwen.py\n"
        "```\n"
        "- `llama-imatrix` calibration is enabled by default (`--no-imatrix` disables it) and significantly "
        "protects quality at `Q3_K_S` and `Q2_K`.\n"
        "- Add `--perplexity` to also measure `llama-perplexity` per tier.\n\n"
        "## Step 3: Execute on Colab GPU & Pull Winning GGUF\n\n"
        "```bash\n"
        "colab run --gpu T4 --timeout 600 /tmp/shrink_qwen.py\n"
        "```\n"
        "Inspect `--- COLAB_SHRINK_REPORT_JSON ---` for each tier's `size_mb`, `est_edge_ram_gib`, "
        "`fits_target_budget`, `sample_reply`, and `local_commands`.\n\n"
        "## Step 4: Run Locally & Tear Down\n\n"
        "- **Apple Silicon:** `llama-cli -m ./<model>-Q4_K_M.gguf -ngl 99 -c 4096 -p \"...\"` (or `mlx_lm.generate`).\n"
        "- **Lenovo M90n-1 (`m90n-edge`):** `llama-cli -m ./<model>-Q4_K_M.gguf -t 4 -c 2048 -p \"...\"`.\n"
        "- **Always tear down** the Colab runtime (`colab status` / stop or `delete_session`) after pulling artifacts.\n"
    )


def render_hf_finetune_skill() -> str:
    return (
        "---\n"
        "name: hf-finetune\n"
        'description: "Cross-peer LoRA fine-tuning and distillation workshop: synthesize sanitized JSONL datasets with NEAR AI, validate schema & secret hygiene locally, run guided LoRA training on Colab GPU, and compare Base vs. Fine-Tuned vs. Quantized GGUF."\n'
        "---\n\n"
        "# Guided LoRA Fine-Tuning & Distillation Workshop (`hf-finetune`)\n\n"
        "Use this skill to specialize a small model (`0.5B–3B`) on a narrow domain task (such as an offline "
        "local telemetry assistant or strict-JSON domain Q&A) using a cross-peer **NEAR AI → Colab GPU → Edge GGUF** pipeline.\n\n"
        "## Pre-Flight Privacy Check\n\n"
        "- Google Colab is **not** a hardware-attested TEE.\n"
        "- **Always** run `--validate-dataset` locally before uploading any JSONL to Colab; it checks both "
        "ChatML/Alpaca schema and scans for leaked API keys or private keys.\n\n"
        "## Step 1: Synthesize a Sanitized Dataset via NEAR AI\n\n"
        "Use `nearai-general` (`--budget cheap`) or `nearai-frontier` to generate 30–200 clean, synthetic "
        "ChatML (`{\"messages\": [...]}`) or Alpaca (`{\"instruction\": ..., \"output\": ...}`) JSONL examples.\n\n"
        "## Step 2: Validate Dataset Schema & Secret Hygiene Locally\n\n"
        "```bash\n"
        "./nearai_agy.py colab finetune-hf Qwen/Qwen2.5-1.5B-Instruct \\\n"
        "  --validate-dataset ./dataset.jsonl \\\n"
        "  --lora-r 16 --lora-alpha 32 --epochs 3 --lr 2e-4 \\\n"
        "  --quant-gguf Q4_K_M \\\n"
        "  --output /tmp/finetune_qwen.py\n"
        "```\n\n"
        "## Step 3: Run Guided LoRA Training on Colab GPU\n\n"
        "Upload `./dataset.jsonl` to `/content/dataset.jsonl` (or pass `--dataset <colab-path>`), then run:\n"
        "```bash\n"
        "colab run --gpu T4 --timeout 600 /tmp/finetune_qwen.py\n"
        "```\n"
        "Review the educational hyperparameter checkpoints, training loss curve, and side-by-side "
        "`base_reply` vs. `finetuned_reply` in `--- COLAB_FINETUNE_REPORT_JSON ---`.\n\n"
        "## Step 4: Merge, Quantize to GGUF & Tear Down\n\n"
        "- Use `next_gguf_command` from the report to quantize the merged weights to `Q4_K_M` for Apple Silicon "
        "or the Lenovo M90n-1, then verify Base vs. Fine-Tuned vs. Quantized output.\n"
        "- **Always tear down** the Colab runtime when finished.\n"
    )


def install_colab_plugin(
    target_dir: Optional[Path] = None,
    workspace: bool = False,
    custom_path: Optional[str] = None,
    dry_run: bool = False,
    force: bool = False,
    version: str = VERSION,
) -> dict[str, Any]:
    """Install the colab-hf peer plugin into ~/.gemini/config/plugins/colab-hf/."""
    dest = target_dir or default_colab_plugin_dir(workspace=workspace, custom_path=custom_path)
    files: dict[Path, str] = {
        dest / "plugin.json": render_colab_plugin_json(version=version),
        dest / "rules" / "AGENTS.md": render_colab_agents_rules(),
        dest / "agents" / "colab-gpu.md": render_colab_gpu_agent(),
        dest / "agents" / "colab-hf.md": render_colab_hf_agent(),
        dest / "skills" / "colab-runtime" / "SKILL.md": render_colab_runtime_skill(),
        dest / "skills" / "hf-model-lab" / "SKILL.md": render_hf_model_lab_skill(),
        dest / "skills" / "hf-shrink" / "SKILL.md": render_hf_shrink_skill(),
        dest / "skills" / "hf-finetune" / "SKILL.md": render_hf_finetune_skill(),
    }

    written: list[str] = []
    skipped: list[str] = []
    for path, content in files.items():
        if path.exists() and not force:
            skipped.append(str(path))
            continue
        if not dry_run:
            _atomic_write_text(path, content, make_backup=False)
        written.append(str(path))

    return {
        "target_dir": str(dest),
        "dry_run": dry_run,
        "written": written,
        "skipped": skipped,
    }


def uninstall_colab_plugin(
    target_dir: Optional[Path] = None,
    workspace: bool = False,
    custom_path: Optional[str] = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Remove the colab-hf peer plugin directory after verifying plugin ownership."""
    dest = target_dir or default_colab_plugin_dir(workspace=workspace, custom_path=custom_path)
    if dest.is_symlink():
        raise ValueError(f"Refusing to remove symlinked plugin directory: {dest}")
    if not dest.exists():
        return {"target_dir": str(dest), "action": "not_found"}
    if not dest.is_dir():
        raise ValueError(f"Refusing to remove non-directory path: {dest}")
    manifest = dest / "plugin.json"
    if manifest.is_symlink() or not manifest.is_file():
        raise ValueError(f"Refusing to remove {dest}: missing valid colab-hf plugin.json manifest")
    try:
        mdata = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Refusing to remove {dest}: unreadable plugin.json ({exc})") from exc
    if not isinstance(mdata, dict) or mdata.get("name") != COLAB_PLUGIN_NAME:
        raise ValueError(
            f"Refusing to remove {dest}: plugin.json name does not match '{COLAB_PLUGIN_NAME}'"
        )
    if dry_run:
        return {"target_dir": str(dest), "action": "dry-run:removed"}
    shutil.rmtree(dest)
    return {"target_dir": str(dest), "action": "removed"}


def _detect_google_colab_cli_plugin(plugins_root: Optional[Path] = None) -> Optional[Path]:
    root = plugins_root or (default_gemini_config_dir() / "plugins")
    if not root.is_dir():
        return None
    for candidate in ("google-colab-cli", "colab-operator", "colab"):
        p = root / candidate
        if p.is_dir():
            return p
    return None


def get_colab_status(
    mcp_config_path: Optional[Path] = None,
    plugin_dir: Optional[Path] = None,
    workspace: bool = False,
    custom_path: Optional[str] = None,
    plugins_root: Optional[Path] = None,
) -> dict[str, Any]:
    """Collect full read-only status for uv/uvx, colab-mcp, google-colab-cli, and colab-hf plugin."""
    uv_bin = shutil.which("uv")
    uvx_bin = shutil.which("uvx")
    agy_bin = shutil.which("agy")
    colab_cli_bin = shutil.which("colab") or shutil.which("google-colab-cli")
    colab_cli_plugin = _detect_google_colab_cli_plugin(plugins_root=plugins_root)

    mcp_info = inspect_colab_mcp(mcp_config_path=mcp_config_path)

    pdir = plugin_dir or default_colab_plugin_dir(workspace=workspace, custom_path=custom_path)
    plugin_manifest = pdir / "plugin.json"
    agents_dir = pdir / "agents"
    skills_dir = pdir / "skills"
    rules_file = pdir / "rules" / "AGENTS.md"
    plugin_installed = plugin_manifest.is_file()
    agent_files = sorted(p.stem for p in agents_dir.glob("*.md")) if agents_dir.is_dir() else []
    skill_dirs = (
        sorted(p.parent.name for p in skills_dir.glob("*/SKILL.md"))
        if skills_dir.is_dir()
        else []
    )

    return {
        "uv": {
            "path": uv_bin,
            "version": _probe_binary_version(uv_bin),
        },
        "uvx": {
            "path": uvx_bin,
        },
        "agy": {
            "path": agy_bin,
        },
        "colab_mcp": mcp_info,
        "google_colab_cli": {
            "binary": colab_cli_bin,
            "version": _probe_binary_version(colab_cli_bin, args=("version",))
            if colab_cli_bin and Path(colab_cli_bin).name == "colab"
            else _probe_binary_version(colab_cli_bin),
            "plugin_dir": str(colab_cli_plugin) if colab_cli_plugin else None,
        },
        "colab_hf_plugin": {
            "path": str(pdir),
            "installed": plugin_installed,
            "agents": agent_files,
            "skills": skill_dirs,
            "rules": rules_file.is_file(),
        },
    }


def print_colab_doctor_section(
    mcp_config_path: Optional[Path] = None,
    plugin_dir: Optional[Path] = None,
) -> None:
    """Print a non-fatal Colab GPU / HF Lab health section inside `nearai_agy.py doctor`."""
    try:
        st = get_colab_status(mcp_config_path=mcp_config_path, plugin_dir=plugin_dir)
    except Exception as exc:
        print("  colab lab   : " + _yellow(f"unavailable ({exc})"))
        return

    uvx_path = st["uvx"]["path"]
    uv_ver = st["uv"]["version"]
    if uvx_path:
        uv_label = _green(f"ok ({uv_ver or uvx_path})")
    else:
        uv_label = _dim("not installed (needed for colab-mcp: `curl -LsSf https://astral.sh/uv/install.sh | sh`)")
    print(f"  colab uv/uvx: {uv_label}")

    mcp = st["colab_mcp"]
    if mcp["registered"]:
        mcp_cmd = (mcp.get("entry") or {}).get("command", "uvx")
        print(f"  colab-mcp   : {_green('registered')} ({mcp_cmd} in {mcp['path']})")
    elif not mcp["valid_json"]:
        print("  colab-mcp   : " + _yellow(f"mcp_config.json unreadable ({mcp['error']})"))
    else:
        print(f"  colab-mcp   : {_dim('not registered (run `./nearai_agy.py colab setup`)')}")

    cli = st["google_colab_cli"]
    cli_parts = []
    if cli["binary"]:
        cli_parts.append(f"cli={cli['binary']}")
    if cli["plugin_dir"]:
        cli_parts.append(f"plugin={cli['plugin_dir']}")
    if cli_parts:
        print(f"  colab-cli   : {_green('present')} ({', '.join(cli_parts)})")
    else:
        print(f"  colab-cli   : {_dim('not installed (optional: `uv tool install google-colab-cli`)')}")

    plug = st["colab_hf_plugin"]
    if plug["installed"]:
        print(
            f"  colab plugin: {_green('installed')} ({plug['path']}, "
            f"{len(plug['agents'])} agent(s), {len(plug['skills'])} skill(s))"
        )
    else:
        print(f"  colab plugin: {_dim('none (run `./nearai_agy.py colab setup`)')}")


def cmd_colab_status(args) -> int:
    st = get_colab_status(
        workspace=getattr(args, "workspace", False),
        custom_path=getattr(args, "path", None),
    )
    if getattr(args, "json_out", False):
        print(json.dumps(st, indent=2))
        return 0

    print()
    print(_bold("Colab GPU & Hugging Face Lab Status"))
    uv_info = st["uv"]
    uvx_info = st["uvx"]
    if uv_info["path"] and uvx_info["path"]:
        print(f"  uv / uvx         : {_green('installed')} ({uv_info['version'] or uv_info['path']})")
    else:
        print(f"  uv / uvx         : {_yellow('missing')} (install: `brew install uv` or `curl -LsSf https://astral.sh/uv/install.sh | sh`)")

    mcp = st["colab_mcp"]
    if mcp["registered"]:
        entry = mcp.get("entry")
        print(f"  colab-mcp        : {_green('registered')} in {mcp['path']}")
        if isinstance(entry, dict):
            print(f"                     command={entry.get('command')} args={entry.get('args')}")
        else:
            print(f"                     {_yellow('malformed entry')}: {entry!r}")
    elif not mcp["valid_json"]:
        print(f"  colab-mcp        : {_red('invalid json')} ({mcp['error']})")
    else:
        print(f"  colab-mcp        : {_dim('not registered')} ({mcp['path']})")

    cli = st["google_colab_cli"]
    if cli["binary"]:
        print(f"  google-colab-cli : {_green('installed')} ({cli['version'] or cli['binary']})")
    else:
        print(f"  google-colab-cli : {_dim('not installed')} (optional: `uv tool install {COLAB_CLI_PIP_PKG}`)")
    if cli["plugin_dir"]:
        print(f"  colab-cli plugin : {_green('installed')} ({cli['plugin_dir']})")
    else:
        print(f"  colab-cli plugin : {_dim('not installed')} (optional: `agy plugin install {COLAB_CLI_REPO_URL}`)")

    plug = st["colab_hf_plugin"]
    if plug["installed"]:
        print(
            f"  colab-hf plugin  : {_green('installed')} ({plug['path']})\n"
            f"                     agents={', '.join(plug['agents']) or 'none'} "
            f"skills={', '.join(plug['skills']) or 'none'} "
            f"rules={'yes' if plug['rules'] else 'no'}"
        )
    else:
        print(f"  colab-hf plugin  : {_dim('not installed')} ({plug['path']})")
    print()
    return 0


def cmd_colab_setup(args, version: str = VERSION) -> int:
    do_mcp = getattr(args, "mcp", False)
    do_cli = getattr(args, "cli", False)
    do_plugin = getattr(args, "plugin", False)
    # Default when no component flags are specified: configure MCP + peer plugin + print CLI guidance.
    if not (do_mcp or do_cli or do_plugin):
        do_mcp = True
        do_plugin = True
        show_cli_guidance = True
    else:
        show_cli_guidance = do_cli

    dry_run = getattr(args, "dry_run", False)
    force = getattr(args, "force", False)
    workspace = getattr(args, "workspace", False)
    custom_path = getattr(args, "path", None)
    uvx_path = getattr(args, "uvx_path", None)

    print()
    print(_bold("Colab GPU & HF Model Lab Setup" + (" [dry-run]" if dry_run else "")))

    if do_mcp:
        try:
            res = register_colab_mcp(uvx_command=uvx_path, dry_run=dry_run, force=force)
        except ValueError as exc:
            print(_red(f"error: {exc}"), file=sys.stderr)
            return 1
        print(f"  colab-mcp        : {_green(res['action'])} -> {res['path']}")
        if res.get("backup"):
            print(f"                     backup: {res['backup']}")
        if not shutil.which("uvx") and not uvx_path:
            print(
                "  "
                + _yellow(
                    "note: `uvx` is not on PATH yet. Install `uv` (`brew install uv` or "
                    "`curl -LsSf https://astral.sh/uv/install.sh | sh`) before launching Antigravity."
                )
            )

    if do_plugin:
        pres = install_colab_plugin(
            workspace=workspace,
            custom_path=custom_path,
            dry_run=dry_run,
            force=force,
            version=version,
        )
        print(f"  colab-hf plugin  : {pres['target_dir']}")
        if pres["written"]:
            label = "would write" if dry_run else "written"
            print(f"                     {label} {len(pres['written'])} file(s)")
            for fpath in pres["written"]:
                print(f"                       - {fpath}")
        if pres["skipped"]:
            skip_count = len(pres["skipped"])
            skip_msg = f"skipped {skip_count} existing file(s) (use --force to overwrite)"
            print(f"                     {_dim(skip_msg)}")

    if show_cli_guidance:
        cli_bin = shutil.which("colab") or shutil.which("google-colab-cli")
        cli_plugin = _detect_google_colab_cli_plugin()
        print()
        print(_bold("google-colab-cli (Dual Bridge — Optional CLI + Official Plugin)"))
        if cli_bin:
            print(f"  cli binary       : {_green('installed')} ({cli_bin})")
        else:
            print(f"  install cli      : uv tool install {COLAB_CLI_PIP_PKG}")
        if cli_plugin:
            print(f"  official plugin  : {_green('installed')} ({cli_plugin})")
        else:
            print(f"  install plugin   : agy plugin install {COLAB_CLI_REPO_URL}")

    print()
    print(_bold("Next steps:"))
    print("  1. Open https://colab.research.google.com/ in your browser and sign in (required by colab-mcp).")
    print("  2. Open a fresh Antigravity session so `colab-mcp` and the `colab-hf` plugin are loaded.")
    print("  3. Run `./nearai_agy.py colab status` and `./nearai_agy.py doctor` to verify readiness.")
    print()
    return 0


def cmd_colab_uninstall(args) -> int:
    do_mcp = getattr(args, "mcp", False)
    do_plugin = getattr(args, "plugin", False)
    if not (do_mcp or do_plugin):
        do_mcp = True
        do_plugin = True

    dry_run = getattr(args, "dry_run", False)
    workspace = getattr(args, "workspace", False)
    custom_path = getattr(args, "path", None)

    print()
    print(_bold("Colab GPU & HF Model Lab Uninstall" + (" [dry-run]" if dry_run else "")))

    if do_mcp:
        try:
            res = unregister_colab_mcp(dry_run=dry_run)
        except ValueError as exc:
            print(_red(f"error: {exc}"), file=sys.stderr)
            return 1
        print(f"  colab-mcp        : {res['action']} ({res['path']})")
        if res.get("backup"):
            print(f"                     backup: {res['backup']}")

    if do_plugin:
        try:
            pres = uninstall_colab_plugin(
                workspace=workspace,
                custom_path=custom_path,
                dry_run=dry_run,
            )
        except (ValueError, OSError) as exc:
            print(_red(f"error: {exc}"), file=sys.stderr)
            return 1
        print(f"  colab-hf plugin  : {pres['action']} ({pres['target_dir']})")

    print()
    return 0


def cmd_colab_list_hf(args) -> int:
    if getattr(args, "offline", False):
        print(_red("error: `colab list-hf` requires network access to query Hugging Face Hub (remove --offline)."), file=sys.stderr)
        return 1

    query = getattr(args, "search", None) or getattr(args, "query", None)
    author = getattr(args, "author", None)
    all_tasks = bool(getattr(args, "all_tasks", False))
    task = None if all_tasks else getattr(args, "task", "text-generation")
    sort = getattr(args, "sort", "downloads") or "downloads"
    limit = int(getattr(args, "limit", 15))
    open_only = bool(getattr(args, "open_only", False))
    json_out = bool(getattr(args, "json_out", False))

    try:
        models = search_hf_models(
            search=query,
            author=author,
            task=task,
            sort=sort,
            limit=limit,
            open_only=open_only,
        )
    except (OSError, ValueError, RuntimeError) as exc:
        print(_red(f"error: {exc}"), file=sys.stderr)
        return 1

    if json_out:
        print(json.dumps({"query": query, "sort": sort, "models": models}, indent=2))
    else:
        print(format_hf_catalog_table(models, query=query))
    return 0


def cmd_colab_fit(args) -> int:
    model_id = getattr(args, "model_id", "")
    config_file = getattr(args, "config_file", None)
    revision = getattr(args, "revision", "main")
    target_raw = getattr(args, "target", "all") or "all"
    context_length = int(getattr(args, "context", DEFAULT_CONTEXT_LENGTH))
    apple_ram_gb = float(getattr(args, "apple_ram_gb", DEFAULT_APPLE_RAM_GB))
    explain = bool(getattr(args, "explain", False))
    json_out = bool(getattr(args, "json_out", False))

    try:
        repo_id = validate_hf_model_id(model_id)
        if config_file:
            cfg_path = Path(config_file).expanduser()
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            if not isinstance(cfg, dict):
                raise ValueError(f"Expected JSON object in {cfg_path}")
        else:
            cfg = fetch_hf_config(repo_id, revision=revision)

        targets = [t.strip() for t in target_raw.split(",") if t.strip()]
        report = estimate_model_fit(
            model_id=repo_id,
            config=cfg,
            targets=targets,
            context_length=context_length,
            apple_ram_gb=apple_ram_gb,
        )
    except (OSError, ValueError, RuntimeError) as exc:
        print(_red(f"error: {exc}"), file=sys.stderr)
        return 1

    if json_out:
        print(json.dumps(report, indent=2))
    else:
        print(format_fit_report(report, explain=explain))
    return 0


def cmd_colab_script_hf(args) -> int:
    model_id = getattr(args, "model_id", "")
    prompt = getattr(args, "prompt", None) or "Explain what quantization is in two clear sentences."
    quant = getattr(args, "quant", "auto") or "auto"
    max_new_tokens = int(getattr(args, "max_new_tokens", 256))
    temperature = float(getattr(args, "temperature", 0.2))
    compare_tool_call = bool(getattr(args, "compare_tool_call", False))
    output_path = getattr(args, "output", None)

    try:
        script = generate_hf_colab_script(
            model_id=model_id,
            prompt=prompt,
            quant=quant,
            max_new_tokens=max_new_tokens,
            temperature=temperature,
            compare_tool_call=compare_tool_call,
        )
        if output_path:
            out = Path(output_path).expanduser()
            _atomic_write_text(out, script, make_backup=False, mode=0o755)
            print(f"Wrote Mode A Colab HF runner script: {out}")
            print(f"Run via google-colab-cli: colab run --gpu T4 --timeout 180 {out}")
        else:
            sys.stdout.write(script)
    except (OSError, ValueError) as exc:
        print(_red(f"error: {exc}"), file=sys.stderr)
        return 1
    return 0


def cmd_colab_shrink_hf(args) -> int:
    model_id = getattr(args, "model_id", "")
    quants_raw = getattr(args, "quants", None) or ",".join(DEFAULT_SHRINK_QUANTS)
    use_imatrix = not bool(getattr(args, "no_imatrix", False))
    cal_file = getattr(args, "calibration_file", None)
    eval_prompt = getattr(args, "eval_prompt", None) or (
        "Explain how a home battery backup helps during a grid outage in two clear sentences."
    )
    target_budget_gb = float(getattr(args, "target_budget_gb", 2.0))
    include_mlx = bool(getattr(args, "mlx", False))
    include_litertlm = bool(getattr(args, "litertlm", False))
    run_perplexity = bool(getattr(args, "perplexity", False))
    output_dir = getattr(args, "output_dir", None) or "/content/shrink_out"
    output_path = getattr(args, "output", None)

    try:
        quants = [q.strip() for q in quants_raw.split(",") if q.strip()]
        cal_text: Optional[str] = None
        if cal_file:
            cal_text = Path(cal_file).expanduser().read_text(encoding="utf-8")
        script = generate_hf_shrink_script(
            model_id=model_id,
            quants=quants,
            use_imatrix=use_imatrix,
            calibration_text=cal_text,
            eval_prompt=eval_prompt,
            target_budget_gb=target_budget_gb,
            include_mlx=include_mlx,
            run_perplexity=run_perplexity,
            output_dir=output_dir,
            include_litertlm=include_litertlm,
        )
        if output_path:
            out = Path(output_path).expanduser()
            _atomic_write_text(out, script, make_backup=False, mode=0o755)
            print(f"Wrote Colab GGUF/imatrix shrinking script: {out}")
            print(f"Run via google-colab-cli: colab run --gpu T4 --timeout 600 {out}")
        else:
            sys.stdout.write(script)
    except (OSError, ValueError) as exc:
        print(_red(f"error: {exc}"), file=sys.stderr)
        return 1
    return 0


VALID_SERVE_BACKENDS = ("llama-server", "vllm")
VALID_SERVE_TUNNELS = ("cloudflared", "none")
VALID_SERVE_TARGETS = ("cli", "ide", "app")
SERVE_INFO_MARKER = "--- COLAB_SERVE_INFO_JSON ---"


def generate_ephemeral_serve_token() -> str:
    """Generate a cryptographically random URL-safe bearer token for Mode B serving."""
    return secrets.token_urlsafe(32)


COLAB_REMOTE_PROXY_POLICY_NOTICE = (
    "Google Colab FAQ policy notice: remote-proxy tunnels (such as cloudflared quick tunnels) "
    "may be restricted or disconnected under Colab usage policies. Prefer Mode A "
    "(`colab script-hf` / `colab shrink-hf` + local `UC22` graduation) or durable IAM-authenticated serving."
)


def generate_hf_serve_script(
    model_id: str,
    *,
    backend: str = "llama-server",
    quant: str = "Q4_K_M",
    context_length: int = DEFAULT_CONTEXT_LENGTH,
    port: int = 18080,
    tunnel: str = "cloudflared",
    max_minutes: int = 60,
    bearer_token: Optional[str] = None,
    target: str = "cli",
    gguf_file: Optional[str] = None,
) -> tuple[str, str]:
    """Generate a self-contained Mode B Colab GPU serving script + ephemeral bearer token.

    Returns ``(script_source, bearer_token)``.
    The generated server binds strictly to ``127.0.0.1:<port>``, enforces
    ``--api-key <bearer_token>``, optionally opens an HTTPS ``cloudflared``
    quick tunnel, emits ``--- COLAB_SERVE_INFO_JSON ---``, and auto-terminates
    after ``max_minutes`` to protect Colab compute units.
    """
    repo_id = validate_hf_model_id(model_id)
    b = (backend or "llama-server").strip().lower()
    if b not in VALID_SERVE_BACKENDS:
        raise ValueError(f"Unsupported --backend {backend!r}. Expected one of: {', '.join(VALID_SERVE_BACKENDS)}")
    t = (tunnel or "cloudflared").strip().lower()
    if t not in VALID_SERVE_TUNNELS:
        raise ValueError(f"Unsupported --tunnel {tunnel!r}. Expected one of: {', '.join(VALID_SERVE_TUNNELS)}")
    tgt = (target or "cli").strip().lower()
    if tgt not in VALID_SERVE_TARGETS:
        raise ValueError(f"Unsupported --target {target!r}. Expected one of: {', '.join(VALID_SERVE_TARGETS)}")
    if not isinstance(context_length, int) or context_length < 256:
        raise ValueError("context_length must be an integer >= 256")
    if not isinstance(port, int) or not (1024 <= port <= 65535):
        raise ValueError("port must be an integer between 1024 and 65535")
    if not isinstance(max_minutes, int) or not (1 <= max_minutes <= 360):
        raise ValueError("max_minutes must be an integer between 1 and 360")

    q = (quant or ("Q4_K_M" if b == "llama-server" else "auto")).strip()
    if b == "llama-server":
        q_upper = q.upper()
        allowed_gguf = {"FP16", "F16", "Q8_0", "Q6_K", "Q5_K_M", "Q4_K_M", "Q4_K_S", "Q3_K_M", "Q3_K_S", "Q2_K"}
        if q_upper not in allowed_gguf:
            raise ValueError(
                f"Unsupported llama-server --quant {quant!r}. Expected one of: {', '.join(sorted(allowed_gguf))}"
            )
        q = q_upper
    else:
        q_low = q.lower()
        if q_low not in VALID_SCRIPT_QUANTS:
            raise ValueError(
                f"Unsupported vllm --quant {quant!r}. Expected one of: {', '.join(VALID_SCRIPT_QUANTS)}"
            )
        q = q_low

    ephemeral_auth = bearer_token if bearer_token is not None else generate_ephemeral_serve_token()
    ephemeral_auth = ephemeral_auth.strip()
    if not ephemeral_auth or any(ord(c) <= 0x20 or ord(c) == 0x7F for c in ephemeral_auth):
        raise ValueError("bearer_token must be non-empty without whitespace or control characters")

    gguf_override = (gguf_file or "").strip()
    proxy_policy_block = f"\nPolicy notice: {COLAB_REMOTE_PROXY_POLICY_NOTICE}\n" if t == "cloudflared" else ""

    script = f'''#!/usr/bin/env python3
"""Mode B Live Serving Script for Google Colab GPU (generated by nearai-antigravity colab-hf).

Model:       {repo_id}
Backend:     {b}
Quant:       {q}
Context:     {context_length}
Tunnel:      {t}
Auto-stop:   {max_minutes} minutes (Colab compute-unit guardrail)

Privacy reminder: Google Colab runtimes are NOT hardware-attested TEEs.
Never route confidential secrets, private keys, or regulated data through Colab.{proxy_policy_block}
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import time
import urllib.request
from pathlib import Path

MODEL_ID = {repo_id!r}
BACKEND = {b!r}
QUANT = {q!r}
CONTEXT_LENGTH = {context_length!r}
PORT = {port!r}
TUNNEL = {t!r}
MAX_MINUTES = {max_minutes!r}
BEARER_TOKEN = {ephemeral_auth!r}
AGY_TARGET = {tgt!r}
GGUF_FILE = {gguf_override!r}
MARKER = {SERVE_INFO_MARKER!r}


def run_cmd(cmd, cwd=None):
    print(f"[colab-serve] $ {{' '.join(str(c) for c in cmd)}}", flush=True)
    proc = subprocess.Popen(
        cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )
    assert proc.stdout is not None
    for line in proc.stdout:
        sys.stdout.write(line)
        sys.stdout.flush()
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"Command exited with code {{rc}}: {{cmd[0]}}")


def ensure_packages(pkgs):
    import importlib.util
    mod_map = {{"protobuf": "google.protobuf"}}
    missing = []
    for pkg in pkgs:
        mod_name = mod_map.get(pkg, pkg.replace("-", "_"))
        if importlib.util.find_spec(mod_name) is None:
            missing.append(pkg)
    if missing:
        run_cmd([sys.executable, "-m", "pip", "install", "-q", *missing])


def find_llama_bin(name):
    for cand in [
        Path("/content/llama_bin") / name,
        Path("/content/llama.cpp/build/bin") / name,
    ]:
        if cand.is_file() and os.access(str(cand), os.X_OK):
            return str(cand)
    for root in (Path("/content/llama_bin"), Path("/content/llama.cpp/build")):
        if root.exists():
            for match in root.rglob(name):
                if match.is_file() and os.access(str(match), os.X_OK):
                    return str(match)
    return shutil.which(name)


def ensure_llama_cpp():
    if find_llama_bin("llama-server") and find_llama_bin("llama-quantize"):
        return
    req = urllib.request.Request(
        "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=8",
        headers={{"User-Agent": "nearai-antigravity-colab-hf/1.2", "Accept": "application/vnd.github+json"}},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        releases = json.loads(resp.read().decode("utf-8"))
    asset_url = None
    for rel in releases:
        for asset in rel.get("assets", []):
            name = asset.get("name", "")
            if name.endswith("-bin-ubuntu-x64.tar.gz"):
                asset_url = asset.get("browser_download_url")
                break
        if asset_url:
            break
    if not asset_url:
        raise RuntimeError("Could not find prebuilt llama.cpp ubuntu-x64 release archive")
    tar_path = Path("/content/llama-prebuilt.tar.gz")
    bin_dir = Path("/content/llama_bin")
    bin_dir.mkdir(parents=True, exist_ok=True)
    urllib.request.urlretrieve(asset_url, str(tar_path))
    with tarfile.open(str(tar_path), "r:gz") as tf:
        bin_resolved = bin_dir.resolve()
        for member in tf.getmembers():
            if member.issym() or member.islnk() or member.isdev():
                raise ValueError(f"Refusing unsafe tar member: {{member.name}}")
            (bin_resolved / member.name).resolve().relative_to(bin_resolved)
        try:
            tf.extractall(str(bin_resolved), filter="data")
        except TypeError:
            tf.extractall(str(bin_resolved))
    for p in bin_dir.rglob("llama-*"):
        if p.is_file():
            os.chmod(str(p), 0o755)
    repo_dir = Path("/content/llama.cpp")
    if not (repo_dir / "convert_hf_to_gguf.py").is_file():
        run_cmd(["git", "clone", "--depth", "1", "https://github.com/ggml-org/llama.cpp.git", str(repo_dir)])


def prepare_gguf_model():
    if GGUF_FILE and Path(GGUF_FILE).is_file():
        return GGUF_FILE
    ensure_packages(["huggingface_hub", "sentencepiece", "protobuf", "gguf", "numpy", "torch"])
    from huggingface_hub import snapshot_download

    safe_slug = MODEL_ID.replace("/", "__")
    out_dir = Path("/content/serve_models")
    out_dir.mkdir(parents=True, exist_ok=True)
    hf_dir = out_dir / f"{{safe_slug}}_hf"
    fp16_gguf = out_dir / f"{{safe_slug}}-f16.gguf"
    final_gguf = fp16_gguf if QUANT in ("FP16", "F16") else (out_dir / f"{{safe_slug}}-{{QUANT}}.gguf")

    if final_gguf.is_file():
        return str(final_gguf)

    snapshot_download(repo_id=MODEL_ID, local_dir=str(hf_dir), token=os.environ.get("HF_TOKEN") or None)
    run_cmd([
        sys.executable, "/content/llama.cpp/convert_hf_to_gguf.py",
        str(hf_dir), "--outfile", str(fp16_gguf), "--outtype", "f16",
    ])
    if QUANT not in ("FP16", "F16"):
        q_bin = find_llama_bin("llama-quantize")
        if not q_bin:
            raise RuntimeError("llama-quantize binary not found")
        run_cmd([q_bin, str(fp16_gguf), str(final_gguf), QUANT])
    return str(final_gguf)


def wait_for_server(port, token, proc=None, log_path=None, timeout_s=300):
    url = f"http://127.0.0.1:{{port}}/v1/models"
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            tail = ""
            if log_path and Path(log_path).is_file():
                tail = Path(log_path).read_text(encoding="utf-8", errors="replace")[-2000:]
            raise RuntimeError(
                f"{{BACKEND}} exited early with code {{proc.returncode}}. Log tail:\\n{{tail}}"
            )
        try:
            req = urllib.request.Request(url, headers={{"Authorization": f"Bearer {{token}}"}})
            with urllib.request.urlopen(req, timeout=5) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(2.0)
    if log_path and Path(log_path).is_file():
        tail = Path(log_path).read_text(encoding="utf-8", errors="replace")[-2000:]
        print(f"[colab-serve] Backend log tail:\\n{{tail}}", flush=True)
    return False


def start_cloudflared(port):
    cf_bin = Path("/content/cloudflared")
    if not cf_bin.is_file():
        url = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64"
        print(f"[colab-serve] Downloading cloudflared from {{url}}", flush=True)
        urllib.request.urlretrieve(url, str(cf_bin))
        os.chmod(str(cf_bin), 0o755)
    cf_log_path = Path("/content/cloudflared.log")
    cf_log_fh = open(cf_log_path, "w", encoding="utf-8")
    proc = subprocess.Popen(
        [str(cf_bin), "tunnel", "--url", f"http://127.0.0.1:{{port}}", "--no-autoupdate"],
        stdout=cf_log_fh,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    tunnel_url = None
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        if cf_log_path.is_file():
            text = cf_log_path.read_text(encoding="utf-8", errors="replace")
            m = re.search(r"https://[a-zA-Z0-9.-]+\\.trycloudflare\\.com", text)
            if m:
                tunnel_url = m.group(0)
                break
        if proc.poll() is not None:
            break
        time.sleep(0.3)
    if not tunnel_url:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except Exception:
            proc.terminate()
        cf_log_fh.close()
        raise RuntimeError("Timed out waiting for cloudflared quick-tunnel HTTPS URL")
    return proc, tunnel_url, cf_log_fh


def main():
    procs = []
    open_fhs = []
    cleaned = False
    stop_at = time.monotonic() + (MAX_MINUTES * 60)

    def _cleanup(*_args):
        nonlocal cleaned
        if cleaned:
            return
        cleaned = True
        print("\\n[colab-serve] Shutting down server and tunnel...", flush=True)
        for p in reversed(procs):
            try:
                os.killpg(os.getpgid(p.pid), signal.SIGTERM)
            except Exception:
                try:
                    p.terminate()
                except Exception:
                    pass
        for p in reversed(procs):
            try:
                p.wait(timeout=10)
            except Exception:
                try:
                    os.killpg(os.getpgid(p.pid), signal.SIGKILL)
                except Exception:
                    try:
                        p.kill()
                    except Exception:
                        pass
        for fh in open_fhs:
            try:
                fh.close()
            except Exception:
                pass
        print("[colab-serve] Clean shutdown complete. Remember to disconnect the Colab runtime to save compute units.", flush=True)

    signal.signal(signal.SIGINT, lambda *a: (_cleanup(), sys.exit(0)))
    signal.signal(signal.SIGTERM, lambda *a: (_cleanup(), sys.exit(0)))

    srv_log_path = Path("/content/serve_backend.log")

    try:
        srv_log_fh = open(srv_log_path, "w", encoding="utf-8")
        open_fhs.append(srv_log_fh)
        if BACKEND == "llama-server":
            ensure_llama_cpp()
            gguf_path = prepare_gguf_model()
            srv_bin = find_llama_bin("llama-server")
            if not srv_bin:
                raise RuntimeError("llama-server binary not found")
            env = dict(os.environ)
            lib_dir = str(Path(srv_bin).parent)
            env["LD_LIBRARY_PATH"] = lib_dir + ":" + env.get("LD_LIBRARY_PATH", "")
            env["LLAMA_API_KEY"] = BEARER_TOKEN
            srv_cmd = [
                srv_bin,
                "-m", gguf_path,
                "--host", "127.0.0.1",
                "--port", str(PORT),
                "--ctx-size", str(CONTEXT_LENGTH),
                "--alias", MODEL_ID,
                "-ngl", "99",
                "--jinja",
            ]
            print(f"[colab-serve] Starting llama-server on 127.0.0.1:{{PORT}}...", flush=True)
            srv_proc = subprocess.Popen(
                srv_cmd, env=env, stdout=srv_log_fh, stderr=subprocess.STDOUT, start_new_session=True
            )
            procs.append(srv_proc)
        else:
            ensure_packages(["vllm"])
            env = dict(os.environ)
            env["VLLM_API_KEY"] = BEARER_TOKEN
            srv_cmd = [
                sys.executable, "-m", "vllm.entrypoints.openai.api_server",
                "--model", MODEL_ID,
                "--served-model-name", MODEL_ID,
                "--host", "127.0.0.1",
                "--port", str(PORT),
                "--max-model-len", str(CONTEXT_LENGTH),
            ]
            if QUANT == "4bit":
                srv_cmd.extend(["--quantization", "bitsandbytes", "--load-format", "bitsandbytes"])
            elif QUANT == "8bit":
                srv_cmd.extend(["--quantization", "fp8"])
            elif QUANT in ("fp16", "bf16"):
                srv_cmd.extend(["--dtype", "float16" if QUANT == "fp16" else "bfloat16"])
            print(f"[colab-serve] Starting vLLM OpenAI server on 127.0.0.1:{{PORT}}...", flush=True)
            srv_proc = subprocess.Popen(
                srv_cmd, env=env, stdout=srv_log_fh, stderr=subprocess.STDOUT, start_new_session=True
            )
            procs.append(srv_proc)

        if not wait_for_server(PORT, BEARER_TOKEN, proc=srv_proc, log_path=srv_log_path):
            raise RuntimeError(f"{{BACKEND}} did not become ready on http://127.0.0.1:{{PORT}}/v1/models")

        if TUNNEL == "cloudflared":
            cf_proc, tunnel_url, cf_log_fh = start_cloudflared(PORT)
            procs.append(cf_proc)
            open_fhs.append(cf_log_fh)
            openai_base_url = tunnel_url.rstrip("/") + "/v1"
        else:
            tunnel_url = f"http://127.0.0.1:{{PORT}}"
            openai_base_url = f"http://127.0.0.1:{{PORT}}/v1"

        import shlex as _shlex
        connect_cmd = (
            f"./nearai_agy.py local-model run --url {{_shlex.quote(openai_base_url)}} "
            f"--model {{_shlex.quote(MODEL_ID)}} --context {{CONTEXT_LENGTH}} "
            f"--api-key-env COLAB_SERVE_TOKEN --target {{_shlex.quote(AGY_TARGET)}}"
        )
        info_obj = {{
            "model_id": MODEL_ID,
            "backend": BACKEND,
            "quant": QUANT,
            "context": CONTEXT_LENGTH,
            "port": PORT,
            "tunnel": TUNNEL,
            "tunnel_url": tunnel_url,
            "openai_base_url": openai_base_url,
            "auth_required": True,
            "max_minutes": MAX_MINUTES,
            "connect_command": connect_cmd,
        }}
        print(MARKER, flush=True)
        print(json.dumps(info_obj, indent=2), flush=True)
        print(f"\\n[colab-serve] Server live for up to {{MAX_MINUTES}} minutes. Press Ctrl+C to stop.", flush=True)
        print(f"[colab-serve] Connect from your Mac with:\\n  {{connect_cmd}}", flush=True)

        while time.monotonic() < stop_at:
            for idx, p in enumerate(procs):
                if p.poll() is not None:
                    name = BACKEND if idx == 0 else "cloudflared"
                    raise RuntimeError(f"{{name}} exited unexpectedly with code {{p.returncode}}")
            time.sleep(5)
        print(f"[colab-serve] Auto-shutdown timer ({{MAX_MINUTES}}m) reached.", flush=True)
    finally:
        _cleanup()


if __name__ == "__main__":
    main()
'''
    return script, ephemeral_auth


def parse_serve_info_report(output_text: str) -> dict[str, Any]:
    """Extract the structured JSON block emitted by a Mode B ``colab serve`` script."""
    return parse_marked_json_report(output_text, SERVE_INFO_MARKER)


def cmd_colab_serve(args) -> int:
    model_id = getattr(args, "model_id", "")
    backend = getattr(args, "backend", "llama-server") or "llama-server"
    quant = getattr(args, "quant", None)
    if not quant:
        quant = "Q4_K_M" if backend == "llama-server" else "auto"
    context_length = int(getattr(args, "context", DEFAULT_CONTEXT_LENGTH))
    port = int(getattr(args, "port", 18080))
    tunnel = getattr(args, "tunnel", "cloudflared") or "cloudflared"
    max_minutes = int(getattr(args, "max_minutes", 60))
    bearer_token = getattr(args, "token", None)
    target = getattr(args, "target", "cli") or "cli"
    gguf_file = getattr(args, "gguf_file", None)
    output_path = getattr(args, "output", None)
    json_out = bool(getattr(args, "json_out", False))
    policy_warning = COLAB_REMOTE_PROXY_POLICY_NOTICE if tunnel == "cloudflared" else None

    try:
        script, ephemeral_auth = generate_hf_serve_script(
            model_id=model_id,
            backend=backend,
            quant=quant,
            context_length=context_length,
            port=port,
            tunnel=tunnel,
            max_minutes=max_minutes,
            bearer_token=bearer_token,
            target=target,
            gguf_file=gguf_file,
        )
        if policy_warning:
            print(_yellow(f"warning: {policy_warning}"), file=sys.stderr)
        written_path: Optional[str] = None
        if output_path:
            out = Path(output_path).expanduser()
            # Mode 0o600 because the generated script embeds an ephemeral bearer token.
            _atomic_write_text(out, script, make_backup=False, mode=0o600)
            written_path = str(out)
        if json_out:
            print(
                json.dumps(
                    {
                        "model_id": model_id,
                        "backend": backend,
                        "quant": quant,
                        "context_length": context_length,
                        "port": port,
                        "tunnel": tunnel,
                        "max_minutes": max_minutes,
                        "target": target,
                        "output": written_path,
                        "token_env_var": "COLAB_SERVE_TOKEN",
                        "proxy_policy_warning": policy_warning,
                    },
                    indent=2,
                )
            )
        elif output_path:
            print(f"Wrote Mode B Colab serving script (chmod 600): {written_path}")
            print(f"  Backend: {backend} | Quant: {quant} | Context: {context_length} | Auto-stop: {max_minutes}m")
            print(f"  1. Start on Colab GPU:   colab run --gpu T4 --timeout 600 {written_path}")
            print(f"  2. Export bearer token:  export COLAB_SERVE_TOKEN={ephemeral_auth}")
            print(
                f"  3. Connect Antigravity:  ./nearai_agy.py local-model run "
                f"--url https://<trycloudflare-host>/v1 --model {shlex.quote(model_id)} "
                f"--context {context_length} --api-key-env COLAB_SERVE_TOKEN --target {shlex.quote(target)}"
            )
            print("  4. Teardown when done:   Ctrl+C the Colab run and verify `colab status` shows no active sessions.")
        else:
            sys.stdout.write(script)
            print(
                f"# Ephemeral bearer token (set locally before running local-model run): "
                f"export COLAB_SERVE_TOKEN={ephemeral_auth}",
                file=sys.stderr,
            )
    except (OSError, ValueError) as exc:
        print(_red(f"error: {exc}"), file=sys.stderr)
        return 1
    return 0


def cmd_colab_finetune_hf(args) -> int:
    model_id = getattr(args, "model_id", None)
    validate_path = getattr(args, "validate_dataset", None)
    validate_only = bool(getattr(args, "validate_only", False))
    json_out = bool(getattr(args, "json_out", False))
    dataset_path = getattr(args, "dataset", None) or "/content/dataset.jsonl"
    lora_r = int(getattr(args, "lora_r", 16))
    lora_alpha = int(getattr(args, "lora_alpha", 32))
    epochs = int(getattr(args, "epochs", 3))
    learning_rate = float(getattr(args, "lr", 2e-4))
    max_seq_len = int(getattr(args, "max_seq_len", 1024))
    eval_prompt = getattr(args, "eval_prompt", None) or (
        "What should the Local Outage Cockpit report when battery state-of-charge drops below 20%?"
    )
    quant_gguf = getattr(args, "quant_gguf", "Q4_K_M")
    include_litertlm = bool(getattr(args, "litertlm", False))
    output_dir = getattr(args, "output_dir", None) or "/content/finetune_out"
    output_path = getattr(args, "output", None)

    try:
        if validate_path:
            vrep = validate_sft_dataset(validate_path)
            if json_out and validate_only:
                print(json.dumps(vrep, indent=2))
                return 0 if vrep["valid"] else 1
            status_lbl = _green("VALID") if vrep["valid"] else _red("INVALID")
            print(
                f"Dataset validation ({vrep['path']}): {status_lbl} "
                f"({vrep['valid_records']}/{vrep['total_records']} valid records; "
                f"chatml={vrep['formats']['chatml']}, alpaca={vrep['formats']['alpaca']})",
                file=sys.stderr if (not output_path and not validate_only) else sys.stdout,
            )
            for w in vrep["warnings"]:
                print(
                    "  " + _yellow(f"warning: {w}"),
                    file=sys.stderr if (not output_path and not validate_only) else sys.stdout,
                )
            for e in vrep["errors"]:
                print("  " + _red(f"error: {e}"), file=sys.stderr)
            if not vrep["valid"]:
                return 1
            if validate_only:
                return 0

        if not model_id:
            print(_red("error: model_id is required unless --validate-only is specified"), file=sys.stderr)
            return 1

        script = generate_hf_finetune_script(
            model_id=model_id,
            dataset_path=dataset_path,
            lora_r=lora_r,
            lora_alpha=lora_alpha,
            epochs=epochs,
            learning_rate=learning_rate,
            max_seq_len=max_seq_len,
            eval_prompt=eval_prompt,
            quant_gguf=quant_gguf,
            output_dir=output_dir,
            include_litertlm=include_litertlm,
        )
        if output_path:
            out = Path(output_path).expanduser()
            _atomic_write_text(out, script, make_backup=False, mode=0o755)
            print(f"Wrote Colab LoRA fine-tuning script: {out}")
            print(f"Run via google-colab-cli: colab run --gpu T4 --timeout 600 {out}")
        else:
            sys.stdout.write(script)
    except (OSError, ValueError) as exc:
        print(_red(f"error: {exc}"), file=sys.stderr)
        return 1
    return 0


# ---------------------------------------------------------------------------
# Phase S1.4 — Advisory Multi-Process Colab Runtime Leases
# ---------------------------------------------------------------------------

COLAB_LEASE_SCHEMA_VERSION = 1
DEFAULT_LEASE_TTL_SECONDS = 3600
MAX_LEASE_TTL_SECONDS = 86400
MAX_EXPIRED_UNVERIFIED = 50
_MAX_LEASE_RUNTIME_ID_CHARS = 128
_MAX_LEASE_NOTE_CHARS = 240


def _colab_lease_paths() -> tuple[Path, Path]:
    """Return (lock_path, state_path) inside the live CACHE_DIR.

    Uses two separate files so ``os.replace()`` on the JSON state file never
    replaces the inode held by ``fcntl.flock``.
    """
    from agy_bridge.core import config as _cfg

    cache_dir = _cfg.CACHE_DIR
    return (cache_dir / "colab_leases.lock", cache_dir / "colab_leases.json")


def _validate_runtime_id(runtime_id: str) -> str:
    cleaned = (runtime_id or "").strip()
    if not cleaned:
        raise ValueError("runtime_id must be a non-empty string")
    if len(cleaned) > _MAX_LEASE_RUNTIME_ID_CHARS:
        raise ValueError(f"runtime_id exceeds {_MAX_LEASE_RUNTIME_ID_CHARS} characters")
    if any(ch in cleaned for ch in ("\n", "\r", "\x00")):
        raise ValueError("runtime_id contains invalid control characters")
    return cleaned


def _validate_lease_ttl(ttl: int | float) -> int:
    if isinstance(ttl, bool):
        raise ValueError("ttl must be a positive integer (seconds)")
    try:
        ttl_int = int(ttl)
    except (TypeError, ValueError) as exc:
        raise ValueError("ttl must be a positive integer (seconds)") from exc
    if ttl_int <= 0 or ttl_int > MAX_LEASE_TTL_SECONDS:
        raise ValueError(f"ttl must be between 1 and {MAX_LEASE_TTL_SECONDS} seconds")
    return ttl_int


def _redact_lease_note(note: Optional[str]) -> Optional[str]:
    if note is None:
        return None
    cleaned = str(note).strip()
    if not cleaned:
        return None
    try:
        from agy_bridge.attestation.evidence import redact_secrets

        cleaned = redact_secrets(cleaned)
    except Exception:
        pass
    return cleaned[:_MAX_LEASE_NOTE_CHARS]


def _public_lease_view(lease: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of a lease entry without exposing owner_token."""
    return {k: v for k, v in lease.items() if k != "owner_token"}


def _empty_lease_state() -> dict[str, Any]:
    return {
        "schema_version": COLAB_LEASE_SCHEMA_VERSION,
        "active_leases": [],
        "expired_unverified": [],
    }


def _corrupt_lease_response(error: str, state_path: Path) -> dict[str, Any]:
    return {
        "schema_version": COLAB_LEASE_SCHEMA_VERSION,
        "status": "corrupt",
        "advisory": True,
        "state_path": str(state_path),
        "active_leases": [],
        "active_lease_count": None,
        "expired_unverified": [],
        "expired_leases_pruned": 0,
        "no_active_local_leases": False,
        "error": error,
    }


def _load_and_validate_lease_state(state_path: Path) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    """Load and strictly validate ``colab_leases.json``.

    Returns ``(state_dict, None)`` on success (or empty state when file does not exist),
    or ``(None, error_message)`` on unreadable or corrupt state.
    """
    if state_path.is_symlink():
        return None, f"Refusing to read symlinked lease state: {state_path}"
    if not state_path.exists():
        return _empty_lease_state(), None
    if not state_path.is_file():
        return None, f"Lease state path is not a regular file: {state_path}"
    try:
        raw = state_path.read_text(encoding="utf-8")
    except OSError as exc:
        return None, f"Failed to read lease state: {exc}"
    try:
        data = json.loads(raw)
    except (ValueError, TypeError) as exc:
        return None, f"Malformed JSON in lease state: {exc}"
    if not isinstance(data, dict):
        return None, "Lease state root must be a JSON object"
    if data.get("schema_version") != COLAB_LEASE_SCHEMA_VERSION:
        return None, f"Unsupported lease state schema_version: {data.get('schema_version')!r}"
    active = data.get("active_leases")
    expired = data.get("expired_unverified", [])
    if not isinstance(active, list) or not isinstance(expired, list):
        return None, "Lease state lists must be JSON arrays"
    for entry in active:
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("runtime_id"), str)
            or not isinstance(entry.get("lease_id"), str)
            or not isinstance(entry.get("owner_token"), str)
            or isinstance(entry.get("expires_at"), bool)
            or not isinstance(entry.get("expires_at"), (int, float))
            or not math.isfinite(float(entry["expires_at"]))
        ):
            return None, "Corrupt active lease entry in lease state"
    for entry in expired:
        if not isinstance(entry, dict):
            return None, "Corrupt expired_unverified entry in lease state"
    return {
        "schema_version": COLAB_LEASE_SCHEMA_VERSION,
        "active_leases": list(active),
        "expired_unverified": list(expired),
    }, None


def _prune_expired_leases(state: dict[str, Any], now: float) -> tuple[dict[str, Any], int]:
    """Lazily move expired active leases into ``expired_unverified`` (no remote delete)."""
    still_active: list[dict[str, Any]] = []
    newly_expired: list[dict[str, Any]] = []
    for entry in state["active_leases"]:
        if float(entry["expires_at"]) <= now:
            pub = _public_lease_view(entry)
            pub["expired_detected_at"] = round(now, 3)
            newly_expired.append(pub)
        else:
            still_active.append(entry)
    expired_list = list(state["expired_unverified"]) + newly_expired
    if len(expired_list) > MAX_EXPIRED_UNVERIFIED:
        expired_list = expired_list[-MAX_EXPIRED_UNVERIFIED:]
    return (
        {
            "schema_version": COLAB_LEASE_SCHEMA_VERSION,
            "active_leases": still_active,
            "expired_unverified": expired_list,
        },
        len(newly_expired),
    )


@contextlib.contextmanager
def _lease_flock(lock_path: Path):
    """Acquire an exclusive ``fcntl.flock`` on the persistent lockfile inode."""
    if _fcntl is None:
        raise RuntimeError("fcntl file locking is unavailable on this platform")
    if lock_path.is_symlink():
        raise ValueError(f"Refusing to lock symlinked lease lockfile: {lock_path}")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_CREAT | os.O_RDWR
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(str(lock_path), flags, 0o600)
    try:
        try:
            os.fchmod(fd, 0o600)
        except OSError:
            pass
        _fcntl.flock(fd, _fcntl.LOCK_EX)
        yield
    finally:
        try:
            _fcntl.flock(fd, _fcntl.LOCK_UN)
        except OSError:
            pass
        os.close(fd)


def _save_lease_state(state_path: Path, state: dict[str, Any]) -> None:
    from agy_bridge.core.fs_safe import safe_atomic_write_text

    payload = json.dumps(state, indent=2, sort_keys=True) + "\n"
    safe_atomic_write_text(state_path, payload, mode=0o600, overwrite=True)


def _get_lease_worktree() -> str:
    try:
        from agy_bridge.core.ledger import _detect_process_worktree

        wt, _branch, _src = _detect_process_worktree()
        return wt or ""
    except Exception:
        return ""


def acquire_colab_lease(
    runtime_id: str,
    *,
    ttl: int = DEFAULT_LEASE_TTL_SECONDS,
    note: Optional[str] = None,
    now: Optional[float] = None,
) -> dict[str, Any]:
    """Acquire an advisory local lease on ``runtime_id``."""
    rid = _validate_runtime_id(runtime_id)
    ttl_sec = _validate_lease_ttl(ttl)
    ts = float(time.time() if now is None else now)
    lock_path, state_path = _colab_lease_paths()
    if _fcntl is None:
        return {
            "schema_version": COLAB_LEASE_SCHEMA_VERSION,
            "status": "error",
            "advisory": True,
            "no_active_local_leases": False,
            "error": "fcntl file locking is unavailable on this platform",
        }
    try:
        with _lease_flock(lock_path):
            state, err_msg = _load_and_validate_lease_state(state_path)
            if state is None:
                return _corrupt_lease_response(err_msg or "Corrupt lease state", state_path)
            state, pruned = _prune_expired_leases(state, ts)
            lease_id = secrets.token_hex(16)
            owner_token = secrets.token_hex(24)
            entry: dict[str, Any] = {
                "runtime_id": rid,
                "lease_id": lease_id,
                "owner_token": owner_token,
                "acquired_at": round(ts, 3),
                "expires_at": round(ts + ttl_sec, 3),
                "pid": os.getpid(),
                "worktree": _get_lease_worktree(),
                "note": _redact_lease_note(note),
            }
            state["active_leases"].append(entry)
            _save_lease_state(state_path, state)
            total_active = len(state["active_leases"])
            rt_active = sum(1 for e in state["active_leases"] if e.get("runtime_id") == rid)
            return {
                "schema_version": COLAB_LEASE_SCHEMA_VERSION,
                "status": "ok",
                "advisory": True,
                "runtime_id": rid,
                "lease_id": lease_id,
                "owner_token": owner_token,
                "acquired_at": entry["acquired_at"],
                "expires_at": entry["expires_at"],
                "pid": entry["pid"],
                "worktree": entry["worktree"],
                "note": entry["note"],
                "active_lease_count": total_active,
                "runtime_active_lease_count": rt_active,
                "expired_leases_pruned": pruned,
                "no_active_local_leases": False,
                "error": None,
            }
    except (OSError, ValueError, RuntimeError) as exc:
        return {
            "schema_version": COLAB_LEASE_SCHEMA_VERSION,
            "status": "error",
            "advisory": True,
            "no_active_local_leases": False,
            "error": str(exc),
        }


def renew_colab_lease(
    runtime_id: str,
    lease_id: str,
    owner_token: str,
    *,
    ttl: int = DEFAULT_LEASE_TTL_SECONDS,
    now: Optional[float] = None,
) -> dict[str, Any]:
    """Renew an existing advisory lease after verifying ``owner_token``."""
    rid = _validate_runtime_id(runtime_id)
    ttl_sec = _validate_lease_ttl(ttl)
    if not lease_id or not owner_token:
        return {
            "schema_version": COLAB_LEASE_SCHEMA_VERSION,
            "status": "error",
            "advisory": True,
            "no_active_local_leases": False,
            "error": "lease_id and owner_token are required",
        }
    ts = float(time.time() if now is None else now)
    lock_path, state_path = _colab_lease_paths()
    if _fcntl is None:
        return {
            "schema_version": COLAB_LEASE_SCHEMA_VERSION,
            "status": "error",
            "advisory": True,
            "no_active_local_leases": False,
            "error": "fcntl file locking is unavailable on this platform",
        }
    try:
        with _lease_flock(lock_path):
            state, err_msg = _load_and_validate_lease_state(state_path)
            if state is None:
                return _corrupt_lease_response(err_msg or "Corrupt lease state", state_path)
            state, pruned = _prune_expired_leases(state, ts)
            target_idx: Optional[int] = None
            for idx, entry in enumerate(state["active_leases"]):
                if entry.get("runtime_id") == rid and entry.get("lease_id") == lease_id:
                    target_idx = idx
                    break
            if target_idx is None:
                _save_lease_state(state_path, state)
                return {
                    "schema_version": COLAB_LEASE_SCHEMA_VERSION,
                    "status": "not_found",
                    "advisory": True,
                    "runtime_id": rid,
                    "lease_id": lease_id,
                    "active_lease_count": len(state["active_leases"]),
                    "expired_leases_pruned": pruned,
                    "no_active_local_leases": len(state["active_leases"]) == 0,
                    "error": f"Active lease '{lease_id}' not found for runtime '{rid}'",
                }
            entry = state["active_leases"][target_idx]
            if not hmac.compare_digest(str(entry.get("owner_token", "")), str(owner_token)):
                return {
                    "schema_version": COLAB_LEASE_SCHEMA_VERSION,
                    "status": "unauthorized",
                    "advisory": True,
                    "runtime_id": rid,
                    "lease_id": lease_id,
                    "active_lease_count": len(state["active_leases"]),
                    "expired_leases_pruned": pruned,
                    "no_active_local_leases": False,
                    "error": "Invalid owner_token for lease",
                }
            entry["expires_at"] = round(ts + ttl_sec, 3)
            _save_lease_state(state_path, state)
            total_active = len(state["active_leases"])
            rt_active = sum(1 for e in state["active_leases"] if e.get("runtime_id") == rid)
            return {
                "schema_version": COLAB_LEASE_SCHEMA_VERSION,
                "status": "ok",
                "advisory": True,
                "runtime_id": rid,
                "lease_id": lease_id,
                "acquired_at": entry.get("acquired_at"),
                "expires_at": entry["expires_at"],
                "active_lease_count": total_active,
                "runtime_active_lease_count": rt_active,
                "expired_leases_pruned": pruned,
                "no_active_local_leases": False,
                "error": None,
            }
    except (OSError, ValueError, RuntimeError) as exc:
        return {
            "schema_version": COLAB_LEASE_SCHEMA_VERSION,
            "status": "error",
            "advisory": True,
            "no_active_local_leases": False,
            "error": str(exc),
        }


def release_colab_lease(
    runtime_id: str,
    lease_id: str,
    owner_token: str,
    *,
    now: Optional[float] = None,
) -> dict[str, Any]:
    """Release an advisory local lease after verifying ``owner_token``.

    Explicitly advisory: releasing the last local lease NEVER triggers automatic
    deletion of a remote Colab VM.
    """
    rid = _validate_runtime_id(runtime_id)
    if not lease_id or not owner_token:
        return {
            "schema_version": COLAB_LEASE_SCHEMA_VERSION,
            "status": "error",
            "advisory": True,
            "no_active_local_leases": False,
            "error": "lease_id and owner_token are required",
        }
    ts = float(time.time() if now is None else now)
    lock_path, state_path = _colab_lease_paths()
    if _fcntl is None:
        return {
            "schema_version": COLAB_LEASE_SCHEMA_VERSION,
            "status": "error",
            "advisory": True,
            "no_active_local_leases": False,
            "error": "fcntl file locking is unavailable on this platform",
        }
    try:
        with _lease_flock(lock_path):
            state, err_msg = _load_and_validate_lease_state(state_path)
            if state is None:
                return _corrupt_lease_response(err_msg or "Corrupt lease state", state_path)
            state, pruned = _prune_expired_leases(state, ts)
            target_idx: Optional[int] = None
            for idx, entry in enumerate(state["active_leases"]):
                if entry.get("runtime_id") == rid and entry.get("lease_id") == lease_id:
                    target_idx = idx
                    break
            if target_idx is None:
                _save_lease_state(state_path, state)
                return {
                    "schema_version": COLAB_LEASE_SCHEMA_VERSION,
                    "status": "not_found",
                    "advisory": True,
                    "runtime_id": rid,
                    "lease_id": lease_id,
                    "active_lease_count": len(state["active_leases"]),
                    "expired_leases_pruned": pruned,
                    "no_active_local_leases": len(state["active_leases"]) == 0,
                    "error": f"Active lease '{lease_id}' not found for runtime '{rid}'",
                }
            entry = state["active_leases"][target_idx]
            if not hmac.compare_digest(str(entry.get("owner_token", "")), str(owner_token)):
                return {
                    "schema_version": COLAB_LEASE_SCHEMA_VERSION,
                    "status": "unauthorized",
                    "advisory": True,
                    "runtime_id": rid,
                    "lease_id": lease_id,
                    "active_lease_count": len(state["active_leases"]),
                    "expired_leases_pruned": pruned,
                    "no_active_local_leases": False,
                    "error": "Invalid owner_token for lease",
                }
            state["active_leases"].pop(target_idx)
            _save_lease_state(state_path, state)
            total_active = len(state["active_leases"])
            rt_active = sum(1 for e in state["active_leases"] if e.get("runtime_id") == rid)
            return {
                "schema_version": COLAB_LEASE_SCHEMA_VERSION,
                "status": "ok",
                "advisory": True,
                "runtime_id": rid,
                "lease_id": lease_id,
                "released": True,
                "active_lease_count": total_active,
                "runtime_active_lease_count": rt_active,
                "expired_leases_pruned": pruned,
                "no_active_local_leases": total_active == 0,
                "error": None,
            }
    except (OSError, ValueError, RuntimeError) as exc:
        return {
            "schema_version": COLAB_LEASE_SCHEMA_VERSION,
            "status": "error",
            "advisory": True,
            "no_active_local_leases": False,
            "error": str(exc),
        }


def get_colab_lease_status(
    runtime_id: Optional[str] = None,
    *,
    now: Optional[float] = None,
    read_only: bool = False,
) -> dict[str, Any]:
    """Return advisory Colab lease status (never leaks ``owner_token``).

    When ``read_only=True``, never creates or modifies ``colab_leases.lock`` or
    ``colab_leases.json``.
    """
    rid = _validate_runtime_id(runtime_id) if runtime_id else None
    ts = float(time.time() if now is None else now)
    lock_path, state_path = _colab_lease_paths()

    if read_only:
        if state_path.is_symlink():
            return _corrupt_lease_response(f"Refusing to read symlinked lease state: {state_path}", state_path)
        if not state_path.exists():
            return {
                "schema_version": COLAB_LEASE_SCHEMA_VERSION,
                "status": "ok",
                "advisory": True,
                "state_path": str(state_path),
                "active_leases": [],
                "active_lease_count": 0,
                "expired_unverified": [],
                "expired_leases_pruned": 0,
                "no_active_local_leases": True,
                "error": None,
            }

        def _read_only_inspect() -> dict[str, Any]:
            state, err_msg = _load_and_validate_lease_state(state_path)
            if state is None:
                return _corrupt_lease_response(err_msg or "Corrupt lease state", state_path)
            state, pruned = _prune_expired_leases(state, ts)
            active = [_public_lease_view(e) for e in state["active_leases"]]
            expired = list(state["expired_unverified"])
            if rid is not None:
                active = [e for e in active if e.get("runtime_id") == rid]
                expired = [e for e in expired if e.get("runtime_id") == rid]
            return {
                "schema_version": COLAB_LEASE_SCHEMA_VERSION,
                "status": "ok",
                "advisory": True,
                "state_path": str(state_path),
                "active_leases": active,
                "active_lease_count": len(active),
                "expired_unverified": expired,
                "expired_leases_pruned": pruned,
                "no_active_local_leases": len(active) == 0,
                "error": None,
            }

        try:
            if _fcntl is not None and lock_path.exists() and not lock_path.is_symlink():
                with _lease_flock(lock_path):
                    return _read_only_inspect()
            return _read_only_inspect()
        except (OSError, ValueError, RuntimeError) as exc:
            return _corrupt_lease_response(str(exc), state_path)

    if _fcntl is None:
        return {
            "schema_version": COLAB_LEASE_SCHEMA_VERSION,
            "status": "error",
            "advisory": True,
            "no_active_local_leases": False,
            "error": "fcntl file locking is unavailable on this platform",
        }
    try:
        with _lease_flock(lock_path):
            state, err_msg = _load_and_validate_lease_state(state_path)
            if state is None:
                return _corrupt_lease_response(err_msg or "Corrupt lease state", state_path)
            state, pruned = _prune_expired_leases(state, ts)
            if pruned > 0:
                _save_lease_state(state_path, state)
            active = [_public_lease_view(e) for e in state["active_leases"]]
            expired = list(state["expired_unverified"])
            if rid is not None:
                active = [e for e in active if e.get("runtime_id") == rid]
                expired = [e for e in expired if e.get("runtime_id") == rid]
            return {
                "schema_version": COLAB_LEASE_SCHEMA_VERSION,
                "status": "ok",
                "advisory": True,
                "state_path": str(state_path),
                "active_leases": active,
                "active_lease_count": len(active),
                "expired_unverified": expired,
                "expired_leases_pruned": pruned,
                "no_active_local_leases": len(active) == 0,
                "error": None,
            }
    except (OSError, ValueError, RuntimeError) as exc:
        return _corrupt_lease_response(str(exc), state_path)


def cmd_colab_lease(args) -> int:
    action = getattr(args, "lease_command", None)
    json_out = bool(getattr(args, "json_out", False))
    try:
        if action == "acquire":
            res = acquire_colab_lease(
                args.runtime,
                ttl=getattr(args, "ttl", DEFAULT_LEASE_TTL_SECONDS),
                note=getattr(args, "note", None),
            )
        elif action == "renew":
            res = renew_colab_lease(
                args.runtime,
                args.lease_id,
                args.owner_token,
                ttl=getattr(args, "ttl", DEFAULT_LEASE_TTL_SECONDS),
            )
        elif action == "release":
            res = release_colab_lease(
                args.runtime,
                args.lease_id,
                args.owner_token,
            )
        elif action == "status":
            res = get_colab_lease_status(runtime_id=getattr(args, "runtime", None))
        else:
            print(_red("error: expected colab lease {acquire,renew,release,status}"), file=sys.stderr)
            return 2
    except ValueError as exc:
        res = {
            "schema_version": COLAB_LEASE_SCHEMA_VERSION,
            "status": "error",
            "advisory": True,
            "no_active_local_leases": False,
            "error": str(exc),
        }

    ok = res.get("status") == "ok"
    if json_out:
        print(json.dumps(res, indent=2))
        return 0 if ok else 1

    if not ok:
        print(_red(f"colab lease {action}: {res.get('status')} — {res.get('error')}"), file=sys.stderr)
        return 1

    if action == "acquire":
        print(f"Acquired advisory lease for runtime '{res['runtime_id']}'")
        print(f"  lease_id    : {res['lease_id']}")
        print(f"  owner_token : {res['owner_token']}")
        print(f"  expires_at  : {res['expires_at']}")
        print(f"  active      : {res['active_lease_count']}")
    elif action == "renew":
        print(f"Renewed advisory lease '{res['lease_id']}' for runtime '{res['runtime_id']}' (expires_at={res['expires_at']})")
    elif action == "release":
        print(
            f"Released advisory lease '{res['lease_id']}' for runtime '{res['runtime_id']}' "
            f"(active={res['active_lease_count']}, no_active_local_leases={res['no_active_local_leases']})"
        )
        print("  Note: advisory only; releasing a lease never deletes a remote Colab VM automatically.")
    elif action == "status":
        print(
            f"Colab advisory leases: {res['active_lease_count']} active, "
            f"{len(res['expired_unverified'])} expired_unverified "
            f"(no_active_local_leases={res['no_active_local_leases']})"
        )
        for entry in res["active_leases"]:
            print(f"  - active  {entry['runtime_id']}  lease_id={entry['lease_id']}  expires_at={entry['expires_at']}")
        for entry in res["expired_unverified"]:
            print(f"  - expired {entry.get('runtime_id')}  lease_id={entry.get('lease_id')}  expired_detected_at={entry.get('expired_detected_at')}")
    return 0
