#!/usr/bin/env python3
"""Backwards-compatibility shim for `nearai_agy.py` -> `agy_bridge`."""
from __future__ import annotations

import importlib
import sys
import types
from pathlib import Path

_SRC = str(Path(__file__).resolve().parent / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

_SUBMODULE_NAMES = (
    "agy_bridge.attestation.evidence",
    "agy_bridge.core.config",
    "agy_bridge.core.privacy",
    "agy_bridge.core.catalog",
    "agy_bridge.core.settings_sync",
    "agy_bridge.core.proxy",
    "agy_bridge.core.launchers",
    "agy_bridge.core.ledger",
    "agy_bridge.peers.local",
    "agy_bridge.peers.nearai",
    "agy_bridge.peers.colab",
    "agy_bridge.peers.grok",
    "agy_bridge.workflows.council",
    "agy_bridge.cli.main",
)

_SUBMODULES = [importlib.import_module(name) for name in _SUBMODULE_NAMES]
_NS = globals()

for _mod in _SUBMODULES:
    for _k, _v in _mod.__dict__.items():
        if _k.startswith("__") and _k.endswith("__"):
            continue
        _NS[_k] = _v

# Preserve legacy `colab_hf` and `grok_peer` module attributes on `nearai_agy`
colab_hf = importlib.import_module("agy_bridge.peers.colab")
grok_peer = importlib.import_module("agy_bridge.peers.grok")


class _CompatModule(types.ModuleType):
    """Propagate monkeypatches/setattr from `nearai_agy` to owning `agy_bridge` submodules."""

    def __setattr__(self, name: str, value) -> None:
        super().__setattr__(name, value)
        for mod_name, mod in list(sys.modules.items()):
            if mod is not None and mod_name.startswith("agy_bridge.") and name in mod.__dict__:
                setattr(mod, name, value)


if __name__ in sys.modules:
    sys.modules[__name__].__class__ = _CompatModule

if __name__ == "__main__":
    raise SystemExit(main())
