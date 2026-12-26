"""Opt-in MCP App contract. Only explicit refresh and preflight may probe services."""
import json
import math
import os
import re
import stat
from datetime import datetime, timezone
from functools import partial
from importlib import resources
from pathlib import Path

from agy_bridge.attestation.evidence import collect_evidence, build_verification_summary, redact_secrets
from agy_bridge.core.ledger import load_ledger_entries, summarize_ledger, get_ledger_health
from agy_bridge.core.privacy import DLP_MODES, redact_text_secrets, scan_text_for_secrets
from agy_bridge.core.quota import collect_quota_snapshot
from agy_bridge.core.readiness import collect_swarm_readiness
from agy_bridge.core.trust import ATTESTATION_STATES
from agy_bridge.core.ui_state import (
    DEFAULT_UI_STATE, UiStateConflictError, load_ui_state, save_ui_mode_default,
    valid_id, validate_mode,
)
from agy_bridge.peers.claude import detect_claude_auth
from agy_bridge.peers.codex import detect_codex_auth
from agy_bridge.peers.colab import get_colab_lease_status
from agy_bridge.peers.colab_hosted import list_owned_sessions
from agy_bridge.peers.grok import detect_grok_auth
from .council import COUNCIL_PRESETS, is_model_tee, resolve_council_panel
from .eval_bench import load_eval_history, rank_from_eval_history
from .mcp_server import _load_offline_catalog, _resolve_gateway, _resolve_optional_api_key

UI_RESOURCE_URI = "ui://agy-bridge/assistant.html"
COUNCIL_CARD_URI = "ui://agy-bridge/council-card.html"
PRIVACY_CARD_URI = "ui://agy-bridge/privacy-card.html"
COMMAND_CENTER_URI = "ui://agy-bridge/command-center.html"
FILE_VIEWER_URI = "ui://agy-bridge/file-viewer.html"
UI_RESOURCE_MIME = "text/html;profile=mcp-app"
MAX_UI_HTML_BYTES = 10 * 1024 * 1024
FILE_VIEWER_EXTENSIONS = (".agy-profile.json", ".attest.json", ".council.json")
MAX_VIEWER_FILE_BYTES = 2 * 1024 * 1024
UI_RESOURCES: dict[str, tuple[str, str, str]] = {
    UI_RESOURCE_URI: (
        "assistant.html",
        "Antigravity Bridge Assistant",
        "Team, Usage and Checks",
    ),
    COUNCIL_CARD_URI: (
        "council-card.html",
        "Antigravity Bridge Council Card",
        "Interactive Consensus vs. Unique Catches review card",
    ),
    PRIVACY_CARD_URI: (
        "privacy-card.html",
        "Antigravity Bridge Privacy Card",
        "Sanitized two-layer DLP redaction preview card",
    ),
    COMMAND_CENTER_URI: (
        "command-center.html",
        "Bridge Command Center",
        "Full-page Bridge overview of team, usage, readiness, evals and Colab leases",
    ),
    FILE_VIEWER_URI: (
        "file-viewer.html",
        "Bridge Artifact Viewer",
        "Read-only viewer for .agy-profile.json, .attest.json and .council.json",
    ),
}
UI_APP_TOOL_META = {"ui": {"visibility": ["app"]}}
UI_ENTRYPOINT_TOOL_META = {
    "ui": {"resourceUri": UI_RESOURCE_URI},
    "com.google.antigravity/ui": {"entrypoints": [
        {"type": "aux_pane", "title": "Antigravity Bridge", "hideFloatingComposer": True}
    ]},
}
COMMAND_CENTER_ENTRYPOINT_META = {
    "ui": {"resourceUri": COMMAND_CENTER_URI},
    "com.google.antigravity/ui": {"entrypoints": [
        {"type": "global", "title": "Bridge Command Center"}
    ]},
}
FILE_VIEWER_ENTRYPOINT_META = {
    "ui": {"resourceUri": FILE_VIEWER_URI},
    "com.google.antigravity/ui": {"entrypoints": [
        {
            "type": "file",
            "title": "Bridge Artifact Viewer",
            "extensions": list(FILE_VIEWER_EXTENSIONS),
        }
    ]},
}
_LOCAL_RO_ANNOTATIONS = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}
_NET_RO_ANNOTATIONS = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": True,
}
_LOCAL_RW_ANNOTATIONS = {
    "readOnlyHint": False,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}
NOTE = "Budget is an advisory target, not a guaranteed proxy spend cap."
OPEN = "open_agy_bridge_assistant"
OPEN_COMMAND_CENTER = "open_agy_bridge_command_center"
OPEN_FILE_VIEWER = "open_agy_bridge_file_viewer"


