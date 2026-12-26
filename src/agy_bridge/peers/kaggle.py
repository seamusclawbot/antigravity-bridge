"""Kaggle free weekly GPU/TPU sibling peer for sanitized cloud evaluation and shrinking.

Stdlib-only (Python 3.10+) module. Kaggle is an external, **non-TEE** cloud
environment whose free weekly quota is represented honestly as
``pricing_source="unknown"`` (never coerced to ``$0.00`` metered USD).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import sys
from pathlib import Path
from typing import Any, Optional

from agy_bridge.core.fs_safe import _validate_safe_destination, safe_atomic_write_text
from agy_bridge.core.privacy import scan_text_for_secrets
from agy_bridge.peers.colab import (
    DEFAULT_CONTEXT_LENGTH,
    QUANT_FORMATS,
    estimate_kv_cache_gb,
    fetch_hf_config,
    inspect_hf_architecture,
    validate_hf_model_id,
)

MAX_KAGGLE_DATASET_BYTES = 10 * 1024 * 1024  # 10 MiB scan cap
VALID_KAGGLE_TASKS = ("eval", "shrink")
VALID_KAGGLE_ACCELERATORS = ("gpu", "tpu", "none")

KAGGLE_HARDWARE_PROFILES: dict[str, dict[str, Any]] = {
    "kaggle-t4x2": {
        "id": "kaggle-t4x2",
        "label": "Kaggle Dual NVIDIA T4 (2x15 GB)",
        "kind": "gpu",
        "total_memory_gb": 30.0,
        "usable_memory_gb": 27.0,
        "ideal_memory_gb": 24.0,
        "trust_tier": "external",
        "tee": False,
        "pricing_source": "unknown",
        "quota_note": "Free weekly Kaggle GPU quota (non-metered; pricing_source='unknown', never $0.00).",
    },
    "kaggle-p100": {
        "id": "kaggle-p100",
        "label": "Kaggle NVIDIA P100 (16 GB)",
        "kind": "gpu",
        "total_memory_gb": 16.0,
        "usable_memory_gb": 14.5,
        "ideal_memory_gb": 13.0,
        "trust_tier": "external",
        "tee": False,
        "pricing_source": "unknown",
        "quota_note": "Free weekly Kaggle GPU quota (non-metered; pricing_source='unknown', never $0.00).",
    },
    "kaggle-tpu-v3": {
        "id": "kaggle-tpu-v3",
        "label": "Kaggle Cloud TPU v3-8",
        "kind": "tpu",
        "total_memory_gb": 128.0,
        "usable_memory_gb": 112.0,
        "ideal_memory_gb": 96.0,
        "trust_tier": "external",
        "tee": False,
        "pricing_source": "unknown",
        "quota_note": "Free weekly Kaggle TPU quota (non-metered; pricing_source='unknown', never $0.00).",
    },
}

_SLUG_RE = re.compile(r"[^a-z0-9-]+")


def _slugify_model_id(model_id: str, task: str) -> str:
    raw = f"agy-bridge-{task}-{model_id}".lower().replace("/", "-").replace("_", "-").replace(".", "-")
    slug = _SLUG_RE.sub("-", raw).strip("-")
    return slug[:64] or f"agy-bridge-{task}"


def detect_kaggle_auth(*, kaggle_json_path: Optional[Path] = None) -> dict[str, Any]:
    """Inspect local Kaggle CLI/env/file auth readiness without reading or leaking secrets."""
    cli_path = shutil.which("kaggle")
    env_username_set = bool(os.environ.get("KAGGLE_USERNAME", "").strip())
    env_key_set = bool(os.environ.get("KAGGLE_KEY", "").strip())
    env_ready = env_username_set and env_key_set

    cfg_path = (
        Path(kaggle_json_path).expanduser()
        if kaggle_json_path is not None
        else Path.home() / ".kaggle" / "kaggle.json"
    )
    json_exists = False
    json_is_symlink = False
    json_mode_octal: Optional[str] = None
    json_mode_secure = False
    try:
        st = os.lstat(cfg_path)
    except FileNotFoundError:
        st = None
    except OSError:
        st = None
    if st is not None:
        if stat.S_ISLNK(st.st_mode):
            json_is_symlink = True
        elif stat.S_ISREG(st.st_mode):
            json_exists = True
            mode = stat.S_IMODE(st.st_mode)
            json_mode_octal = oct(mode)
            json_mode_secure = (mode & 0o077) == 0

    warnings: list[str] = []
    if json_is_symlink:
        warnings.append(f"Refusing to trust symlinked Kaggle credentials path: {cfg_path}")
    elif json_exists and not json_mode_secure:
        warnings.append(
            f"Kaggle credentials file permissions are {json_mode_octal}; run `chmod 600` to restrict access."
        )

    return {
        "cli_installed": bool(cli_path),
        "cli_path": cli_path,
        "env_username_set": env_username_set,
        "env_key_set": env_key_set,
        "env_configured": env_ready,
        "kaggle_json_path": str(cfg_path),
        "kaggle_json_exists": json_exists,
        "kaggle_json_is_symlink": json_is_symlink,
        "kaggle_json_mode": json_mode_octal,
        "kaggle_json_mode_secure": json_mode_secure,
        "configured": bool(env_ready or (json_exists and not json_is_symlink)),
        "trust_tier": "external",
        "tee": False,
        "pricing_source": "unknown",
        "warnings": warnings,
    }


def estimate_kaggle_fit(
    model_id: str,
    config: dict[str, Any],
    *,
    context_length: int = DEFAULT_CONTEXT_LENGTH,
) -> dict[str, Any]:
    """Estimate Hugging Face model fit across Kaggle's non-TEE hardware profiles."""
    repo_id = validate_hf_model_id(model_id)
    arch = inspect_hf_architecture(repo_id, config)
    kv_gb = estimate_kv_cache_gb(arch, context_length=context_length)
    params = arch["params"]

    targets: list[dict[str, Any]] = []
    for tid, prof in KAGGLE_HARDWARE_PROFILES.items():
        usable = float(prof["usable_memory_gb"])
        ideal = float(prof["ideal_memory_gb"])
        best_quant: Optional[dict[str, Any]] = None
        for q in QUANT_FORMATS:
            if q["kind"] == "fp8":
                continue
            weights_gb = (params * q["bytes_per_param"]) / (1024 ** 3)
            overhead_gb = max(0.35, 0.10 * weights_gb)
            total_gb = weights_gb + kv_gb + overhead_gb
            if total_gb <= ideal:
                status = "comfortable"
            elif total_gb <= usable:
                status = "tight"
            else:
                status = "no-fit"
            if status in ("comfortable", "tight"):
                best_quant = {
                    "quant": q["name"],
                    "total_gb": round(total_gb, 2),
                    "status": status,
                }
                break
        if best_quant is None:
            verdict = "NO-GO"
        elif best_quant["status"] == "comfortable":
            verdict = "GO"
        else:
            verdict = "TIGHT"
        targets.append(
            {
                "target": tid,
                "label": prof["label"],
                "usable_memory_gb": usable,
                "verdict": verdict,
                "best_quant": best_quant,
                "trust_tier": "external",
                "tee": False,
                "pricing_source": "unknown",
            }
        )

    return {
        "model_id": repo_id,
        "params_billions": arch["params_billions"],
        "context_length": context_length,
        "kv_cache_gb": round(kv_gb, 3),
        "trust_tier": "external",
        "tee": False,
        "pricing_source": "unknown",
        "targets": targets,
    }


