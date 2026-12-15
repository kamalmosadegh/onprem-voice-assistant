"""Almacén de datos del panel (M5) con datos sintéticos de demostración.

Todo el contenido sembrado es SINTÉTICO y está etiquetado como demo en la
interfaz: nombres, números de teléfono (+34 6XX XXX XXX inventados),
resúmenes en español, tickets, citas y documentos de ejemplo. Ningún dato
real de clientes entra aquí.

Privacidad (§8): por defecto NO se guardan grabaciones ni transcripciones
completas; cada llamada conserva solo el resumen en español y datos
estructurados. El almacén es en memoria (se resiembra al reiniciar): es el
punto de integración donde en producción se conectaría PostgreSQL local.

Autenticación: stub local con contraseñas con hash PBKDF2-HMAC-SHA256 y
sal por usuario. Las cuentas demo están DESACTIVADAS por defecto: solo se
siembran con ``VA_DEMO_ACCOUNTS=1`` (o ``VA_DASHBOARD_DEMO=1``) y nunca en
modo producción (``VA_ENV=prod``). Para un despliegue real sin demo, cree
el primer administrador con ``VA_ADMIN_EMAIL`` + ``VA_ADMIN_PASSWORD``
(mín. 12 caracteres); en producción se sustituiría por el proveedor de
identidad de la empresa (SSO/LDAP) detrás de la VPN.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import random
import secrets
import threading
from datetime import datetime, timedelta, timezone

# --------------------------------------------------------------------------
# Roles y permisos (RBAC, §11.7)
# --------------------------------------------------------------------------
ROLES = ("super_admin", "admin", "dept_manager", "operator", "read_only")

ROLE_LABELS_ES = {
    "super_admin": "Superadministrador",
    "admin": "Administrador",
    "dept_manager": "Responsable de departamento",
    "operator": "Operador",
    "read_only": "Solo lectura",
}

PERMISSIONS: dict[str, set[str]] = {
    # Lectura de métricas, llamadas, tickets, citas, KB y departamentos.
    "read": set(ROLES),
    "tickets_write": {"super_admin", "admin", "dept_manager", "operator"},
    "appointments_write": {"super_admin", "admin", "dept_manager", "operator"},
    "kb_write": {"super_admin", "admin", "dept_manager"},
    "departments_write": {"super_admin", "admin"},
    "settings_write": {"super_admin", "admin"},
    "users_list": {"super_admin", "admin"},
    "users_manage": {"super_admin"},
    "audit_read": {"super_admin", "admin"},
    # Exportar datos de llamadas es una acción sensible (§8): no para
    # el rol de solo lectura.
    "export": {"super_admin", "admin", "dept_manager", "operator"},
    # Ver el número de teléfono completo; el resto ve el número enmascarado.
    "caller_number_full": {"super_admin", "admin", "dept_manager"},
}


def can(role: str, permission: str) -> bool:
    return role in PERMISSIONS.get(permission, set())


# Cuentas demo: DESACTIVADAS por defecto (ver demo_accounts_enabled).
# Solo se siembran con opt-in explícito y nunca en producción.
DEMO_USERS = [
    # email, contraseña demo, nombre, rol, departamento
    ("superadmin@demo.local", "demo-superadmin", "Lucía Ferrer", "super_admin", None),
    ("admin@demo.local", "demo-admin", "Marco Ruiz", "admin", None),
    ("responsable@demo.local", "demo-responsable", "Carmen Vidal", "dept_manager", "Citas"),
    ("operador@demo.local", "demo-operador", "Diego Sanz", "operator", "Recepción"),
    # read_only tiene departamento propio: su alcance es ese departamento (§8).
    ("lectura@demo.local", "demo-lectura", "Ana Beltrán", "read_only", "Citas"),
]

_TRUE_VALUES = ("1", "true", "yes", "on")


def production_mode(environ: dict | None = None) -> bool:
    """Modo producción: ``VA_ENV=prod|production`` o ``VA_PROD=1``."""
    env = os.environ if environ is None else environ
    return (env.get("VA_ENV", "").strip().lower() in ("prod", "production")
            or env.get("VA_PROD", "").strip().lower() in _TRUE_VALUES)


def demo_accounts_enabled(environ: dict | None = None) -> bool:
    """Opt-in explícito de cuentas demo; producción siempre las apaga."""
    env = os.environ if environ is None else environ
    if production_mode(env):
        return False
    return (env.get("VA_DEMO_ACCOUNTS", "").strip().lower() in _TRUE_VALUES
            or env.get("VA_DASHBOARD_DEMO", "").strip().lower() in _TRUE_VALUES)

_PBKDF2_ITERATIONS = 120_000


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS
    )
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


# Hash señuelo con el mismo coste PBKDF2: el login lo verifica cuando el
# correo no existe, para que el tiempo de respuesta no revele si la cuenta
# existe (enumeración por temporización). El resumen es ceros: ninguna
# contraseña coincide con él en la práctica.
DUMMY_PASSWORD_HASH = (
    f"pbkdf2_sha256${_PBKDF2_ITERATIONS}$" + "00" * 16 + "$" + "00" * 32
)


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iterations, salt_hex, digest_hex = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        candidate = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"),
            bytes.fromhex(salt_hex), int(iterations),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(candidate.hex(), digest_hex)


def mask_phone(number: str) -> str:
    digits = [c for c in number if c.isdigit()]
    if len(digits) < 4:
        return "***"
    return "+34 *** *** " + "".join(digits[-3:])


# --------------------------------------------------------------------------
# Datos sintéticos de demostración (español)
# --------------------------------------------------------------------------
_DEPARTMENTS = [
    # nombre, extensión, horario, regla de enrutamiento
    ("Recepción", "100", "L–V 08:00–20:00", "Primera línea; deriva según motivo"),
    ("Citas", "110", "L–V 08:00–18:00", "Reservas, cambios y cancelaciones"),
    ("Facturación", "120", "L–V 09:00–17:00", "Facturas, pagos y reembolsos"),
    ("Soporte técnico", "130", "L–S 08:00–22:00", "Incidencias y averías"),
    ("Ventas", "140", "L–V 09:00–19:00", "Presupuestos y nuevos clientes"),
]

_CATEGORIES = [
    # categoría, departamento, motivos, resúmenes (plantillas)
    ("Horarios e información", "Recepción",
     ["Consulta de horario", "Dirección y acceso", "Servicios disponibles"],
     ["El cliente preguntó por el horario de apertura; se le informó del "
      "horario habitual y del horario reducido de los sábados.",
      "Se facilitó la dirección de la oficina y las opciones de aparcamiento "
      "cercanas. Consulta resuelta sin transferencia."]),
    ("Reserva de cita", "Citas",
     ["Nueva cita", "Cambio de cita", "Cancelación de cita"],
     ["La clienta reservó una cita para la próxima semana; se confirmó la "
      "fecha y se envió la confirmación por mensaje.",
      "El cliente cambió su cita al jueves por la tarde por motivos "
      "laborales. Se actualizó la agenda y se reenvió la confirmación.",
      "Se canceló la cita prevista y se ofreció una nueva fecha; el cliente "
      "prefirió llamar más adelante."]),
    ("Facturación", "Facturación",
     ["Factura duplicada", "Consulta de cargo", "Solicitud de reembolso"],
     ["El cliente detectó un cargo duplicado en su factura. Se creó un "
      "ticket para revisión y se le indicó el plazo de respuesta.",
      "Consulta sobre el importe de la última factura; se explicó el "
      "desglose y el cliente quedó conforme."]),
    ("Incidencia técnica", "Soporte técnico",
     ["Avería del servicio", "Problema de acceso", "Error en la aplicación"],
     ["El cliente no podía acceder a su cuenta. Tras verificar su identidad "
      "se restableció el acceso y se comprobó el funcionamiento.",
      "Incidencia de conexión intermitente; se realizaron las comprobaciones "
      "básicas y se escaló al equipo técnico con un ticket prioritario."]),
    ("Presupuesto", "Ventas",
     ["Presupuesto nuevo", "Ampliación de servicio"],
     ["La clienta solicitó un presupuesto para ampliar el servicio actual. "
      "Se recogieron los datos y se derivó la solicitud a Ventas.",
      "Consulta de precios para un nuevo contrato; se informó de las "
      "tarifas vigentes y se ofreció enviar la propuesta por correo."]),
    ("Reclamación", "Recepción",
     ["Reclamación de servicio", "Queja por espera"],
     ["El cliente presentó una reclamación por una espera prolongada. Se "
      "registró la queja, se pidió disculpas y se creó un ticket de "
      "seguimiento para la responsable del departamento."]),
]

_NAMES = [
    "María García", "José Martínez", "Carmen López", "Antonio Ruiz",
    "Lucía Fernández", "Manuel Torres", "Elena Navarro", "Francisco Gil",
    "Isabel Romero", "Javier Ortiz", "Rosa Medina", "Miguel Serrano",
    "Pilar Cano", "Andrés Vega", "Beatriz Luna", "Sergio Marín",
]

_KB_DOCUMENTS = [
    # título, categoría, departamento, estado, contenido
    ("Horario de atención al público", "Información general", "Recepción", "active",
     "El horario de atención al público es de lunes a viernes de 8:00 a 20:00. "
     "Los sábados atendemos de 9:00 a 14:00 solo con cita previa. "
     "Los domingos y festivos la oficina permanece cerrada. "
     "Fuera del horario de atención, el asistente de voz puede registrar su "
     "solicitud y un agente le devolverá la llamada el siguiente día laborable."),
    ("Cómo reservar, cambiar o cancelar una cita", "Citas", "Citas", "active",
     "Para reservar una cita puede llamar por teléfono o usar el asistente de "
     "voz indicando el servicio y la fecha preferida. Recibirá una "
     "confirmación por mensaje con la fecha y la hora de la cita. "
     "Para cambiar o cancelar una cita, avise con al menos 24 horas de "
     "antelación para poder ofrecer el hueco a otro cliente. "
     "Las cancelaciones con menos de 24 horas pueden conllevar un cargo de "
     "10 euros según las condiciones del servicio."),
    ("Facturación y formas de pago", "Facturación", "Facturación", "active",
     "Las facturas se emiten el primer día laborable de cada mes y se envían "
     "por correo electrónico. Aceptamos pago con tarjeta, domiciliación "
     "bancaria y transferencia. Si detecta un cargo duplicado en su factura, "
     "contacte con el departamento de Facturación en la extensión 120 y "
     "revisaremos el cargo en un plazo máximo de cinco días laborables. "
     "Los reembolsos aprobados se abonan en un plazo de 7 a 14 días."),
    ("Soporte técnico: incidencias frecuentes", "Soporte", "Soporte técnico", "active",
     "Si no puede acceder a su cuenta, compruebe primero que la contraseña es "
     "correcta y que no tiene activado el bloqueo de mayúsculas. "
     "Para averías del servicio, el departamento de Soporte técnico atiende "
     "de lunes a sábado de 8:00 a 22:00 en la extensión 130. "
     "Las incidencias urgentes se escalan a un técnico de guardia con un "
     "tiempo de respuesta objetivo de dos horas."),
    ("Presupuestos y nuevos clientes", "Ventas", "Ventas", "active",
     "Para solicitar un presupuesto, el departamento de Ventas necesita el "
     "tipo de servicio, la localidad y la fecha estimada de inicio. "
     "Enviamos la propuesta detallada por correo electrónico en un plazo de "
     "dos días laborables. Los presupuestos tienen una validez de 30 días "
     "desde su emisión."),
    ("Privacidad y grabación de llamadas", "Privacidad", "Recepción", "active",
     "Las llamadas pueden grabarse con fines de calidad solo cuando el "
     "cliente lo acepta expresamente. Por defecto no conservamos "
     "grabaciones ni transcripciones completas: guardamos únicamente un "
     "resumen de la llamada y los datos necesarios para gestionar su "
     "solicitud. Puede ejercer sus derechos de acceso y supresión "
     "escribiendo a privacidad@empresa-demo.local."),
    ("Política de devoluciones (borrador)", "Facturación", "Facturación", "pending",
     "Borrador pendiente de aprobación: las devoluciones podrán solicitarse "
     "en un plazo de 14 días naturales desde la compra, presentando el "
     "justificante de pago. Este documento aún no está aprobado y no debe "
     "usarse para responder a clientes."),
    ("Promoción de verano 2025 (caducada)", "Ventas", "Ventas", "inactive",
     "Promoción caducada del verano de 2025. Documento desactivado: el "
     "asistente no debe utilizarlo para responder preguntas de clientes."),
]


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


class DataStore:
    """Estado en memoria del panel. Seguro para hilos (lock global simple)."""

    def __init__(self, seed: bool = True,
                 demo_accounts: bool | None = None) -> None:
        # None = según entorno (apagadas por defecto y en producción).
        self.demo_accounts = (demo_accounts_enabled()
                              if demo_accounts is None else demo_accounts)
        self.lock = threading.RLock()
        self.departments: list[dict] = []
        self.calls: list[dict] = []
        self.tickets: list[dict] = []
        self.appointments: list[dict] = []
        self.kb_documents: list[dict] = []
        self.users: list[dict] = []
        self.sessions: dict[str, dict] = {}  # token -> {user_id, expires_at}
        self.audit_log: list[dict] = []
        self.kb_version = 0  # sube con cada cambio de KB (invalida el índice)
        self.settings: dict = {
            "business_hours": "L–V 08:00–20:00; S 09:00–14:00 (cita previa)",
            "timezone": "Europe/Madrid",
            "primary_language": "es",
            "additional_languages": ["en", "fr"],
            "voice": "es-ES femenina (local)",
            "greeting_es": "Gracias por llamar. ¿En qué puedo ayudarle?",
            "escalation_rule": "Transferir a un agente si el cliente lo pide "
                               "o tras dos intentos sin resolver.",
            "retention_days": 90,
            "recordings_enabled": False,
            "full_transcripts_enabled": False,
            "notifications_enabled": True,
            "integrations": "SIP local; calendario interno (demo)",
        }
        self._counters = {"call": 0, "ticket": 0, "appointment": 0,
                          "kb": 0, "department": 0, "user": 0}
        if seed:
            self._seed()
        self.ensure_admin_from_env()

    # -- utilidades --------------------------------------------------------
    def next_id(self, kind: str, prefix: str) -> str:
        self._counters[kind] += 1
        return f"{prefix}-{self._counters[kind]:04d}"

    def audit(self, user: dict | None, action: str, entity: str,
              entity_id: str = "") -> None:
        """Registro de auditoría (§8): quién hizo qué, sin contenido sensible."""
        self.audit_log.append({
            "at": _iso(datetime.now(timezone.utc)),
            "user": (user or {}).get("email", "sistema"),
            "role": (user or {}).get("role", "-"),
            "action": action,
            "entity": entity,
            "entity_id": entity_id,
        })

    def find_user(self, email: str) -> dict | None:
        email = email.strip().lower()
        return next((u for u in self.users if u["email"] == email), None)

    def ensure_demo_accounts(self, enabled: bool) -> None:
        """Siembra o retira las cuentas demo según el opt-in vigente.

        Retirarlas también invalida sus sesiones: apagar la demo en un
        despliegue no debe dejar tokens demo vivos.
        """
        self.demo_accounts = enabled
        demo_emails = {email for email, *_ in DEMO_USERS}
        with self.lock:
            if enabled:
                for email, password, name, role, dept in DEMO_USERS:
                    if self.find_user(email) is None:
                        self.users.append({
                            "id": self.next_id("user", "USR"),
                            "email": email, "name": name, "role": role,
                            "department": dept, "active": True,
                            "password_hash": hash_password(password),
                        })
            else:
                removed_ids = {u["id"] for u in self.users
                               if u["email"] in demo_emails}
                self.users = [u for u in self.users
                              if u["email"] not in demo_emails]
                self.sessions = {
                    tok: sess for tok, sess in self.sessions.items()
                    if sess["user_id"] not in removed_ids
                }

    def ensure_admin_from_env(self, environ: dict | None = None) -> bool:
        """Primer super_admin real desde VA_ADMIN_EMAIL/VA_ADMIN_PASSWORD.

        Sin esto, apagar la demo dejaría el panel sin ninguna cuenta.
        No sobrescribe una cuenta existente ni acepta contraseñas cortas.
        """
        env = os.environ if environ is None else environ
        email = env.get("VA_ADMIN_EMAIL", "").strip().lower()
        password = env.get("VA_ADMIN_PASSWORD", "")
        if not email or len(password) < 12 or self.find_user(email):
            return False
        with self.lock:
            if self.find_user(email):
                return False
            self.users.append({
                "id": self.next_id("user", "USR"),
                "email": email,
                "name": env.get("VA_ADMIN_NAME", "Administrador").strip()[:120]
                        or "Administrador",
                "role": "super_admin", "department": None, "active": True,
                "password_hash": hash_password(password),
            })
        return True

    # -- siembra demo ------------------------------------------------------
    def _seed(self) -> None:
        rng = random.Random(42)
        now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)

        for name, ext, hours, routing in _DEPARTMENTS:
            self.departments.append({
                "id": self.next_id("department", "DEP"),
                "name": name, "extension": ext, "hours": hours,
                "routing_rule": routing, "active": True,
                "appointment_duration_min": 30,
            })

        if self.demo_accounts:
            for email, password, name, role, dept in DEMO_USERS:
                self.users.append({
                    "id": self.next_id("user", "USR"),
                    "email": email, "name": name, "role": role,
                    "department": dept, "active": True,
                    "password_hash": hash_password(password),
                })

        # Llamadas: ~4-6 por día laborable durante 14 días (sintéticas).
        outcomes = (["resolved"] * 11 + ["transferred"] * 3 + ["answered"] * 3
                    + ["missed"] * 2 + ["pending"] * 1)
        for day_offset in range(13, -1, -1):
            day = now - timedelta(days=day_offset)
            if day.weekday() == 6:  # domingo: sin llamadas
                continue
            for _ in range(rng.randint(3, 6)):
                category, dept, reasons, summaries = rng.choice(_CATEGORIES)
                outcome = rng.choice(outcomes)
                started = day.replace(
                    hour=rng.choice([8, 9, 9, 10, 10, 11, 12, 13, 16, 17, 18, 19]),
                    minute=rng.choice([0, 7, 15, 23, 31, 42, 50]),
                )
                if started > now:
                    started = now - timedelta(minutes=rng.randint(20, 300))
                language = rng.choices(["es", "en", "fr"], weights=[86, 10, 4])[0]
                self.calls.append({
                    "id": self.next_id("call", "LL"),
                    "started_at": _iso(started),
                    "duration_s": 0 if outcome == "missed" else rng.randint(45, 420),
                    "caller_number": f"+34 6{rng.randint(10, 99)} "
                                     f"{rng.randint(100, 999)} {rng.randint(100, 999)}",
                    "caller_name": rng.choice(_NAMES),
                    "language": language,
                    "reason": rng.choice(reasons),
                    "summary_es": (
                        "Llamada perdida fuera de horario; pendiente de "
                        "devolver la llamada." if outcome == "missed"
                        else rng.choice(summaries)
                    ),
                    "department": dept,
                    "category": category,
                    "priority": rng.choices(
                        ["low", "normal", "high"], weights=[2, 7, 1])[0],
                    "outcome": outcome,
                    "status": "pending" if outcome in ("pending", "missed")
                              else "completed",
                    "appointment_id": None,
                    "transferred_to": dept if outcome == "transferred" else None,
                    "actions": (
                        ["Ticket creado"] if outcome == "pending" else
                        ["Transferida a " + dept] if outcome == "transferred" else
                        ["Resumen guardado"]
                    ),
                    "demo": True,
                })
        self.calls.sort(key=lambda c: c["started_at"], reverse=True)

        # Citas: próximas y recientes.
        services = ["Primera visita", "Revisión", "Consulta de seguimiento",
                    "Instalación", "Presupuesto presencial"]
        for i in range(14):
            when = now + timedelta(days=rng.randint(-3, 7),
                                   hours=rng.randint(1, 9))
            when = when.replace(minute=rng.choice([0, 30]))
            status = ("completed" if when < now else
                      rng.choices(["confirmed", "pending", "cancelled"],
                                  weights=[7, 2, 1])[0])
            # Incluye Recepción: el operador demo tiene alcance a su
            # departamento y debe ver citas propias (§8).
            dept = rng.choice(["Citas", "Citas", "Recepción",
                               "Soporte técnico", "Ventas"])
            self.appointments.append({
                "id": self.next_id("appointment", "CIT"),
                "client_name": rng.choice(_NAMES),
                "phone": f"+34 6{rng.randint(10, 99)} {rng.randint(100, 999)} "
                         f"{rng.randint(100, 999)}",
                "service": rng.choice(services),
                "department": dept,
                "starts_at": _iso(when),
                "duration_min": rng.choice([30, 30, 45, 60]),
                "status": status,
                "confirmation_status": "sent" if status in ("confirmed", "completed")
                                       else "pending",
                "reminder_status": "sent" if status == "completed" else
                                   "scheduled" if status == "confirmed" else "pending",
                "demo": True,
            })
        self.appointments.sort(key=lambda a: a["starts_at"])
        # Vincula algunas llamadas de reserva con citas.
        appt_ids = [a["id"] for a in self.appointments]
        for call in self.calls:
            if call["category"] == "Reserva de cita" and appt_ids:
                call["appointment_id"] = appt_ids.pop(0)

        # Tickets en los cuatro estados del pliego.
        ticket_specs = [
            ("Cargo duplicado en factura", "Facturación", "Facturación", "high", "Pending"),
            ("Avería intermitente de conexión", "Incidencia técnica", "Soporte técnico", "high", "In progress"),
            ("Reclamación por espera prolongada", "Reclamación", "Recepción", "normal", "In progress"),
            ("Presupuesto ampliación de servicio", "Presupuesto", "Ventas", "normal", "Pending"),
            ("Cambio de cita solicitado", "Reserva de cita", "Citas", "low", "Resolved"),
            ("Acceso a cuenta restablecido", "Incidencia técnica", "Soporte técnico", "normal", "Resolved"),
            ("Consulta de horario resuelta", "Horarios e información", "Recepción", "low", "Closed"),
            ("Reembolso aprobado y abonado", "Facturación", "Facturación", "normal", "Closed"),
            ("Devolver llamada perdida", "Horarios e información", "Recepción", "normal", "Pending"),
            ("Revisar documentación de alta", "Presupuesto", "Ventas", "low", "In progress"),
        ]
        assignees = ["Carmen Vidal", "Diego Sanz", "Marco Ruiz", "Sin asignar"]
        for title, category, dept, priority, status in ticket_specs:
            created = now - timedelta(days=rng.randint(0, 9),
                                      hours=rng.randint(1, 10))
            self.tickets.append({
                "id": self.next_id("ticket", "TIC"),
                "title": title, "category": category, "department": dept,
                "priority": priority, "status": status,
                "assignee": rng.choice(assignees),
                "call_id": rng.choice(self.calls)["id"] if self.calls else None,
                "created_at": _iso(created),
                "updated_at": _iso(created + timedelta(hours=rng.randint(1, 30))),
                "notes": [{"at": _iso(created), "author": "Asistente de voz",
                           "text": "Ticket creado automáticamente tras la llamada."}],
                "history": [{"at": _iso(created), "event": "Creado",
                             "by": "Asistente de voz"}],
                "demo": True,
            })
        self.tickets.sort(key=lambda t: t["created_at"], reverse=True)

        for title, category, dept, status, content in _KB_DOCUMENTS:
            self.kb_documents.append({
                "id": self.next_id("kb", "KB"),
                "title": title, "category": category, "department": dept,
                "status": status,  # active | inactive | pending
                "source_type": "upload", "source_url": None,
                "format": "txt", "version": 1,
                "content": content,
                "chunks": max(1, len(content) // 800 + 1),
                "updated_at": _iso(now - timedelta(days=rng.randint(1, 20))),
                "indexed_at": _iso(now - timedelta(days=rng.randint(0, 5)))
                              if status == "active" else None,
                "created_by": None,
                "approved_by": None,
                "demo": True,
            })
        self.kb_version += 1
