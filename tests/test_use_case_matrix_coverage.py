"""Offline CLI, profile, MCP, and playbook drift checks for docs/reference/capability-matrix.md."""

from __future__ import annotations

import argparse
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agy_bridge.cli import main as cli_main
from agy_bridge.peers.local import CONNECT_PRESET_NAMES
from agy_bridge.workflows.mcp_server import McpServer

REPO_ROOT = Path(__file__).resolve().parents[1]
MATRIX_PATH = REPO_ROOT / "docs" / "reference" / "capability-matrix.md"
README_PATH = REPO_ROOT / "README.md"
USE_CASES_DIR = REPO_ROOT / "docs" / "use-cases"
PROFILES_DIR = REPO_ROOT / "profiles"


def _introspect_cli_parser() -> argparse.ArgumentParser:
    captured: list[argparse.ArgumentParser] = []

    def _fake_parse(self: argparse.ArgumentParser, *args, **kwargs):
        captured.append(self)
        raise SystemExit(0)

    with mock.patch.object(argparse.ArgumentParser, "parse_args", _fake_parse):
        try:
            cli_main.main([])
        except SystemExit:
            pass
    assert captured, "Failed to capture ArgumentParser from agy_bridge.cli.main.main()"
    return captured[0]


def _extract_section(text: str, heading: str) -> str:
    pattern = re.compile(
        rf"^### {re.escape(heading)}.*?\n(.*?)(?=\n### |\n## |\Z)",
        re.MULTILINE | re.DOTALL,
    )
    match = pattern.search(text)
    assert match, f"Missing section '### {heading}' in {MATRIX_PATH}"
    return match.group(1)


