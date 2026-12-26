"""Backwards-compatibility shim for ``agy_bridge.attestation.verifiers.gcp_confidential_space``."""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

_SRC = str(Path(__file__).resolve().parents[1] / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

sys.modules[__name__] = importlib.import_module("agy_bridge.attestation.verifiers.gcp_confidential_space")
