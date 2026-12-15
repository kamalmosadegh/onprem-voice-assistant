"""Arranque del panel: ``python -m voice_assistant.dashboard``.

Variables: VA_HOST (def. 127.0.0.1), VA_PORT (def. 8000).
Cuentas demo apagadas por defecto: VA_DEMO_ACCOUNTS=1 para la demo local;
VA_ENV=prod cierra /docs y apaga la demo. Primer admin real sin demo:
VA_ADMIN_EMAIL + VA_ADMIN_PASSWORD. Si se accede por un nombre/IP de la
red local, añádalo a VA_ALLOWED_HOSTS (protección DNS-rebinding).
En producción se sirve tras la VPN/reverse-proxy local con TLS (§8).
"""

from __future__ import annotations

import os


def main() -> None:
    import uvicorn

    from .store import demo_accounts_enabled

    host = os.environ.get("VA_HOST", "127.0.0.1")
    port = int(os.environ.get("VA_PORT", "8000"))
    print(f"Panel de administración en http://{host}:{port}  (Ctrl+C para salir)")
    if demo_accounts_enabled():
        print("Cuentas demo ACTIVADAS (ver pantalla de acceso). "
              "No use este modo en producción.")
    elif not os.environ.get("VA_ADMIN_EMAIL"):
        print("Sin cuentas demo y sin VA_ADMIN_EMAIL: nadie podrá iniciar "
              "sesión. Defina VA_ADMIN_EMAIL/VA_ADMIN_PASSWORD o, solo "
              "para demo local, VA_DEMO_ACCOUNTS=1.")
    uvicorn.run("voice_assistant.dashboard.app:app", host=host, port=port)


if __name__ == "__main__":
    main()
