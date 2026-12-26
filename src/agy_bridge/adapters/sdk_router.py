"""Optional Google Antigravity SDK & Google ADK router adapter (`agy-bridge adapter`).

Strictly stdlib-only at module import time. Optional dependencies
(``google-antigravity`` / ``google-adk``) live exclusively in
``pyproject.toml`` ``[project.optional-dependencies]`` (``[sdk]`` / ``[adk]``)
and are lazily imported only inside explicit factory methods.
"""
from __future__ import annotations

import importlib
import importlib.util
import json
import re
import sys
import urllib.parse
from typing import Any, Iterable

from agy_bridge.core.config import DEFAULT_GATEWAY, _validate_gateway_url
from agy_bridge.core.launchers import _load_profile
from agy_bridge.core.privacy import scan_text_for_secrets
from agy_bridge.core.trust import compile_execution_plan

_ENV_VAR_RE = re.compile(r"^[A-Z_][A-Z0-9_]*$")
_MIN_HTTP_TOKEN_LENGTH = 32
_LOCAL_HOME_PATH_RE = re.compile(
    r"(?:/Users/(?!you\b)[A-Za-z0-9._-]+|/home/(?!you\b|user\b)[A-Za-z0-9._-]+)"
)
_OAUTH_BOUNDARY_NOTE = (
    "Dedicated Bridge bearer token required for HTTP MCP. "
    "Antigravity OAuth 2.0 PKCE client is not a Bridge authorization server."
)


def _safe_find_spec(module_name: str) -> bool:
    """Safely check module availability without importing third-party packages."""
    try:
        return importlib.util.find_spec(module_name) is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        return False


def probe_sdk_adk_adapters() -> dict[str, Any]:
    """Detect optional ``google-antigravity`` SDK and ``google-adk`` without importing them."""
    sdk_installed = _safe_find_spec("google.antigravity") or _safe_find_spec("google_antigravity")
    adk_installed = _safe_find_spec("google.adk")
    return {
        "core_dependencies": [],
        "adapters": {
            "antigravity_sdk": {
                "installed": sdk_installed,
                "modules_checked": ["google.antigravity", "google_antigravity"],
                "extra": "sdk",
                "install_hint": 'pip install "antigravity-bridge[sdk]"',
            },
            "google_adk": {
                "installed": adk_installed,
                "modules_checked": ["google.adk"],
                "extra": "adk",
                "install_hint": 'pip install "antigravity-bridge[adk]"',
            },
        },
    }


def _assert_sanitized_text(text: str) -> None:
    if scan_text_for_secrets(text):
        raise ValueError("Adapter output rejected: secret-like material detected")
    if _LOCAL_HOME_PATH_RE.search(text):
        raise ValueError("Adapter output rejected: local home path detected")


def _validate_http_url_no_creds(url: str) -> str:
    clean = (url or "").strip()
    parsed = urllib.parse.urlsplit(clean)
    if (parsed.scheme or "").lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Expected http:// or https:// URL, got {url!r}")
    if parsed.username or parsed.password or "@" in parsed.netloc:
        raise ValueError("HTTP MCP URL must not contain embedded credentials")
    return clean


