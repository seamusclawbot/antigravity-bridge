import argparse
import contextlib
import functools
import io
import re
import shlex
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
README = ROOT / "README.md"
QUICK = ROOT / "docs/QUICKSTART.md"
WORK = sorted(ROOT.glob("docs/workflows/*.md"))
CORE = [README, QUICK, *WORK]
LEGACY = r"\./nearai_agy\.py|(?<![/\w])nearai-agy(?![/\w])|\./bin/nearai-"
VERSION = r"(?im)^\s*(?:[#>* -]+\s*)?v\d+\.\d+(?:\.\d+| Phase)"
VERIFY = r"(?is)\bAntigravity\b.{0,450}?\b(?:ask|paste|enter|prompt|chat|IDE|App|CLI)\b.{0,650}?\b(?:check|verify|confirm|expect|look for|compare|see|inspect)\b"
UNDO = r"(?im)^\s*[#* ]*(?:Undo|Reset)\b"
FENCE = re.compile(r"^ *```([^\n]*)\n(.*?)^ *```[ \t]*$", re.M | re.S)


@functools.lru_cache(None)
def grammar():
    sys.path.insert(0, str(ROOT / "src"))
    from agy_bridge.cli.main import build_parser

    def strict(parser):
        parser.allow_abbrev = False
        for action in parser._actions:
            if isinstance(action, argparse._SubParsersAction):
                for child in action.choices.values():
                    strict(child)
            # Require explicit -- before forwarding unknown flags.
            if action.nargs == argparse.REMAINDER:
                action.nargs = "*"
    parser = build_parser()
    strict(parser)
    return parser


def parse(argv):
    if argv[:1] != ["agy-bridge"] or len(argv) < 2:
        raise ValueError("expected agy-bridge command")
    args = argv[1:argv.index("--") if "--" in argv else None]
    if not args:
        raise ValueError("missing subcommand")
    err = io.StringIO()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
        try:
            return grammar().parse_args(args)
        except SystemExit as exc:
            if exc.code:
                raise ValueError(err.getvalue().strip().splitlines()[-1]) from exc


def commands(markdown):
    for lang, body in FENCE.findall(markdown):
        if lang.strip() not in ("bash", "sh", ""):
            continue
        for line in body.replace("\\\n", " ").splitlines():
            if "agy-bridge" not in line or line.lstrip().startswith("#"):
                continue
            line = re.sub(r"<[\w.-]+>", "sample", line)
            lexer = shlex.shlex(line, posix=True, punctuation_chars=";&|")
            lexer.whitespace_split = True
            part = []
            for token in [*lexer, ";"]:
                if token in (";", "&&", "||", "|", "&"):
                    if part[:1] == ["agy-bridge"]:
                        yield part
                    part = []
                elif part or (token not in ("$", "env") and not re.match(r"\w+=", token)):
                    part.append(token)


def links(path):
    body = FENCE.sub("", path.read_text())
    for href in re.findall(r"\]\(<?([^\s)>]+)|^\[[^]]+\]:\s*<?([^\s>]+)", body, re.M):
        url = urlsplit(href[0] or href[1])
        if not url.scheme and not url.netloc:
            yield (path.parent / unquote(url.path)).resolve() if url.path else path, unquote(url.fragment)


def live_options(parser):
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--runner", choices=["nearai", "codex"], default="nearai")
    parser.add_argument("--model", action="append")
    parser.add_argument("--out", type=Path)


def _extract_json(raw: str):
    import json
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\}|\[.*\])\s*```", text, re.S)
    if fence:
        text = fence.group(1)
    else:
        start_obj = text.find("{")
        start_arr = text.find("[")
        starts = [i for i in (start_obj, start_arr) if i >= 0]
        if starts:
            start = min(starts)
            end = text.rfind("}" if text[start] == "{" else "]")
            if end >= start:
                text = text[start : end + 1]
    return json.loads(text)


def review(prompt, runner, model):
    import json
    import os
    import subprocess
    import tempfile
    import urllib.request

    if runner == "codex":
        with tempfile.TemporaryDirectory() as cwd:
            out_file = Path(cwd) / "last.txt"
            subprocess.run(
                ["codex", "exec", "--skip-git-repo-check", "--ephemeral", "--sandbox",
                 "read-only", "-c", 'approval_policy="never"', "-c", "features.shell_tool=false",
                 "-m", model, "-o", str(out_file), "-"],
                cwd=cwd, input=prompt, capture_output=True, text=True, timeout=300, check=True)
            return _extract_json(out_file.read_text(encoding="utf-8"))
    sys.path.insert(0, str(ROOT / "src"))
    from agy_bridge.core.config import load_config, resolve_api_key
    api_key = os.environ.get("NEAR_AI_KEY") or resolve_api_key(load_config())
    if not api_key:
        raise RuntimeError("NEAR_AI_KEY not set in environment or ~/.config/nearai-agy/config.json")
    cfg = load_config()
    base_url = str(cfg.get("gateway_url") or "https://cloud-api.near.ai/v1").rstrip("/")
    request = urllib.request.Request(
        base_url + "/chat/completions",
        data=json.dumps({"model": model, "messages": [{"role": "user", "content": prompt}]}).encode(),
        headers={"Authorization": "Bearer " + api_key,
                 "Content-Type": "application/json",
                 "User-Agent": "agy-bridge-docs-acceptance/1.0"})
    with urllib.request.urlopen(request, timeout=240) as response:
        return _extract_json(json.load(response)["choices"][0]["message"]["content"])


def report(data, path):
    import json
    body = json.dumps(data, indent=2)
    if path:
        if path.suffix == ".md":
            body = f"# Documentation acceptance\n\n```json\n{body}\n```"
        path.write_text(body + "\n")
    else:
        print(body)
