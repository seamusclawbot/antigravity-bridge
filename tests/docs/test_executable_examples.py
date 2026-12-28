import json
import re
import shlex
import subprocess
import sys

import pytest

from tools.docs.common import CORE, FENCE, ROOT


def examples():
    seen = {}
    for path in [*CORE, *ROOT.glob("docs/guides/*.md")]:
        body = path.read_text()
        for marker in re.finditer(r"<!--\s*acceptance:\s*([\w.-]+)\s*-->\s*", body):
            block = FENCE.match(body, marker.end())
            assert block and block[1].strip() in ("bash", "sh"), path
            assert marker[1] not in seen, marker[1]
            seen[marker[1]] = shlex.split(block[2], comments=True)
    assert len(seen) >= 6
    return seen


LOCAL = "connect ollama --model qwen2.5-coder:7b --dry-run --json"
SAFE = {
    "suppliers-local-silicon": "local-model silicon --json",
    "readme-local-preview": LOCAL,
    "quickstart-local-preview": LOCAL,
    "workflow-connect-preview": LOCAL,
    "quickstart-doctor": "doctor",
    "quickstart-pro-preview": "pro setup --dry-run",
    "workflow-privacy-explain": "privacy explain frontier --json",
    "workflow-ui-status": "ui status --json",
}


@pytest.mark.parametrize("scenario,argv", examples().items())
def test_example(tmp_path, scenario, argv):
    # Review any new executable example before allowing it to run in CI.
    assert argv == ["agy-bridge", *SAFE[scenario].split()]
    fake_agy = tmp_path / "agy"
    fake_agy.write_text("#!/bin/sh\necho 'agy 2.8.0'\n")
    fake_agy.chmod(0o755)
    (tmp_path / "sitecustomize.py").write_text(
        "import sys\ndef offline(event, args):\n"
        "    if event in ('socket.connect', 'socket.getaddrinfo'):\n"
        "        raise RuntimeError('offline example')\nsys.addaudithook(offline)\n"
    )
    env = {key: str(tmp_path) for key in ("HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "PATH")}
    env.update(PYTHONPATH=f"{tmp_path}:{ROOT / 'src'}", PYTHONNOUSERSITE="1")
    result = subprocess.run([sys.executable, "-m", "agy_bridge.cli.main", *argv[1:]],
                            cwd=tmp_path, env=env, capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr + result.stdout
    out = result.stdout
    if "--json" in argv:
        data = json.loads(out)
        if argv[1] == "connect":
            assert data["default_model"] == argv[argv.index("--model") + 1]
            assert not data["auth_configured"]
        elif argv[1] == "local-model":
            assert data["offline"] is True
            assert isinstance(data["accelerators"], list)
        elif argv[1] == "privacy":
            assert data["profile_name"] == "frontier"
        else:
            assert data["installed"] is False
    elif argv[1] == "pro":
        assert "subagents" in out and not list(tmp_path.rglob("plugins/**/*"))
    else:
        assert str(fake_agy) in out