class UIHtmlError(ValueError):
    """Static bundle validation messages safe to return to the client."""


def load_ui_resource_html(uri: str, override_path: str | None = None) -> str:
    """Load a packaged MCP App HTML resource (with symlink and 10 MiB safety checks)."""
    entry = UI_RESOURCES.get(uri)
    if entry is None:
        raise KeyError(f"Unknown UI resource: {uri}")
    filename = entry[0]
    label = "Assistant HTML" if uri == UI_RESOURCE_URI else f"UI resource {filename}"
    override = (override_path or os.environ.get("AGY_BRIDGE_UI_HTML")) if uri == UI_RESOURCE_URI else None
    source = Path(override) if override else resources.files("agy_bridge.resources").joinpath(filename)
    try:
        if isinstance(source, Path):
            if source.is_symlink():
                raise UIHtmlError(f"{label} must be a regular non-symlink file")
            size = source.stat().st_size
            if not source.is_file():
                raise UIHtmlError(f"{label} must be a regular non-symlink file")
            if size > MAX_UI_HTML_BYTES:
                raise UIHtmlError(f"{label} exceeds 10 MiB")
        with source.open("rb") as stream:
            data = stream.read(MAX_UI_HTML_BYTES + 1)
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"Missing {filename} bundle. Build UI or use --ui-html.") from exc
    if len(data) > MAX_UI_HTML_BYTES:
        raise UIHtmlError(f"{label} exceeds 10 MiB")
    html = data.decode("utf-8")
    if not html.strip():
        raise UIHtmlError(f"{label} is empty")
    return html


def load_ui_html(override_path: str | None = None) -> str:
    return load_ui_resource_html(UI_RESOURCE_URI, override_path=override_path)


def _enum(*choices):
    return {"type": "string", "enum": list(choices)}


STRING = {"type": "string"}
BOOL = {"type": "boolean"}
BUDGET = {"type": ["number", "null"], "minimum": 0}
TEAM = dict(mode=_enum("swarm", "council"), preset=STRING,
            panel={"type": "array", "items": STRING}, tee_only=BOOL,
            dlp_mode=_enum(*DLP_MODES), budget_target_usd=BUDGET)


def _tool(name, description, fields, required=(), *, annotations=None, meta=None):
    schema = dict(type="object", properties=fields, required=list(required), additionalProperties=False)
    resolved_meta = meta if meta is not None else (UI_ENTRYPOINT_TOOL_META if name == OPEN else UI_APP_TOOL_META)
    return dict(name=name, description=description, inputSchema=schema,
                annotations=dict(annotations or _LOCAL_RO_ANNOTATIONS),
                _meta=resolved_meta)


UI_TOOL_DEFS = [
    _tool(OPEN, "Open Antigravity Bridge Assistant", dict(tab=_enum("team", "usage", "checks")),
          annotations=_LOCAL_RO_ANNOTATIONS),
    _tool(OPEN_COMMAND_CENTER, "Open Bridge Command Center",
          dict(section=_enum("overview", "team", "usage", "readiness", "evals", "colab")),
          annotations=_LOCAL_RO_ANNOTATIONS, meta=COMMAND_CENTER_ENTRYPOINT_META),
    _tool(OPEN_FILE_VIEWER, "Open Bridge Artifact Viewer (read-only)",
          dict(path=STRING), ["path"],
          annotations=_LOCAL_RO_ANNOTATIONS, meta=FILE_VIEWER_ENTRYPOINT_META),
    _tool("ui_team_state", "Read cached models and defaults", dict(mode=TEAM["mode"], search=STRING),
          annotations=_LOCAL_RO_ANNOTATIONS),
    _tool("ui_team_validate", "Validate team policy", TEAM, ["mode"],
          annotations=_LOCAL_RO_ANNOTATIONS),
    _tool("ui_team_save", "Save validated defaults",
          dict(TEAM, expected_revision=dict(type="integer", minimum=0)), ["mode", "expected_revision"],
          annotations=_LOCAL_RW_ANNOTATIONS),
    _tool("ui_usage_summary", "Summarize local ledger",
          dict(window=_enum("24h", "7d", "30d"), group_by=_enum("peer", "model"), budget_target_usd=BUDGET),
          annotations=_LOCAL_RO_ANNOTATIONS),
    _tool("ui_quota_refresh", "Probe provider quotas", dict(timeout=dict(type="number"), check_local=BOOL),
          annotations=_NET_RO_ANNOTATIONS),
    _tool("ui_readiness", "Check local readiness",
          {k: TEAM[k] for k in ("mode", "panel", "tee_only", "dlp_mode")},
          annotations=_LOCAL_RO_ANNOTATIONS),
    _tool("ui_attestation_check", "Check trusted gateway evidence",
          dict(model=STRING, provider=STRING, verify_crypto=BOOL, gateway=STRING),
          annotations=_NET_RO_ANNOTATIONS),
]


