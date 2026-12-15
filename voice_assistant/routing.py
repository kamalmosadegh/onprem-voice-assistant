"""Department routing, escalation, business hours, call outcomes, sessions.

Spec coverage (SPEC-CHECKLIST.md): M4 §10.1-10.3 (department routing,
transfers to extensions, human escalation, configurable rules, business
hours / out-of-hours, staff-unavailable and capacity fallbacks,
disconnected-call handling, outcome logging), M2 §8.1-8.4 (purpose and
department identification, human-intervention recognition, structured
classification), §1.4/§5.4 capacity target of 5 simultaneous calls, and
§8/13.3 privacy: outcome logs store structured fields plus a short
Spanish summary only -- there is deliberately **no transcript column**.

Primary language is Spanish (Spain); English is the fallback (§1.5/§5).
Stdlib only, zero budget, no network, no secrets.

All datetimes are naive local wall-clock times (the business's timezone);
timezone-aware inputs are accepted and their wall-clock time is used.
"""

from __future__ import annotations

import sqlite3
import re
import threading
import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from enum import Enum
from pathlib import Path
from typing import Callable, Iterable, Optional, Union

from voice_assistant.telephony import CallSession, CallState, ConsoleAdapter

__all__ = [
    "BusinessHours",
    "default_business_hours",
    "PROMPTS",
    "get_prompt",
    "DepartmentRoute",
    "RoutingAction",
    "RoutingDecision",
    "Router",
    "default_router",
    "normalize_text",
    "CallOutcome",
    "CallOutcomeLogger",
    "handle_disconnect",
    "CapacityError",
    "ManagedSession",
    "SessionManager",
    "RoutingError",
]


class RoutingError(Exception):
    """Base class for routing errors."""


class CapacityError(RoutingError):
    """All simultaneous-session slots are in use (spec target: 5)."""


def _naive(dt: datetime) -> datetime:
    """Wall-clock naive datetime; aware inputs keep their local time."""
    return dt.replace(tzinfo=None) if dt.tzinfo is not None else dt


def normalize_text(text: str) -> str:
    """Lowercase + strip accents, so 'facturación' matches 'facturacion'."""
    decomposed = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


# --------------------------------------------------------------------------
# Business hours (§10.2)
# --------------------------------------------------------------------------

@dataclass
class BusinessHours:
    """Opening windows per weekday (Mon=0 .. Sun=6); split shifts allowed.

    Example (Spain-style split shift, Mon-Fri):
        BusinessHours({d: [(time(9), time(14)), (time(16), time(19))]
                       for d in range(5)})
    """

    windows: dict = field(default_factory=dict)  # weekday -> [(open, close)]
    holidays: set = field(default_factory=set)   # set[date], always closed

    def is_open(self, when: datetime) -> bool:
        when = _naive(when)
        if when.date() in self.holidays:
            return False
        return any(start <= when.time() < end
                   for start, end in self.windows.get(when.weekday(), []))

    def windows_for(self, day: date) -> list:
        if day in self.holidays:
            return []
        return list(self.windows.get(day.weekday(), []))

    def next_opening(self, when: datetime, search_days: int = 14) -> Optional[datetime]:
        """First opening moment at/after ``when`` (itself if already open)."""
        when = _naive(when)
        if self.is_open(when):
            return when
        for offset in range(search_days + 1):
            day = when.date() + timedelta(days=offset)
            for start, _end in sorted(self.windows_for(day)):
                candidate = datetime.combine(day, start)
                if candidate > when:
                    return candidate
        return None

    def describe(self, language: str = "es") -> str:
        days_es = ["lunes", "martes", "miércoles", "jueves", "viernes",
                   "sábado", "domingo"]
        days_en = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
                   "Saturday", "Sunday"]
        names = days_es if language == "es" else days_en
        parts = []
        for weekday in range(7):
            wins = self.windows.get(weekday)
            if wins:
                spans = ", ".join(f"{s:%H:%M}-{e:%H:%M}" for s, e in wins)
                parts.append(f"{names[weekday]} {spans}")
        return "; ".join(parts)


