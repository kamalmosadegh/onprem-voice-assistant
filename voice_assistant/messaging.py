"""Messaging outbox: confirmations, reminders, cancellations (M4 §10.5).

What is real here: a local SQLite outbox that queues confirmation /
reminder / cancellation / info messages, logs every delivery attempt,
and retries failures with exponential backoff. Spanish templates are
primary, English the fallback (§1.5).

What is deliberately *not* here: a real sending provider. The posting
does not expose the client's messaging API (provided in discovery) and
zero budget rules out paid SMS/WhatsApp services, so with no provider
configured, attempting to send raises :class:`NotConfiguredError`
explicitly and the message stays queued -- it is never marked sent and
never silently dropped. A provider is any object with
``send(message) -> provider_message_id`` (raising on failure); wiring a
client SMS/WhatsApp/email API later means implementing that one method,
with credentials from env only, never in code.

Stdlib only, no network, no secrets. Synthetic recipients in tests.
"""

from __future__ import annotations

import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from pathlib import Path
from typing import Callable, Optional, Union

__all__ = [
    "MessagingError",
    "NotConfiguredError",
    "MessageKind",
    "MessageStatus",
    "OutboxMessage",
    "MessageOutbox",
    "compute_backoff_seconds",
    "render_template",
]


class MessagingError(Exception):
    """Base class for messaging errors."""


class NotConfiguredError(MessagingError):
    """Sending attempted with no provider configured. Nothing was sent."""


class MessageKind(str, Enum):
    CONFIRMATION = "confirmation"
    REMINDER = "reminder"
    CANCELLATION = "cancellation"
    INFO = "info"          # links / general information (§10.5)


class MessageStatus(str, Enum):
    QUEUED = "queued"
    SENT = "sent"
    FAILED = "failed"      # retry scheduled (next_attempt_at set)
    DEAD_LETTER = "dead_letter"  # attempts exhausted, needs a human


# Spanish primary, English fallback. {link} is only ever filled with a
# link the caller actually provided -- never invented (§8.5).
_TEMPLATES = {
    MessageKind.CONFIRMATION: {
        "es": "Hola {name}, su cita con {department} está confirmada para "
              "el {when}. Si necesita cambiarla, llámenos. Gracias.",
        "en": "Hello {name}, your appointment with {department} is "
              "confirmed for {when}. If you need to change it, please "
              "call us. Thank you.",
    },
    MessageKind.REMINDER: {
        "es": "Hola {name}, le recordamos su cita con {department} el "
              "{when}. Si no puede asistir, llámenos para cambiarla.",
        "en": "Hello {name}, a reminder of your appointment with "
              "{department} on {when}. If you cannot attend, please call "
              "us to reschedule.",
    },
    MessageKind.CANCELLATION: {
        "es": "Hola {name}, su cita con {department} del {when} ha sido "
              "cancelada. Si desea una nueva cita, llámenos.",
        "en": "Hello {name}, your appointment with {department} on "
              "{when} has been cancelled. If you would like a new "
              "appointment, please call us.",
    },
    MessageKind.INFO: {
        "es": "Hola {name}, aquí tiene la información solicitada: {info}",
        "en": "Hello {name}, here is the information you requested: {info}",
    },
}


def render_template(kind: Union[MessageKind, str], language: str = "es",
                    **fields) -> str:
    entry = _TEMPLATES[MessageKind(kind)]
    text = entry.get(language) or entry.get("es") or entry["en"]
    return text.format(**fields)


def compute_backoff_seconds(attempt: int, base_seconds: float = 60.0,
                            cap_seconds: float = 3600.0) -> float:
    """Exponential backoff: base, 2*base, 4*base, ... capped (attempt>=1)."""
    if attempt < 1:
        raise ValueError("attempt numbering starts at 1")
    return min(base_seconds * (2 ** (attempt - 1)), cap_seconds)


@dataclass
class OutboxMessage:
    id: int
    kind: str
    recipient: str
    body: str
    language: str = "es"
    appointment_id: Optional[int] = None
    status: str = MessageStatus.QUEUED.value
    attempts: int = 0
    scheduled_at: Optional[datetime] = None
    next_attempt_at: Optional[datetime] = None
    provider_message_id: str = ""
    last_error: str = ""
    created_at: str = ""
    sent_at: Optional[datetime] = None