def _check(value, schema):
    kind = schema["type"]
    if isinstance(kind, list):
        if value is None and "null" in kind:
            return
        kind = "number"
    if kind == "array":
        if not isinstance(value, list):
            raise ValueError
        for item in value:
            _check(item, schema["items"])
    elif kind in ("number", "integer"):
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError
        if kind == "integer" and type(value) is not int:
            raise ValueError
        if "minimum" in schema and value < schema["minimum"]:
            raise ValueError
    elif kind == "boolean":
        if type(value) is not bool:
            raise ValueError
    elif not isinstance(value, str) or ("enum" in schema and value not in schema["enum"]):
        raise ValueError


def _safe(value):
    if isinstance(value, str):
        return value if not scan_text_for_secrets(value) else None
    if type(value) in (int, float, bool) and math.isfinite(value):
        return value
    return None


def _fields(obj, names):
    return {key: _safe(obj[key]) for key in names.split() if key in obj}


def _trust(mid, catalog):
    if mid.startswith("local:"):
        return "local"
    return "tee" if is_model_tee(mid, catalog) else "external"


MODE_DESCRIPTIONS = {
    "swarm": (
        "Set preferred models, privacy/DLP policy, and an advisory budget target to attach "
        "to your next prompt or /swarm run. Existing skills and subagents remain available."
    ),
    "council": (
        "Select 2–4 council-callable models for a concurrent adversarial review "
        "(agy-bridge council / diff-review) synthesizing Consensus Issues vs. Unique Catches."
    ),
}

PEER_LABELS = {
    "local": "Local / Self-hosted ($0)", "nearai": "NEAR AI", "grok": "Grok (xAI)",
    "codex": "OpenAI Codex", "openai": "OpenAI API", "anthropic": "Anthropic API",
    "openrouter": "OpenRouter", "claude": "Claude Code",
}
LOCAL_HOST = "Local / Self-hosted"
ROUTES = {
    "codex:gpt-6.3-astra": "openai-codex",
    "grok:grok-4.7": "xai",
    "claude:claude-code": "anthropic-claude",
    "local:self-hosted": "local",
}


def _sources():
    try:
        ready = bool(_resolve_optional_api_key())
    except (Exception, SystemExit):
        ready = False
    sources = [dict(id="nearai", label="NEAR AI", auth_kind="api_key", auth_ready=ready,
                    auth_label="Key set" if ready else "Key needed")]
    for peer, detect in (("codex", detect_codex_auth), ("grok", detect_grok_auth),
                         ("claude", detect_claude_auth)):
        try:
            auth = detect(probe_version=False)
            oauth = bool(auth.get("oauth_cli", {}).get("authenticated"))
            key = bool(auth.get("api_key", {}).get("present"))
        except (Exception, SystemExit):
            oauth = key = False
        sources.append(dict(id=peer, label=PEER_LABELS[peer], auth_ready=oauth or key,
                            auth_kind="oauth" if oauth else "api_key" if key else "oauth_or_api_key",
                            auth_label="OAuth login" if oauth else "Key set" if key else "Not configured"))
    sources.append(dict(id="local", label=LOCAL_HOST, auth_kind="none",
                        auth_ready=True, auth_label="Local (no key)"))
    return sources


def _model_info(mid, catalog, sources, *, listed=False):
    peer, sep, _ = mid.partition(":")
    source = peer if sep else "nearai"
    route = source in ("codex", "grok", "claude")
    trust = "external" if route else _trust(mid, catalog)
    if route:
        host = f"{peer.title()} · Subscription"
    elif trust == "local":
        host = LOCAL_HOST
    else:
        host = "NEAR AI · TEE-hosted" if trust == "tee" else "NEAR AI · Cloud proxy"
    auth = sources[source]
    return dict(id=mid, source=source, trust_class=trust, tee_eligible=trust == "tee",
                host_label=host, auth_ready=auth["auth_ready"], auth_label=auth["auth_label"],
                council_eligible=not route and (listed or mid != "local:self-hosted"))


