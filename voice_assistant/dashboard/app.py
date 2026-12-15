"""Panel de administración (M5) + privacidad (§8) del asistente de voz.

FastAPI, un solo proceso, sin CDN ni recursos externos: la interfaz es
HTML/CSS/JS en línea (``ui.py``) y funciona sin internet. Idioma principal
de la interfaz: español (pliego §M5), con conmutador a inglés.

Superficie:
- ``GET  /``                     interfaz (SPA en español)
- ``GET  /api/health``           estado de componentes (Ollama/STT/TTS/RAG)
- ``POST /api/ask``              pregunta -> respuesta con citas + latencias
- ``POST /api/tts``              texto -> audio, o 503 claro si no hay TTS
- ``POST /api/auth/login``       stub local demo (hash PBKDF2) -> token
- ``GET  /api/metrics``          métricas §11.1
- ``GET  /api/calls``            historial §11.2 (+ ``/export.csv``)
- ``/api/tickets``               tickets §11.3
- ``/api/appointments``          citas §11.4
- ``/api/kb``                    base de conocimiento §11.5
- ``/api/departments``           departamentos §11.6
- ``GET  /api/reports``          informes §11.8 (+ ``/export.csv``)
- ``/api/settings``              ajustes §11.9
- ``GET  /api/users``            usuarios y roles §11.7
- ``GET  /api/audit``            registro de auditoría §8

Los datos sembrados son sintéticos de demostración (ver ``store.py``).
``/api/ask``, ``/api/tts`` y ``/api/health`` no requieren sesión (son la
superficie del asistente); el resto exige token y aplica RBAC por rol.

Seguridad (variables de entorno):
- Cuentas demo apagadas por defecto: ``VA_DEMO_ACCOUNTS=1`` las activa
  (nunca en producción). Primer admin real: ``VA_ADMIN_EMAIL`` +
  ``VA_ADMIN_PASSWORD``.
- ``VA_ENV=prod`` (o ``VA_PROD=1``): cierra ``/docs``/``/openapi.json``,
  apaga la demo y añade HSTS.
- Host permitido (anti DNS-rebinding): por defecto localhost/127.0.0.1/::1
  (+ ``VA_HOST`` si es un nombre/IP concreto); amplíe con
  ``VA_ALLOWED_HOSTS=panel.empresa.local,192.168.1.10``.
- Límite sin sesión por IP en ask/tts/login/health:
  ``VA_UNAUTH_RATE_LIMIT_PER_MINUTE`` (def. 30). ``VA_TRUST_PROXY=1`` solo
  tras un reverse-proxy propio que sobrescriba ``X-Forwarded-For``.
"""

from __future__ import annotations

import csv
import io
import json
import os
import secrets
import tempfile
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field

try:  # Importación como paquete (uso normal) o como módulo suelto.
    from .demo import NO_SOURCE_MESSAGE, demo_answer
    from .store import (
        DEMO_USERS, DUMMY_PASSWORD_HASH, DataStore, can,
        demo_accounts_enabled, hash_password, mask_phone, production_mode,
        verify_password,
    )
    from .ui import INDEX_HTML
except ImportError:  # pragma: no cover
    from demo import NO_SOURCE_MESSAGE, demo_answer  # type: ignore
    from store import (  # type: ignore
        DEMO_USERS, DUMMY_PASSWORD_HASH, DataStore, can,
        demo_accounts_enabled, hash_password, mask_phone, production_mode,
        verify_password,
    )
    from ui import INDEX_HTML  # type: ignore

_AUTO = object()  # centinela: autodetectar componente del equipo
TICKET_STATUSES = ("Pending", "In progress", "Resolved", "Closed")
APPOINTMENT_STATUSES = ("pending", "confirmed", "completed", "cancelled")
KB_STATUSES = ("active", "inactive", "pending")


# --------------------------------------------------------------------------
# Modelos de entrada
# --------------------------------------------------------------------------
class AskRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class TtsRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=1, max_length=200)


# Todos los campos de texto tienen tope de longitud: sin tope, un campo
# «libre» es una vía de almacenamiento/DoS y de payloads en CSV/UI.
class TicketCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    category: str = Field(default="General", max_length=80)
    department: str = Field(default="Recepción", max_length=80)
    priority: str = Field(default="normal", max_length=20)
    assignee: str = Field(default="Sin asignar", max_length=120)
    call_id: str | None = Field(default=None, max_length=40)


class TicketPatch(BaseModel):
    status: str | None = Field(default=None, max_length=40)
    assignee: str | None = Field(default=None, max_length=120)
    priority: str | None = Field(default=None, max_length=20)
    department: str | None = Field(default=None, max_length=80)
    note: str | None = Field(default=None, max_length=2000)


class AppointmentCreate(BaseModel):
    client_name: str = Field(min_length=1, max_length=120)
    phone: str = Field(default="", max_length=40)
    service: str = Field(default="Consulta", max_length=120)
    department: str = Field(default="Citas", max_length=80)
    starts_at: str = Field(max_length=40)
    duration_min: int = Field(default=30, ge=5, le=480)


class AppointmentPatch(BaseModel):
    status: str | None = Field(default=None, max_length=40)
    starts_at: str | None = Field(default=None, max_length=40)
    service: str | None = Field(default=None, max_length=120)
    department: str | None = Field(default=None, max_length=80)


class KbCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=200_000)
    category: str = Field(default="General", max_length=80)
    department: str = Field(default="Recepción", max_length=80)
    source_type: str = Field(default="upload", max_length=20)  # upload|website|manual
    source_url: str | None = Field(default=None, max_length=2000)
    format: str = Field(default="txt", max_length=20)
    status: str = Field(default="pending", max_length=20)  # aprobación previa


class KbPatch(BaseModel):
    status: str | None = Field(default=None, max_length=20)
    title: str | None = Field(default=None, max_length=200)
    category: str | None = Field(default=None, max_length=80)
    department: str | None = Field(default=None, max_length=80)
    content: str | None = Field(default=None, max_length=200_000)


class DepartmentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    extension: str = Field(default="", max_length=20)
    hours: str = Field(default="", max_length=120)
    routing_rule: str = Field(default="", max_length=500)
    appointment_duration_min: int = Field(default=30, ge=5, le=480)


