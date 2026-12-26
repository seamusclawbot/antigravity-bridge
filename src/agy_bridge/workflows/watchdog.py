"""Deterministic health digests, read-only Colab lease watchdogs, and draft-only council audits."""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agy_bridge.attestation.evidence import redact_secrets
from agy_bridge.core.ack import (
    ArtifactSink,
    build_delegation_receipt,
    build_tiny_ack,
    default_council_summary,
)
from agy_bridge.core.catalog import load_catalog
from agy_bridge.core.config import DEFAULT_GATEWAY, load_config, resolve_api_key
from agy_bridge.core.drift import (
    DEFAULT_BASELINE_PATH,
    build_catalog_snapshot,
    collect_profile_models,
    diff_catalog_snapshots,
    load_catalog_snapshot,
)
from agy_bridge.core.fs_safe import _validate_safe_destination
from agy_bridge.core.ledger import get_ledger_health, load_ledger_entries, summarize_ledger
from agy_bridge.core.privacy import redact_text_secrets
from agy_bridge.core.readiness import collect_swarm_readiness
from agy_bridge.core.trust import classify_route_trust
from agy_bridge.peers import colab as colab_hf
from agy_bridge.peers import colab_hosted
from agy_bridge.workflows.council import (
    collect_review_input,
    format_council_markdown,
    is_model_tee,
    resolve_council_panel,
    run_council,
)

_SEVERITY_RANK = {"ok": 0, "attention": 1, "critical": 2}


def _bump_status(current: str, candidate: str) -> str:
    if _SEVERITY_RANK.get(candidate, 0) > _SEVERITY_RANK.get(current, 0):
        return candidate
    return current


def _redact_report_text(text: str) -> str:
    redacted = str(redact_secrets(str(text or "")))
    redacted, _ = redact_text_secrets(redacted)
    return redacted


def _format_health_digest_markdown(report: dict[str, Any]) -> str:
    lines: list[str] = [
        "# Antigravity Bridge Health Digest",
        "",
        f"- **Generated (UTC):** `{report.get('generated_at_utc')}`",
        f"- **Status:** `{report.get('status')}`",
        f"- **Offline:** `{report.get('offline')}` | **Window:** `{report.get('since')}` | **LLM calls:** `{report.get('llm_calls', 0)}`",
        "",
    ]
    findings = report.get("findings") or []
    lines.append(f"## Findings ({len(findings)})")
    lines.append("")
    if findings:
        for item in findings:
            lines.append(f"- {item}")
    else:
        lines.append("_No issues detected._")
    lines.append("")

    ledger = report.get("ledger") or {}
    lines.append("## Ledger Summary")
    lines.append("")
    lines.append(
        f"- Calls: `{ledger.get('total_calls', 0)}` | "
        f"Cost: `${float(ledger.get('total_cost_usd', 0.0)):.6f}` | "
        f"Est. local savings: `${float(ledger.get('total_estimated_savings_usd', 0.0)):.6f}`"
    )
    lhealth = report.get("ledger_health") or {}
    lines.append(
        f"- Health: valid=`{lhealth.get('valid_entries', 0)}` "
        f"corrupt=`{lhealth.get('corrupt_lines', 0)}` "
        f"dropped=`{lhealth.get('dropped_records', 0)}`"
    )
    lines.append("")

    leases = report.get("colab_leases") or {}
    lines.append("## Colab Leases (Advisory, Read-Only)")
    lines.append("")
    lines.append(
        f"- Status: `{leases.get('status', 'unknown')}` | "
        f"Active: `{leases.get('active_lease_count')}` | "
        f"Expired/unverified: `{len(leases.get('expired_unverified') or [])}`"
    )
    lines.append("- _Note: `agy-bridge` never auto-deletes remote Colab VMs._")
    lines.append("")

    drift = report.get("drift")
    if isinstance(drift, dict):
        lines.append("## Model Drift")
        lines.append("")
        lines.append(
            f"- Severity: `{drift.get('severity')}` | "
            f"Removed: `{len(drift.get('removed_models') or [])}` | "
            f"TEE downgrades: `{len(drift.get('tee_downgrades') or [])}` | "
            f"Context regressions: `{len(drift.get('context_regressions') or [])}` | "
            f"Pricing changes: `{len(drift.get('pricing_changes') or [])}`"
        )
        lines.append("")

    return "\n".join(lines)