def _scan_optional_dataset(dataset_path: Path) -> int:
    target = Path(dataset_path).expanduser()
    try:
        st = os.lstat(target)
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"Dataset file not found: {target}") from exc
    if stat.S_ISLNK(st.st_mode):
        raise ValueError(f"Refusing to read symlinked dataset file: {target}")
    if not stat.S_ISREG(st.st_mode):
        raise ValueError(f"Dataset path is not a regular file: {target}")
    if st.st_size > MAX_KAGGLE_DATASET_BYTES:
        raise ValueError(
            f"Dataset size ({st.st_size} bytes) exceeds {MAX_KAGGLE_DATASET_BYTES}-byte secret-scan limit"
        )
    text = target.read_text(encoding="utf-8", errors="replace")
    hits = scan_text_for_secrets(text)
    if hits:
        kinds = sorted({h["kind"] for h in hits})
        raise ValueError(
            f"Refusing to build Kaggle bundle: detected secret(s) in dataset ({', '.join(kinds)})."
        )
    return len(text.encode("utf-8"))


def generate_kaggle_kernel_bundle(
    model_id: str,
    *,
    task: str = "eval",
    accelerator: str = "gpu",
    out_dir: Optional[Path] = None,
    dataset_path: Optional[Path] = None,
    prompt: str = "Summarize quantization trade-offs in two sentences.",
) -> dict[str, Any]:
    """Generate a private, sanitized Kaggle kernel bundle (``kernel-metadata.json`` + ``run.py``)."""
    repo_id = validate_hf_model_id(model_id)
    task_norm = (task or "eval").strip().lower()
    if task_norm not in VALID_KAGGLE_TASKS:
        raise ValueError(f"Unsupported task {task!r}. Choose from: {', '.join(VALID_KAGGLE_TASKS)}")
    accel_norm = (accelerator or "gpu").strip().lower()
    if accel_norm not in VALID_KAGGLE_ACCELERATORS:
        raise ValueError(
            f"Unsupported accelerator {accelerator!r}. Choose from: {', '.join(VALID_KAGGLE_ACCELERATORS)}"
        )

    prompt_hits = scan_text_for_secrets(prompt or "")
    if prompt_hits:
        kinds = sorted({h["kind"] for h in prompt_hits})
        raise ValueError(
            f"Refusing to build Kaggle bundle: detected secret(s) in prompt ({', '.join(kinds)})."
        )

    dataset_bytes = 0
    if dataset_path is not None:
        dataset_bytes = _scan_optional_dataset(dataset_path)

    slug = _slugify_model_id(repo_id, task_norm)
    metadata: dict[str, Any] = {
        "id": f"YOUR_KAGGLE_USERNAME/{slug}",
        "title": f"agy-bridge {task_norm} {repo_id}",
        "code_file": "run.py",
        "language": "python",
        "kernel_type": "script",
        "is_private": True,
        "enable_gpu": accel_norm == "gpu",
        "enable_tpu": accel_norm == "tpu",
        "enable_internet": False,
        "dataset_sources": [],
        "competition_sources": [],
        "kernel_sources": [],
    }
    metadata_text = json.dumps(metadata, indent=2) + "\n"

    run_script = f'''#!/usr/bin/env python3
"""Sanitized Kaggle kernel script generated by antigravity-bridge.

Model:       {repo_id}
Task:        {task_norm}
Accelerator: {accel_norm}

Privacy notice: Kaggle is an external, non-TEE cloud environment.
Use only public, synthetic, or sanitized datasets and prompts.
"""
import json
import platform

MODEL_ID = {repo_id!r}
TASK = {task_norm!r}
ACCELERATOR = {accel_norm!r}
PROMPT = {prompt!r}


def main():
    info = {{
        "model_id": MODEL_ID,
        "task": TASK,
        "accelerator": ACCELERATOR,
        "python": platform.python_version(),
        "trust_tier": "external",
        "tee": False,
        "pricing_source": "unknown",
    }}
    print("KAGGLE_RUN_INFO_JSON")
    print(json.dumps(info, indent=2))
    print(f"Prompt ready ({{len(PROMPT)}} chars). Attach authorized model weights before running inference.")


if __name__ == "__main__":
    main()
'''
    written_files: list[str] = []
    if out_dir is not None:
        dest_dir = Path(out_dir).expanduser()
        if dest_dir.exists() and dest_dir.is_symlink():
            raise ValueError(f"Refusing to write Kaggle bundle into symlink directory: {dest_dir}")
        meta_dest = dest_dir / "kernel-metadata.json"
        script_dest = dest_dir / "run.py"
        _validate_safe_destination(meta_dest, allowed_root=dest_dir, overwrite=True)
        _validate_safe_destination(script_dest, allowed_root=dest_dir, overwrite=True)
        safe_atomic_write_text(meta_dest, metadata_text, mode=0o600, allowed_root=dest_dir, overwrite=True)
        safe_atomic_write_text(script_dest, run_script, mode=0o600, allowed_root=dest_dir, overwrite=True)
        written_files = [str(meta_dest), str(script_dest)]

    return {
        "model_id": repo_id,
        "task": task_norm,
        "accelerator": accel_norm,
        "trust_tier": "external",
        "tee": False,
        "pricing_source": "unknown",
        "dataset_scanned_bytes": dataset_bytes,
        "metadata": metadata,
        "metadata_text": metadata_text,
        "script_text": run_script,
        "written_files": written_files,
    }