def default_business_hours() -> BusinessHours:
    """Mon-Fri 09:00-18:00. A demo default, meant to be reconfigured."""
    return BusinessHours({d: [(time(9, 0), time(18, 0))] for d in range(5)})


# --------------------------------------------------------------------------
# Spoken prompts: Spanish primary, English fallback (§1.5, §5, M5 Spanish UI)
# --------------------------------------------------------------------------

PROMPTS = {
    "greeting": {
        "es": "Hola, gracias por llamar. Soy el asistente virtual. "
              "¿En qué puedo ayudarle?",
        "en": "Hello, thank you for calling. I am the virtual assistant. "
              "How can I help you?",
    },
    "out_of_hours": {
        "es": "Gracias por llamar. En este momento estamos fuera del "
              "horario de atención. Puedo tomar nota de su mensaje y le "
              "llamaremos en el próximo horario laboral, o puede dejar "
              "una cita si lo prefiere.",
        "en": "Thank you for calling. We are currently outside business "
              "hours. I can take a message and we will call you back in "
              "the next working period, or book an appointment if you prefer.",
    },
    "escalation": {
        "es": "Entendido. Le paso con una persona de nuestro equipo. "
              "Un momento, por favor.",
        "en": "Understood. I will transfer you to a member of our team. "
              "One moment, please.",
    },
    "transfer": {
        "es": "Le transfiero con {department}. Un momento, por favor.",
        "en": "Transferring you to {department}. One moment, please.",
    },
    "staff_unavailable": {
        "es": "En este momento no hay nadie disponible en {department}. "
              "Puedo tomar nota y le llamarán lo antes posible, o "
              "concertar una cita.",
        "en": "Nobody is available in {department} right now. I can take "
              "a message and they will call you back as soon as possible, "
              "or book an appointment.",
    },
    "capacity": {
        "es": "Todas nuestras líneas están ocupadas en este momento. "
              "Si me deja su número, le llamaremos en cuanto quede una "
              "línea libre. Gracias por su paciencia.",
        "en": "All our lines are busy right now. If you leave your "
              "number, we will call you back as soon as a line is free. "
              "Thank you for your patience.",
    },
    "clarify_department": {
        "es": "Para pasarle con el departamento adecuado, ¿podría "
              "decirme si su consulta es de ventas, soporte técnico, "
              "facturación o recepción?",
        "en": "So I can route you correctly, could you tell me whether "
              "your enquiry is about sales, technical support, billing, "
              "or reception?",
    },
    "callback_offer": {
        "es": "¿Quiere que le llamemos nosotros? Solo necesito su nombre "
              "y un número de teléfono.",
        "en": "Would you like us to call you back? I just need your name "
              "and a phone number.",
    },
    "goodbye": {
        "es": "Gracias por su llamada. Que tenga un buen día.",
        "en": "Thank you for your call. Have a good day.",
    },
}


def get_prompt(key: str, language: str = "es", **fmt) -> str:
    """Prompt in ``language``; Spanish is primary, English the fallback.

    Fallback chain: requested language -> Spanish -> English. Unknown
    languages therefore get Spanish, never an empty string or a KeyError
    mid-call.
    """
    entry = PROMPTS[key]
    text = entry.get(language) or entry.get("es") or entry["en"]
    return text.format(**fmt) if fmt else text


# --------------------------------------------------------------------------
# Department routing rules (§10.1, §10.2)
# --------------------------------------------------------------------------

@dataclass
class DepartmentRoute:
    """One routable department: extension, keywords, live availability."""

    department: str                       # slug, e.g. "soporte"
    display_name: str                     # spoken name, e.g. "soporte técnico"
    extension: str = ""                   # e.g. "102"
    keywords: tuple = ()                  # Spanish + English trigger words
    staff_available: bool = True
    fallback_department: str = ""         # slug to try when unavailable
    priority: int = 0                     # higher wins keyword ties