class BridgeRouterAdapter:
    """Stdlib-first configuration & trust-policy adapter for Antigravity SDK and ADK."""

    def __init__(
        self,
        *,
        profile_name: str | None = None,
        profile_data: dict[str, Any] | None = None,
        model: str | None = None,
        base_url: str | None = None,
        tee_only: bool = False,
        allow_unverified: bool = False,
        allow_lan: bool = False,
        max_spend_usd: float | None = None,
        dlp_mode: str = "warn",
        enable_swarm_tools: bool = False,
        allow_tools: Iterable[str] | None = None,
        untrusted_workspace: bool = False,
        search_root: str | None = None,
    ) -> None:
        self.profile_name = profile_name.strip() if isinstance(profile_name, str) and profile_name.strip() else None
        self.profile_data = profile_data
        self.model = model.strip() if isinstance(model, str) and model.strip() else None
        self.base_url = base_url.strip() if isinstance(base_url, str) and base_url.strip() else None
        self.tee_only = bool(tee_only)
        self.allow_unverified = bool(allow_unverified)
        self.allow_lan = bool(allow_lan)
        self.max_spend_usd = max_spend_usd
        self.dlp_mode = (dlp_mode or "warn").strip().lower()
        self.enable_swarm_tools = bool(enable_swarm_tools)
        self.allow_tools = (
            sorted({str(t).strip() for t in allow_tools if str(t).strip()})
            if allow_tools is not None
            else None
        )
        self.untrusted_workspace = bool(untrusted_workspace)
        self.search_root = search_root.strip() if isinstance(search_root, str) and search_root.strip() else None

    def validate_trust_policy(self, catalog: Any = None) -> dict[str, Any]:
        """Validate profile attestation and TEE-only policy fail-closed."""
        if not self.profile_name and self.profile_data is None:
            return {
                "profile_name": None,
                "attestation_required": False,
                "trust_posture": "tee_only" if self.tee_only else "caller_configured",
                "routes": [],
            }

        eff_name = self.profile_name or "custom"
        eff_data = self.profile_data if self.profile_data is not None else _load_profile(eff_name)
        plan = compile_execution_plan(
            eff_data,
            profile_name=eff_name,
            catalog=catalog,
            offline=True,
            allow_lan=self.allow_lan,
        )
        if plan.attestation_required and not self.allow_unverified:
            raise ValueError(
                f"Profile '{eff_name}' requires attestation; pass allow_unverified=True "
                "only after inspecting `agy-bridge attest-evidence`."
            )
        if self.tee_only:
            non_tee = [
                r.virtual_id
                for r in plan.routes
                if r.trust.execution_location != "provider_tee"
            ]
            if non_tee:
                raise ValueError(
                    f"tee_only=True rejected profile '{eff_name}' with non-TEE route(s): "
                    + ", ".join(non_tee)
                )
        return {
            "profile_name": eff_name,
            "attestation_required": bool(plan.attestation_required),
            "trust_posture": "provider_tee_evidence_only" if self.tee_only else "mixed_profile",
            "routes": [
                {
                    "virtual_model_id": r.virtual_id,
                    "trust_tier": r.trust.execution_location,
                    "eligibility": r.trust.eligibility,
                    "attestation": r.trust.attestation,
                }
                for r in plan.routes
            ],
        }

    def mcp_stdio_spec(self) -> dict[str, Any]:
        """Return stdlib MCP stdio launch specification for SDK/ADK consumers."""
        args = ["mcp-serve", "--caller-role", "external"]
        if self.enable_swarm_tools:
            args.append("--enable-swarm-tools")
            if self.search_root:
                args.extend(["--search-root", self.search_root])
        if self.untrusted_workspace:
            args.append("--untrusted-workspace")
        if self.allow_tools:
            args.extend(["--allow-tools", ",".join(self.allow_tools)])
        return {
            "name": "agy_bridge",
            "transport": "stdio",
            "command": "agy-bridge",
            "args": args,
            "enabled_tools": list(self.allow_tools) if self.allow_tools else None,
        }

    def mcp_http_spec(
        self,
        *,
        url: str,
        token_env: str = "AGY_BRIDGE_MCP_TOKEN",
    ) -> dict[str, Any]:
        """Return sanitized Watch-status Streamable HTTP MCP spec (no literal secrets)."""
        clean_url = _validate_http_url_no_creds(url)
        clean_env = (token_env or "").strip()
        if not _ENV_VAR_RE.match(clean_env):
            raise ValueError(f"Invalid token_env variable name: {token_env!r}")
        return {
            "name": "agy_bridge",
            "transport": "streamable-http",
            "url": clean_url,
            "headers": {"Authorization": f"Bearer ${{{clean_env}}}"},
            "enabled_tools": list(self.allow_tools) if self.allow_tools else None,
            "watch_status": "watch_opt_in_only",
            "auth_note": _OAUTH_BOUNDARY_NOTE,
        }

    def local_openai_spec(
        self,
        *,
        base_url: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        """Return sanitized OpenAI-compatible router config dict (stdlib-only)."""
        policy = self.validate_trust_policy()
        resolved_url = (base_url or self.base_url or DEFAULT_GATEWAY).strip()
        validated_url = _validate_gateway_url(resolved_url, allow_lan=self.allow_lan)
        resolved_model = (model or self.model or "Qwen/Qwen3.8-27B").strip()
        return {
            "model": resolved_model,
            "base_url": validated_url,
            "trust_posture": policy["trust_posture"],
            "profile_name": policy["profile_name"],
            "dlp_mode": self.dlp_mode,
            "max_spend_usd": self.max_spend_usd,
        }

    def adk_integration_spec(
        self,
        *,
        base_url: str | None = None,
        model: str | None = None,
        mcp_transport: str = "stdio",
        http_url: str | None = None,
        token_env: str = "AGY_BRIDGE_MCP_TOKEN",
    ) -> dict[str, Any]:
        """Return sanitized Google ADK integration specification (stdlib-only)."""
        model_spec = self.local_openai_spec(base_url=base_url, model=model)
        if mcp_transport == "http":
            if not http_url:
                raise ValueError("http_url is required when mcp_transport='http'")
            mcp_spec = self.mcp_http_spec(url=http_url, token_env=token_env)
        elif mcp_transport == "stdio":
            mcp_spec = self.mcp_stdio_spec()
        else:
            raise ValueError(f"Unsupported mcp_transport: {mcp_transport!r}")
        return {
            "framework": "google-adk",
            "model": model_spec,
            "mcp_toolset": mcp_spec,
        }

    def build_antigravity_sdk_config(
        self,
        *,
        base_url: str | None = None,
        model: str | None = None,
        include_mcp: bool = True,
        lightweight: bool = True,
        sdk_module: Any = None,
    ) -> Any:
        """Lazily build a ``google-antigravity`` ``LocalOpenAIAgentConfig`` instance."""
        spec = self.local_openai_spec(base_url=base_url, model=model)
        if sdk_module is None:
            try:
                sdk_module = importlib.import_module("google.antigravity")
            except ImportError:
                try:
                    sdk_module = importlib.import_module("google_antigravity")
                except ImportError as exc:
                    raise ImportError(
                        'Optional dependency "google-antigravity" is not installed. '
                        'Install with: pip install "antigravity-bridge[sdk]"'
                    ) from exc

        kwargs: dict[str, Any] = {
            "model": spec["model"],
            "base_url": spec["base_url"],
        }
        if include_mcp and hasattr(sdk_module, "types") and hasattr(sdk_module.types, "McpStdioServer"):
            mcp_spec = self.mcp_stdio_spec()
            srv_kwargs: dict[str, Any] = {
                "name": mcp_spec["name"],
                "command": mcp_spec["command"],
                "args": mcp_spec["args"],
            }
            if mcp_spec["enabled_tools"]:
                srv_kwargs["enabled_tools"] = mcp_spec["enabled_tools"]
            kwargs["mcp_servers"] = [sdk_module.types.McpStdioServer(**srv_kwargs)]

        cfg = sdk_module.LocalOpenAIAgentConfig(**kwargs)
        if lightweight and hasattr(cfg, "lightweight"):
            cfg = cfg.lightweight()
        return cfg

    def build_adk_mcp_toolset(
        self,
        *,
        transport: str = "stdio",
        http_url: str | None = None,
        bearer_token: str | None = None,
        adk_module: Any = None,
    ) -> Any:
        """Lazily build a Google ADK ``MCPToolset`` instance."""
        if transport not in ("stdio", "http"):
            raise ValueError(f"Unsupported transport: {transport!r} (expected 'stdio' or 'http')")
        if transport == "http":
            clean_url = _validate_http_url_no_creds(http_url or "")
            tok = (bearer_token or "").strip()
            if len(tok) < _MIN_HTTP_TOKEN_LENGTH:
                raise ValueError(
                    f"HTTP MCP requires a dedicated bearer_token of at least {_MIN_HTTP_TOKEN_LENGTH} characters"
                )
        if adk_module is None:
            try:
                adk_module = importlib.import_module("google.adk.tools.mcp_tool")
            except ImportError as exc:
                raise ImportError(
                    'Optional dependency "google-adk" is not installed. '
                    'Install with: pip install "antigravity-bridge[adk]"'
                ) from exc

        tool_filter = list(self.allow_tools) if self.allow_tools else None
        if transport == "stdio":
            mcp_spec = self.mcp_stdio_spec()
            conn = adk_module.StdioConnectionParams(
                command=mcp_spec["command"],
                args=mcp_spec["args"],
            )
        else:
            conn = adk_module.StreamableHTTPConnectionParams(
                url=clean_url,
                headers={"Authorization": f"Bearer {tok}"},
            )
        return adk_module.MCPToolset(connection_params=conn, tool_filter=tool_filter)

    def render_adapter_snippet(
        self,
        *,
        target: str = "sdk",
        base_url: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        """Emit a sanitized copy-paste Python snippet and structured spec (zero secrets)."""
        clean_target = (target or "sdk").strip().lower()
        if clean_target not in ("sdk", "adk"):
            raise ValueError(f"Unsupported adapter target: {target!r} (expected 'sdk' or 'adk')")

        if clean_target == "sdk":
            spec = {
                "target": "sdk",
                "model": self.local_openai_spec(base_url=base_url, model=model),
                "mcp": self.mcp_stdio_spec(),
                "extra": "sdk",
                "install_hint": 'pip install "antigravity-bridge[sdk]"',
            }
            code = (
                "from agy_bridge.adapters import BridgeRouterAdapter\n"
                "\n"
                "adapter = BridgeRouterAdapter(\n"
                f"    profile_name={self.profile_name!r},\n"
                f"    model={spec['model']['model']!r},\n"
                f"    base_url={spec['model']['base_url']!r},\n"
                f"    tee_only={self.tee_only!r},\n"
                f"    allow_unverified={self.allow_unverified!r},\n"
                f"    enable_swarm_tools={self.enable_swarm_tools!r},\n"
                f"    allow_tools={self.allow_tools!r},\n"
                f"    untrusted_workspace={self.untrusted_workspace!r},\n"
                ")\n"
                "config = adapter.build_antigravity_sdk_config(include_mcp=True, lightweight=True)\n"
            )
        else:
            spec = self.adk_integration_spec(base_url=base_url, model=model, mcp_transport="stdio")
            spec["target"] = "adk"
            spec["extra"] = "adk"
            spec["install_hint"] = 'pip install "antigravity-bridge[adk]"'
            code = (
                "from agy_bridge.adapters import BridgeRouterAdapter\n"
                "\n"
                "adapter = BridgeRouterAdapter(\n"
                f"    profile_name={self.profile_name!r},\n"
                f"    model={spec['model']['model']!r},\n"
                f"    base_url={spec['model']['base_url']!r},\n"
                f"    tee_only={self.tee_only!r},\n"
                f"    allow_unverified={self.allow_unverified!r},\n"
                f"    enable_swarm_tools={self.enable_swarm_tools!r},\n"
                f"    allow_tools={self.allow_tools!r},\n"
                f"    untrusted_workspace={self.untrusted_workspace!r},\n"
                ")\n"
                "toolset = adapter.build_adk_mcp_toolset(transport='stdio')\n"
            )

        out = {"target": clean_target, "spec": spec, "snippet": code}
        _assert_sanitized_text(json.dumps(out, sort_keys=True))
        return out


def cmd_adapter(args) -> int:
    """CLI handler for `agy-bridge adapter {status,snippet}`."""
    subcmd = getattr(args, "adapter_command", None)
    if subcmd == "status":
        status = probe_sdk_adk_adapters()
        if getattr(args, "json_out", False):
            print(json.dumps(status, indent=2, sort_keys=True))
        else:
            print("Core dependencies: [] (stdlib-only)")
            for name, info in status["adapters"].items():
                state = "installed" if info["installed"] else "not installed"
                print(f"- {name}: {state} ({info['install_hint']})")
        return 0

    if subcmd == "snippet":
        raw_allow = getattr(args, "allow_tools", None)
        allow_list = [t.strip() for t in str(raw_allow).split(",") if t.strip()] if raw_allow else None
        try:
            adapter = BridgeRouterAdapter(
                profile_name=getattr(args, "profile", None),
                model=getattr(args, "model", None),
                base_url=getattr(args, "base_url", None),
                tee_only=bool(getattr(args, "tee_only", False)),
                allow_unverified=bool(getattr(args, "allow_unverified", False)),
                allow_lan=bool(getattr(args, "allow_lan", False)),
                enable_swarm_tools=bool(getattr(args, "enable_swarm_tools", False)),
                allow_tools=allow_list,
                untrusted_workspace=bool(getattr(args, "untrusted_workspace", False)),
            )
            payload = adapter.render_adapter_snippet(
                target=getattr(args, "target", "sdk"),
                base_url=getattr(args, "base_url", None),
                model=getattr(args, "model", None),
            )
        except (ValueError, SystemExit) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2

        if getattr(args, "json_out", False):
            print(json.dumps(payload, indent=2, sort_keys=True))
        else:
            print(payload["snippet"], end="")
        return 0

    print("error: specify an adapter subcommand: status or snippet", file=sys.stderr)
    return 2
