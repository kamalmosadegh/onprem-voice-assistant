"""Panel de administración M5 (español) + privacidad §8.

Uso: ``python -m voice_assistant.dashboard`` o
``uvicorn voice_assistant.dashboard.app:app --host 127.0.0.1 --port 8000``.
"""

from .app import app, create_app

__all__ = ["app", "create_app"]