class RoutingAction(str, Enum):
    ANSWER = "answer"                        # assistant handles it in-department
    TRANSFER = "transfer"                    # transfer to department extension
    ESCALATE_HUMAN = "escalate_human"        # human intervention recognised
    OUT_OF_HOURS = "out_of_hours"            # closed: message/callback/appointment
    STAFF_UNAVAILABLE = "staff_unavailable"  # fallback: message/callback/alt dept
    CAPACITY = "capacity"                    # all lines busy: callback offer
    CLARIFY = "clarify"                      # department not identified yet


@dataclass
class RoutingDecision:
    action: RoutingAction
    reason: str
    department: str = ""
    extension: str = ""
    prompt_key: str = "greeting"
    language: str = "es"
    priority: str = "normal"       # low | normal | high | urgent
    callback_needed: bool = False
    next_opening: Optional[datetime] = None

    @property
    def prompt(self) -> str:
        return get_prompt(self.prompt_key, self.language,
                          department=self.department or "recepción")


# Escalation triggers (§8.2 human-intervention recognition, §8.4 urgency).
_HUMAN_KEYWORDS = (
    "humano", "una persona", "persona real", "agente", "operador",
    "hablar con alguien", "atencion al cliente", "human", "real person",
    "agent", "operator", "speak to someone",
)
_URGENT_KEYWORDS = (
    "urgente", "emergencia", "queja", "reclamacion", "denuncia",
    "abogado", "urgent", "emergency", "complaint", "lawyer",
)


_NEGATIONS = ("no", "not", "never", "nunca", "jamas", "sin")


def _keyword_hit(haystack: str, keyword: str) -> bool:
    """Word-boundary keyword match (plurals allowed), negation-aware.

    Plain substring matching escalated «humanidad» (contains "human")
    and «no es urgente» / «no quiero hablar con un humano». A hit is
    ignored when a negation appears earlier in the same clause.
    """
    pattern = r"\b" + re.escape(normalize_text(keyword)) + r"(?:e?s)?\b"
    for match in re.finditer(pattern, haystack):
        clause_start = max(haystack.rfind(sep, 0, match.start())
                           for sep in ",.;:!?") + 1
        before = haystack[clause_start:match.start()]
        if any(re.search(r"\b" + neg + r"\b", before)
               for neg in _NEGATIONS):
            continue
        return True
    return False


