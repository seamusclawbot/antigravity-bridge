"""Read-only swarm diagnostics shared by doctor and MCP."""
import json
import shutil
from pathlib import Path

from agy_bridge.peers import colab as colab_hf
from agy_bridge.peers.nearai import PRO_PLUGIN_GLOBAL_DIR, _evaluate_attestation_route
from .catalog import _extract_models, load_catalog
from .config import DEFAULT_GATEWAY, PROFILE_DIR, LAUNCHER_DIR, load_config, _validate_gateway_url
from .quota import collect_quota_snapshot
from .settings_sync import validate_custom_models_configured
from .trust import compile_execution_plan


def collect_swarm_readiness(
    *, offline=False, profile_name=None, include_quota: bool = True,
    include_colab_leases: bool = True, launcher_dir=None, cfg=None, catalog=None,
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
            if catalog is not None:
                eff_catalog = catalog
            else:
                try:
                    eff_catalog = load_catalog(cfg or {}, offline=True)
                except (Exception, SystemExit):
                    eff_catalog = {"models": []}
            gw = _validate_gateway_url((cfg or {}).get("gateway_url") or DEFAULT_GATEWAY)
            exec_plan = compile_execution_plan(
                profile_data,
                profile_name=profile_name,
                catalog=eff_catalog,
                offline=offline,
                gateway_url=gw,
                cfg=cfg,
            )
            if exec_plan.blocking_reasons:
                p_status = "failed"
                for reason in exec_plan.blocking_reasons:
                    blocking.append(f"profile_check: {reason}")
            if att_req:
                if offline:
                    if p_status != "failed":
                        p_status = "skipped_offline"
                    preflight_res = {"status": "skipped_offline"}
                else:
                    tee_models: list[str] = []
                    for r in exec_plan.routes:
                        if (
                            r.trust.execution_location == "provider_tee"
                            and r.readiness != "unavailable"
                            and r.physical_model
                            and r.physical_model not in tee_models
                        ):
                            tee_models.append(r.physical_model)
                    if not tee_models:
                        tee_models = [target_models[0]] if target_models else [""]
                    if len(tee_models) == 1:
                        gate = _evaluate_attestation_route(gateway=gw, model=tee_models[0])
                        preflight_res = gate
                        if gate.get("failed"):
                            p_status = "failed"
                            blocking.append(
                                f"profile_check: attestation_required preflight failed ({', '.join(gate['failed'])})"
                            )
                    else:
                        route_gates: dict[str, dict] = {}
                        failed_models: list[str] = []
                        combined_failed: list[str] = []
                        for phys_model in tee_models:
                            gate = _evaluate_attestation_route(gateway=gw, model=phys_model)
                            route_gates[phys_model] = gate
                            if gate.get("failed"):
                                p_status = "failed"
                                failed_models.append(phys_model)
                                for item in gate["failed"]:
                                    if item not in combined_failed:
                                        combined_failed.append(item)
                                blocking.append(
                                    f"profile_check: attestation_required preflight failed for {phys_model} ({', '.join(gate['failed'])})"
                                )
                        preflight_res = {
                            "mode": "opt_in_attestation_route_check",
                            "status": "fail_closed" if failed_models else "eligible",
                            "failed": combined_failed,
                            "models": route_gates,
                        }
            profile_check = {
                "profile": profile_name,
                "path": str(profile_path) if profile_path else None,
                "status": p_status,
                "attestation_required": att_req,
                "preflight": preflight_res,
                "execution_plan": exec_plan.to_dict(),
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