def cmd_kaggle(args) -> int:
    """CLI handler for ``agy-bridge kaggle {status,fit,bundle}``."""
    subcmd = getattr(args, "kaggle_command", None)
    json_out = bool(getattr(args, "json_out", False))

    if subcmd == "status":
        res = detect_kaggle_auth()
        if json_out:
            print(json.dumps(res, indent=2))
            return 0
        print(
            f"Kaggle Peer Status: configured={res['configured']} cli={res['cli_installed']} "
            f"env={res['env_configured']} kaggle_json={res['kaggle_json_exists']} "
            "(external, non-TEE, pricing_source=unknown)"
        )
        for w in res["warnings"]:
            print(f"  warning: {w}", file=sys.stderr)
        return 0

    if subcmd == "fit":
        model_id = getattr(args, "model_id", "")
        ctx = int(getattr(args, "context", DEFAULT_CONTEXT_LENGTH))
        cfg_file = getattr(args, "config_file", None)
        try:
            if cfg_file:
                p = Path(cfg_file).expanduser()
                if p.is_symlink() or not p.is_file():
                    raise ValueError(f"Invalid config file path: {p}")
                cfg = json.loads(p.read_text(encoding="utf-8"))
            else:
                cfg = fetch_hf_config(model_id)
            res = estimate_kaggle_fit(model_id, cfg, context_length=ctx)
        except (OSError, ValueError, RuntimeError) as exc:
            msg = str(exc)
            if json_out:
                print(json.dumps({"error": msg}))
            else:
                print(f"error: {msg}", file=sys.stderr)
            return 1
        if json_out:
            print(json.dumps(res, indent=2))
            return 0
        print(
            f"Kaggle Hardware Fit: {res['model_id']} (~{res['params_billions']}B, "
            f"ctx={res['context_length']}, pricing_source=unknown)"
        )
        for t in res["targets"]:
            bq = t["best_quant"]
            detail = f"{bq['quant']} (~{bq['total_gb']} GiB)" if bq else "exceeds budget"
            print(f"  - {t['target']:<14}  {t['verdict']:<5}  {detail}")
        return 0

    if subcmd == "bundle":
        model_id = getattr(args, "model_id", "")
        task = getattr(args, "task", "eval") or "eval"
        accel = getattr(args, "accelerator", "gpu") or "gpu"
        out_dir = getattr(args, "out_dir", None)
        dataset = getattr(args, "dataset", None)
        prompt = getattr(args, "prompt", None) or "Summarize quantization trade-offs in two sentences."
        try:
            res = generate_kaggle_kernel_bundle(
                model_id,
                task=task,
                accelerator=accel,
                out_dir=Path(out_dir) if out_dir else None,
                dataset_path=Path(dataset) if dataset else None,
                prompt=prompt,
            )
        except (OSError, ValueError) as exc:
            msg = str(exc)
            if json_out:
                print(json.dumps({"error": msg}))
            else:
                print(f"error: {msg}", file=sys.stderr)
            return 1
        if json_out:
            compact = {k: v for k, v in res.items() if k not in ("metadata_text", "script_text")}
            print(json.dumps(compact, indent=2))
            return 0
        if res["written_files"]:
            print(f"Wrote sanitized Kaggle bundle ({task}, {accel}):")
            for wf in res["written_files"]:
                print(f"  - {wf}")
        else:
            sys.stdout.write(res["script_text"])
        return 0

    print("error: expected kaggle {status,fit,bundle}", file=sys.stderr)
    return 2