class Router:
    """Configurable routing rules engine. Pure decisions, no I/O.

    Decision order (first match wins):
    1. capacity (active_calls >= max_concurrent) -> callback offer
    2. out of hours -> message/callback/appointment (urgency still flagged)
    3. escalation triggers: explicit human request, urgent/complaint
       keywords, low STT/intent confidence, repeated failures
    4. department identified (explicit or keyword match):
       staff available -> transfer to extension (or answer in-department
       when ``transfer=False``); staff unavailable -> fallback department
       if configured and staffed, else message/callback
    5. department unknown -> clarify question
    """

    def __init__(self, routes: Iterable[DepartmentRoute] = (),
                 business_hours: Optional[BusinessHours] = None,
                 max_concurrent: int = 5,
                 low_confidence_threshold: float = 0.5,
                 max_failed_attempts: int = 2,
                 default_language: str = "es"):
        self.routes = {r.department: r for r in routes}
        self.business_hours = business_hours or default_business_hours()
        self.max_concurrent = max_concurrent
        self.low_confidence_threshold = low_confidence_threshold
        self.max_failed_attempts = max_failed_attempts
        self.default_language = default_language

    # -- identification -----------------------------------------------------

    def detect_department(self, text: str) -> Optional[DepartmentRoute]:
        """Best keyword match (accent-insensitive); None if no signal."""
        haystack = normalize_text(text)
        best, best_score = None, 0
        for route in self.routes.values():
            score = sum(1 for kw in route.keywords
                        if _keyword_hit(haystack, kw))
            ranked = score * 100 + route.priority
            if score and ranked > best_score:
                best, best_score = route, ranked
        return best

    def escalation_reason(self, text: str = "", confidence: Optional[float] = None,
                          failed_attempts: int = 0) -> Optional[str]:
        """Why this call needs a human, or None (§8.2/§8.4)."""
        haystack = normalize_text(text)
        if any(_keyword_hit(haystack, kw) for kw in _HUMAN_KEYWORDS):
            return "caller asked for a human"
        if any(_keyword_hit(haystack, kw) for kw in _URGENT_KEYWORDS):
            return "urgent or complaint keywords"
        if confidence is not None and confidence < self.low_confidence_threshold:
            return f"low confidence ({confidence:.2f})"
        if failed_attempts >= self.max_failed_attempts:
            return f"{failed_attempts} failed attempts"
        return None

    # -- decision -----------------------------------------------------------

    def route(self, text: str = "", department: str = "",
              when: Optional[datetime] = None, active_calls: int = 0,
              confidence: Optional[float] = None, failed_attempts: int = 0,
              language: Optional[str] = None,
              transfer: bool = True) -> RoutingDecision:
        lang = language or self.default_language
        when = _naive(when) if when else datetime.now()
        urgent = any(_keyword_hit(normalize_text(text), kw)
                     for kw in _URGENT_KEYWORDS)
        priority = "urgent" if urgent else "normal"

        if active_calls >= self.max_concurrent:
            return RoutingDecision(
                RoutingAction.CAPACITY, reason="all lines busy",
                prompt_key="capacity", language=lang, priority=priority,
                callback_needed=True)

        if not self.business_hours.is_open(when):
            return RoutingDecision(
                RoutingAction.OUT_OF_HOURS, reason="outside business hours",
                prompt_key="out_of_hours", language=lang, priority=priority,
                callback_needed=True,
                next_opening=self.business_hours.next_opening(when))

        reason = self.escalation_reason(text, confidence, failed_attempts)
        if reason:
            route = self.routes.get(department) or self.detect_department(text)
            if route is not None and not route.staff_available:
                fallback = self.routes.get(route.fallback_department)
                if fallback is not None and fallback.staff_available:
                    route = fallback
                else:
                    # No prometer una persona que no está: mensaje/cita.
                    return RoutingDecision(
                        RoutingAction.STAFF_UNAVAILABLE,
                        reason=f"{reason}; no staff available in "
                               f"{route.department}",
                        department=route.display_name,
                        prompt_key="staff_unavailable", language=lang,
                        priority="high" if priority == "normal" else priority,
                        callback_needed=True)
            return RoutingDecision(
                RoutingAction.ESCALATE_HUMAN, reason=reason,
                department=route.department if route else "",
                extension=route.extension if route else "",
                prompt_key="escalation", language=lang,
                priority="high" if priority == "normal" else priority)

        route = self.routes.get(department) or self.detect_department(text)
        if route is None:
            return RoutingDecision(
                RoutingAction.CLARIFY, reason="department not identified",
                prompt_key="clarify_department", language=lang,
                priority=priority)

        if not route.staff_available:
            fallback = self.routes.get(route.fallback_department)
            if fallback is not None and fallback.staff_available:
                return RoutingDecision(
                    RoutingAction.TRANSFER,
                    reason=f"{route.department} unavailable; fallback department",
                    department=fallback.display_name,
                    extension=fallback.extension, prompt_key="transfer",
                    language=lang, priority=priority)
            return RoutingDecision(
                RoutingAction.STAFF_UNAVAILABLE,
                reason=f"no staff available in {route.department}",
                department=route.display_name, prompt_key="staff_unavailable",
                language=lang, priority=priority, callback_needed=True)

        if transfer and route.extension:
            return RoutingDecision(
                RoutingAction.TRANSFER, reason="department identified",
                department=route.display_name, extension=route.extension,
                prompt_key="transfer", language=lang, priority=priority)
        return RoutingDecision(
            RoutingAction.ANSWER, reason="department identified",
            department=route.department, extension=route.extension,
            prompt_key="greeting", language=lang, priority=priority)


