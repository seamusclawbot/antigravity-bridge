"""Read-only swarm diagnostics shared by doctor and MCP."""
import json
import shutil
from pathlib import Path

from agy_bridge.peers import colab as colab_hf
from agy_bridge.peers.nearai import PRO_PLUGIN_GLOBAL_DIR, _evaluate_attestation_route
from .catalog import _extract_models
from .config import DEFAULT_GATEWAY, PROFILE_DIR, LAUNCHER_DIR, load_config, _validate_gateway_url
from .quota import collect_quota_snapshot
from .settings_sync import validate_custom_models_configured


def collect_swarm_readiness(
    *, offline=False, profile_name=None, include_quota: bool = True,
    include_colab_leases: bool = True, launcher_dir=None, cfg=None,
) -> dict:
    launcher_dir = launcher_dir or LAUNCHER_DIR
    if cfg is None and profile_name and not offline:
        cfg = load_config()
    blocking: list[str] = []

    # 1. Custom model sync (ErrNoMessagesFit guard)
    target_models: list[str] = []
    profile_data = None
    profile_path = None
    if profile_name:
        cand = PROFILE_DIR / f"{profile_name}.json"
        if not cand.is_file():
            alt = Path(profile_name).expanduser()
            if alt.is_file():
                cand = alt
        if cand.is_file():
            profile_path = cand
            try:
                profile_data = json.loads(cand.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                blocking.append(f"profile_check: invalid JSON in {cand} ({exc})")
        else:
            blocking.append(f"profile_check: profile '{profile_name}' not found")
    if isinstance(profile_data, dict):
        sel_inc = (profile_data.get("select") or {}).get("include") if isinstance(profile_data.get("select"), dict) else []
        for mid in list(profile_data.get("include") or []) + list(sel_inc or []):
            if isinstance(mid, str) and mid and mid not in target_models:
                target_models.append(mid)
        for mid in (profile_data.get("tiers") or {}).values():
            if isinstance(mid, str) and mid and mid not in target_models:
                target_models.append(mid)
    elif not profile_name and launcher_dir.is_dir():
        for lf in sorted(launcher_dir.glob("nearai-*")):
            if lf.name == "nearai-agent-runner":
                continue
            try:
                text = lf.read_text(encoding="utf-8", errors="replace")
                for mid in _extract_models(text):
                    if mid and mid not in target_models:
                        target_models.append(mid)
            except OSError:
                continue

    missing_custom = validate_custom_models_configured(target_models) if target_models else []
    custom_models_sync = {
        "status": "ok" if not missing_custom else "missing_limits",
        "checked_count": len(target_models),
        "missing_models": missing_custom,
    }
    if missing_custom:
        blocking.append(f"custom_models_sync: {len(missing_custom)} model(s) missing token limits")

    # 2. Quota telemetry (read-only, bounded 6s)
    quota = collect_quota_snapshot(include_local=not offline, offline=offline, timeout=6.0) if include_quota else None

    # 3. Peer availability (read-only)
    pro_dir = PRO_PLUGIN_GLOBAL_DIR
    nearai_plugin_ok = pro_dir.exists() and (pro_dir / "plugin.json").exists()
    peers: dict[str, dict[str, object]] = {
        "nearai": {
            "status": "ok" if nearai_plugin_ok else "missing",
            "plugin_dir": str(pro_dir),
            "swarm_skill_installed": (pro_dir / "skills" / "agy-swarm" / "SKILL.md").is_file(),
        },
        "colab": {
            "status": "ok" if shutil.which("colab") else "unavailable",
        },
        "grok": {
            "status": "ok" if (shutil.which("grok") or shutil.which("grok-cli")) else "unavailable",
        },
        "codex": {
            "status": "ok" if shutil.which("codex") else "unavailable",
        },
        "claude": {
            "status": "ok" if shutil.which("claude") else "unavailable",
        },
    }

    # 4. Advisory Colab leases (strictly read-only — never mutates state)
    colab_leases = colab_hf.get_colab_lease_status(read_only=True) if include_colab_leases else {}
    if colab_leases.get("status") == "corrupt":
        blocking.append(f"colab_leases: corrupt state ({colab_leases.get('error')})")

    # 5. Optional profile check
    profile_check = None
    if profile_name:
        if profile_data is None:
            profile_check = {
                "profile": profile_name,
                "status": "missing" if profile_path is None else "invalid",
                "attestation_required": None,
                "preflight": None,
            }
        else:
            att_req = bool(profile_data.get("attestation_required"))
            preflight_res = None
            p_status = "ok"
            if att_req:
                if offline:
                    p_status = "skipped_offline"
                    preflight_res = {"status": "skipped_offline"}
                else:
                    gw = _validate_gateway_url(cfg.get("gateway_url") or DEFAULT_GATEWAY)
                    first_model = target_models[0] if target_models else ""
                    gate = _evaluate_attestation_route(gateway=gw, model=first_model)
                    preflight_res = gate
                    if gate.get("failed"):
                        p_status = "failed"
                        blocking.append(
                            f"profile_check: attestation_required preflight failed ({', '.join(gate['failed'])})"
                        )
            profile_check = {
                "profile": profile_name,
                "path": str(profile_path) if profile_path else None,
                "status": p_status,
                "attestation_required": att_req,
                "preflight": preflight_res,
            }

    ready = len(blocking) == 0
    report = {
        "schema_version": 1,
        "ready": ready,
        "offline": offline,
        "blocking_issues": blocking,
        "checks": {
            "custom_models_sync": custom_models_sync,
            "quota": quota,
            "peers": peers,
            "colab_leases": colab_leases,
            "profile_check": profile_check,
        },
    }

    if not include_quota:
        del report["checks"]["quota"]
    if not include_colab_leases:
        del report["checks"]["colab_leases"]
    return report
