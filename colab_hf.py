#!/usr/bin/env python3
"""colab_hf.py — Phase 10 Foundation: Peer-Plugin Contract & Dual Colab Bridge.

Stdlib-only (Python 3.9+) module managing the ``colab-hf`` peer plugin and dual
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

import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Optional

COLAB_PLUGIN_NAME = "colab-hf"
COLAB_MCP_SERVER_KEY = "colab-mcp"
COLAB_MCP_GIT_URL = "git+https://github.com/googlecolab/colab-mcp"
COLAB_CLI_REPO_URL = "https://github.com/googlecolab/google-colab-cli"
COLAB_CLI_PIP_PKG = "google-colab-cli"
HF_HUB_BASE_URL = "https://huggingface.co"
HF_CONFIG_MAX_BYTES = 2 * 1024 * 1024  # 2 MiB cap for config.json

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
            "label": "Lenovo M90n-1 Nano IoT (8 GB CPU-only)",
            "category": "edge-cpu",
            "accelerator": "Intel Core i3 8th-Gen (CPU-only, fanless)",
            "total_memory_gb": 8.0,
            "usable_memory_gb": 2.5,
            "ideal_memory_gb": 2.0,
            "supports_fp8": False,
            "supports_bf16": False,
            "recommended_runtime": "llama.cpp (GGUF Q4_K_M / Q3_K_S + imatrix)",
            "notes": "Conservative 2.0-2.5 GB LLM RAM cap so Ubuntu, SQLite & pypowerwall-server never starve.",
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

    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(HF_CONFIG_MAX_BYTES + 1)
            if len(raw) > HF_CONFIG_MAX_BYTES:
                raise ValueError(f"config.json for {repo_id} exceeded {HF_CONFIG_MAX_BYTES} byte limit")
            data = json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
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
    # Conservative fallback when architecture dims are missing (~0.08 GiB per 1B params at 4096 ctx)
    params_b = max(0.1, float(arch.get("params_billions") or 1.0))
    return 0.08 * params_b * (context_length / 4096.0) * batch_size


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

    if not targets or "all" in targets:
        selected_ids = list(profiles.keys())
    else:
        selected_ids = []
        for t in targets:
            if t not in profiles:
                valid = ", ".join(profiles.keys())
                raise ValueError(f"Unknown hardware target '{t}'. Valid targets: all, {valid}")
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
            "On Apple Silicon, ~30% of unified RAM is reserved for macOS. On the 8 GB Lenovo M90n-1 Nano IoT "
            "(`m90n-edge`), LLM RAM is capped at 2.0-2.5 GiB so Ubuntu, SQLite, and `pypowerwall-server` "
            "(OutageManagement Local Outage Cockpit) stay responsive during grid/internet outages."
        )

    lines.append("")
    return "\n".join(lines)


VALID_SCRIPT_QUANTS = ("auto", "fp16", "bf16", "4bit", "8bit")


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
            shutil.copy2(path, backup_path)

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


def render_colab_plugin_json(version: str = "1.2.1") -> str:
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
        "   - Check for an existing runtime before allocating a new one.\n"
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
        "2. **Size Before Loading:** Always run the educational Hardware Fit Advisor first:\n"
        "   ```bash\n"
        "   ./nearai_agy.py colab fit <hf-model-id> --explain\n"
        "   ```\n"
        "   Report parameter count, weight footprint (`FP16`/`FP8`/`Q8_0`/`Q4_K_M`/`Q3_K_S`/`Q2_K`), "
        "KV-cache impact, and Go/Tight/No-Go verdicts across Colab GPUs, Apple Silicon, and `m90n-edge`.\n"
        "3. **Generate & Run Mode A Script:** Emit a reproducible script via:\n"
        "   ```bash\n"
        "   ./nearai_agy.py colab script-hf <hf-model-id> --quant auto --compare-tool-call --output /tmp/run_hf.py\n"
        "   ```\n"
        "   Execute it via `colab-mcp` (active signed-in browser tab) or `google-colab-cli` "
        "(`colab run --gpu T4 /tmp/run_hf.py`), right-sizing the GPU based on the fit report.\n"
        "4. **Compare & Tear Down:** Parse `--- COLAB_HF_METRICS_JSON ---` (load time, tokens/sec, "
        "peak VRAM, tool-calling JSON validity), compare side-by-side against Gemini / NEAR AI if requested, "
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


def install_colab_plugin(
    target_dir: Optional[Path] = None,
    workspace: bool = False,
    custom_path: Optional[str] = None,
    dry_run: bool = False,
    force: bool = False,
    version: str = "1.2.1",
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
    """Remove the colab-hf peer plugin directory."""
    dest = target_dir or default_colab_plugin_dir(workspace=workspace, custom_path=custom_path)
    if not dest.exists():
        return {"target_dir": str(dest), "action": "not_found"}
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
        entry = mcp.get("entry") or {}
        print(f"  colab-mcp        : {_green('registered')} in {mcp['path']}")
        print(f"                     command={entry.get('command')} args={entry.get('args')}")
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


def cmd_colab_setup(args, version: str = "1.2.1") -> int:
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
        pres = uninstall_colab_plugin(
            workspace=workspace,
            custom_path=custom_path,
            dry_run=dry_run,
        )
        print(f"  colab-hf plugin  : {pres['action']} ({pres['target_dir']})")

    print()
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