def _team(args, catalog):
    sources = {row["id"]: row for row in _sources()}
    models = []
    seen = set()
    for row in catalog.get("models", []):
        if not isinstance(row, dict) or not valid_id(row.get("id")):
            continue
        mid = row["id"]
        seen.add(mid)
        provider = row.get("provider_type") or row.get("provider") or row.get("owned_by")
        model = _model_info(mid, catalog, sources, listed=True)
        metadata = _fields(row, "prompt_price completion_price price_tier")
        metadata["provider"] = _safe(provider)
        metadata["context_length"] = _safe(row.get("context_length", row.get("context")))
        for key, value in metadata.items():
            if isinstance(value, str) and (not re.fullmatch(r"[A-Za-z0-9$+_. -]+", value)
                                           or value.lower().startswith(("bearer ", "basic "))):
                value = None
            model[key] = value
        models.append(model)
    for mid, provider in ROUTES.items():
        if mid not in seen:
            models.append(dict(_model_info(mid, catalog, sources), provider=provider))
    search = args.get("search", "").casefold()
    models = [m for m in models if any(search in str(m[k] or "").casefold()
                                      for k in ("id", "provider", "host_label", "source"))]
    return dict(load_ui_state(), mode=args.get("mode", "swarm"), models=models,
                sources=list(sources.values()), mode_descriptions=MODE_DESCRIPTIONS,
                presets=COUNCIL_PRESETS, dlp_modes=list(DLP_MODES))


def _validate(args, catalog):
    mode = args["mode"]
    values = {**DEFAULT_UI_STATE["defaults"][mode], **args}
    del values["mode"]
    validate_mode(mode, values)
    panel = values["panel"]
    errors, warnings = [], []
    if len(set(map(str.lower, panel))) != len(panel):
        errors.append("Select unique models.")
    if mode == "council":
        try:
            panel = resolve_council_panel(values["preset"], ",".join(panel),
                                          tee_only=values["tee_only"], catalog=catalog)
        except ValueError as exc:
            errors.append(str(exc))
    elif not panel:
        errors.append("Select at least one swarm model.")
    sources = {row["id"]: row for row in _sources()}
    listed = {row["id"] for row in catalog.get("models", [])
              if isinstance(row, dict) and valid_id(row.get("id"))}
    trust = {}
    for mid in panel:
        model = _model_info(mid, catalog, sources, listed=mid in listed)
        trust[mid] = model["trust_class"]
        if mode == "council" and not model["council_eligible"]:
            errors.append(f"{mid} is Swarm/skill-only and not directly callable by agy-bridge council.")
        if not model["auth_ready"]:
            warnings.append(f"{mid} ({model['host_label']}) requires credentials or login ({model['auth_label']}).")
    count = list(trust.values()).count("tee")
    if values["tee_only"] and count != len(panel):
        errors.append("TEE-only selection contains ineligible models.")
    if "external" in trust.values() and values["dlp_mode"] in ("off", "warn"):
        warnings.append("External models may receive unredacted data.")
    summary = dict(selected_count=len(panel), tee_eligible_count=count, tee_hosted_count=count, models=trust,
                   attestation_status="unchecked")
    noun = "model" if len(panel) == 1 else "models"
    return dict(valid=not errors, errors=errors, warnings=warnings, enforcement_note=NOTE,
                panel=panel, trust_summary=summary,
                attachment=None if errors else dict(values, mode=mode, panel=panel),
                attachment_label=f"{mode.title()} · {len(panel)} {noun}")


def _usage(args):
    window, group = args.get("window", "24h"), args.get("group_by", "peer")
    totals = summarize_ledger(load_ledger_entries(since=window))
    spend = totals["total_cost_usd"]
    target = args.get("budget_target_usd")
    groups = {name: _fields(row, "count prompt_tokens completion_tokens cost_usd estimated_savings_usd")
              for name, row in totals["by_" + group].items() if valid_id(name)}
    labels = PEER_LABELS.copy()
    for name in groups:
        labels.setdefault(name, name.replace("_", " ").replace("-", " ").title() if group == "peer" else name)
    return dict(peer_labels=labels,
                usage_scope_note="Tracks calls routed through agy-bridge (including self-hosted/LAN "
                                 "models logged as Local / Self-hosted). Built-in Google Antigravity "
                                 "usage appears under Provider quota.",
                window=window, group_by=group, groups=groups, spend_usd=spend,
                calls=totals["total_calls"], tokens=totals["total_prompt_tokens"] + totals["total_completion_tokens"],
                estimated_savings_usd=totals["total_estimated_savings_usd"],
                remaining_usd=None if target is None else target - spend, enforcement_note=NOTE,
                health=_fields(get_ledger_health(), "exists valid_entries corrupt_lines dropped_records"))


