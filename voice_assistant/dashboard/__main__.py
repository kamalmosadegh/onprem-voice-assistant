"""Arranque del panel: ``python -m voice_assistant.dashboard``.

Variables: VA_HOST (def. 127.0.0.1), VA_PORT (def. 8000).
En producción se sirve tras la VPN/reverse-proxy local con TLS (§8).
"""

from __future__ import annotations

import os


def main() -> None:
    import uvicorn

    host = os.environ.get("VA_HOST", "127.0.0.1")
    port = int(os.environ.get("VA_PORT", "8000"))
    print(f"Panel de administración en http://{host}:{port}  (Ctrl+C para salir)")
    print("Cuentas demo: superadmin@demo.local / demo-superadmin (ver pantalla de acceso)")
    uvicorn.run("voice_assistant.dashboard.app:app", host=host, port=port)


if __name__ == "__main__":
    main()
