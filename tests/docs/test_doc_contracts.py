import re

import pytest

from tools.docs.common import (
    CORE, FENCE, LEGACY, QUICK, README, ROOT, UNDO, VERIFY, VERSION, WORK,
    commands, links, parse,
)


def test_commands():
    for path in CORE + [
        p for folder in ("guides", "videos", "overview", "use-cases")
        for p in ROOT.glob(f"docs/{folder}/*.md")
    ]:
        for argv in commands(path.read_text()):
            try:
                parse(argv)
            except ValueError as exc:
                pytest.fail(f"{path}: {argv}: {exc}")


@pytest.mark.parametrize("bad", [
    "disconnect", "run frontier --spend-cap 1", "connect ollama --target nope",
    "run frontier --dlp nope", "council --preset nope question", "pro bogus",
])
def test_invalid(bad):
    argv, = commands(f"```sh\nKEY=x agy-bridge {bad} # comment\n```")
    with pytest.raises(ValueError):
        parse(argv)


@pytest.mark.parametrize("path", CORE, ids=lambda p: p.name)
def test_conventions(path):
    body = path.read_text()
    for pattern in (LEGACY, VERSION, "--allow-unverified",
                    r"(?:sk-|ghp_|AIza|NEAR_AI_KEY=['\"]?)[\w-]{20,}"):
        assert not re.search(pattern, body)
    assert len(body.split()) <= {README: 500, QUICK: 480}.get(path, 800)
    if path in (README, QUICK):
        version = re.search(r'requires-python\s*=\s*">=([\d.]+)', (ROOT / "pyproject.toml").read_text())[1]
        assert set(re.findall(r"Python ([\d.]+\+?)", body)) == {version + "+"}
        assert len(body.partition("```")[0].split()) <= 90
    tracks = re.split(r"^### Option ", body, flags=re.M) if path == QUICK else [body]
    assert re.search("Before you start|Prerequisites", tracks[0], re.I)
    if path == QUICK:
        assert len(tracks) >= 3
        tracks = tracks[1:]
    for track in tracks:
        assert re.search(VERIFY, track)
        assert re.search(UNDO, track)


def test_links():
    graph = {}
    errors = []
    for path in [*ROOT.glob("*.md"), *ROOT.glob("docs/**/*.md")]:
        if "node_modules" in path.parts:
            continue
        if path.relative_to(ROOT).parts[:2] in (("docs", "plans"), ("docs", "maintainers")):
            continue
        graph[path] = set()
        for target, anchor in links(path):
            graph[path].add(target)
            if not target.exists():
                errors.append((path.name, target.name))
            elif anchor and target.suffix == ".md":
                body = FENCE.sub("", target.read_text())
                ids = set(re.findall(r'(?:name|id)="([^"]+)"', body))
                for title in re.findall(r"^#+ (.+)", body, re.M):
                    slug = re.sub(r"[^\w -]", "", title.strip().lower()).replace(" ", "-")
                    i = 0
                    while (slug if not i else f"{slug}-{i}") in ids:
                        i += 1
                    ids.add(slug if not i else f"{slug}-{i}")
                if anchor not in ids:
                    errors.append((path.name, target.name, anchor))
    assert not errors, str(errors)
    direct = graph[README]
    assert {QUICK, *WORK, ROOT / "docs/reference/capability-matrix.md"} <= direct
    assert ROOT / "docs/guides/troubleshooting.md" in direct.union(*(graph.get(p, set()) for p in direct))


def test_shell_extraction():
    snippet = r"""
```bash
NEAR_AI_KEY=example agy-bridge connect ollama \
  --model <model> # preview
agy-bridge run frontier -- --forward-this
```
"""
    first, second = commands(snippet)
    assert first == ["agy-bridge", "connect", "ollama", "--model", "sample"]
    assert second[-2:] == ["--", "--forward-this"]
    parse(first)
    parse(second)
