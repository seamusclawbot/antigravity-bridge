"""Optional isolated adapters for external agent SDKs/frameworks (zero core deps)."""
from .sdk_router import BridgeRouterAdapter, cmd_adapter, probe_sdk_adk_adapters

__all__ = [
    "BridgeRouterAdapter",
    "cmd_adapter",
    "probe_sdk_adk_adapters",
]