def default_router(business_hours: Optional[BusinessHours] = None) -> Router:
    """Demo departments (Spanish names, extensions 100-103). Reconfigure
    per client; nothing here is a real company."""
    return Router(
        routes=[
            DepartmentRoute("recepcion", "recepción", "100",
                            keywords=("recepcion", "informacion general",
                                      "reception", "general information")),
            DepartmentRoute("ventas", "ventas", "101",
                            keywords=("ventas", "comprar", "precio",
                                      "presupuesto", "sales", "buy", "price",
                                      "quote")),
            DepartmentRoute("soporte", "soporte técnico", "102",
                            keywords=("soporte", "tecnico", "averia",
                                      "no funciona", "error", "support",
                                      "technical", "broken")),
            DepartmentRoute("facturacion", "facturación", "103",
                            keywords=("factura", "facturacion", "pago",
                                      "cobro", "invoice", "billing",
                                      "payment")),
        ],
        business_hours=business_hours,
    )


# --------------------------------------------------------------------------
# Call outcome logging (§10.3, §8/13.3: structured data + summary only)
# --------------------------------------------------------------------------

@dataclass
class CallOutcome:
    call_id: str
    outcome: str                     # resolved|transferred|escalated|message_taken|
                                     # appointment_booked|missed|disconnected|abandoned
    started_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None
    caller_number: str = ""
    language: str = "es"
    department: str = ""
    category: str = ""
    priority: str = "normal"
    transferred_to: str = ""
    appointment_id: Optional[int] = None
    summary_es: str = ""             # short Spanish summary, never a transcript
    callback_needed: bool = False
    disconnect_reason: str = ""

    @property
    def duration_s(self) -> Optional[float]:
        if self.started_at and self.ended_at:
            return (_naive(self.ended_at) - _naive(self.started_at)).total_seconds()
        return None