def _quota(args):
    snapshot = collect_quota_snapshot(timeout=max(1., min(15., args.get("timeout", 6.))),
                                      include_local=args.get("check_local", False))
    agy = snapshot.get("antigravity") or {}
    groups = [
        dict(name=_safe(g.get("name")), buckets=[
            _fields(b, "id window remaining_fraction reset_time") for b in g.get("buckets", [])
        ]) for g in agy.get("groups", [])
    ]
    grok = snapshot.get("grok") or {}
    percentages = (grok.get("metrics") or {}).get("percentages")
    return dict(captured_at_utc=snapshot.get("captured_at_utc") or datetime.now(timezone.utc).isoformat(),
                antigravity=dict(status=_safe(agy.get("status")), groups=groups),
                colab=_fields(snapshot.get("colab") or {}, "status balance_cu usage_rate_cu_hr active_assignments"),
                grok=dict(status=_safe(grok.get("status")), percentages=None if percentages is None else
                          [_safe(n) for n in percentages]),
                local_endpoints=[_fields(e, "name status models_count") for e in snapshot.get("local_endpoints", [])])


def _readiness(args, catalog):
    report = collect_swarm_readiness(offline=True, include_quota=False, include_colab_leases=False)
    checks = report["checks"]
    checks["peers"]["nearai"].pop("plugin_dir", None)
    checks["custom_models_sync"].pop("missing_models", None)
    mode = args.get("mode", "swarm")
    selection = {**load_ui_state()["defaults"][mode], "mode": mode, **args}
    validation = _validate(selection, catalog)
    report.update(validation["trust_summary"], policy_valid=validation["valid"],
                  errors=validation["errors"], warnings=validation["warnings"])
    return report


def _attestation(args, default_gateway):
    gateway = _resolve_gateway(args.get("gateway"), default_gateway, require_trusted_host=True)
    crypto = args.get("verify_crypto", False)
    evidence = collect_evidence(gateway=gateway, model=args.get("model", ""),
                                provider=args.get("provider", ""), verify_crypto=crypto,
                                include_tls_fingerprint=True)
    summary = build_verification_summary(evidence)
    valid = (evidence.get("validation") or {}).get("valid") is True and not evidence.get("errors")
    if crypto:
        results = [evidence.get("gateway_quote_verification") or {}]
        for key in ("model_quote_verifications", "gpu_verifications"):
            results.extend(item.get("result") or {} for item in evidence.get(key) or [])
        valid = valid and all(item.get("verified") is True for item in results)
    return dict(ok=valid, status=_safe(evidence.get("status", "unverified")), verify_crypto=crypto,
                verification_summary=_fields(summary, "overall request_binding tls_binding gateway_quote model_execution"))


def _eval_summary() -> dict:
    """Return read-only sanitized empirical eval summary (zero network)."""
    try:
        rows = load_eval_history()
        ranked = rank_from_eval_history()
    except Exception:
        return dict(status="unavailable", total_runs=0, top_ranked=[])
    top_ranked = []
    for row in ranked[:5]:
        if not isinstance(row, dict):
            continue
        raw_rate = row.get("pass_rate")
        pass_rate = float(raw_rate) if (type(raw_rate) in (int, float) and math.isfinite(raw_rate)) else None
        raw_cost = row.get("cost_per_successful_task_usd")
        cost = float(raw_cost) if (type(raw_cost) in (int, float) and math.isfinite(raw_cost)) else None
        top_ranked.append(dict(
            model=_safe(row.get("model") or row.get("candidate_id") or row.get("label")),
            provider=_safe(row.get("provider") or row.get("peer")),
            task_class=_safe(row.get("task_class")),
            pass_rate=pass_rate,
            cost_per_successful_task_usd=cost,
        ))
    return dict(status="ok", total_runs=len(rows), top_ranked=top_ranked)


