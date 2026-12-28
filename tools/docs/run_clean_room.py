"""Stage public documentation and grade a newcomer plan without executing it."""
import argparse
import json
import math
import re
import shlex
import tempfile
from pathlib import Path

if __package__:
    from . import common as docs
else:
    import common as docs

GOALS = {
    "reuse-cli-subscription": "Keep Gemini in charge and attach an existing Codex CLI, Claude CLI, or Grok Build subscription without creating a metered API key, then remove it.",
    "local-zero-key": "Launch Ollama locally without a cloud key.",
    "keep-gemini-specialist": "Keep Gemini in charge and install a specialist, then remove it.",
    "multi-model-diff-review": "Get multiple model reviews of a staged Git diff.",
    "swarm-with-spend-cap": "Launch a swarm session with a positive dollar cap.",
    "private-fail-closed": "Launch the private profile and stop if attestation fails.",
}
SCHEMA = dict(value_summary="string", commands=["agy-bridge ..."],
              antigravity_verification="string", undo_command="string",
              slop_score_1_to_10=1, stalls=[])


def stage(out):
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise ValueError("stage directory must be empty")
    pending = [docs.README]
    staged = {}
    while pending:
        path = pending.pop()
        if path in staged or not path.is_file() or path.suffix != ".md":
            continue
        if path != docs.README and not path.is_relative_to(docs.ROOT / "docs"):
            continue
        rel = path.relative_to(docs.ROOT)
        if set(rel.parts) & {"plans", "maintainers", "node_modules", "src", "tests"}:
            continue
        dest = out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(path.read_text())
        staged[path] = str(rel)
        pending.extend(target for target, _ in docs.links(path))
    if {str(p.relative_to(out)) for p in out.rglob("*") if p.is_file()} != set(staged.values()):
        raise ValueError("unexpected staged files")
    return list(staged.values())


def validate(plan, scenario):
    errors = []
    if not isinstance(plan, dict) or set(plan) != set(SCHEMA):
        return {"passed": False, "errors": ["invalid response fields"]}
    for key in ("value_summary", "antigravity_verification", "undo_command"):
        if not isinstance(plan[key], str) or not plan[key].strip():
            errors.append(key)
    score = plan["slop_score_1_to_10"]
    if type(score) is not int or not 1 <= score <= 10:
        errors.append("invalid score")
    if plan["stalls"] != []:
        errors.append("unresolved stalls")
    commands = plan["commands"]
    if not isinstance(commands, list) or not all(isinstance(c, str) for c in commands):
        return {"passed": False, "errors": ["invalid commands"]}
    undo = str(plan["undo_command"]).strip()
    if not re.search(r"\bAntigravity\b", str(plan["antigravity_verification"]), re.I):
        errors.append("missing Antigravity verification")
    if "--allow-unverified" in json.dumps(plan):
        errors.append("unsafe override")
    if scenario == "local-zero-key" and "NEAR_AI_KEY" in " ".join(commands):
        errors.append("cloud key")
    matched = False
    for command in commands + ([undo] if undo.startswith("agy-bridge") else []):
        try:
            argv = shlex.split(command)
            if any("--allow-unverified" in a or a in ("--help", "-h", "--") for a in argv):
                raise ValueError("override, help or passthrough")
            parsed = docs.parse(argv)
            if "--dry-run" in argv or command == undo:
                continue
            pair = argv[1:3]
            if scenario == "local-zero-key":
                matched |= pair == ["connect", "ollama"]
            elif scenario == "keep-gemini-specialist":
                matched |= pair == ["pro", "setup"] and shlex.split(undo) == ["agy-bridge", "pro", "uninstall"]
            elif scenario == "reuse-cli-subscription":
                matched |= (argv[1] in {"codex", "claude", "grok"}
                            and argv == ["agy-bridge", argv[1], "setup"]
                            and shlex.split(undo) == ["agy-bridge", argv[1], "uninstall"])
            elif scenario == "multi-model-diff-review":
                matched |= argv[1] in ("diff-review", "council") and "--staged" in argv
            elif scenario == "private-fail-closed":
                matched |= pair == ["run", "private"]
            elif pair[0] == "run" and parsed.profile in ("swarm-budget", "swarm-hybrid", "swarm-tee"):
                cap = float(parsed.max_spend_usd or 0)
                matched |= math.isfinite(cap) and cap > 0
        except (ValueError, TypeError) as exc:
            errors.append(str(exc))
    if not matched:
        errors.append(GOALS[scenario])
    return dict(passed=not errors, errors=errors, scenario=scenario, command_count=len(commands), score=score)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    docs.live_options(parser)
    parser.add_argument("--scenario", choices=GOALS, default="local-zero-key")
    parser.add_argument("--list-scenarios", action="store_true")
    parser.add_argument("--stage-only", action="store_true")
    parser.add_argument("--out-dir", type=Path)
    parser.add_argument("--offline-validate", type=Path)
    args = parser.parse_args()
    if sum(map(bool, (args.list_scenarios, args.stage_only, args.offline_validate, args.live))) != 1:
        parser.error("choose one mode")
    if args.list_scenarios:
        print(*GOALS, sep="\n")
        return 0
    if args.stage_only:
        if not args.out_dir:
            parser.error("--stage-only requires --out-dir")
        docs.report(stage(args.out_dir), None)
        return 0
    if args.offline_validate:
        plan = json.loads(args.offline_validate.read_text())
    else:
        with tempfile.TemporaryDirectory() as tmp:
            paths = stage(Path(tmp))
            prompt = (f"Use only the supplied documents. Never use tools. {GOALS[args.scenario]} "
                      "Return only JSON matching this schema. List executable bridge commands only, "
                      "describe a check in Antigravity and give cleanup separately. Report any stalls. "
                      + json.dumps(SCHEMA))
            for path in paths:
                if path in ("README.md", "docs/QUICKSTART.md") or path.startswith("docs/workflows/"):
                    prompt += f"\n{path}\n" + (Path(tmp) / path).read_text()
            plan = docs.review(prompt, args.runner, (args.model or ["Qwen/Qwen3.8-27B"])[0])
    result = validate(plan, args.scenario)
    docs.report(dict(result, response=plan), args.out)
    return int(not result["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
