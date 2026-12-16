"""Uniform Peer protocol for Antigravity Bridge peer integrations."""
from __future__ import annotations

from typing import Any, Dict, Protocol, runtime_checkable


@runtime_checkable
class PeerAdapter(Protocol):
    """Contract implemented by peer modules (nearai, colab, grok, local, codex, claude)."""

    name: str

    def status(self) -> Dict[str, Any]:
        """Return structured readiness and auth status without leaking secrets."""
        ...

    def print_doctor_section(self) -> None:
        """Render a non-fatal health summary section for `agy-bridge doctor`."""
        ...