class CallOutcomeLogger:
    """SQLite outcome log. No recording/transcript column exists (§13.3).

    Summaries are truncated to ``max_summary_chars`` so a full transcript
    cannot be stored by accident. ``purge_older_than`` implements the
    configurable-retention requirement (§13.2) at this layer.
    """

    MAX_SUMMARY_CHARS = 280

    def __init__(self, db_path: Union[str, Path] = ":memory:"):
        self.db_path = str(db_path)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock, self._conn:
            self._conn.execute("""
                CREATE TABLE IF NOT EXISTS call_outcomes (
                    call_id TEXT PRIMARY KEY,
                    started_at TEXT, ended_at TEXT, duration_s REAL,
                    caller_number TEXT, language TEXT, department TEXT,
                    category TEXT, priority TEXT, outcome TEXT,
                    transferred_to TEXT, appointment_id INTEGER,
                    summary_es TEXT, callback_needed INTEGER,
                    disconnect_reason TEXT
                )""")

    def log(self, outcome: CallOutcome) -> CallOutcome:
        summary = (outcome.summary_es or "")[: self.MAX_SUMMARY_CHARS]
        with self._lock, self._conn:
            self._conn.execute(
                """INSERT OR REPLACE INTO call_outcomes VALUES
                   (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (outcome.call_id,
                 _naive(outcome.started_at).isoformat() if outcome.started_at else None,
                 _naive(outcome.ended_at).isoformat() if outcome.ended_at else None,
                 outcome.duration_s, outcome.caller_number, outcome.language,
                 outcome.department, outcome.category, outcome.priority,
                 outcome.outcome, outcome.transferred_to,
                 outcome.appointment_id, summary,
                 int(outcome.callback_needed), outcome.disconnect_reason))
        outcome.summary_es = summary
        return outcome

    def get(self, call_id: str) -> Optional[dict]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM call_outcomes WHERE call_id=?",
                (call_id,)).fetchone()
        return dict(row) if row else None

    def list_outcomes(self, department: str = "", outcome: str = "",
                      limit: int = 100) -> list:
        query, params = "SELECT * FROM call_outcomes WHERE 1=1", []
        if department:
            query += " AND department=?"; params.append(department)
        if outcome:
            query += " AND outcome=?"; params.append(outcome)
        query += " ORDER BY COALESCE(ended_at, started_at) DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    def columns(self) -> list:
        with self._lock:
            rows = self._conn.execute(
                "PRAGMA table_info(call_outcomes)").fetchall()
        return [r["name"] for r in rows]

    def purge_older_than(self, days: int, now: Optional[datetime] = None) -> int:
        """Configurable retention: delete outcomes older than ``days``."""
        cutoff = (_naive(now) if now else datetime.now()) - timedelta(days=days)
        with self._lock, self._conn:
            cur = self._conn.execute(
                "DELETE FROM call_outcomes WHERE COALESCE(ended_at, started_at) < ?",
                (cutoff.isoformat(),))
        return cur.rowcount

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def handle_disconnect(session: CallSession, logger: Optional[CallOutcomeLogger] = None,
                      reason: str = "caller disconnected",
                      appointment_pending: bool = False,
                      department: str = "", summary_es: str = "") -> CallOutcome:
    """Disconnected-call handling (§10.3).

    Ends the session state machine, records a structured ``disconnected``
    outcome (summary only), and flags a callback when something was left
    unfinished -- e.g. an appointment whose confirmation never completed.
    Nothing is spoken: the caller is gone.
    """
    if session.state != CallState.ENDED:
        session.transition(CallState.ENDED)
    session.log_turn("system", "event", text=f"disconnected: {reason}")
    started = (datetime.fromisoformat(session.started_at)
               if session.started_at else None)
    outcome = CallOutcome(
        call_id=session.session_id, outcome="disconnected",
        started_at=started, ended_at=datetime.now(),
        caller_number=session.caller, department=department,
        summary_es=summary_es or "Llamada desconectada antes de finalizar.",
        callback_needed=appointment_pending, disconnect_reason=reason)
    if logger is not None:
        logger.log(outcome)
    return outcome


# --------------------------------------------------------------------------
# Concurrency: up to 5 simultaneous sessions (§1.4, §5.4, §8.3)
# --------------------------------------------------------------------------

@dataclass
class ManagedSession:
    session_id: str
    adapter: ConsoleAdapter
    created_at: datetime = field(default_factory=datetime.now)


class SessionManager:
    """Thread-safe manager for simultaneous console sessions.

    Each session owns its own ``ConsoleAdapter`` (hence its own
    ``CallSession``, turn log and pipeline callback state), so concurrent
    callers cannot see or corrupt each other's context. Creating a
    session beyond ``max_sessions`` (spec target 5) raises
    :class:`CapacityError` -- the router turns that into the spoken
    capacity/callback prompt instead of silently dropping the call.
    """

    def __init__(self, max_sessions: int = 5):
        self.max_sessions = max_sessions
        self._lock = threading.Lock()
        self._sessions: dict = {}

    @property
    def active_count(self) -> int:
        with self._lock:
            return len(self._sessions)

    def create_console_session(self, on_text: Callable,
                               output_fn: Callable = lambda _t: None
                               ) -> ManagedSession:
        with self._lock:
            if len(self._sessions) >= self.max_sessions:
                raise CapacityError(
                    f"all {self.max_sessions} session slots are busy; "
                    "offer a callback (see Router capacity fallback)")
            adapter = ConsoleAdapter(on_text=on_text, output_fn=output_fn)
            managed = ManagedSession(session_id=uuid.uuid4().hex[:12],
                                     adapter=adapter)
            self._sessions[managed.session_id] = managed
            return managed

    def get(self, session_id: str) -> ManagedSession:
        with self._lock:
            try:
                return self._sessions[session_id]
            except KeyError:
                raise RoutingError(f"unknown session {session_id!r}") from None

    def handle_text(self, session_id: str, text: str) -> Optional[str]:
        """Run one turn on one session; safe to call from many threads."""
        return self.get(session_id).adapter.handle_text(text)

    def close_session(self, session_id: str) -> None:
        with self._lock:
            managed = self._sessions.pop(session_id, None)
        if managed is not None:
            managed.adapter.stop()

    def close_all(self) -> None:
        with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
        for managed in sessions:
            managed.adapter.stop()
