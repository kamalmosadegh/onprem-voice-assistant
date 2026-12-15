"""Convenience re-export; the canonical settings live in the package.

Prefer ``from voice_assistant.config import Settings, load_settings``
in new code. This shim exists so ``import config`` also works when
running scripts from the repository root.
"""

from voice_assistant.config import Settings, load_settings

__all__ = ["Settings", "load_settings"]
