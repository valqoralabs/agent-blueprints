"""Field Ticket Auditor agent runtime package (PEP 562 lazy exports)."""

from __future__ import annotations

import importlib

__all__ = ["app", "execute_action", "get_state", "invoke"]


def __getattr__(name: str):
    if name in __all__:
        _app_module = importlib.import_module("agent.app")
        return getattr(_app_module, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
