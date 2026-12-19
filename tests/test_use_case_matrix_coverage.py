"""Offline CLI, profile, MCP, and playbook drift checks for docs/USE_CASE_MATRIX.md."""

from __future__ import annotations

import argparse
import re
import unittest
from pathlib import Path
from unittest import mock

from agy_bridge.cli import main as cli_main
from agy_bridge.peers.local import CONNECT_PRESET_NAMES
from agy_bridge.workflows.mcp_server import McpServer

REPO_ROOT = Path(__file__).resolve().parents[1]
MATRIX_PATH = REPO_ROOT / "docs" / "USE_CASE_MATRIX.md"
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

        resp = McpServer().handle_request(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
        )
        live_tools = [t["name"] for t in resp["result"]["tools"]]
        missing_tools = [t for t in live_tools if f"`{t}`" not in section]
        self.assertEqual(missing_tools, [], f"Undocumented MCP tools: {missing_tools}")

    def test_all_enabled_swarm_mcp_tools_documented(self) -> None:
        section = _extract_section(self.matrix_text, "3.3 Profiles")
        resp = McpServer(enable_swarm_tools=True).handle_request(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
        )
        enabled_tools = [t["name"] for t in resp["result"]["tools"]]
        self.assertGreaterEqual(len(enabled_tools), 5)
        missing_tools = [t for t in enabled_tools if f"`{t}`" not in section]
        self.assertEqual(
            missing_tools,
            [],
            f"Undocumented swarm-enabled MCP tools: {missing_tools}",
        )

    def test_all_use_case_playbooks_linked_and_present(self) -> None:
        on_disk = sorted(p.name for p in USE_CASES_DIR.glob("*.md"))
        self.assertGreaterEqual(len(on_disk), 12)
        matrix_links = sorted(set(re.findall(r"\(use-cases/([0-9a-z-]+\.md)\)", self.matrix_text)))
        self.assertEqual(matrix_links, on_disk)
        for name in on_disk:
            self.assertIn(
                f"docs/use-cases/{name}",
                self.readme_text,
                f"Playbook docs/use-cases/{name} is not linked from README.md",
            )


if __name__ == "__main__":
    unittest.main()
