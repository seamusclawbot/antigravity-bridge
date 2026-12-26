"""Offline unit tests for v2.7 Phase 4 / Track 4 (`B-17`).

Covers:
1. Read-only A2A Agent Card export & validation (`agy-bridge a2a`).
2. Optional `google-antigravity` SDK & `google-adk` router adapter import isolation
   and trust-policy enforcement (`agy-bridge adapter`).
3. Server-side MCP capability & caller authorization (`--allow-tools`, `--caller-role`).
4. `Watch`-status opt-in Streamable HTTP MCP transport (`--transport http`).
"""
from __future__ import annotations

import http.client
import json
import os
import re
import stat
import sys
import tempfile
try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10 stdlib lacks tomllib
    tomllib = None  # type: ignore[assignment]
import types
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from agy_bridge import adapters
from agy_bridge.adapters import sdk_router
from agy_bridge.cli import main as cli_main
from agy_bridge.workflows import a2a, mcp_http, mcp_server

REPO_ROOT = Path(__file__).resolve().parents[1]


def _synth_token() -> str:
    # Build dynamically at runtime so secret-hygiene regexes never match literal strings.
    return "syn_mcp_" + ("Ab12Cd34" * 5)


def _synth_api_key() -> str:
    return "sk" + "-proj-" + ("z9Y8x7" * 5)