def run_health_digest(
    *,
    offline: bool = True,
    since: str = "24h",
    baseline_path: Path | None = None,
    include_quota: bool = False,
    out_path: str | None = None,
    catalog: dict[str, Any] | None = None,
    profile_models: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    """Build a deterministic, zero-LLM health digest covering readiness, leases, ledger, and drift."""
    readiness = collect_swarm_readiness(
        offline=offline,
        include_quota=include_quota,
        include_colab_leases=True,
    )
    colab_leases = colab_hf.get_colab_lease_status(read_only=True)
    ledger_entries = load_ledger_entries(since=since)
    ledger_summary = summarize_ledger(ledger_entries)
    ledger_health = get_ledger_health()

    status = "ok"
    findings: list[str] = []

    custom_sync = (readiness.get("checks") or {}).get("custom_models_sync") or {}
    missing_models = custom_sync.get("missing_models") or []
    if missing_models:
        status = _bump_status(status, "attention")
        findings.append(
            f"Custom model limits missing for {len(missing_models)} model(s): "
            f"{', '.join(str(m) for m in missing_models[:5])}. Run `agy-bridge sync-settings`."
        )

    for issue in readiness.get("blocking_issues") or []:
        if "custom_models_sync:" in str(issue):
            continue
        status = _bump_status(status, "attention")
        findings.append(f"Readiness: {issue}")

    if colab_leases.get("status") == "corrupt":
        status = _bump_status(status, "critical")
        findings.append(f"Colab lease state is corrupt: {colab_leases.get('error')}")
    expired_leases = colab_leases.get("expired_unverified") or []
    if expired_leases:
        status = _bump_status(status, "attention")
        rids = ", ".join(str(e.get("runtime_id") or "unknown") for e in expired_leases[:5])
        findings.append(
            f"{len(expired_leases)} expired/unverified Colab lease(s) ({rids}); "
            "verify and terminate any idle remote VMs manually (never auto-deleted)."
        )

    corrupt_lines = int(ledger_health.get("corrupt_lines") or 0)
    if corrupt_lines > 0:
        status = _bump_status(status, "attention")
        findings.append(f"Usage ledger contains {corrupt_lines} corrupt line(s).")

    eff_baseline = Path(baseline_path).expanduser() if baseline_path is not None else DEFAULT_BASELINE_PATH
    drift_report: dict[str, Any] | None = None
    if eff_baseline.exists() or eff_baseline.is_symlink():
        try:
            baseline_snap = load_catalog_snapshot(eff_baseline)
            if catalog is not None:
                eff_catalog = catalog
            else:
                try:
                    eff_catalog = load_catalog(load_config(), offline=offline)
                except (Exception, SystemExit):
                    eff_catalog = {"models": []}
            current_snap = build_catalog_snapshot(eff_catalog, source="offline" if offline else "live")
            eff_profile_models = profile_models if profile_models is not None else collect_profile_models()
            drift_report = diff_catalog_snapshots(
                baseline_snap,
                current_snap,
                profile_models=eff_profile_models,
            )
            if drift_report["tee_downgrades"]:
                status = _bump_status(status, "critical")
                findings.append(
                    f"Model drift: {len(drift_report['tee_downgrades'])} TEE downgrade(s) detected."
                )
            if drift_report["removed_models"]:
                sev = "critical" if drift_report["severity"] == "critical" else "attention"
                status = _bump_status(status, sev)
                findings.append(
                    f"Model drift: {len(drift_report['removed_models'])} model(s) removed since baseline."
                )
            if drift_report["context_regressions"]:
                status = _bump_status(status, "attention")
                findings.append(
                    f"Model drift: {len(drift_report['context_regressions'])} context regression(s) detected."
                )
            if drift_report["pricing_changes"]:
                status = _bump_status(status, "attention")
                findings.append(
                    f"Model drift: {len(drift_report['pricing_changes'])} pricing change(s) detected."
                )
        except (OSError, ValueError) as exc:
            status = _bump_status(status, "attention")
            findings.append(f"Catalog baseline could not be evaluated: {exc}")

    report: dict[str, Any] = {
        "schema_version": 1,
        "kind": "health_digest",
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "status": status,
        "offline": bool(offline),
        "since": since,
        "llm_calls": 0,
        "findings": findings,
        "readiness": readiness,
        "colab_leases": colab_leases,
        "ledger": ledger_summary,
        "ledger_health": ledger_health,
        "drift": drift_report,
    }

    if out_path:
        dest = Path(out_path)
        _validate_safe_destination(dest)
        raw_text = (
            json.dumps(report, indent=2) + "\n"
            if dest.suffix.lower() == ".json"
            else _format_health_digest_markdown(report) + "\n"
        )
        redacted_text = _redact_report_text(raw_text)
        with ArtifactSink(dest, mode=0o600) as sink:
            sink.write_chunk(redacted_text)
            final_path, nbytes = sink.commit()
        report["artifact"] = str(final_path)
        report["artifact_bytes"] = nbytes

    return report


def run_lease_watchdog(*, warn_minutes_remaining: int = 15, now: float | None = None) -> dict[str, Any]:
    """Read-only inspection of advisory Colab leases; never mutates state or deletes remote VMs."""
    ref_now = float(time.time() if now is None else now)
    warn_seconds = max(0, int(warn_minutes_remaining)) * 60.0
    lease_status = colab_hf.get_colab_lease_status(read_only=True, now=ref_now)

    active = list(lease_status.get("active_leases") or [])
    expired = list(lease_status.get("expired_unverified") or [])
    expiring_soon: list[dict[str, Any]] = []
    reminders: list[str] = []
    status = "ok"

    if lease_status.get("status") == "corrupt":
        status = "critical"
        reminders.append(
            f"Colab lease state file is corrupt ({lease_status.get('error')}); inspect manually before spawning VMs."
        )
    else:
        for entry in active:
            exp_at = entry.get("expires_at")
            try:
                remaining_s = float(exp_at) - ref_now
            except (TypeError, ValueError):
                continue
            if remaining_s <= warn_seconds:
                item = dict(entry)
                item["minutes_remaining"] = round(max(0.0, remaining_s) / 60.0, 2)
                expiring_soon.append(item)
                status = _bump_status(status, "attention")
                reminders.append(
                    f"Lease for '{entry.get('runtime_id', 'unknown')}' expires in "
                    f"{item['minutes_remaining']:.1f}m; save outputs and stop the VM manually when done "
                    "(agy-bridge never auto-deletes remote Colab VMs)."
                )
        for entry in expired:
            status = _bump_status(status, "attention")
            reminders.append(
                f"Lease for '{entry.get('runtime_id', 'unknown')}' is expired/unverified; "
                "verify in Colab UI or CLI and stop it manually (agy-bridge never auto-deletes remote Colab VMs)."
            )

    owned_sessions = colab_hosted.list_owned_sessions(read_only=True, now=ref_now)
    if owned_sessions.get("status") == "corrupt":
        status = _bump_status(status, "critical")
        reminders.append(
            f"Hosted Colab session registry is corrupt ({owned_sessions.get('error')}); inspect manually."
        )
    else:
        for sess in owned_sessions.get("stale_sessions") or []:
            status = _bump_status(status, "attention")
            reminders.append(
                f"Owned Hosted Colab session '{sess.get('session_id')}' on runtime "
                f"'{sess.get('runtime_id')}' is stale ({sess.get('age_seconds', 0):.0f}s old); "
                "close session or confirm deletion manually (never auto-deleted)."
            )

    return {
        "schema_version": 1,
        "kind": "lease_watchdog",
        "status": status,
        "read_only": True,
        "auto_delete_remote_vms": False,
        "llm_calls": 0,
        "warn_minutes_remaining": int(warn_minutes_remaining),
        "state_path": lease_status.get("state_path"),
        "active_leases": active,
        "expiring_soon": expiring_soon,
        "expired_unverified": expired,
        "owned_sessions": owned_sessions,
        "reminders": reminders,
    }


def run_council_audit(
    *,
    staged: bool = False,
    diff_range: str | None = None,
    preset: str = "tee-security",
    tee_only: bool = True,
    dlp_mode: str = "redact",
    timeout: float = 90.0,
    out_path: str,
    delegation_receipt: bool = False,
    gateway_url: str | None = None,
    nearai_key: str | None = None,
    catalog: dict[str, Any] | None = None,
    cwd: Path | None = None,
    invoker=None,
) -> dict[str, Any]:
    """Run a strictly read-only council audit and write results solely to ``out_path`` (mode ``0o600``)."""
    dest = Path(out_path)
    _validate_safe_destination(dest)

    cfg = load_config()
    eff_gateway = gateway_url or cfg.get("gateway_url") or DEFAULT_GATEWAY
    if catalog is not None:
        eff_catalog = catalog
    else:
        try:
            eff_catalog = load_catalog(cfg, offline=True)
        except (Exception, SystemExit):
            eff_catalog = {"models": []}

    panel = resolve_council_panel(preset=preset, tee_only=tee_only, catalog=eff_catalog)
    use_diff = not staged and not diff_range
    review_text, input_meta = collect_review_input(
        use_diff=use_diff,
        staged=staged,
        range_spec=diff_range,
        cwd=cwd,
    )

    eff_key = nearai_key
    if eff_key is None:
        try:
            eff_key = resolve_api_key(cfg, prompt=False)
        except SystemExit:
            eff_key = ""

    council_kwargs: dict[str, Any] = {
        "review_text": review_text,
        "panel": panel,
        "gateway_url": eff_gateway,
        "nearai_key": eff_key,
        "timeout": float(timeout),
        "dlp_mode": dlp_mode,
        "catalog": eff_catalog,
    }
    if invoker is not None:
        council_kwargs["invoker"] = invoker

    report = run_council(**council_kwargs)
    report["input"] = input_meta
    rendered = _redact_report_text(format_council_markdown(report))

    with ArtifactSink(dest, mode=0o600) as sink:
        sink.write_chunk(rendered + "\n")
        final_path, nbytes = sink.commit()
        sha256_hex = sink.sha256_hex

    succeeded = int(report.get("succeeded", 0) or 0)
    total = len(report.get("panel") or panel)
    consensus_count = len(report.get("consensus_issues") or [])
    unique_count = len(report.get("unique_catches") or [])
    findings_total = consensus_count + unique_count

    if delegation_receipt:
        all_tee = all(is_model_tee(m, eff_catalog) for m in panel)
        trust = classify_route_trust(
            trust_tier="tee" if all_tee else "external",
            transport_class="remote_https",
            attestation_state="unchecked",
        )
        priv = report.get("privacy") or {}
        dlp_hits = int(priv.get("dlp_hits") or 0)
        if succeeded == 0:
            policy_verdict = "failed"
        elif dlp_hits > 0:
            policy_verdict = "redacted"
        else:
            policy_verdict = "passed"
        return build_delegation_receipt(
            status="ok" if succeeded > 0 else "error",
            task_class="council-audit",
            trust=trust,
            artifact_sha256=sha256_hex,
            bytes_written=nbytes,
            findings_count=findings_total,
            policy_verdict=policy_verdict,
            summary=default_council_summary(succeeded, total, consensus_count, unique_count),
        )

    return build_tiny_ack(
        status="ok" if succeeded > 0 else "error",
        command="watchdog council-audit",
        artifact=str(final_path),
        bytes_written=nbytes,
        summary=default_council_summary(succeeded, total, consensus_count, unique_count),
        metrics={
            "models_succeeded": succeeded,
            "models_total": total,
            "consensus_issues": consensus_count,
            "unique_catches": unique_count,
            "artifact_sha256": sha256_hex[:16],
        },
    )
