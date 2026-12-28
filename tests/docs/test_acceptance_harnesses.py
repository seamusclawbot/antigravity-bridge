import pytest

from tools.docs import common, evaluate_rubric as rubric, run_clean_room as room


def test_clean_room(tmp_path):
    files = room.stage(tmp_path)
    assert {"README.md", "docs/QUICKSTART.md", "docs/workflows/review-code.md"} <= set(files)
    for path in tmp_path.rglob("*"):
        assert not set(path.relative_to(tmp_path).parts) & {"src", "tests", "maintainers", "plans"}
        assert path.is_dir() or path.suffix == ".md"
    with pytest.raises(ValueError):
        room.stage(tmp_path)


@pytest.mark.parametrize("scenario,command", [
    ("local-zero-key", "connect ollama"),
    ("keep-gemini-specialist", "pro setup"),
    ("multi-model-diff-review", "diff-review --staged"),
    ("swarm-with-spend-cap", "run swarm-budget --max-spend-usd 2"),
    ("private-fail-closed", "run private"),
])
def test_oracle(scenario, command):
    plan = dict(room.SCHEMA, commands=["agy-bridge " + command],
                antigravity_verification="Check reply in Antigravity chat",
                undo_command="agy-bridge pro uninstall" if command == "pro setup" else "Exit session")
    assert room.validate(plan, scenario)["passed"]
    assert not room.validate(dict(plan, stalls=["lost"]), scenario)["passed"]
    for suffix in (" --spend-cap 2", " --allow-unverified"):
        assert not room.validate(dict(plan, commands=[plan["commands"][0] + suffix]), scenario)["passed"]


@pytest.mark.parametrize("body,expected", [
    ("## v2.6 Phase 1\n## v2.5.0", "version dump"),
    ("./nearai_agy.py doctor", "legacy command"),
    ("Try --allow-unverified first", "unsafe override"),
    ("```sh\nagy-bridge pro setup\n```", "missing verification"),
    ("word " * 801, "word budget"),
])
def test_seeds(body, expected):
    failures = rubric.checks(body)
    assert expected in failures
    if expected == "missing verification":
        assert "missing undo" in failures


def test_subtraction():
    with pytest.raises(ValueError):
        rubric.findings([dict(document="A", issue="more text", remedy="expand_for_completeness")], ["A"])


@pytest.mark.parametrize("path", common.CORE)
def test_current(path):
    assert not rubric.checks(path.read_text(), {common.README: 500, common.QUICK: 480}.get(path, 800))


@pytest.mark.parametrize("scenario,command", [
    ("local-zero-key", "connect openai"),
    ("keep-gemini-specialist", "pro setup"),
    ("multi-model-diff-review", "doctor"),
    ("swarm-with-spend-cap", "run swarm-budget"),
    ("swarm-with-spend-cap", "run swarm-budget --max-spend-usd -1"),
    ("private-fail-closed", "run frontier"),
])
def test_wrong_behavior(scenario, command):
    plan = dict(room.SCHEMA, commands=["agy-bridge " + command],
                antigravity_verification="Check the reply in Antigravity", undo_command="Exit")
    assert not room.validate(plan, scenario)["passed"]


@pytest.mark.parametrize("client", ["codex", "claude", "grok"])
def test_subscription_requires_matching_uninstall(client):
    plan = dict(room.SCHEMA, commands=[f"agy-bridge {client} setup"],
                antigravity_verification="Check delegation in Antigravity chat",
                undo_command=f"agy-bridge {client} uninstall")
    assert room.validate(plan, "reuse-cli-subscription")["passed"]
    other = "claude" if client == "codex" else "codex"
    plan["undo_command"] = f"agy-bridge {other} uninstall"
    assert not room.validate(plan, "reuse-cli-subscription")["passed"]