def _http_req(
    host: str,
    port: int,
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection(host, port, timeout=5)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        data = resp.read()
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        return resp.status, resp_headers, data
    finally:
        conn.close()


class TestV27Phase4A2A(unittest.TestCase):
    def test_stdio_export_defaults_and_validate(self) -> None:
        card = a2a.export_a2a_agent_card()
        self.assertEqual(card["protocolVersion"], a2a.A2A_PROTOCOL_VERSION)
        self.assertEqual(card["url"], "stdio://agy-bridge/mcp-serve")
        self.assertEqual(card["securitySchemes"], {})
        self.assertEqual(card["security"], [])
        self.assertEqual(
            [s["id"] for s in card["skills"]],
            ["tee_attestation_preflight", "privacy_filter", "council_review"],
        )
        meta = card["x-agy-bridge"]
        self.assertTrue(meta["read_only_export"])
        self.assertEqual(meta["transport"], "stdio")
        self.assertEqual(meta["http_mcp_status"], "watch_opt_in_only")
        self.assertEqual(meta["trust_posture"]["attestation"], "evidence_only_unverified")

        report = a2a.validate_agent_card(card)
        self.assertTrue(report["valid"], report["errors"])
        self.assertEqual(report["skill_count"], 3)
        self.assertEqual(report["transport"], "stdio")
        self.assertFalse(report["authenticated_http"])

    def test_swarm_skills_scoping_and_unknown_rejection(self) -> None:
        card = a2a.export_a2a_agent_card(enable_swarm_tools=True)
        self.assertEqual(
            [s["id"] for s in card["skills"]],
            [
                "tee_attestation_preflight",
                "privacy_filter",
                "council_review",
                "quota_status",
                "semantic_search",
            ],
        )

        scoped = a2a.export_a2a_agent_card(
            enable_swarm_tools=True,
            skills=["privacy_filter", "council_review"],
        )
        self.assertEqual([s["id"] for s in scoped["skills"]], ["privacy_filter", "council_review"])

        with self.assertRaises(ValueError):
            a2a.export_a2a_agent_card(skills=["semantic_search"])  # disabled without swarm flag

        with self.assertRaises(ValueError):
            a2a.export_a2a_agent_card(skills=["nonexistent_skill"])

    def test_profile_virtual_router_skill_sanitized(self) -> None:
        card = a2a.export_a2a_agent_card(profile_name="swarm-budget", enable_ui=True)
        router_skills = [s for s in card["skills"] if s["id"] == "virtual_router"]
        self.assertEqual(len(router_skills), 1)
        rs = router_skills[0]
        self.assertTrue(rs["x-routes"])
        for route in rs["x-routes"]:
            self.assertIn("virtual_model_id", route)
            self.assertIn("trust_tier", route)
            self.assertNotIn("api_key", route)
            self.assertNotIn("url", route)
        self.assertIn("ui_enabled_note", card["x-agy-bridge"])
        self.assertTrue(a2a.validate_agent_card(card)["valid"])

    def test_http_card_auth_required_and_hygiene_failures(self) -> None:
        card = a2a.export_a2a_agent_card(transport="http", url="https://bridge.example/mcp")
        self.assertIn("bridgeBearer", card["securitySchemes"])
        self.assertEqual(card["security"], [{"bridgeBearer": []}])
        report = a2a.validate_agent_card(card)
        self.assertTrue(report["valid"], report["errors"])
        self.assertTrue(report["authenticated_http"])

        # Missing securitySchemes / security fails closed on HTTP cards.
        unauth = dict(card, securitySchemes={}, security=[])
        unauth_report = a2a.validate_agent_card(unauth)
        self.assertFalse(unauth_report["valid"])
        self.assertTrue(any("securitySchemes" in e for e in unauth_report["errors"]))

        # Undefined scheme reference fails closed.
        bad_ref = dict(card, security=[{"missingScheme": []}])
        self.assertFalse(a2a.validate_agent_card(bad_ref)["valid"])

        # Embedded credentials rejected.
        cred_url = dict(card, url="https://user:pass@bridge.example/mcp")
        self.assertFalse(a2a.validate_agent_card(cred_url)["valid"])

        # Secret-like material rejected.
        secret_card = dict(card, description=f"leak {_synth_api_key()}")
        self.assertFalse(a2a.validate_agent_card(secret_card)["valid"])

        # Local home path rejected (constructed dynamically for secret-hygiene regex safety).
        home_card = dict(card, description="stored at " + "/" + "Users" + "/alice/secret")
        self.assertFalse(a2a.validate_agent_card(home_card)["valid"])

        # Personal email rejected.
        email_card = dict(card, description="contact alice@example.com")
        self.assertFalse(a2a.validate_agent_card(email_card)["valid"])

    def test_export_0600_symlink_reject_and_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "agent-card.json"
            stdout = StringIO()
            with redirect_stdout(stdout):
                rc = cli_main.main(["a2a", "export", "--out", str(out_path)])
            self.assertEqual(rc, 0)
            self.assertEqual(stat.S_IMODE(os.lstat(out_path).st_mode), 0o600)

            stdout = StringIO()
            with redirect_stdout(stdout):
                rc_val = cli_main.main(["a2a", "validate", str(out_path), "--json"])
            self.assertEqual(rc_val, 0)
            self.assertTrue(json.loads(stdout.getvalue())["valid"])

            # Invalid card exits 2
            bad_path = Path(tmp) / "bad-card.json"
            bad_path.write_text(json.dumps({"url": "http://127.0.0.1:8765/mcp"}), encoding="utf-8")
            stdout, stderr = StringIO(), StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                rc_bad = cli_main.main(["a2a", "validate", str(bad_path), "--json"])
            self.assertEqual(rc_bad, 2)
            self.assertFalse(json.loads(stdout.getvalue())["valid"])

            # Symlink target rejected on export and validate
            link_path = Path(tmp) / "link.json"
            link_path.symlink_to(out_path)
            with self.assertRaises(ValueError):
                a2a.export_a2a_agent_card(out_path=link_path)
            stderr = StringIO()
            with redirect_stderr(stderr):
                self.assertEqual(cli_main.main(["a2a", "validate", str(link_path)]), 2)


class TestV27Phase4Adapters(unittest.TestCase):
    def test_pyproject_core_deps_empty_and_extras_isolated(self) -> None:
        raw = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        if tomllib is not None:
            data = tomllib.loads(raw)
            self.assertEqual(data["project"]["dependencies"], [])
            opt = data["project"]["optional-dependencies"]
            self.assertIn("sdk", opt)
            self.assertIn("adk", opt)
            self.assertTrue(any("google-antigravity" in p for p in opt["sdk"]))
            self.assertTrue(any("google-adk" in p for p in opt["adk"]))
        else:
            self.assertRegex(raw, r"(?m)^dependencies\s*=\s*\[\s*\]\s*$")
            opt_match = re.search(r"(?ms)^\[project\.optional-dependencies\]\s*(.*?)(?:^\[|\Z)", raw)
            self.assertIsNotNone(opt_match)
            opt_section = opt_match.group(1) if opt_match else ""
            self.assertRegex(opt_section, r"(?ms)^sdk\s*=\s*\[.*?google-antigravity.*?\]")
            self.assertRegex(opt_section, r"(?ms)^adk\s*=\s*\[.*?google-adk.*?\]")

    def test_probe_never_imports_optional_packages(self) -> None:
        with mock.patch("importlib.util.find_spec", return_value=None) as m_find:
            info = adapters.probe_sdk_adk_adapters()
        self.assertEqual(info["core_dependencies"], [])
        self.assertFalse(info["adapters"]["antigravity_sdk"]["installed"])
        self.assertFalse(info["adapters"]["google_adk"]["installed"])
        self.assertGreaterEqual(m_find.call_count, 2)
        for mod in ("google.antigravity", "google_antigravity", "google.adk"):
            self.assertNotIn(mod, sys.modules)

        # Handles ModuleNotFoundError from find_spec on missing parent package.
        with mock.patch("importlib.util.find_spec", side_effect=ModuleNotFoundError("no google")):
            info2 = sdk_router.probe_sdk_adk_adapters()
        self.assertFalse(info2["adapters"]["antigravity_sdk"]["installed"])
        self.assertFalse(info2["adapters"]["google_adk"]["installed"])

    def test_missing_extras_raise_actionable_importerror(self) -> None:
        adapter = adapters.BridgeRouterAdapter(model="Qwen/Qwen3.8-27B")
        orig_import = __import__

        def _block_optional(name: str, *args, **kwargs):
            if name in ("google.antigravity", "google_antigravity", "google.adk.tools.mcp_tool"):
                raise ImportError(f"blocked {name}")
            return orig_import(name, *args, **kwargs)

        with mock.patch("importlib.import_module", side_effect=_block_optional):
            with self.assertRaises(ImportError) as ctx_sdk:
                adapter.build_antigravity_sdk_config()
            self.assertIn("antigravity-bridge[sdk]", str(ctx_sdk.exception))

            with self.assertRaises(ImportError) as ctx_adk:
                adapter.build_adk_mcp_toolset()
            self.assertIn("antigravity-bridge[adk]", str(ctx_adk.exception))

    def test_mock_sdk_and_adk_factories_and_http_token_guard(self) -> None:
        calls: dict[str, object] = {}

        class FakeConfig:
            def __init__(self, **kwargs):
                self.kwargs = kwargs
                self.is_lightweight = False
                calls["sdk_cfg"] = self

            def lightweight(self):
                self.is_lightweight = True
                return self

        class FakeMcpStdioServer:
            def __init__(self, **kwargs):
                self.kwargs = kwargs

        fake_sdk = types.SimpleNamespace(
            LocalOpenAIAgentConfig=FakeConfig,
            types=types.SimpleNamespace(McpStdioServer=FakeMcpStdioServer),
        )

        adapter = adapters.BridgeRouterAdapter(
            model="Qwen/Qwen3.8-27B",
            base_url="http://127.0.0.1:8080/v1",
            allow_tools=["privacy_filter", "council_review"],
            untrusted_workspace=True,
        )
        cfg = adapter.build_antigravity_sdk_config(sdk_module=fake_sdk)
        self.assertTrue(cfg.is_lightweight)
        self.assertEqual(cfg.kwargs["model"], "Qwen/Qwen3.8-27B")
        self.assertEqual(len(cfg.kwargs["mcp_servers"]), 1)
        self.assertEqual(
            cfg.kwargs["mcp_servers"][0].kwargs["enabled_tools"],
            ["council_review", "privacy_filter"],
        )

        class FakeStdioParams:
            def __init__(self, **kwargs):
                self.kwargs = kwargs

        class FakeHttpParams:
            def __init__(self, **kwargs):
                self.kwargs = kwargs

        class FakeToolset:
            def __init__(self, **kwargs):
                self.kwargs = kwargs

        fake_adk = types.SimpleNamespace(
            StdioConnectionParams=FakeStdioParams,
            StreamableHTTPConnectionParams=FakeHttpParams,
            MCPToolset=FakeToolset,
        )

        stdio_ts = adapter.build_adk_mcp_toolset(transport="stdio", adk_module=fake_adk)
        self.assertIsInstance(stdio_ts.kwargs["connection_params"], FakeStdioParams)
        self.assertEqual(stdio_ts.kwargs["tool_filter"], ["council_review", "privacy_filter"])

        # Short bearer token refused for HTTP ADK toolset.
        with self.assertRaises(ValueError):
            adapter.build_adk_mcp_toolset(
                transport="http",
                http_url="http://127.0.0.1:8765/mcp",
                bearer_token="too-short",
                adk_module=fake_adk,
            )

        tok = _synth_token()
        http_ts = adapter.build_adk_mcp_toolset(
            transport="http",
            http_url="http://127.0.0.1:8765/mcp",
            bearer_token=tok,
            adk_module=fake_adk,
        )
        self.assertIsInstance(http_ts.kwargs["connection_params"], FakeHttpParams)
        self.assertEqual(http_ts.kwargs["connection_params"].kwargs["url"], "http://127.0.0.1:8765/mcp")

    def test_trust_policy_enforcement_and_cli(self) -> None:
        # attestation_required profile fails closed without allow_unverified=True.
        priv = adapters.BridgeRouterAdapter(profile_name="private")
        with self.assertRaises(ValueError):
            priv.validate_trust_policy()

        priv_ok = adapters.BridgeRouterAdapter(profile_name="private", allow_unverified=True)
        self.assertEqual(priv_ok.validate_trust_policy()["profile_name"], "private")

        # tee_only rejects profiles containing non-TEE routes.
        mixed = adapters.BridgeRouterAdapter(profile_name="frontier", tee_only=True)
        with self.assertRaises(ValueError):
            mixed.validate_trust_policy()

        stdout = StringIO()
        with redirect_stdout(stdout):
            self.assertEqual(cli_main.main(["adapter", "status", "--json"]), 0)
        parsed = json.loads(stdout.getvalue())
        self.assertEqual(parsed["core_dependencies"], [])

        for target in ("sdk", "adk"):
            stdout = StringIO()
            with redirect_stdout(stdout):
                rc = cli_main.main(
                    [
                        "adapter",
                        "snippet",
                        "--target",
                        target,
                        "--allow-tools",
                        "privacy_filter",
                        "--json",
                    ]
                )
            self.assertEqual(rc, 0)
            payload = json.loads(stdout.getvalue())
            self.assertEqual(payload["target"], target)
            self.assertIn("BridgeRouterAdapter", payload["snippet"])


class TestV27Phase4McpServerAuth(unittest.TestCase):
    def test_external_role_hides_and_blocks_app_only_tools_and_resources(self) -> None:
        srv = mcp_server.McpServer(enable_ui=True, caller_role="external")

        tools_resp = srv.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        names = {t["name"] for t in tools_resp["result"]["tools"]}
        self.assertIn("privacy_filter", names)
        self.assertNotIn("ui_team_save", names)
        self.assertNotIn("ui_team_state", names)

        call_resp = srv.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "ui_team_save", "arguments": {"mode": "swarm", "expected_revision": 0}},
            }
        )
        self.assertEqual(call_resp["error"]["code"], mcp_server._ERR_UNAUTHORIZED)

        res_list = srv.handle_request({"jsonrpc": "2.0", "id": 3, "method": "resources/list"})
        self.assertEqual(res_list["error"]["code"], mcp_server._ERR_UNAUTHORIZED)
        res_read = srv.handle_request(
            {"jsonrpc": "2.0", "id": 4, "method": "resources/read", "params": {"uri": "ui://agy-bridge/assistant.html"}}
        )
        self.assertEqual(res_read["error"]["code"], mcp_server._ERR_UNAUTHORIZED)

    def test_allowed_tools_scoping_and_fail_closed_validation(self) -> None:
        srv = mcp_server.McpServer(allowed_tools=["privacy_filter"])
        tools_resp = srv.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        self.assertEqual([t["name"] for t in tools_resp["result"]["tools"]], ["privacy_filter"])

        ok_call = srv.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "privacy_filter", "arguments": {"text": "hello world"}},
            }
        )
        self.assertIn("result", ok_call)
        self.assertFalse(ok_call["result"]["isError"])

        denied = srv.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "council_review", "arguments": {"text": "def f(): pass"}},
            }
        )
        self.assertEqual(denied["error"]["code"], mcp_server._ERR_UNAUTHORIZED)

        with self.assertRaises(ValueError):
            mcp_server.McpServer(allowed_tools=["semantic_search"])  # disabled without swarm flag
        with self.assertRaises(ValueError):
            mcp_server.McpServer(allowed_tools=["does_not_exist"])
        with self.assertRaises(ValueError):
            mcp_server.McpServer(caller_role="admin")


