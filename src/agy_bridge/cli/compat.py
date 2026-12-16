"""Backwards-compatible `nearai-agy` CLI entrypoint."""
from __future__ import annotations

from agy_bridge.cli.main import main as _main


def main(argv=None) -> int:
    return _main(argv)