def _colab_leases_summary() -> dict:
    """Return read-only sanitized Colab lease and owned-session counts (zero network)."""
    lease_status = "unavailable"
    active_leases = 0
    owned_sessions = 0
    try:
        leases = get_colab_lease_status(read_only=True)
        if isinstance(leases, dict):
            raw_status = leases.get("status")
            lease_status = _safe(raw_status) or ("ok" if leases.get("no_active_local_leases") is not None else "unavailable")
            raw_list = leases.get("leases") or leases.get("active_leases")
            if isinstance(raw_list, list):
                active_leases = len(raw_list)
            elif leases.get("active_count") is not None and type(leases.get("active_count")) is int:
                active_leases = max(0, leases["active_count"])
    except Exception:
        lease_status = "unavailable"
    try:
        sessions = list_owned_sessions(read_only=True)
        if isinstance(sessions, dict):
            raw_sessions = sessions.get("sessions")
            if isinstance(raw_sessions, list):
                owned_sessions = len(raw_sessions)
            elif type(sessions.get("count")) is int:
                owned_sessions = max(0, sessions["count"])
    except Exception:
        owned_sessions = 0
    return dict(
        status=lease_status,
        active_lease_count=active_leases,
        owned_session_count=owned_sessions,
        read_only=True,
    )


def _command_center(args, catalog) -> dict:
    return dict(
        team=_team({}, catalog),
        usage=_usage({}),
        readiness=_readiness({}, catalog),
        eval_summary=_eval_summary(),
        colab_leases=_colab_leases_summary(),
        initial_section=args.get("section", "overview"),
        surface_capabilities=dict(
            surface="global",
            can_save_defaults=True,
            can_copy_cli=True,
            can_attach_context=False,
            can_send_message=False,
        ),
    )


def _redact_json_deep(value, *, _depth: int = 0):
    if _depth > 32:
        return "[truncated:max_depth]"
    if isinstance(value, str):
        after_a, _ = redact_text_secrets(value)
        return redact_secrets(after_a)
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, list):
        return [_redact_json_deep(v, _depth=_depth + 1) for v in value]
    if isinstance(value, dict):
        return {
            _redact_json_deep(str(k), _depth=_depth + 1): _redact_json_deep(v, _depth=_depth + 1)
            for k, v in value.items()
        }
    return redact_secrets(str(value))


def _summarize_viewer_artifact(ext: str, data: dict) -> dict:
    if ext == ".agy-profile.json":
        slots = data.get("models")
        if not isinstance(slots, list):
            routes = data.get("routes")
            slots = routes if isinstance(routes, list) else []
        slot_count = len(slots)
        return dict(slot_count=slot_count, slot_limit=32, slot_limit_ok=slot_count <= 32)
    if ext == ".attest.json":
        vs = data.get("verification_summary") if isinstance(data.get("verification_summary"), dict) else {}
        raw_overall = vs.get("overall") or data.get("overall") or data.get("status") or "unverified"
        low = str(raw_overall).strip().lower()
        overall = low if low in ("verified", "failed", "unverified") else "unverified"
        return dict(overall=overall)
    if ext == ".council.json":
        ev = data.get("runtime_evidence") if isinstance(data.get("runtime_evidence"), list) else []
        raw_mode = data.get("evidence_mode")
        ev_mode = (
            "runtime_evidence_attached"
            if raw_mode == "runtime_evidence_attached" and ev
            else "static_review_only"
        )
        consensus = len(data.get("consensus_issues") or []) if isinstance(data.get("consensus_issues"), list) else 0
        unique = len(data.get("unique_catches") or []) if isinstance(data.get("unique_catches"), list) else 0
        return dict(evidence_mode=ev_mode, consensus=consensus, unique=unique)
    return {}


class _ViewerValidationError(ValueError):
    """Sanitized file viewer validation error safe to expose to MCP clients."""