class TestUseCaseMatrixCoverage(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.matrix_text = MATRIX_PATH.read_text(encoding="utf-8")
        cls.readme_text = README_PATH.read_text(encoding="utf-8")
        cls.parser = _introspect_cli_parser()

    def test_all_top_level_cli_commands_documented(self) -> None:
        sub_action = next(
            a for a in self.parser._actions if isinstance(a, argparse._SubParsersAction)
        )
        section = _extract_section(self.matrix_text, "3.1 Top-Level CLI Commands")
        documented = set(re.findall(r"^\|\s*`([^`]+)`\s*\|", section, re.MULTILINE))
        live = set(sub_action.choices.keys())
        missing = sorted(live - documented)
        extra = sorted(documented - live)
        self.assertEqual(missing, [], f"Undocumented top-level CLI commands: {missing}")
        self.assertEqual(extra, [], f"Stale top-level CLI commands in matrix: {extra}")

    def test_grouped_help_and_privacy_preview(self) -> None:
        short = self.parser.format_help()
        expanded = self.parser.format_help_all()
        self.assertIn("context %", short)
        self.assertNotIn("Compatibility aliases", short)
        self.assertIn("Compatibility aliases", expanded)
        for command in self.parser.commands.choices:
            self.assertRegex(expanded, rf"(?m)^  {re.escape(command)}\s")
        for args in (["lite"], ["--profile", "lite"]):
            parsed = self.parser.parse_args(["privacy", "explain", *args, "--json"])
            self.assertEqual(parsed.profile, "lite")

    def test_all_nested_subcommands_documented(self) -> None:
        sub_action = next(
            a for a in self.parser._actions if isinstance(a, argparse._SubParsersAction)
        )
        section = _extract_section(self.matrix_text, "3.2 Nested Subcommands")
        for parent_name, subparser in sub_action.choices.items():
            nested_actions = [
                a for a in subparser._actions if isinstance(a, argparse._SubParsersAction)
            ]
            if not nested_actions:
                continue
            line_match = re.search(
                rf"^- \*\*`{re.escape(parent_name)}`.*$", section, re.MULTILINE
            )
            self.assertIsNotNone(
                line_match,
                f"Missing nested subcommand bullet for `{parent_name}` in Section 3.2",
            )
            line = line_match.group(0)
            documented_children = set(re.findall(r"`([a-z0-9_-]+)`", line)) - {parent_name}
            live_children = set(nested_actions[0].choices.keys())
            missing = sorted(live_children - documented_children)
            self.assertEqual(
                missing,
                [],
                f"Undocumented `{parent_name}` subcommands in Section 3.2: {missing}",
            )

    def test_all_connect_presets_documented(self) -> None:
        section = _extract_section(self.matrix_text, "3.2 Nested Subcommands")
        missing = sorted(p for p in CONNECT_PRESET_NAMES if f"`{p}`" not in section)
        self.assertEqual(missing, [], f"Undocumented connect presets: {missing}")

    def test_all_profiles_and_mcp_tools_documented(self) -> None:
        section = _extract_section(self.matrix_text, "3.3 Profiles")
        live_profiles = sorted(p.name for p in PROFILES_DIR.glob("*.json"))
        missing_profiles = [p for p in live_profiles if f"`{p}`" not in section]
        self.assertEqual(missing_profiles, [], f"Undocumented profiles: {missing_profiles}")

    def test_mcp_combinations_documented(self) -> None:
        section = _extract_section(self.matrix_text, "3.3 Profiles")
        base = {"tee_attestation_preflight", "privacy_filter", "council_review"}
        swarm_tools = {"quota_status", "semantic_search"}
        pane = {
            "open_agy_bridge_assistant",
            "open_agy_bridge_command_center",
            "open_agy_bridge_file_viewer",
            "ui_team_state",
            "ui_team_validate",
            "ui_team_save",
            "ui_usage_summary",
            "ui_quota_refresh",
            "ui_readiness",
            "ui_attestation_check",
        }
        uri = "ui://agy-bridge/assistant.html"
        expected_uris = [
            "ui://agy-bridge/assistant.html",
            "ui://agy-bridge/council-card.html",
            "ui://agy-bridge/privacy-card.html",
            "ui://agy-bridge/command-center.html",
            "ui://agy-bridge/file-viewer.html",
        ]

        def rpc(server, method, **params):
            return server.handle_request(dict(jsonrpc="2.0", id=1, method=method, params=params))

        for ui, swarm in [(False, False), (False, True), (True, False), (True, True)]:
            with self.subTest(ui=ui, swarm=swarm):
                server = McpServer(enable_ui=ui, enable_swarm_tools=swarm)
                caps = rpc(server, "initialize")["result"]["capabilities"]
                self.assertEqual("resources" in caps, ui)
                tools = rpc(server, "tools/list")["result"]["tools"]
                expected = base | (pane if ui else set()) | (swarm_tools if swarm else set())
                self.assertCountEqual([t["name"] for t in tools], expected)
                for name in expected:
                    self.assertIn(f"`{name}`", section)
                listing = rpc(server, "resources/list")
                read = rpc(server, "resources/read", uri=uri)
                if not ui:
                    for response in (listing, read):
                        self.assertEqual(response["error"]["code"], -32601)
                    continue
                self.assertEqual([r["uri"] for r in listing["result"]["resources"]], expected_uris)
                for res_uri in expected_uris:
                    self.assertIn(f"`{res_uri}`", section)
                    content, = rpc(server, "resources/read", uri=res_uri)["result"]["contents"]
                    self.assertEqual(content["uri"], res_uri)
                    self.assertTrue(content["text"].strip())
                unknown = rpc(server, "resources/read", uri=uri + ".unknown")
                self.assertEqual(unknown["error"]["code"], -32602)
                with tempfile.TemporaryDirectory() as directory:
                    missing = McpServer(enable_ui=True, enable_swarm_tools=swarm,
                                        ui_html_path=str(Path(directory) / "missing.html"))
                    error = rpc(missing, "resources/read", uri=uri)["error"]
                    self.assertEqual(error["code"], -32603)

    def test_all_use_case_playbooks_linked_and_present(self) -> None:
        on_disk = sorted(p.name for p in USE_CASES_DIR.glob("*.md"))
        self.assertGreaterEqual(len(on_disk), 14)
        matrix_links = sorted(set(re.findall(r"\(\.\./use-cases/([0-9a-z-]+\.md)\)", self.matrix_text)))
        self.assertEqual(matrix_links, on_disk)

    def test_readme_links_to_first_steps_and_workflows(self) -> None:
        self.assertIn("(docs/QUICKSTART.md)", self.readme_text)
        for name in (
            "connect-a-model",
            "add-a-specialist",
            "review-code",
            "build-a-swarm",
            "use-a-gpu",
            "control-data-and-spend",
        ):
            self.assertIn(f"(docs/workflows/{name}.md)", self.readme_text)


if __name__ == "__main__":
    unittest.main()