class MessageOutbox:
    """Local outbox + delivery log + retry-with-backoff worker logic.

    ``provider``: None (default) or an object with
    ``send(message: OutboxMessage) -> str`` returning the provider's
    message id and raising on failure. ``clock`` is injectable so retry
    timing is testable without sleeping.
    """

    def __init__(self, db_path: Union[str, Path] = ":memory:",
                 provider=None, max_attempts: int = 3,
                 base_backoff_seconds: float = 60.0,
                 clock: Callable[[], datetime] = datetime.now):
        self.db_path = str(db_path)
        self.provider = provider
        self.max_attempts = max_attempts
        self.base_backoff_seconds = base_backoff_seconds
        self.clock = clock
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock, self._conn:
            if self.db_path != ":memory:":
                self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript("""
                CREATE TABLE IF NOT EXISTS outbox (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL, recipient TEXT NOT NULL,
                    body TEXT NOT NULL, language TEXT DEFAULT 'es',
                    appointment_id INTEGER,
                    status TEXT NOT NULL DEFAULT 'queued',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    scheduled_at TEXT, next_attempt_at TEXT,
                    provider_message_id TEXT DEFAULT '',
                    last_error TEXT DEFAULT '',
                    idempotency_key TEXT UNIQUE,
                    created_at TEXT NOT NULL, sent_at TEXT);
                CREATE TABLE IF NOT EXISTS delivery_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    message_id INTEGER NOT NULL REFERENCES outbox(id),
                    attempted_at TEXT NOT NULL, result TEXT NOT NULL,
                    detail TEXT DEFAULT '', next_retry_at TEXT);
            """)

    # -- queueing (always works, provider or not) -----------------------------

    def enqueue(self, kind: Union[MessageKind, str], recipient: str,
                body: str, language: str = "es",
                appointment_id: Optional[int] = None,
                scheduled_at: Optional[datetime] = None,
                idempotency_key: str = "") -> OutboxMessage:
        if not (recipient or "").strip() or not (body or "").strip():
            raise MessagingError("recipient and body are required")
        kind = MessageKind(kind).value
        with self._lock, self._conn:
            if idempotency_key:
                existing = self._conn.execute(
                    "SELECT id FROM outbox WHERE idempotency_key=?",
                    (idempotency_key,)).fetchone()
                if existing:  # same logical message: queue once only
                    return self._get_locked(existing["id"])
            cur = self._conn.execute(
                """INSERT INTO outbox (kind, recipient, body, language,
                   appointment_id, scheduled_at, next_attempt_at,
                   idempotency_key, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (kind, recipient.strip(), body, language, appointment_id,
                 scheduled_at.isoformat() if scheduled_at else None,
                 scheduled_at.isoformat() if scheduled_at else None,
                 idempotency_key or None,
                 self.clock().isoformat(timespec="seconds")))
            return self._get_locked(cur.lastrowid)

    def queue_confirmation(self, recipient: str, name: str, department: str,
                           when: str, appointment_id: Optional[int] = None,
                           language: str = "es") -> OutboxMessage:
        return self._queue_templated(MessageKind.CONFIRMATION, recipient,
                                     name, department, when, appointment_id,
                                     language)

    def queue_reminder(self, recipient: str, name: str, department: str,
                       when: str, appointment_id: Optional[int] = None,
                       language: str = "es",
                       scheduled_at: Optional[datetime] = None) -> OutboxMessage:
        return self._queue_templated(MessageKind.REMINDER, recipient, name,
                                     department, when, appointment_id,
                                     language, scheduled_at)

    def queue_cancellation(self, recipient: str, name: str, department: str,
                           when: str, appointment_id: Optional[int] = None,
                           language: str = "es") -> OutboxMessage:
        return self._queue_templated(MessageKind.CANCELLATION, recipient,
                                     name, department, when, appointment_id,
                                     language)

    def _queue_templated(self, kind, recipient, name, department, when,
                         appointment_id, language, scheduled_at=None):
        body = render_template(kind, language, name=name,
                               department=department, when=when)
        key = (f"{kind.value}:{appointment_id}:{when}"
               if appointment_id is not None else "")
        return self.enqueue(kind, recipient, body, language=language,
                            appointment_id=appointment_id,
                            scheduled_at=scheduled_at, idempotency_key=key)

    # -- queries ----------------------------------------------------------------

    def _row_to_message(self, row) -> OutboxMessage:
        parse = lambda v: datetime.fromisoformat(v) if v else None  # noqa: E731
        return OutboxMessage(
            id=row["id"], kind=row["kind"], recipient=row["recipient"],
            body=row["body"], language=row["language"],
            appointment_id=row["appointment_id"], status=row["status"],
            attempts=row["attempts"], scheduled_at=parse(row["scheduled_at"]),
            next_attempt_at=parse(row["next_attempt_at"]),
            provider_message_id=row["provider_message_id"],
            last_error=row["last_error"], created_at=row["created_at"],
            sent_at=parse(row["sent_at"]))

    def _get_locked(self, message_id: int) -> OutboxMessage:
        row = self._conn.execute("SELECT * FROM outbox WHERE id=?",
                                 (message_id,)).fetchone()
        if row is None:
            raise MessagingError(f"no outbox message {message_id}")
        return self._row_to_message(row)

    def get(self, message_id: int) -> OutboxMessage:
        with self._lock:
            return self._get_locked(message_id)

    def list_messages(self, status: str = "", kind: str = "") -> list:
        query, params = "SELECT * FROM outbox WHERE 1=1", []
        if status:
            query += " AND status=?"; params.append(status)
        if kind:
            query += " AND kind=?"; params.append(kind)
        query += " ORDER BY id"
        with self._lock:
            return [self._row_to_message(r)
                    for r in self._conn.execute(query, params)]

    def delivery_log(self, message_id: Optional[int] = None) -> list:
        query, params = "SELECT * FROM delivery_log", []
        if message_id is not None:
            query += " WHERE message_id=?"; params.append(message_id)
        query += " ORDER BY id"
        with self._lock:
            return [dict(r) for r in self._conn.execute(query, params)]

    # -- sending (explicit refusal without a provider) --------------------------

    def _require_provider(self) -> None:
        if self.provider is None:
            raise NotConfiguredError(
                "no messaging provider is configured, so nothing was "
                "sent; the message stays queued in the local outbox. "
                "The client's messaging API is provided in discovery "
                "(spec §10.5); wire it as provider=... with credentials "
                "from env only.")

    def send_one(self, message_id: int,
                 now: Optional[datetime] = None) -> OutboxMessage:
        """Attempt delivery of one message now.

        No provider -> NotConfiguredError, message untouched (still
        queued, attempt logged as 'not_configured'). Provider failure ->
        attempts+1, status 'failed' with next_attempt_at = now + backoff,
        or 'dead_letter' once max_attempts is exhausted. The failure is
        recorded, not raised, so a worker loop can continue.
        """
        now = now or self.clock()
        message = self.get(message_id)
        if message.status in (MessageStatus.SENT.value,
                              MessageStatus.DEAD_LETTER.value):
            return message
        if self.provider is None:
            self._log_attempt(message_id, now, "not_configured",
                              "no provider configured")
            self._require_provider()  # raises NotConfiguredError
        try:
            provider_id = self.provider.send(message) or ""
        except Exception as exc:  # provider failure: schedule retry
            attempts = message.attempts + 1
            if attempts >= self.max_attempts:
                status, next_at = MessageStatus.DEAD_LETTER.value, None
            else:
                status = MessageStatus.FAILED.value
                next_at = now + timedelta(seconds=compute_backoff_seconds(
                    attempts, self.base_backoff_seconds))
            with self._lock, self._conn:
                self._conn.execute(
                    "UPDATE outbox SET status=?, attempts=?, last_error=?, "
                    "next_attempt_at=? WHERE id=?",
                    (status, attempts, str(exc)[:300],
                     next_at.isoformat() if next_at else None, message_id))
            self._log_attempt(message_id, now, status, str(exc)[:300], next_at)
            return self.get(message_id)
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE outbox SET status='sent', attempts=attempts+1, "
                "provider_message_id=?, sent_at=?, last_error='' WHERE id=?",
                (str(provider_id), now.isoformat(timespec="seconds"),
                 message_id))
        self._log_attempt(message_id, now, "sent", str(provider_id))
        return self.get(message_id)

    def process_due(self, now: Optional[datetime] = None,
                    limit: int = 50) -> list:
        """Send every due queued/failed message. Raises NotConfiguredError
        (sending nothing) when no provider is configured."""
        self._require_provider()
        now = now or self.clock()
        with self._lock:
            rows = self._conn.execute(
                "SELECT id FROM outbox WHERE status IN ('queued','failed') "
                "AND (next_attempt_at IS NULL OR next_attempt_at <= ?) "
                "ORDER BY id LIMIT ?", (now.isoformat(), limit)).fetchall()
        return [self.send_one(r["id"], now=now) for r in rows]

    def _log_attempt(self, message_id: int, when: datetime, result: str,
                     detail: str = "",
                     next_retry_at: Optional[datetime] = None) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO delivery_log (message_id, attempted_at, result,"
                " detail, next_retry_at) VALUES (?,?,?,?,?)",
                (message_id, when.isoformat(timespec="seconds"), result,
                 detail, next_retry_at.isoformat() if next_retry_at else None))

    def close(self) -> None:
        with self._lock:
            self._conn.close()