class DepartmentPatch(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    extension: str | None = Field(default=None, max_length=20)
    hours: str | None = Field(default=None, max_length=120)
    routing_rule: str | None = Field(default=None, max_length=500)
    active: bool | None = None
    appointment_duration_min: int | None = Field(default=None, ge=5, le=480)


class SettingsPatch(BaseModel):
    business_hours: str | None = Field(default=None, max_length=200)
    timezone: str | None = Field(default=None, max_length=60)
    primary_language: str | None = Field(default=None, max_length=10)
    voice: str | None = Field(default=None, max_length=120)
    greeting_es: str | None = Field(default=None, max_length=500)
    escalation_rule: str | None = Field(default=None, max_length=500)
    retention_days: int | None = Field(default=None, ge=1, le=3650)
    recordings_enabled: bool | None = None
    full_transcripts_enabled: bool | None = None
    notifications_enabled: bool | None = None
    integrations: str | None = Field(default=None, max_length=500)


class UserCreate(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=8, max_length=200)
    name: str = Field(min_length=1, max_length=120)
    role: str = Field(max_length=40)
    department: str | None = Field(default=None, max_length=80)


# --------------------------------------------------------------------------
# Detección defensiva de componentes del equipo (STT/TTS/RAG/LLM)
# --------------------------------------------------------------------------
def _import_sibling(name: str) -> tuple[Any | None, str]:
    """Importa voice_assistant.<name> sin romper el panel si aún no existe."""
    for module_name in (f"voice_assistant.{name}", name):
        try:
            module = __import__(module_name, fromlist=["*"])
            return module, f"módulo {module_name}"
        except Exception as exc:  # módulo ausente o dependencia no instalada
            last = f"{type(exc).__name__}: {exc}"
    return None, last[:160]


def _ollama_base_url() -> str:
    raw = (
        os.environ.get("VA_LLM_BASE_URL")
        or os.environ.get("LLM_BASE_URL")
        or os.environ.get("OLLAMA_BASE_URL")
        or os.environ.get("OLLAMA_HOST")
        or "http://127.0.0.1:11434/v1"
    ).rstrip("/")
    if "://" not in raw:
        raw = "http://" + raw
    return raw


def _check_ollama(base_url: str, timeout: float = 0.6) -> bool:
    root = base_url[:-3] if base_url.endswith("/v1") else base_url
    for url in (f"{root}/api/tags", f"{base_url}/models"):
        try:
            request = urllib.request.Request(url, headers={"Accept": "application/json"})
            with urllib.request.urlopen(request, timeout=timeout) as response:
                if response.status == 200:
                    return True
        except Exception:
            continue
    return False


def _find_engine(module: Any, method: str) -> Any | None:
    """Primera clase/función del módulo que ofrece ``method`` (sin instanciar)."""
    if module is None:
        return None
    for name in dir(module):
        obj = getattr(module, name, None)
        if isinstance(obj, type) and callable(getattr(obj, method, None)):
            return obj
    func = getattr(module, method, None)
    return func if callable(func) else None


def _resolve_engine(module: Any, factory_name: str,
                    method: str) -> tuple[Any | None, str]:
    """Motor real vía la factoría del equipo (create_tts/create_stt).

    La factoría devuelve el mejor motor disponible o un objeto
    ``Unavailable*`` explícito; en ese caso el panel informa de que no está
    disponible (con el motivo) en lugar de fingir que funciona.
    """
    if module is None:
        return None, "módulo no encontrado"
    factory = getattr(module, factory_name, None)
    if callable(factory):
        try:
            engine = factory()
        except Exception as exc:
            return None, f"{factory_name} falló: {type(exc).__name__}: {exc}"[:160]
        available = getattr(engine, "is_available", None)
        if callable(available):
            try:
                if not available():
                    reason = getattr(engine, "reason", "motor no disponible")
                    return None, str(reason)[:160]
            except Exception as exc:
                return None, f"is_available falló: {exc}"[:160]
        name = getattr(engine, "engine_name", type(engine).__name__)
        return engine, f"motor: {name}"
    engine = _find_engine(module, method)
    return engine, "motor detectado" if engine is not None else "sin motor"


def _normalise_citations(raw: Any) -> list[dict]:
    citations = []
    for item in raw or []:
        if isinstance(item, dict):
            citations.append({
                "title": str(item.get("title") or item.get("source") or "Fuente"),
                "source": str(item.get("source") or item.get("title") or ""),
                "snippet": str(item.get("snippet") or item.get("excerpt")
                               or item.get("text") or "")[:400],
                "score": item.get("score"),
                "chunk_id": item.get("chunk_id"),
            })
        else:  # dataclass Citation u objeto similar
            citations.append({
                "title": str(getattr(item, "source", "Fuente")),
                "source": str(getattr(item, "source", "")),
                "snippet": str(getattr(item, "text", ""))[:400],
                "score": getattr(item, "score", None),
                "chunk_id": getattr(item, "chunk_id", None),
            })
    return citations


_CSV_FORMULA_LEADERS = ("=", "+", "-", "@", "|", "%", "\t", "\r")


def _csv_safe_cell(value: Any) -> Any:
    """Neutraliza inyección de fórmulas CSV (Excel/Sheets).

    Una celda que empieza por ``= + - @ | %`` (o tabulador/CR, que Excel
    salta antes de evaluar) se ejecuta como fórmula al abrir el archivo:
    p. ej. un nombre de cliente ``=cmd|...``. Se antepone un apóstrofo,
    que Excel muestra como texto. Los números no se tocan.
    """
    if not isinstance(value, str) or not value:
        return value
    stripped = value.lstrip(" \t\r\n")
    if stripped[:1] in _CSV_FORMULA_LEADERS or value[:1] in ("\t", "\r"):
        return "'" + value
    return value


def _csv_response(rows: list[dict], fieldnames: list[str], filename: str) -> Response:
    """CSV compatible con Excel en español: BOM UTF-8 y separador «;»."""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fieldnames, delimiter=";",
                            extrasaction="ignore")
    writer.writeheader()
    writer.writerows(
        {key: _csv_safe_cell(value) for key, value in row.items()}
        for row in rows)
    return Response(
        content="\ufeff" + buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _parse_dt(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


# --------------------------------------------------------------------------
# Middleware de seguridad: Host (DNS-rebinding), límite sin sesión,
# cabeceras de seguridad y tope de tamaño de cuerpo.
# --------------------------------------------------------------------------
_MAX_BODY_BYTES = 1024 * 1024  # la KB admite 200k caracteres; 1 MiB sobra
_SECURITY_HEADERS = {
    # La UI es en línea (sin CDN): unsafe-inline solo para su propio
    # script/estilo; todo lo demás queda confinado al propio origen.
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "media-src 'self' blob:; connect-src 'self'; font-src 'self'; "
        "object-src 'none'; base-uri 'self'; form-action 'self'; "
        "frame-ancestors 'none'"),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}
# Rutas sin sesión con coste (LLM/TTS) o sensibles (login): límite por IP.
# El valor es el multiplicador sobre el límite base por minuto.
_UNAUTH_RATE_LIMITED = {
    ("POST", "/api/ask"): 1,
    ("POST", "/api/tts"): 1,
    ("POST", "/api/auth/login"): 1,
    ("GET", "/api/health"): 4,
}


def _normalise_host(value: str) -> str:
    host = value.strip().lower().rstrip(".")
    if host.startswith("["):  # IPv6 con puerto: [::1]:8000
        return host[1:].split("]", 1)[0]
    return host.split(":", 1)[0]


def _resolve_allowed_hosts(param: Any) -> set[str]:
    if param is not None:
        return {_normalise_host(h) for h in param if str(h).strip()}
    allowed = {"localhost", "127.0.0.1", "::1"}
    for entry in os.environ.get("VA_ALLOWED_HOSTS", "").split(","):
        if entry.strip():
            allowed.add(_normalise_host(entry) if entry.strip() != "*"
                        else "*")
    bind_host = os.environ.get("VA_HOST", "").strip()
    if bind_host and bind_host not in ("0.0.0.0", "::", "*"):
        allowed.add(_normalise_host(bind_host))
    return allowed


def _resolve_rate_limit(param: int | None) -> int:
    if param is not None:
        return max(0, param)
    try:
        return max(0, min(10_000, int(os.environ.get(
            "VA_UNAUTH_RATE_LIMIT_PER_MINUTE", "30"))))
    except ValueError:
        return 30


class _SecurityMiddleware:
    """ASGI puro: se aplica también a respuestas de error (401/422/404)."""

    def __init__(self, app: Any, *, allowed_hosts: set[str],
                 production: bool, rate_limit_per_minute: int,
                 trust_proxy: bool = False) -> None:
        self.app = app
        self.allowed_hosts = allowed_hosts
        self.production = production
        self.rate_limit = rate_limit_per_minute
        self.trust_proxy = trust_proxy
        self._hits: dict[tuple[str, str, str], list[float]] = {}

    def _headers(self, path: str) -> list[tuple[bytes, bytes]]:
        headers = dict(_SECURITY_HEADERS)
        if self.production:
            headers["Strict-Transport-Security"] = \
                "max-age=31536000; includeSubDomains"
        if path == "/" or path.startswith("/api/"):
            # La portada puede llevar las cuentas demo inyectadas y la API
            # lleva datos personales: nada de caché compartida.
            headers["Cache-Control"] = "no-store"
        return [(k.lower().encode(), v.encode())
                for k, v in headers.items()]

    async def _reject(self, send: Any, status: int, detail: str,
                      path: str, extra: dict | None = None) -> None:
        body = json.dumps({"detail": detail}).encode()
        headers = [(b"content-type", b"application/json"),
                   (b"content-length", str(len(body)).encode())]
        headers += self._headers(path)
        for key, value in (extra or {}).items():
            headers.append((key.lower().encode(), str(value).encode()))
        await send({"type": "http.response.start", "status": status,
                    "headers": headers})
        await send({"type": "http.response.body", "body": body})

    def _client_ip(self, scope: dict, headers: dict) -> str:
        if self.trust_proxy:
            forwarded = headers.get("x-forwarded-for", "")
            if forwarded:
                return forwarded.split(",", 1)[0].strip()
        client = scope.get("client")
        return client[0] if client else "unknown"

    def _rate_limited(self, key: tuple[str, str, str], limit: int) -> bool:
        now = time.monotonic()
        hits = [t for t in self._hits.get(key, []) if now - t < 60]
        if len(hits) >= limit:
            self._hits[key] = hits
            return True
        hits.append(now)
        self._hits[key] = hits
        if len(self._hits) > 4096:  # poda: no crecer sin límite por IPs
            self._hits = {k: [t for t in v if now - t < 60]
                          for k, v in self._hits.items()}
            self._hits = {k: v for k, v in self._hits.items() if v}
        return False

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        method = scope.get("method", "GET").upper()
        headers = {k.decode("latin-1").lower(): v.decode("latin-1")
                   for k, v in scope.get("headers", [])}

        # 1) Host: un sitio externo que resuelva a 127.0.0.1 (DNS
        #    rebinding) llega con su propio dominio en Host; se rechaza.
        host = _normalise_host(headers.get("host", ""))
        if "*" not in self.allowed_hosts and host not in self.allowed_hosts:
            await self._reject(
                send, 400,
                "Host no permitido. Si accede por un nombre o IP de la red "
                "local, añádalo a VA_ALLOWED_HOSTS.", path)
            return

        # 2) Límite por IP en la superficie sin sesión.
        multiplier = _UNAUTH_RATE_LIMITED.get((method, path))
        if multiplier and self.rate_limit > 0:
            key = (self._client_ip(scope, headers), method, path)
            if self._rate_limited(key, self.rate_limit * multiplier):
                await self._reject(
                    send, 429,
                    "Demasiadas solicitudes; espere un minuto.", path,
                    extra={"Retry-After": "60"})
                return

        # 3) Tope de cuerpo (también en chunked, sin Content-Length).
        if method in ("POST", "PUT", "PATCH"):
            body = b""
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                if message["type"] != "http.request":
                    continue
                body += message.get("body", b"")
                if len(body) > _MAX_BODY_BYTES:
                    await self._reject(
                        send, 413, "Cuerpo de la solicitud demasiado grande.",
                        path)
                    return
                if not message.get("more_body"):
                    break
            replayed = False

            async def replay_receive() -> dict:
                nonlocal replayed
                if not replayed:
                    replayed = True
                    return {"type": "http.request", "body": body,
                            "more_body": False}
                return {"type": "http.disconnect"}

            receive = replay_receive

        # 4) Cabeceras de seguridad en toda respuesta.
        async def send_with_headers(message: dict) -> None:
            if message["type"] == "http.response.start":
                existing = {k.lower() for k, _ in message.get("headers", [])}
                message = dict(message)
                message["headers"] = list(message.get("headers", [])) + [
                    (k, v) for k, v in self._headers(path)
                    if k not in existing]
            await send(message)

        await self.app(scope, receive, send_with_headers)


# --------------------------------------------------------------------------
# Factoría de la aplicación
# --------------------------------------------------------------------------
def create_app(
    *,
    store: DataStore | None = None,
    rag: Any = _AUTO,
    tts: Any = _AUTO,
    stt: Any = _AUTO,
    demo: bool | None = None,
    ollama_url: str | None = None,
    demo_accounts: bool | None = None,
    production: bool | None = None,
    allowed_hosts: Any = None,
    rate_limit_per_minute: int | None = None,
) -> FastAPI:
    """Crea la app. ``rag``/``tts``/``stt``: _AUTO autodetecta; None = ausente;
    cualquier objeto con la interfaz esperada se usa tal cual (tests/fakes).

    Seguridad: ``demo_accounts``/``production``/``allowed_hosts``/
    ``rate_limit_per_minute`` en None se resuelven del entorno (ver la
    cabecera del módulo). Las cuentas demo están apagadas por defecto y
    producción las apaga siempre, aunque se pidan explícitamente.
    """
    is_production = production_mode() if production is None else production
    if is_production:
        demo_accounts_on = False
    elif demo_accounts is not None:
        demo_accounts_on = demo_accounts
    elif demo is True:
        demo_accounts_on = True  # demo explícita en código (tests/demo local)
    else:
        demo_accounts_on = demo_accounts_enabled()
    if store is None:
        store = DataStore(demo_accounts=demo_accounts_on)
    else:
        store.ensure_demo_accounts(demo_accounts_on)
    store.ensure_admin_from_env()
    force_demo = (
        demo if demo is not None
        else os.environ.get("VA_DASHBOARD_DEMO", "").lower() in ("1", "true", "yes")
    )
    ollama_url = ollama_url if ollama_url is not None else _ollama_base_url()

    rag_module, rag_detail = (None, "forzado a demo") if force_demo else (
        _import_sibling("rag") if rag is _AUTO else (None, "inyectado"))
    tts_module, tts_detail = _import_sibling("tts") if tts is _AUTO else (None, "inyectado")
    stt_module, stt_detail = _import_sibling("stt") if stt is _AUTO else (None, "inyectado")
    llm_module, _ = _import_sibling("llm")

    state: dict[str, Any] = {
        "rag_index": None, "rag_index_kb_version": -1,
        "ollama_cache": (0.0, False),
        "login_failures": {},  # email -> [monotonic timestamps]
    }

    def ollama_reachable() -> bool:
        checked_at, reachable = state["ollama_cache"]
        if time.monotonic() - checked_at > 5:
            reachable = _check_ollama(ollama_url)
            state["ollama_cache"] = (time.monotonic(), reachable)
        return reachable

    def active_kb_docs() -> list[dict]:
        return [d for d in store.kb_documents if d["status"] == "active"]

    def rag_index() -> Any | None:
        """Índice RAG real sobre los documentos activos de la KB del panel.

        Se reconstruye cuando la KB cambia (subir/aprobar/activar/reindexar),
        de modo que la administración de la KB afecta de verdad a /api/ask.
        TF-IDF explícito: determinista y sin descargas de modelos.
        """
        if rag_module is None:
            return None
        if state["rag_index"] is not None and \
                state["rag_index_kb_version"] == store.kb_version:
            return state["rag_index"]
        try:
            index = rag_module.RagIndex(embedder=rag_module.TfidfEmbedder())
            for doc in active_kb_docs():
                index.ingest_text(doc["content"], source=doc["title"])
        except Exception:
            return None
        state["rag_index"] = index
        state["rag_index_kb_version"] = store.kb_version
        return index

    def resolved_tts() -> tuple[Any | None, str]:
        if tts is not _AUTO:
            return tts, "inyectado" if tts is not None else "no disponible"
        if "tts_engine" not in state:
            state["tts_engine"] = _resolve_engine(
                tts_module, "create_tts", "synthesize")
        return state["tts_engine"]

    def resolved_stt() -> tuple[Any | None, str]:
        if stt is not _AUTO:
            return stt, "inyectado" if stt is not None else "no disponible"
        if "stt_engine" not in state:
            state["stt_engine"] = _resolve_engine(
                stt_module, "create_stt", "transcribe")
        return state["stt_engine"]

    def component_status() -> dict:
        tts_engine, tts_info = resolved_tts()
        stt_engine, stt_info = resolved_stt()
        return {
            "ollama": {"reachable": ollama_reachable(), "url": ollama_url},
            "rag": {
                "available": bool(rag is not _AUTO and rag is not None)
                             or rag_module is not None,
                "detail": ("documentos activos de la KB: "
                           f"{len(active_kb_docs())}") if rag_module is not None
                          else rag_detail,
            },
            "stt": {"available": stt_engine is not None,
                    "detail": stt_info if stt_engine is not None else
                              (stt_info or stt_detail)},
            "tts": {"available": tts_engine is not None,
                    "detail": tts_info if tts_engine is not None else
                              (tts_info or tts_detail)},
        }

    def current_mode() -> str:
        if force_demo or (rag_module is None and rag in (_AUTO, None)):
            return "demo"
        return "real"

    app = FastAPI(
        title="Asistente de voz — Panel de administración",
        version="0.1.0",
        # En producción no se expone el esquema de la API.
        docs_url=None if is_production else "/docs",
        redoc_url=None if is_production else "/redoc",
        openapi_url=None if is_production else "/openapi.json",
    )
    app.add_middleware(
        _SecurityMiddleware,
        allowed_hosts=_resolve_allowed_hosts(allowed_hosts),
        production=is_production,
        rate_limit_per_minute=_resolve_rate_limit(rate_limit_per_minute),
        trust_proxy=os.environ.get("VA_TRUST_PROXY", "").strip().lower()
                    in ("1", "true", "yes", "on"),
    )

    # -- autenticación y RBAC ---------------------------------------------
    def current_user(authorization: str | None = Header(default=None)) -> dict:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise HTTPException(401, "Inicie sesión para acceder al panel.")
        token = authorization.split(" ", 1)[1].strip()
        with store.lock:
            session = store.sessions.get(token)
            if not session or session["expires_at"] < datetime.now(timezone.utc):
                store.sessions.pop(token, None)
                raise HTTPException(401, "Sesión caducada; inicie sesión de nuevo.")
            user = next((u for u in store.users if u["id"] == session["user_id"]
                         and u["active"]), None)
        if user is None:
            raise HTTPException(401, "Usuario no válido.")
        return user

    def require(permission: str):
        def dependency(user: dict = Depends(current_user)) -> dict:
            if not can(user["role"], permission):
                raise HTTPException(
                    403, f"Su rol ({user['role']}) no tiene el permiso "
                         f"«{permission}».")
            return user
        return dependency

    def public_user(user: dict) -> dict:
        return {k: user[k] for k in ("id", "email", "name", "role", "department")}

    @app.post("/api/auth/login")
    def login(payload: LoginRequest):
        # Brute-force guard: 10 failures / 5 min per account -> 429.
        now_mono = time.monotonic()
        failures = [t for t in state["login_failures"].get(
            payload.email.strip().lower(), []) if now_mono - t < 300]
        state["login_failures"][payload.email.strip().lower()] = failures
        if len(failures) >= 10:
            raise HTTPException(
                429, "Demasiados intentos fallidos; espere unos minutos.")
        with store.lock:
            # Purge expired sessions so the dict cannot grow unbounded.
            now_utc = datetime.now(timezone.utc)
            for tok in [t for t, sess in store.sessions.items()
                        if sess["expires_at"] < now_utc]:
                store.sessions.pop(tok, None)
            user = store.find_user(payload.email)
            # Siempre se paga el coste PBKDF2, exista o no la cuenta
            # (hash señuelo): si no, el tiempo de respuesta revela qué
            # correos existen. Mismo mensaje genérico en ambos casos.
            stored_hash = user["password_hash"] if user is not None \
                else DUMMY_PASSWORD_HASH
            password_ok = verify_password(payload.password, stored_hash)
            if user is None or not user["active"] or not password_ok:
                failures.append(now_mono)
                store.audit(None, "login_fallido", "auth", payload.email[:80])
                raise HTTPException(401, "Correo o contraseña incorrectos.")
            token = secrets.token_urlsafe(32)
            store.sessions[token] = {
                "user_id": user["id"],
                "expires_at": datetime.now(timezone.utc) + timedelta(hours=8),
            }
            store.audit(user, "login", "auth")
        return {"token": token, "user": public_user(user),
                "demo_auth": demo_accounts_on,
                "note": "Autenticación local; en producción se usaría el "
                        "proveedor de identidad de la empresa."}

    @app.get("/api/auth/me")
    def me(user: dict = Depends(current_user)):
        return {"user": public_user(user)}

    @app.post("/api/auth/logout")
    def logout(authorization: str | None = Header(default=None),
               user: dict = Depends(current_user)):
        token = (authorization or "").split(" ", 1)[-1].strip()
        with store.lock:
            store.sessions.pop(token, None)
            store.audit(user, "logout", "auth")
        return {"ok": True}

    # -- interfaz y salud ---------------------------------------------------
    @app.get("/", response_class=HTMLResponse)
    def index():
        # Las credenciales demo solo viajan en la página si están
        # activadas explícitamente; si no, la lista va vacía.
        accounts = ([[email, password, role]
                     for email, password, _name, role, _dept in DEMO_USERS]
                    if demo_accounts_on else [])
        return HTMLResponse(INDEX_HTML.replace(
            "__VA_DEMO_ACCOUNTS__", json.dumps(accounts)))

    @app.get("/api/health")
    def health():
        components = component_status()
        return {
            "status": "ok",
            "mode": current_mode(),
            "demo_data": True,
            "demo_accounts_enabled": demo_accounts_on,
            "production": is_production,
            "components": components,
            "privacy": {
                "recordings_enabled": store.settings["recordings_enabled"],
                "full_transcripts_enabled":
                    store.settings["full_transcripts_enabled"],
                "retention_days": store.settings["retention_days"],
            },
        }

    # -- asistente: preguntar (citas + latencias por etapa) -----------------
    @app.post("/api/ask")
    def ask(payload: AskRequest):
        question = payload.text.strip()
        if not question:
            raise HTTPException(422, "La pregunta no puede estar vacía.")
        started = time.perf_counter()
        retrieval_ms = llm_ms = 0.0
        answer, citations, mode, has_source = "", [], "demo", False

        injected = rag if rag is not _AUTO else None
        index = None if (force_demo or injected is not None) else rag_index()

        if injected is not None:
            # Objeto RAG inyectado (fake en tests u otro motor): answer().
            stage = time.perf_counter()
            result = injected.answer(question)
            llm_ms = (time.perf_counter() - stage) * 1000
            if isinstance(result, dict):
                answer = str(result.get("answer") or result.get("text") or "")
                citations = _normalise_citations(result.get("citations"))
                mode = str(result.get("mode") or "real")
            else:
                answer = str(getattr(result, "text", result))
                citations = _normalise_citations(getattr(result, "citations", []))
                mode = "real" if getattr(result, "grounded", bool(citations)) \
                    else "no-source"
            has_source = bool(citations)
            if not has_source and mode == "real":
                mode = "no-source"
        elif index is not None:
            stage = time.perf_counter()
            chunks = index.relevant(question, k=4)
            retrieval_ms = (time.perf_counter() - stage) * 1000
            if not chunks:
                answer, mode = NO_SOURCE_MESSAGE, "no-source"
                llm_ms = 0.0
            else:
                stage = time.perf_counter()
                result = None
                if llm_module is not None:
                    client = None
                    if ollama_reachable():
                        try:
                            client = llm_module.LLMClient(
                                llm_module.LLMConfig(
                                    base_url=ollama_url,
                                    model=os.environ.get(
                                        "VA_LLM_MODEL", "llama3.1:8b"),
                                    timeout=20.0))
                        except Exception:
                            client = None
                    result = llm_module.answer_with_fallback(
                        question, chunks, client=client,
                        use_llm=client is not None)
                llm_ms = (time.perf_counter() - stage) * 1000
                if result is None:  # sin módulo LLM: extractivo del panel
                    demo_result = demo_answer(question, documents=[
                        {"title": c.source, "source": c.source, "text": c.text}
                        for c in chunks])
                    answer, citations = demo_result.answer, demo_result.citations
                    mode, has_source = "rag-extractive", demo_result.has_source
                else:
                    answer = result.text
                    citations = _normalise_citations(result.citations)
                    has_source = bool(citations)
                    mode = {"llm": "rag-llm",
                            "extractive-fallback": "rag-extractive",
                            "no-source": "no-source"}.get(result.mode, result.mode)
                    if not has_source:
                        answer = NO_SOURCE_MESSAGE
        else:
            # Demo: extractivo sobre la KB activa (o corpus integrado).
            stage = time.perf_counter()
            docs = [{"title": d["title"], "source": d["title"],
                     "text": d["content"]} for d in active_kb_docs()]
            demo_result = demo_answer(question, documents=docs or None)
            retrieval_ms = (time.perf_counter() - stage) * 1000
            answer, citations = demo_result.answer, demo_result.citations
            has_source, mode = demo_result.has_source, "demo"

        total_ms = (time.perf_counter() - started) * 1000
        return {
            "answer": answer,
            "citations": citations,
            "mode": mode,
            "has_source": has_source,
            "no_source": not has_source,
            "latency": {
                "stt_ms": None,   # pregunta escrita: la etapa STT no se ejecuta
                "retrieval_ms": round(retrieval_ms, 2),
                "llm_ms": round(llm_ms, 2),
                "tts_ms": None,   # se mide en /api/tts (cabecera X-TTS-Ms)
                "total_ms": round(total_ms, 2),
            },
        }

    @app.post("/api/tts")
    def tts_endpoint(payload: TtsRequest):
        engine, detail = resolved_tts()
        if engine is None:
            raise HTTPException(
                503, "La síntesis de voz (TTS) aún no está disponible: "
                     f"{detail}. Instale/configure el componente TTS "
                     "(p. ej. Piper con voz es-ES) y reinicie el panel.")
        started = time.perf_counter()
        try:
            audio = _synthesise(engine, payload.text.strip())
        except Exception as exc:
            raise HTTPException(
                503, f"El motor TTS local falló ({type(exc).__name__}: "
                     f"{str(exc)[:160]}). Revise la configuración de la voz.")
        elapsed_ms = (time.perf_counter() - started) * 1000
        media_type = ("audio/mpeg" if audio[:3] == b"ID3" or audio[:2] == b"\xff\xfb"
                      else "audio/wav")
        return Response(content=audio, media_type=media_type,
                        headers={"X-TTS-Ms": f"{elapsed_ms:.2f}"})

    # -- métricas (§11.1) -----------------------------------------------------
    def filtered_calls(days: int, department: str | None) -> list[dict]:
        since = datetime.now(timezone.utc) - timedelta(days=days)
        return [c for c in store.calls
                if _parse_dt(c["started_at"]) >= since
                and (not department or c["department"] == department)]

    def metrics_payload(days: int, department: str | None) -> dict:
        calls = filtered_calls(days, department)
        total = len(calls)
        missed = sum(c["outcome"] == "missed" for c in calls)
        answered = total - missed
        resolved = sum(c["outcome"] == "resolved" for c in calls)
        transferred = sum(c["outcome"] == "transferred" for c in calls)
        pending = sum(c["outcome"] == "pending" or c["status"] == "pending"
                      for c in calls)
        durations = [c["duration_s"] for c in calls if c["duration_s"] > 0]
        since = datetime.now(timezone.utc) - timedelta(days=days)
        appointments = [a for a in store.appointments
                        if _parse_dt(a["starts_at"]) >= since
                        and (not department or a["department"] == department)]
        by_day = Counter(_parse_dt(c["started_at"]).date().isoformat()
                         for c in calls)
        by_department = Counter(c["department"] for c in calls)
        by_hour = Counter(_parse_dt(c["started_at"]).hour for c in calls)
        return {
            "demo_data": True, "days": days, "department": department,
            "total_calls": total, "answered": answered, "resolved": resolved,
            "transferred": transferred, "missed": missed, "pending": pending,
            "appointments": len(appointments),
            "avg_duration_s": round(sum(durations) / len(durations), 1)
                              if durations else 0,
            "resolution_rate": round(resolved / answered, 4) if answered else 0,
            "by_department": [{"department": k, "calls": v} for k, v in
                              sorted(by_department.items(), key=lambda kv: -kv[1])],
            "by_day": [{"day": k, "calls": by_day[k]} for k in sorted(by_day)],
            "peak_hours": [{"hour": h, "calls": by_hour.get(h, 0)}
                           for h in range(24)],
            "by_category": [{"category": k, "calls": v} for k, v in
                            Counter(c["category"] for c in calls).most_common()],
            "system_status": component_status(),
            "mode": current_mode(),
        }

    @app.get("/api/metrics")
    def metrics(days: int = Query(default=14, ge=1, le=365),
                department: str | None = Query(default=None, max_length=80),
                user: dict = Depends(require("read"))):
        return metrics_payload(days, department)

    # -- historial de llamadas (§11.2) ----------------------------------------
    def call_view(call: dict, user: dict) -> dict:
        view = dict(call)
        if not can(user["role"], "caller_number_full"):
            view["caller_number"] = mask_phone(call["caller_number"])
        return view

    def search_calls(q: str, department: str | None, outcome: str | None,
                     language: str | None, date_from: str | None,
                     date_to: str | None) -> list[dict]:
        needle = q.strip().lower()
        result = []
        for call in store.calls:
            if department and call["department"] != department:
                continue
            if outcome and call["outcome"] != outcome:
                continue
            if language and call["language"] != language:
                continue
            if date_from and call["started_at"][:10] < date_from:
                continue
            if date_to and call["started_at"][:10] > date_to:
                continue
            if needle and needle not in " ".join(str(call[k]) for k in (
                    "id", "caller_name", "caller_number", "reason",
                    "summary_es", "department", "category")).lower():
                continue
            result.append(call)
        return result

    @app.get("/api/calls")
    def calls(q: str = Query(default="", max_length=200),
              department: str | None = Query(default=None, max_length=80),
              outcome: str | None = Query(default=None, max_length=40),
              language: str | None = Query(default=None, max_length=10),
              date_from: str | None = Query(default=None, max_length=20),
              date_to: str | None = Query(default=None, max_length=20),
              user: dict = Depends(require("read"))):
        found = search_calls(q, department, outcome, language, date_from, date_to)
        return {"demo_data": True, "count": len(found),
                "calls": [call_view(c, user) for c in found]}

    @app.get("/api/calls/export.csv")
    def calls_export(q: str = Query(default="", max_length=200),
                     department: str | None = Query(default=None, max_length=80),
                     outcome: str | None = Query(default=None, max_length=40),
                     language: str | None = Query(default=None, max_length=10),
                     date_from: str | None = Query(default=None, max_length=20),
                     date_to: str | None = Query(default=None, max_length=20),
                     user: dict = Depends(require("export"))):
        found = search_calls(q, department, outcome, language, date_from, date_to)
        with store.lock:
            store.audit(user, "exportar_llamadas_csv", "calls", str(len(found)))
        rows = [{
            "ID": c["id"], "Fecha y hora": c["started_at"],
            "Duración (s)": c["duration_s"],
            "Número": call_view(c, user)["caller_number"],
            "Cliente": c["caller_name"], "Idioma": c["language"],
            "Motivo": c["reason"], "Resumen (ES)": c["summary_es"],
            "Departamento": c["department"], "Categoría": c["category"],
            "Prioridad": c["priority"], "Resultado": c["outcome"],
            "Estado": c["status"], "Cita": c["appointment_id"] or "",
            "Transferida a": c["transferred_to"] or "",
            "Datos demo": "sí",
        } for c in found]
        return _csv_response(rows, list(rows[0].keys()) if rows else
                             ["ID", "Fecha y hora", "Resumen (ES)"],
                             "historial-llamadas.csv")

    @app.get("/api/calls/{call_id}")
    def call_detail(call_id: str, user: dict = Depends(require("read"))):
        call = next((c for c in store.calls if c["id"] == call_id), None)
        if call is None:
            raise HTTPException(404, "Llamada no encontrada.")
        return call_view(call, user)

    # -- tickets (§11.3) --------------------------------------------------------
    @app.get("/api/tickets")
    def tickets(status: str | None = Query(default=None, max_length=40),
                department: str | None = Query(default=None, max_length=80),
                q: str = Query(default="", max_length=200),
                user: dict = Depends(require("read"))):
        needle = q.strip().lower()
        found = [t for t in store.tickets
                 if (not status or t["status"] == status)
                 and (not department or t["department"] == department)
                 and (not needle or needle in (t["title"] + t["id"]).lower())]
        return {"demo_data": True, "statuses": list(TICKET_STATUSES),
                "count": len(found), "tickets": found}

    @app.post("/api/tickets", status_code=201)
    def create_ticket(payload: TicketCreate,
                      user: dict = Depends(require("tickets_write"))):
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with store.lock:
            ticket = {
                "id": store.next_id("ticket", "TIC"),
                "title": payload.title, "category": payload.category,
                "department": payload.department, "priority": payload.priority,
                "status": "Pending", "assignee": payload.assignee,
                "call_id": payload.call_id, "created_at": now, "updated_at": now,
                "notes": [], "demo": True,
                "history": [{"at": now, "event": "Creado", "by": user["name"]}],
            }
            store.tickets.insert(0, ticket)
            store.audit(user, "crear_ticket", "ticket", ticket["id"])
        return ticket

    @app.patch("/api/tickets/{ticket_id}")
    def patch_ticket(ticket_id: str, payload: TicketPatch,
                     user: dict = Depends(require("tickets_write"))):
        if payload.status is not None and payload.status not in TICKET_STATUSES:
            raise HTTPException(422, f"Estado no válido; use uno de "
                                     f"{', '.join(TICKET_STATUSES)}.")
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with store.lock:
            ticket = next((t for t in store.tickets if t["id"] == ticket_id), None)
            if ticket is None:
                raise HTTPException(404, "Ticket no encontrado.")
            for field in ("status", "assignee", "priority", "department"):
                value = getattr(payload, field)
                if value is not None and value != ticket[field]:
                    ticket["history"].append({
                        "at": now, "by": user["name"],
                        "event": f"{field}: {ticket[field]} → {value}"})
                    ticket[field] = value
            if payload.note:
                ticket["notes"].append({"at": now, "author": user["name"],
                                        "text": payload.note})
            ticket["updated_at"] = now
            store.audit(user, "actualizar_ticket", "ticket", ticket_id)
        return ticket

    # -- citas (§11.4) ------------------------------------------------------------
    def canonical_department(name: str) -> str:
        """Nombre canónico del departamento o 422 (evita doble reserva
        por variantes de mayúsculas/espacios: «citas» vs «Citas »)."""
        wanted = (name or "").strip().casefold()
        for dept in store.departments:
            if dept["name"].strip().casefold() == wanted:
                return dept["name"]
        raise HTTPException(422, f"Departamento no válido: «{name}».")

    # Alcance por departamento (§8): dept_manager/operator/read_only solo
    # ven y tocan citas de su departamento; sin departamento asignado, el
    # alcance es vacío (fail-closed). Admin/super_admin ven todo.
    _DEPT_SCOPED_ROLES = ("dept_manager", "operator", "read_only")

    def appointment_scope(user: dict) -> str | None:
        """Departamento al que está limitado el usuario, o None = todos.
        Cadena vacía = limitado a ninguno (rol con alcance sin depto.)."""
        if user["role"] not in _DEPT_SCOPED_ROLES:
            return None
        return (user.get("department") or "").strip()

    def in_appointment_scope(user: dict, department: str) -> bool:
        scope = appointment_scope(user)
        return scope is None or (
            bool(scope)
            and department.strip().casefold() == scope.casefold())

    def appointment_view(appointment: dict, user: dict) -> dict:
        """Copia con el teléfono enmascarado salvo permiso expreso
        (read_only y operator no ven el número completo, igual que en
        el historial de llamadas)."""
        view = dict(appointment)
        if not can(user["role"], "caller_number_full"):
            view["phone"] = mask_phone(appointment.get("phone", ""))
        return view

    def check_appointment_conflict(department: str, starts_at: str,
                                   duration_min: int,
                                   exclude_id: str | None = None) -> None:
        start = _parse_dt(starts_at)
        end = start + timedelta(minutes=duration_min)
        for other in store.appointments:
            if other["id"] == exclude_id \
                    or other["department"].strip().casefold() \
                    != department.strip().casefold() \
                    or other["status"] == "cancelled":
                continue
            other_start = _parse_dt(other["starts_at"])
            other_end = other_start + timedelta(minutes=other["duration_min"])
            if start < other_end and other_start < end:
                raise HTTPException(
                    409, f"Conflicto de agenda: {department} ya tiene la cita "
                         f"{other['id']} en ese horario.")

    @app.get("/api/appointments")
    def appointments(department: str | None = Query(default=None, max_length=80),
                     status: str | None = Query(default=None, max_length=40),
                     user: dict = Depends(require("read"))):
        found = [a for a in store.appointments
                 if in_appointment_scope(user, a["department"])
                 and (not department or a["department"] == department)
                 and (not status or a["status"] == status)]
        return {"demo_data": True, "count": len(found),
                "appointments": [appointment_view(a, user) for a in found]}

    @app.post("/api/appointments", status_code=201)
    def create_appointment(payload: AppointmentCreate,
                           user: dict = Depends(require("appointments_write"))):
        try:
            starts = _parse_dt(payload.starts_at)
        except ValueError:
            raise HTTPException(422, "Fecha/hora no válida (use ISO 8601).")
        if not payload.client_name.strip():
            raise HTTPException(422, "El nombre del cliente es obligatorio.")
        if starts < datetime.now(timezone.utc):
            raise HTTPException(
                422, "La cita no puede estar en el pasado.")
        with store.lock:
            department = canonical_department(payload.department)
            if not in_appointment_scope(user, department):
                raise HTTPException(
                    403, "Solo puede crear citas de su departamento "
                         f"({user.get('department') or 'sin asignar'}).")
            check_appointment_conflict(department, payload.starts_at,
                                       payload.duration_min)
            appointment = {
                "id": store.next_id("appointment", "CIT"),
                "client_name": payload.client_name.strip(),
                "phone": payload.phone.strip(),
                "service": payload.service.strip() or "Consulta",
                "department": department,
                "starts_at": payload.starts_at,
                "duration_min": payload.duration_min, "status": "pending",
                "confirmation_status": "pending", "reminder_status": "pending",
                "demo": True,
            }
            store.appointments.append(appointment)
            store.appointments.sort(key=lambda a: a["starts_at"])
            store.audit(user, "crear_cita", "appointment", appointment["id"])
        return appointment_view(appointment, user)

    @app.patch("/api/appointments/{appointment_id}")
    def patch_appointment(appointment_id: str, payload: AppointmentPatch,
                          user: dict = Depends(require("appointments_write"))):
        if payload.status is not None and \
                payload.status not in APPOINTMENT_STATUSES:
            raise HTTPException(422, "Estado de cita no válido.")
        if payload.starts_at is not None:
            try:
                starts = _parse_dt(payload.starts_at)
            except ValueError:
                raise HTTPException(
                    422, "Fecha/hora no válida (use ISO 8601).")
            if starts < datetime.now(timezone.utc):
                raise HTTPException(
                    422, "La cita no puede moverse al pasado.")
        with store.lock:
            appointment = next((a for a in store.appointments
                                if a["id"] == appointment_id), None)
            if appointment is None:
                raise HTTPException(404, "Cita no encontrada.")
            if not in_appointment_scope(user, appointment["department"]):
                raise HTTPException(
                    403, "Esa cita pertenece a otro departamento.")
            if payload.department is not None:
                payload.department = canonical_department(payload.department)
                if not in_appointment_scope(user, payload.department):
                    raise HTTPException(
                        403, "No puede mover la cita a otro departamento.")
            new_start = payload.starts_at or appointment["starts_at"]
            new_dept = payload.department or appointment["department"]
            if payload.status != "cancelled":
                check_appointment_conflict(new_dept, new_start,
                                           appointment["duration_min"],
                                           exclude_id=appointment_id)
            for field in ("status", "starts_at", "service", "department"):
                value = getattr(payload, field)
                if value is not None:
                    appointment[field] = value
            if appointment["status"] == "confirmed":
                appointment["confirmation_status"] = "sent"
                appointment["reminder_status"] = "scheduled"
            store.audit(user, "actualizar_cita", "appointment", appointment_id)
        return appointment_view(appointment, user)

    # -- base de conocimiento (§11.5) ---------------------------------------------
    def kb_view(doc: dict, include_content: bool = False) -> dict:
        view = {k: v for k, v in doc.items() if k != "content"}
        if include_content:
            view["content"] = doc["content"]
        return view

    def kb_approver(user: dict) -> bool:
        """Aprobar/activar KB es de admin/super_admin (§8): el responsable
        de departamento propone documentos, no los activa."""
        return user["role"] in ("super_admin", "admin")

    @app.get("/api/kb")
    def kb_list(status: str | None = Query(default=None, max_length=20),
                department: str | None = Query(default=None, max_length=80),
                user: dict = Depends(require("read"))):
        found = [d for d in store.kb_documents
                 if (not status or d["status"] == status)
                 and (not department or d["department"] == department)]
        return {"demo_data": True, "count": len(found),
                "documents": [kb_view(d) for d in found]}

    @app.post("/api/kb", status_code=201)
    def kb_create(payload: KbCreate, user: dict = Depends(require("kb_write"))):
        if payload.status not in KB_STATUSES:
            raise HTTPException(422, "Estado de documento no válido.")
        # Sin bypass de aprobación: quien no aprueba crea siempre en
        # «pending», aunque pida «active» (antes un dept_manager podía
        # publicar directamente en la KB que responde a clientes).
        status = payload.status if kb_approver(user) else "pending"
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with store.lock:
            doc = {
                "id": store.next_id("kb", "KB"), "title": payload.title,
                "category": payload.category, "department": payload.department,
                "status": status, "source_type": payload.source_type,
                "source_url": payload.source_url, "format": payload.format,
                "version": 1, "content": payload.content,
                "chunks": max(1, len(payload.content) // 800 + 1),
                "updated_at": now,
                "indexed_at": now if status == "active" else None,
                "created_by": user["email"],
                "approved_by": user["email"] if status == "active" else None,
                "demo": True,
            }
            store.kb_documents.insert(0, doc)
            store.kb_version += 1
            store.audit(user, "subir_documento_kb", "kb", doc["id"])
        return kb_view(doc, include_content=True)

    @app.patch("/api/kb/{doc_id}")
    def kb_patch(doc_id: str, payload: KbPatch,
                 user: dict = Depends(require("kb_write"))):
        if payload.status is not None and payload.status not in KB_STATUSES:
            raise HTTPException(422, "Estado de documento no válido.")
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with store.lock:
            doc = next((d for d in store.kb_documents if d["id"] == doc_id), None)
            if doc is None:
                raise HTTPException(404, "Documento no encontrado.")
            if not kb_approver(user):
                # Proponer ≠ aprobar: ni activar (en dos pasos tampoco),
                # ni editar un documento ya activo (sería publicar sin
                # aprobación). Sí puede desactivarlo y proponer cambios
                # sobre documentos pending/inactive.
                if payload.status == "active":
                    raise HTTPException(
                        403, "La activación de documentos requiere "
                             "aprobación de un administrador.")
                edits_live_doc = doc["status"] == "active" and any(
                    getattr(payload, field) is not None
                    and getattr(payload, field) != doc[field]
                    for field in ("title", "category", "department", "content"))
                if edits_live_doc:
                    raise HTTPException(
                        403, "No puede editar un documento activo; "
                             "desactívelo y proponga el cambio para "
                             "aprobación.")
            changed = False
            for field in ("status", "title", "category", "department", "content"):
                value = getattr(payload, field)
                if value is not None and value != doc[field]:
                    doc[field] = value
                    changed = True
            if changed:
                doc["version"] += 1
                doc["updated_at"] = now
                doc["chunks"] = max(1, len(doc["content"]) // 800 + 1)
                if doc["status"] == "active":
                    doc["indexed_at"] = now
                    doc["approved_by"] = user["email"]
                store.kb_version += 1  # el índice RAG se reconstruye al preguntar
                store.audit(user, "actualizar_documento_kb", "kb", doc_id)
        return kb_view(doc, include_content=True)

    @app.post("/api/kb/{doc_id}/reindex")
    def kb_reindex(doc_id: str, user: dict = Depends(require("kb_write"))):
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with store.lock:
            doc = next((d for d in store.kb_documents if d["id"] == doc_id), None)
            if doc is None:
                raise HTTPException(404, "Documento no encontrado.")
            doc["chunks"] = max(1, len(doc["content"]) // 800 + 1)
            doc["indexed_at"] = now
            store.kb_version += 1
            store.audit(user, "reindexar_documento_kb", "kb", doc_id)
        # Fuerza la reconstrucción real del índice para verificar que funciona.
        index = rag_index()
        return {"document": kb_view(doc), "reindexed": True,
                "index_chunks": len(index.chunks) if index is not None else None,
                "note": "Índice reconstruido con los documentos activos."
                        if index is not None else
                        "Sin motor RAG: se reindexará al conectarlo."}

    @app.delete("/api/kb/{doc_id}")
    def kb_delete(doc_id: str, user: dict = Depends(require("kb_write"))):
        with store.lock:
            doc = next((d for d in store.kb_documents if d["id"] == doc_id),
                       None)
            if doc is not None and doc["status"] == "active" \
                    and not kb_approver(user):
                raise HTTPException(
                    403, "Eliminar un documento activo requiere un "
                         "administrador.")
            before = len(store.kb_documents)
            store.kb_documents = [d for d in store.kb_documents
                                  if d["id"] != doc_id]
            if len(store.kb_documents) == before:
                raise HTTPException(404, "Documento no encontrado.")
            store.kb_version += 1
            store.audit(user, "eliminar_documento_kb", "kb", doc_id)
        return {"ok": True}

    # -- departamentos (§11.6) -------------------------------------------------------
    @app.get("/api/departments")
    def departments(user: dict = Depends(require("read"))):
        return {"demo_data": True, "departments": store.departments}

    @app.post("/api/departments", status_code=201)
    def create_department(payload: DepartmentCreate,
                          user: dict = Depends(require("departments_write"))):
        with store.lock:
            if any(d["name"].lower() == payload.name.lower()
                   for d in store.departments):
                raise HTTPException(409, "Ya existe un departamento con ese nombre.")
            department = {"id": store.next_id("department", "DEP"),
                          "active": True, **payload.model_dump()}
            store.departments.append(department)
            store.audit(user, "crear_departamento", "department", department["id"])
        return department

    @app.patch("/api/departments/{department_id}")
    def patch_department(department_id: str, payload: DepartmentPatch,
                         user: dict = Depends(require("departments_write"))):
        with store.lock:
            department = next((d for d in store.departments
                               if d["id"] == department_id), None)
            if department is None:
                raise HTTPException(404, "Departamento no encontrado.")
            for field, value in payload.model_dump(exclude_none=True).items():
                department[field] = value
            store.audit(user, "actualizar_departamento", "department",
                        department_id)
        return department

    @app.delete("/api/departments/{department_id}")
    def delete_department(department_id: str,
                          user: dict = Depends(require("departments_write"))):
        with store.lock:
            before = len(store.departments)
            store.departments = [d for d in store.departments
                                 if d["id"] != department_id]
            if len(store.departments) == before:
                raise HTTPException(404, "Departamento no encontrado.")
            store.audit(user, "eliminar_departamento", "department",
                        department_id)
        return {"ok": True}

    # -- informes (§11.8) --------------------------------------------------------------
    @app.get("/api/reports")
    def reports(days: int = Query(default=30, ge=1, le=365),
                department: str | None = Query(default=None, max_length=80),
                user: dict = Depends(require("read"))):
        payload = metrics_payload(days, department)
        calls = filtered_calls(days, department)
        payload["by_language"] = [
            {"language": k, "calls": v}
            for k, v in Counter(c["language"] for c in calls).most_common()]
        payload["by_outcome"] = [
            {"outcome": k, "calls": v}
            for k, v in Counter(c["outcome"] for c in calls).most_common()]
        payload["tickets_by_status"] = [
            {"status": s,
             "tickets": sum(t["status"] == s for t in store.tickets)}
            for s in TICKET_STATUSES]
        return payload

    @app.get("/api/reports/export.csv")
    def reports_export(days: int = Query(default=30, ge=1, le=365),
                       department: str | None = Query(default=None, max_length=80),
                       user: dict = Depends(require("export"))):
        payload = metrics_payload(days, department)
        with store.lock:
            store.audit(user, "exportar_informe_csv", "reports", f"{days}d")
        rows = [
            {"Métrica": "Llamadas totales", "Valor": payload["total_calls"]},
            {"Métrica": "Contestadas", "Valor": payload["answered"]},
            {"Métrica": "Resueltas", "Valor": payload["resolved"]},
            {"Métrica": "Transferidas", "Valor": payload["transferred"]},
            {"Métrica": "Perdidas", "Valor": payload["missed"]},
            {"Métrica": "Pendientes", "Valor": payload["pending"]},
            {"Métrica": "Citas", "Valor": payload["appointments"]},
            {"Métrica": "Duración media (s)", "Valor": payload["avg_duration_s"]},
            {"Métrica": "Tasa de resolución", "Valor": payload["resolution_rate"]},
        ] + [{"Métrica": f"Llamadas — {d['department']}", "Valor": d["calls"]}
             for d in payload["by_department"]] \
          + [{"Métrica": f"Llamadas — {d['day']}", "Valor": d["calls"]}
             for d in payload["by_day"]]
        return _csv_response(rows, ["Métrica", "Valor"], "informe.csv")

    # -- ajustes (§11.9), usuarios (§11.7), auditoría (§8) ------------------------------
    @app.get("/api/settings")
    def get_settings(user: dict = Depends(require("read"))):
        return {"settings": store.settings, "demo_data": True}

    @app.patch("/api/settings")
    def patch_settings(payload: SettingsPatch,
                       user: dict = Depends(require("settings_write"))):
        with store.lock:
            store.settings.update(payload.model_dump(exclude_none=True))
            store.audit(user, "actualizar_ajustes", "settings")
        return {"settings": store.settings}

    @app.get("/api/users")
    def users(user: dict = Depends(require("users_list"))):
        return {"demo_auth": demo_accounts_on,
                "users": [public_user(u) | {"active": u["active"]}
                          for u in store.users],
                "demo_accounts": [
                    {"email": email, "role": role}
                    for email, _password, _name, role, _dept in DEMO_USERS]
                if demo_accounts_on else []}

    @app.post("/api/users", status_code=201)
    def create_user(payload: UserCreate,
                    user: dict = Depends(require("users_manage"))):
        from .store import ROLES as _ROLES
        if payload.role not in _ROLES:
            raise HTTPException(422, "Rol no válido.")
        with store.lock:
            if store.find_user(payload.email):
                raise HTTPException(409, "Ya existe un usuario con ese correo.")
            new_user = {
                "id": store.next_id("user", "USR"),
                "email": payload.email.strip().lower(), "name": payload.name,
                "role": payload.role, "department": payload.department,
                "active": True, "password_hash": hash_password(payload.password),
            }
            store.users.append(new_user)
            store.audit(user, "crear_usuario", "user", new_user["id"])
        return public_user(new_user)

    @app.get("/api/audit")
    def audit(user: dict = Depends(require("audit_read"))):
        return {"count": len(store.audit_log),
                "entries": list(reversed(store.audit_log[-200:]))}

    @app.exception_handler(RequestValidationError)
    def validation_exception_handler(request: Request,
                                     exc: RequestValidationError):
        fields = []
        for err in exc.errors():
            loc = [str(part) for part in err.get("loc", ())
                   if part not in ("body", "query", "path")]
            fields.append("«" + ".".join(loc) + "»" if loc else "la solicitud")
        return JSONResponse(
            status_code=422,
            content={"detail": "Datos no válidos: revise "
                               + ", ".join(fields) + "."})

    @app.exception_handler(HTTPException)
    def http_exception_handler(request: Request, exc: HTTPException):
        return JSONResponse(status_code=exc.status_code,
                            content={"detail": exc.detail})

    return app


def _synthesise(engine: Any, text: str) -> bytes:
    """Llama al motor TTS según el protocolo del equipo o variantes comunes.

    Protocolo (interfaces.TTSEngine): ``synthesize(text, out_path) -> Path``.
    También acepta funciones ``synthesize(text) -> bytes|Path``.
    """
    instance = engine() if isinstance(engine, type) else engine
    synthesize = getattr(instance, "synthesize", None) or \
        getattr(instance, "speak", None) or \
        getattr(instance, "text_to_speech", None)
    if synthesize is None:
        raise RuntimeError("el motor TTS no ofrece synthesize()")
    try:
        result = synthesize(text)
    except TypeError:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            out_path = Path(tmp.name)
        try:
            result = synthesize(text, out_path)
            path = Path(result) if result else out_path
            return path.read_bytes()
        finally:
            out_path.unlink(missing_ok=True)
    if isinstance(result, (bytes, bytearray)):
        return bytes(result)
    return Path(result).read_bytes()


app = create_app()