def _file_viewer(args, *, untrusted_workspace: bool = False) -> dict:
    raw_path = args.get("path", "")
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise _ViewerValidationError("File path is required.")
    if "\x00" in raw_path:
        raise _ViewerValidationError("File path must not contain null bytes.")

    p = Path(raw_path).expanduser()
    low_name = p.name.lower()
    matched_ext = next((ext for ext in FILE_VIEWER_EXTENSIONS if low_name.endswith(ext)), None)
    if matched_ext is None:
        raise _ViewerValidationError(
            "Unsupported file extension; expected one of: " + ", ".join(FILE_VIEWER_EXTENSIONS)
        )

    try:
        st = os.lstat(p)
    except FileNotFoundError as exc:
        raise _ViewerValidationError("Artifact file not found.") from exc
    except OSError as exc:
        raise _ViewerValidationError("Unable to access artifact file.") from exc

    if stat.S_ISLNK(st.st_mode):
        raise _ViewerValidationError("Refusing to open symlinked artifact file.")
    if not stat.S_ISREG(st.st_mode):
        raise _ViewerValidationError("Artifact path must be a regular file.")
    if st.st_size > MAX_VIEWER_FILE_BYTES:
        raise _ViewerValidationError("Artifact file exceeds 2 MiB limit.")

    if untrusted_workspace:
        cwd_root = Path.cwd().resolve()
        try:
            resolved = p.resolve()
            rel = resolved.relative_to(cwd_root)
        except ValueError as exc:
            raise _ViewerValidationError(
                "Untrusted workspace guard blocked file outside workspace directory."
            ) from exc
        cur = cwd_root
        for part in rel.parts:
            cur = cur / part
            if cur.is_symlink():
                raise _ViewerValidationError(
                    "Untrusted workspace guard blocked symlinked path component."
                )

    try:
        with p.open("rb") as stream:
            raw_bytes = stream.read(MAX_VIEWER_FILE_BYTES + 1)
    except OSError as exc:
        raise _ViewerValidationError("Unable to read artifact file.") from exc

    if len(raw_bytes) > MAX_VIEWER_FILE_BYTES:
        raise _ViewerValidationError("Artifact file exceeds 2 MiB limit.")

    try:
        raw_text = raw_bytes.decode("utf-8")
        parsed = json.loads(raw_text)
    except (UnicodeDecodeError, ValueError) as exc:
        raise _ViewerValidationError("Artifact file is not valid UTF-8 JSON.") from exc

    if not isinstance(parsed, dict):
        raise _ViewerValidationError("Artifact file must contain a JSON object.")

    redacted_data = _redact_json_deep(parsed)
    was_redacted = json.dumps(redacted_data, sort_keys=True) != json.dumps(parsed, sort_keys=True)
    summary = _summarize_viewer_artifact(matched_ext, redacted_data)
    return dict(
        filename=redact_secrets(p.name),
        extension=matched_ext,
        bytes=len(raw_bytes),
        read_only=True,
        redacted=was_redacted,
        summary=summary,
        data=redacted_data,
    )


def _format_command_center_fallback_summary(data: dict) -> str:
    section = data.get("initial_section") if data.get("initial_section") in (
        "overview", "team", "usage", "readiness", "evals", "colab"
    ) else "overview"
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    calls = usage.get("calls") if type(usage.get("calls")) is int and usage["calls"] >= 0 else 0
    raw_spend = usage.get("spend_usd")
    spend = float(raw_spend) if (type(raw_spend) in (int, float) and math.isfinite(raw_spend) and raw_spend >= 0) else 0.0
    evals = data.get("eval_summary") if isinstance(data.get("eval_summary"), dict) else {}
    eval_runs = evals.get("total_runs") if type(evals.get("total_runs")) is int and evals["total_runs"] >= 0 else 0
    colab = data.get("colab_leases") if isinstance(data.get("colab_leases"), dict) else {}
    leases = colab.get("active_lease_count") if type(colab.get("active_lease_count")) is int else 0
    summary = (
        f"Command Center opened on {section}. "
        f"24h: {calls} calls, ${spend:.2f}. "
        f"Evals: {eval_runs} run(s). Colab leases: {leases} active. "
        "Global view (save defaults / copy CLI only)."
    )
    if len(summary) > 320:
        summary = summary[:317] + "..."
    if scan_text_for_secrets(summary):
        return f"Command Center opened on {section}. Summary redacted."
    return summary


def _dispatch(name, args, default_gateway, *, untrusted_workspace: bool = False):
    if name == OPEN_FILE_VIEWER:
        return _file_viewer(args, untrusted_workspace=untrusted_workspace)
    if name == "ui_usage_summary":
        return _usage(args)
    if name == "ui_quota_refresh":
        return _quota(args)
    if name == "ui_attestation_check":
        return _attestation(args, default_gateway)
    catalog = _load_offline_catalog()
    if name == OPEN:
        return dict(team=_team({}, catalog), usage=_usage({}), readiness=_readiness({}, catalog),
                    initial_tab=args.get("tab", "team"))
    if name == OPEN_COMMAND_CENTER:
        return _command_center(args, catalog)
    if name == "ui_team_state":
        return _team(args, catalog)
    if name == "ui_readiness":
        return _readiness(args, catalog)
    revision = args.pop("expected_revision", None)
    result = _validate(args, catalog)
    if name == "ui_team_validate" or not result["valid"]:
        return result
    values = {**DEFAULT_UI_STATE["defaults"][args["mode"]], **args}
    mode = values.pop("mode")
    try:
        return save_ui_mode_default(mode, values, expected_revision=revision)
    except UiStateConflictError as exc:
        return dict(error=str(exc), conflict=True)
    except ValueError:
        state = load_ui_state()
        if state.get("corrupt"):
            return state
        raise