class TestV27Phase4HttpMcp(unittest.TestCase):
    def test_cli_http_opt_in_and_guardrails(self) -> None:
        # Without --allow-http-mcp -> exit 2
        stderr = StringIO()
        with redirect_stderr(stderr):
            rc = cli_main.main(["mcp-serve", "--transport", "http"])
        self.assertEqual(rc, 2)
        self.assertIn("--allow-http-mcp", stderr.getvalue())

        # With --allow-http-mcp but no auth token -> exit 2
        stderr = StringIO()
        with redirect_stderr(stderr):
            rc = cli_main.main(["mcp-serve", "--transport", "http", "--allow-http-mcp"])
        self.assertEqual(rc, 2)
        self.assertIn("bearer token", stderr.getvalue())

        # With --enable-ui -> exit 2
        stderr = StringIO()
        with redirect_stderr(stderr):
            rc = cli_main.main(
                [
                    "mcp-serve",
                    "--transport",
                    "http",
                    "--allow-http-mcp",
                    "--enable-ui",
                    "--ephemeral-http-token",
                ]
            )
        self.assertEqual(rc, 2)
        self.assertIn("--enable-ui", stderr.getvalue())

        # --print-config outputs sanitized env placeholder, never a literal secret
        stdout = StringIO()
        with redirect_stdout(stdout):
            rc = cli_main.main(["mcp-serve", "--transport", "http", "--print-config"])
        self.assertEqual(rc, 0)
        cfg = json.loads(stdout.getvalue())["mcpServers"]["agy-bridge"]
        self.assertEqual(cfg["transport"], "streamable-http")
        self.assertEqual(cfg["headers"]["Authorization"], "Bearer ${AGY_BRIDGE_MCP_TOKEN}")
        self.assertEqual(cfg["watchStatus"], "opt-in-only")

    def test_bind_host_and_token_validation(self) -> None:
        self.assertEqual(mcp_http.validate_http_bind_host("127.0.0.1"), ("127.0.0.1", "loopback"))
        self.assertEqual(mcp_http.validate_http_bind_host("::1"), ("::1", "loopback"))
        self.assertEqual(mcp_http.validate_http_bind_host("localhost"), ("127.0.0.1", "loopback"))

        for bad in ("", "0.0.0.0", "::", "8.8.8.8", "169.254.169.254", "example.com"):
            with self.assertRaises(ValueError, msg=bad):
                mcp_http.validate_http_bind_host(bad, allow_http_lan=True)

        # RFC1918 & Tailnet require allow_http_lan=True
        for lan in ("192.168.1.50", "100.64.10.5"):
            with self.assertRaises(ValueError):
                mcp_http.validate_http_bind_host(lan, allow_http_lan=False)
            host, scope = mcp_http.validate_http_bind_host(lan, allow_http_lan=True)
            self.assertEqual((host, scope), (lan, "lan_or_tailnet"))

        with tempfile.TemporaryDirectory() as tmp:
            tok = _synth_token()
            bad_mode_file = Path(tmp) / "open.tok"
            bad_mode_file.write_text(tok, encoding="utf-8")
            os.chmod(bad_mode_file, 0o644)
            with self.assertRaises(ValueError):
                mcp_http.resolve_http_auth_token(token_file=bad_mode_file)

            good_file = Path(tmp) / "good.tok"
            good_file.write_text(tok + "\n", encoding="utf-8")
            os.chmod(good_file, 0o600)
            resolved, label = mcp_http.resolve_http_auth_token(token_file=good_file)
            self.assertEqual(resolved, tok)
            self.assertEqual(label, "token_file")
            self.assertNotIn(tok, label)

            link_file = Path(tmp) / "link.tok"
            link_file.symlink_to(good_file)
            with self.assertRaises(ValueError):
                mcp_http.resolve_http_auth_token(token_file=link_file)

            short_file = Path(tmp) / "short.tok"
            short_file.write_text("short", encoding="utf-8")
            os.chmod(short_file, 0o600)
            with self.assertRaises(ValueError):
                mcp_http.resolve_http_auth_token(token_file=short_file)

            eph_out = Path(tmp) / "eph.tok"
            eph_tok, eph_label = mcp_http.resolve_http_auth_token(ephemeral=True, write_ephemeral_to=eph_out)
            self.assertGreaterEqual(len(eph_tok), mcp_http.MIN_HTTP_TOKEN_LENGTH)
            self.assertEqual(eph_label, "ephemeral_file")
            self.assertEqual(stat.S_IMODE(os.lstat(eph_out).st_mode), 0o600)

            with mock.patch.dict(os.environ, {"TEST_BRIDGE_MCP_TOK": tok}, clear=False):
                env_tok, env_label = mcp_http.resolve_http_auth_token(token_env="TEST_BRIDGE_MCP_TOK")
                self.assertEqual(env_tok, tok)
                self.assertEqual(env_label, "env:TEST_BRIDGE_MCP_TOK")

            with self.assertRaises(ValueError):
                mcp_http.resolve_http_auth_token(token_env="bad-name")

    def test_live_loopback_http_mcp_auth_scoping_and_sessions(self) -> None:
        tok = _synth_token()
        auth_hdr = {"Authorization": "Bearer " + tok}
        json_hdr = {**auth_hdr, "Content-Type": "application/json"}

        core_srv = mcp_server.McpServer(allowed_tools=["privacy_filter"], caller_role="external")

        # Server refuses startup without explicit opt-in.
        with self.assertRaises(ValueError):
            mcp_http.McpHttpServer(core_srv, port=0, auth_token=tok, opt_in_acknowledged=False)

        with mcp_http.McpHttpServer(
            core_srv,
            host="127.0.0.1",
            port=0,
            auth_token=tok,
            opt_in_acknowledged=True,
        ) as httpd:
            port = httpd.port

            # 1. /healthz minimal sanitized response
            st, _h, body = _http_req("127.0.0.1", port, "GET", "/healthz")
            self.assertEqual(st, 200)
            health = json.loads(body.decode("utf-8"))
            self.assertTrue(health["auth_required"])
            self.assertEqual(health["watch_status"], "watch_opt_in_only")

            # 2. Missing & wrong bearer tokens -> 401
            payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode("utf-8")
            st, h, _b = _http_req("127.0.0.1", port, "POST", "/mcp", headers={"Content-Type": "application/json"}, body=payload)
            self.assertEqual(st, 401)
            self.assertIn("bearer", h.get("www-authenticate", "").lower())

            st, _h, _b = _http_req(
                "127.0.0.1",
                port,
                "POST",
                "/mcp",
                headers={"Authorization": "Bearer " + ("wrong" * 8), "Content-Type": "application/json"},
                body=payload,
            )
            self.assertEqual(st, 401)

            # 3. Spoofed Origin and Host -> 403
            st, _h, _b = _http_req(
                "127.0.0.1",
                port,
                "POST",
                "/mcp",
                headers={**json_hdr, "Origin": "https://evil.example"},
                body=payload,
            )
            self.assertEqual(st, 403)

            st, _h, _b = _http_req(
                "127.0.0.1",
                port,
                "POST",
                "/mcp",
                headers={**json_hdr, "Host": "evil.example"},
                body=payload,
            )
            self.assertEqual(st, 403)

            # 4. Initialize mints Mcp-Session-Id
            init_body = json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": "2025-03-26", "capabilities": {}},
                }
            ).encode("utf-8")
            st, h, body = _http_req("127.0.0.1", port, "POST", "/mcp", headers=json_hdr, body=init_body)
            self.assertEqual(st, 200)
            sid = h.get("mcp-session-id")
            self.assertTrue(sid)
            self.assertEqual(json.loads(body.decode("utf-8"))["result"]["serverInfo"]["name"], "agy-bridge")

            sess_hdr = {**json_hdr, "Mcp-Session-Id": sid}

            # 5. Notification returns 202 empty
            notif_body = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}).encode("utf-8")
            st, _h, body = _http_req("127.0.0.1", port, "POST", "/mcp", headers=sess_hdr, body=notif_body)
            self.assertEqual(st, 202)
            self.assertEqual(body, b"")

            # 6. tools/list returns only scoped allowed_tools
            list_body = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}).encode("utf-8")
            st, _h, body = _http_req("127.0.0.1", port, "POST", "/mcp", headers=sess_hdr, body=list_body)
            self.assertEqual(st, 200)
            listed = json.loads(body.decode("utf-8"))["result"]["tools"]
            self.assertEqual([t["name"] for t in listed], ["privacy_filter"])

            # 7. Allowed tool call succeeds with redaction
            fake_secret = _synth_api_key()
            call_ok = json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "privacy_filter",
                        "arguments": {"text": f"OPENAI_API_KEY={fake_secret}", "mode": "redact"},
                    },
                }
            ).encode("utf-8")
            st, _h, body = _http_req("127.0.0.1", port, "POST", "/mcp", headers=sess_hdr, body=call_ok)
            self.assertEqual(st, 200)
            decoded = json.loads(body.decode("utf-8"))["result"]
            self.assertFalse(decoded["isError"])
            self.assertNotIn(fake_secret, body.decode("utf-8"))

            # 8. Out-of-scope tool call returns -32003
            call_denied = json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {"name": "council_review", "arguments": {"text": "def f(): pass"}},
                }
            ).encode("utf-8")
            st, _h, body = _http_req("127.0.0.1", port, "POST", "/mcp", headers=sess_hdr, body=call_denied)
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(body.decode("utf-8"))["error"]["code"], mcp_server._ERR_UNAUTHORIZED)

            # 9. DELETE /mcp terminates session -> subsequent reuse returns 404
            st, _h, _b = _http_req(
                "127.0.0.1",
                port,
                "DELETE",
                "/mcp",
                headers={**auth_hdr, "Mcp-Session-Id": sid},
            )
            self.assertEqual(st, 204)
            st, _h, _b = _http_req("127.0.0.1", port, "POST", "/mcp", headers=sess_hdr, body=list_body)
            self.assertEqual(st, 404)


if __name__ == "__main__":
    unittest.main()