def _format_open_fallback_summary(data: dict) -> str:
    """Return a bounded, allowlisted plain-text summary safe for mobile/CLI fallback."""
    raw_tab = data.get("initial_tab") if isinstance(data, dict) else None
    tab = raw_tab if raw_tab in ("team", "usage", "checks") else "team"

    readiness = data.get("readiness") if isinstance(data, dict) and isinstance(data.get("readiness"), dict) else {}
    raw_selected = readiness.get("selected_count")
    selected = raw_selected if (type(raw_selected) is int and raw_selected >= 0) else 0
    raw_tee = readiness.get("tee_eligible_count")
    tee_cnt = raw_tee if (type(raw_tee) is int and raw_tee >= 0) else 0
    models_map = readiness.get("models") if isinstance(readiness.get("models"), dict) else None
    if models_map:
        ext_cnt = sum(1 for v in models_map.values() if v == "external")
        local_cnt = sum(1 for v in models_map.values() if v == "local")
    else:
        ext_cnt = max(0, selected - tee_cnt)
        local_cnt = 0
    raw_att = readiness.get("attestation_status")
    att_state = raw_att if (isinstance(raw_att, str) and raw_att in ATTESTATION_STATES) else "unchecked"

    usage = data.get("usage") if isinstance(data, dict) and isinstance(data.get("usage"), dict) else {}
    raw_calls = usage.get("calls")
    calls = raw_calls if (type(raw_calls) is int and raw_calls >= 0) else 0
    raw_spend = usage.get("spend_usd")
    spend = float(raw_spend) if (type(raw_spend) in (int, float) and math.isfinite(raw_spend) and raw_spend >= 0) else 0.0

    team = data.get("team") if isinstance(data, dict) and isinstance(data.get("team"), dict) else {}
    mode = team.get("mode") if team.get("mode") in ("swarm", "council") else "swarm"
    defaults = team.get("defaults") if isinstance(team.get("defaults"), dict) else {}
    mode_defaults = defaults.get(mode) if isinstance(defaults.get(mode), dict) else {}
    raw_target = mode_defaults.get("budget_target_usd")
    if type(raw_target) in (int, float) and math.isfinite(raw_target) and raw_target >= 0:
        target_str = f"${float(raw_target):.2f}"
    else:
        target_str = "unset"

    if local_cnt > 0:
        breakdown = f"{tee_cnt} TEE-eligible, {local_cnt} local, {ext_cnt} external"
    else:
        breakdown = f"{tee_cnt} TEE-eligible, {ext_cnt} external"
    summary = (
        f"Assistant opened on {tab}. "
        f"Team: {selected} selected ({breakdown}; attestation: {att_state}). "
        f"24h: {calls} calls, ${spend:.2f} recorded (advisory target: {target_str})."
    )
    if len(summary) > 320:
        summary = summary[:317] + "..."
    if scan_text_for_secrets(summary):
        return f"Assistant opened on {tab}. Summary redacted."
    return summary


def _call(tool, args, *, default_gateway=None, untrusted_workspace: bool = False, **unused):
    schema = tool["inputSchema"]
    name = tool["name"]
    try:
        if args.keys() - schema["properties"].keys() or set(schema["required"]) - args.keys():
            raise ValueError
        for key, value in args.items():
            _check(value, schema["properties"][key])
        data = _dispatch(name, args.copy(), default_gateway, untrusted_workspace=untrusted_workspace)
        json.dumps(data, allow_nan=False)  # Never emit invalid JSON from malformed ledger values.
    except _ViewerValidationError as exc:
        msg = redact_secrets(str(exc))
        data = dict(valid=False, errors=[msg], error=msg)
    except ValueError:
        data = dict(valid=False, errors=["Invalid arguments or unsafe configuration."], error="Validation failed")
    except (Exception, SystemExit):
        data = dict(error="Assistant operation failed. Check local configuration or service availability.")
    failed = "error" in data or (name == "ui_team_save" and data.get("valid") is False)
    message = data.get("error") or tool["description"]
    if data.get("valid") is False and name.startswith("ui_team_"):
        message = "Team validation failed"
    if name == OPEN and not failed:
        message = _format_open_fallback_summary(data)
    elif name == OPEN_COMMAND_CENTER and not failed:
        message = _format_command_center_fallback_summary(data)
    elif name == OPEN_FILE_VIEWER and not failed:
        message = f"Loaded {data['filename']} ({data['extension']})."
    return dict(content=[dict(type="text", text=message)], structuredContent=data, isError=failed)


UI_HANDLERS = {tool["name"]: partial(_call, tool) for tool in UI_TOOL_DEFS}
