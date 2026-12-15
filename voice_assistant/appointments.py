"""Appointments: SQLite-backed booking by department (spec M4 §10.4).

Real local implementation: departments, availability by department,
book / modify / cancel, duplicate prevention, configurable duration,
business-hours enforcement, confirmation + reminder status fields.

CalDAV (§10.4 "CalDAV/API") is a documented stub: the client's calendar
server is not visible in the posting and is provided in discovery, so
``CalDavSync`` refuses explicitly instead of faking a sync. Generating
an iCalendar (``.ics``) VEVENT for an appointment *is* implemented with
the stdlib, so a calendar hand-off works today without any server.

Stdlib only, zero budget, no network, no secrets. All datetimes are
naive local wall-clock times (the business's timezone); timezone-aware
inputs are accepted and their wall-clock time is used. Synthetic data
only in tests (§13.3).
"""

from __future__ import annotations

import os
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Mapping, Optional, Union

from voice_assistant.routing import BusinessHours, default_business_hours

__all__ = [
    "AppointmentError",
    "DepartmentNotFoundError",
    "AppointmentNotFoundError",
    "SlotUnavailableError",
    "OutsideBusinessHoursError",
    "InvalidAppointmentError",
    "CalDavNotConfiguredError",
    "Department",
    "Appointment",
    "Slot",
    "AppointmentStore",
    "CalDavConfig",
    "CalDavSync",
    "to_icalendar",
]

# Statuses (dashboard §11.4 shows status + confirmation/reminder status).
APPOINTMENT_STATUSES = ("booked", "cancelled", "completed", "no_show")
CONFIRMATION_STATUSES = ("pending", "sent", "confirmed", "failed")
REMINDER_STATUSES = ("pending", "sent", "failed", "not_scheduled")


class AppointmentError(Exception):
    """Base class for appointment errors."""


class DepartmentNotFoundError(AppointmentError):
    pass


class AppointmentNotFoundError(AppointmentError):
    pass


class SlotUnavailableError(AppointmentError):
    """Duplicate booking, or the slot is already at capacity."""


class OutsideBusinessHoursError(AppointmentError):
    pass


class InvalidAppointmentError(AppointmentError):
    """Missing/invalid fields (name, phone, past time, bad duration...)."""


class CalDavNotConfiguredError(AppointmentError):
    """CalDAV sync attempted without client calendar config. No network."""


def _naive(dt: datetime) -> datetime:
    return dt.replace(tzinfo=None) if dt.tzinfo is not None else dt


@dataclass
class Department:
    slug: str                                  # e.g. "soporte"
    display_name: str                          # e.g. "soporte técnico"
    extension: str = ""
    default_duration_minutes: int = 30
    capacity: int = 1        # parallel appointments allowed in one slot
    active: bool = True


@dataclass
class Appointment:
    id: int
    department: str
    caller_name: str
    caller_phone: str
    starts_at: datetime
    ends_at: datetime
    duration_minutes: int
    status: str = "booked"
    confirmation_status: str = "pending"
    reminder_status: str = "pending"
    summary: str = ""        # short structured note, never a transcript (§13.3)
    source: str = "voice"
    created_at: str = ""
    updated_at: str = ""


@dataclass
class Slot:
    starts_at: datetime
    ends_at: datetime
    booked: int
    capacity: int

    @property
    def available(self) -> bool:
        return self.booked < self.capacity


class AppointmentStore:
    """SQLite appointment book. Thread-safe; safe for 5 concurrent calls.

    Duplicate prevention is two-layered: a partial unique index on
    (department, caller_phone, starts_at) for live bookings, plus an
    overlap/capacity check inside a ``BEGIN IMMEDIATE`` transaction so
    two simultaneous calls cannot both take the last place in a slot.
    """

    def __init__(self, db_path: Union[str, Path] = ":memory:",
                 business_hours: Optional[BusinessHours] = None,
                 min_lead_minutes: int = 0):
        self.db_path = str(db_path)
        self.business_hours = business_hours or default_business_hours()
        self.min_lead_minutes = min_lead_minutes
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False,
                                     isolation_level=None)  # explicit txns
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            if self.db_path != ":memory:":
                self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript("""
                CREATE TABLE IF NOT EXISTS departments (
                    slug TEXT PRIMARY KEY, display_name TEXT NOT NULL,
                    extension TEXT DEFAULT '',
                    default_duration_minutes INTEGER DEFAULT 30,
                    capacity INTEGER DEFAULT 1, active INTEGER DEFAULT 1);
                CREATE TABLE IF NOT EXISTS appointments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    department TEXT NOT NULL REFERENCES departments(slug),
                    caller_name TEXT NOT NULL, caller_phone TEXT NOT NULL,
                    starts_at TEXT NOT NULL, ends_at TEXT NOT NULL,
                    duration_minutes INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'booked',
                    confirmation_status TEXT NOT NULL DEFAULT 'pending',
                    reminder_status TEXT NOT NULL DEFAULT 'pending',
                    summary TEXT DEFAULT '', source TEXT DEFAULT 'voice',
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE UNIQUE INDEX IF NOT EXISTS uq_live_duplicate
                    ON appointments(department, caller_phone, starts_at)
                    WHERE status = 'booked';
                CREATE INDEX IF NOT EXISTS ix_appt_dept_start
                    ON appointments(department, starts_at);
            """)

    # -- departments --------------------------------------------------------

    def add_department(self, department: Department) -> Department:
        if department.default_duration_minutes <= 0 or department.capacity < 1:
            raise InvalidAppointmentError(
                "duration must be > 0 and capacity >= 1")
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO departments VALUES (?,?,?,?,?,?)",
                (department.slug, department.display_name,
                 department.extension, department.default_duration_minutes,
                 department.capacity, int(department.active)))
        return department

    def seed_default_departments(self) -> list:
        """Demo departments matching routing.default_router (100-103)."""
        defaults = [
            Department("recepcion", "recepción", "100", 30),
            Department("ventas", "ventas", "101", 30),
            Department("soporte", "soporte técnico", "102", 45),
            Department("facturacion", "facturación", "103", 30),
        ]
        return [self.add_department(d) for d in defaults]

    def get_department(self, slug: str) -> Department:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM departments WHERE slug=?", (slug,)).fetchone()
        if row is None:
            raise DepartmentNotFoundError(f"unknown department {slug!r}")
        return Department(row["slug"], row["display_name"], row["extension"],
                          row["default_duration_minutes"], row["capacity"],
                          bool(row["active"]))

    def list_departments(self, active_only: bool = True) -> list:
        query = "SELECT slug FROM departments"
        if active_only:
            query += " WHERE active=1"
        with self._lock:
            slugs = [r["slug"] for r in self._conn.execute(query + " ORDER BY slug")]
        return [self.get_department(s) for s in slugs]

    # -- availability ---------------------------------------------------------

    def _overlap_count(self, department: str, start: datetime, end: datetime,
                       exclude_id: Optional[int] = None) -> int:
        query = ("SELECT COUNT(*) AS n FROM appointments WHERE department=? "
                 "AND status='booked' AND starts_at < ? AND ends_at > ?")
        params = [department, end.isoformat(), start.isoformat()]
        if exclude_id is not None:
            query += " AND id != ?"; params.append(exclude_id)
        return self._conn.execute(query, params).fetchone()["n"]

    def is_available(self, department: str, starts_at: datetime,
                     duration_minutes: Optional[int] = None) -> bool:
        dept = self.get_department(department)
        start = _naive(starts_at)
        duration = (dept.default_duration_minutes if duration_minutes is None
                    else duration_minutes)
        end = start + timedelta(minutes=duration)
        if duration <= 0 or not dept.active or not self._within_hours(start, end):
            return False
        with self._lock:
            return self._overlap_count(department, start, end) < dept.capacity

    def availability(self, department: str, day: Union[date, datetime],
                     duration_minutes: Optional[int] = None) -> list:
        """Bookable slots for one day, stepped by the appointment duration."""
        dept = self.get_department(department)
        day = day.date() if isinstance(day, datetime) else day
        duration = (dept.default_duration_minutes if duration_minutes is None
                    else duration_minutes)
        if duration <= 0:
            raise InvalidAppointmentError("duration must be positive")
        slots = []
        for open_t, close_t in self.business_hours.windows_for(day):
            cursor = datetime.combine(day, open_t)
            close = datetime.combine(day, close_t)
            while cursor + timedelta(minutes=duration) <= close:
                end = cursor + timedelta(minutes=duration)
                with self._lock:
                    booked = self._overlap_count(department, cursor, end)
                slots.append(Slot(cursor, end, booked, dept.capacity))
                cursor = end
        return slots

    def _within_hours(self, start: datetime, end: datetime) -> bool:
        # Whole appointment inside one opening window (not across a
        # split-shift gap, not past closing).
        return any(datetime.combine(start.date(), o) <= start
                   and end <= datetime.combine(start.date(), c)
                   for o, c in self.business_hours.windows_for(start.date()))

    # -- book / modify / cancel ----------------------------------------------

    def _validate(self, dept: Department, name: str, phone: str,
                  start: datetime, duration: int,
                  now: Optional[datetime]) -> datetime:
        if not dept.active:
            raise InvalidAppointmentError(f"department {dept.slug!r} is inactive")
        if not (name or "").strip() or not (phone or "").strip():
            raise InvalidAppointmentError("caller name and phone are required")
        if duration <= 0:
            raise InvalidAppointmentError("duration must be positive")
        end = start + timedelta(minutes=duration)
        if not self._within_hours(start, end):
            raise OutsideBusinessHoursError(
                f"{start:%Y-%m-%d %H:%M}-{end:%H:%M} is outside business "
                f"hours ({self.business_hours.describe('es')})")
        reference = _naive(now) if now else datetime.now()
        if start < reference + timedelta(minutes=self.min_lead_minutes):
            raise InvalidAppointmentError(
                f"appointment start {start.isoformat()} is in the past "
                f"(or inside the {self.min_lead_minutes}-minute lead time)")
        return end

    def book(self, department: str, caller_name: str, caller_phone: str,
             starts_at: datetime, duration_minutes: Optional[int] = None,
             summary: str = "", source: str = "voice",
             now: Optional[datetime] = None) -> Appointment:
        dept = self.get_department(department)
        start = _naive(starts_at)
        duration = (dept.default_duration_minutes if duration_minutes is None
                    else duration_minutes)
        end = self._validate(dept, caller_name, caller_phone, start,
                             duration, now)
        stamp = datetime.now().isoformat(timespec="seconds")
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                duplicate = self._conn.execute(
                    "SELECT id FROM appointments WHERE department=? AND "
                    "caller_phone=? AND starts_at=? AND status='booked'",
                    (department, caller_phone, start.isoformat())).fetchone()
                if duplicate:
                    raise SlotUnavailableError(
                        f"duplicate: {caller_phone} already has a "
                        f"{department} appointment at {start.isoformat()}")
                if self._overlap_count(department, start, end) >= dept.capacity:
                    raise SlotUnavailableError(
                        f"no capacity left in {department} at "
                        f"{start.isoformat()} (capacity {dept.capacity})")
                cur = self._conn.execute(
                    """INSERT INTO appointments (department, caller_name,
                       caller_phone, starts_at, ends_at, duration_minutes,
                       summary, source, created_at, updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (department, caller_name.strip(), caller_phone.strip(),
                     start.isoformat(), end.isoformat(), duration,
                     (summary or "")[:280], source, stamp, stamp))
                appt_id = cur.lastrowid
                self._conn.execute("COMMIT")
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
        return self.get(appt_id)

    def modify(self, appointment_id: int,
               new_starts_at: Optional[datetime] = None,
               new_department: Optional[str] = None,
               duration_minutes: Optional[int] = None,
               now: Optional[datetime] = None) -> Appointment:
        """Move an appointment; confirmation/reminder reset to pending."""
        current = self.get(appointment_id)
        if current.status != "booked":
            raise InvalidAppointmentError(
                f"cannot modify a {current.status} appointment")
        dept = self.get_department(new_department or current.department)
        start = _naive(new_starts_at) if new_starts_at else current.starts_at
        duration = (current.duration_minutes if duration_minutes is None
                    else duration_minutes)
        end = self._validate(dept, current.caller_name, current.caller_phone,
                             start, duration, now)
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                if self._overlap_count(dept.slug, start, end,
                                       exclude_id=appointment_id) >= dept.capacity:
                    raise SlotUnavailableError(
                        f"no capacity left in {dept.slug} at {start.isoformat()}")
                self._conn.execute(
                    """UPDATE appointments SET department=?, starts_at=?,
                       ends_at=?, duration_minutes=?,
                       confirmation_status='pending',
                       reminder_status='pending', updated_at=? WHERE id=?""",
                    (dept.slug, start.isoformat(), end.isoformat(), duration,
                     datetime.now().isoformat(timespec="seconds"),
                     appointment_id))
                self._conn.execute("COMMIT")
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
        return self.get(appointment_id)

    def cancel(self, appointment_id: int) -> Appointment:
        """Cancel (idempotent); the slot is freed for rebooking."""
        self.get(appointment_id)  # raises if missing
        with self._lock:
            self._conn.execute(
                "UPDATE appointments SET status='cancelled', updated_at=? "
                "WHERE id=? AND status='booked'",
                (datetime.now().isoformat(timespec="seconds"), appointment_id))
        return self.get(appointment_id)

    # -- queries / status fields ----------------------------------------------

    def get(self, appointment_id: int) -> Appointment:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM appointments WHERE id=?",
                (appointment_id,)).fetchone()
        if row is None:
            raise AppointmentNotFoundError(f"no appointment {appointment_id}")
        return Appointment(
            id=row["id"], department=row["department"],
            caller_name=row["caller_name"], caller_phone=row["caller_phone"],
            starts_at=datetime.fromisoformat(row["starts_at"]),
            ends_at=datetime.fromisoformat(row["ends_at"]),
            duration_minutes=row["duration_minutes"], status=row["status"],
            confirmation_status=row["confirmation_status"],
            reminder_status=row["reminder_status"], summary=row["summary"],
            source=row["source"], created_at=row["created_at"],
            updated_at=row["updated_at"])

    def list_appointments(self, department: str = "", status: str = "",
                          day: Optional[Union[date, datetime]] = None) -> list:
        query, params = "SELECT id FROM appointments WHERE 1=1", []
        if department:
            query += " AND department=?"; params.append(department)
        if status:
            query += " AND status=?"; params.append(status)
        if day is not None:
            day = day.date() if isinstance(day, datetime) else day
            query += " AND substr(starts_at,1,10)=?"; params.append(day.isoformat())
        query += " ORDER BY starts_at"
        with self._lock:
            ids = [r["id"] for r in self._conn.execute(query, params)]
        return [self.get(i) for i in ids]

    def set_confirmation_status(self, appointment_id: int, status: str) -> Appointment:
        return self._set_status(appointment_id, "confirmation_status",
                                status, CONFIRMATION_STATUSES)

    def set_reminder_status(self, appointment_id: int, status: str) -> Appointment:
        return self._set_status(appointment_id, "reminder_status",
                                status, REMINDER_STATUSES)

    def _set_status(self, appointment_id: int, column: str, status: str,
                    allowed: tuple) -> Appointment:
        if status not in allowed:
            raise InvalidAppointmentError(
                f"{column} must be one of {allowed}, got {status!r}")
        self.get(appointment_id)
        with self._lock:
            self._conn.execute(
                f"UPDATE appointments SET {column}=?, updated_at=? WHERE id=?",
                (status, datetime.now().isoformat(timespec="seconds"),
                 appointment_id))
        return self.get(appointment_id)

    def close(self) -> None:
        with self._lock:
            self._conn.close()


# --------------------------------------------------------------------------
# CalDAV stub (§10.4) + real iCalendar export
# --------------------------------------------------------------------------

@dataclass
class CalDavConfig:
    """Client calendar config from env only. Password never repr'd/logged."""

    url: str = ""
    username: str = ""
    password: str = field(default="", repr=False)
    calendar: str = ""

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "CalDavConfig":
        env = os.environ if env is None else env
        return cls(url=env.get("CALDAV_URL", "").strip(),
                   username=env.get("CALDAV_USERNAME", "").strip(),
                   password=env.get("CALDAV_PASSWORD", ""),
                   calendar=env.get("CALDAV_CALENDAR", "").strip())

    @property
    def missing_fields(self) -> list:
        return [name for name, value in
                (("CALDAV_URL", self.url), ("CALDAV_USERNAME", self.username),
                 ("CALDAV_PASSWORD", self.password)) if not value]

    @property
    def is_configured(self) -> bool:
        return not self.missing_fields

    def __repr__(self) -> str:
        return (f"CalDavConfig(url={self.url!r}, username={self.username!r}, "
                f"password={'<set>' if self.password else '<unset>'})")


class CalDavSync:
    """CalDAV two-way sync -- documented stub, never fakes a sync.

    The posting does not expose the client's calendar infrastructure
    (provided in discovery), and zero budget rules out paid calendar
    services. Real wiring, once the client provides a server:
    1. Free client library: ``caldav`` + ``icalendar`` (both open source),
       or plain WebDAV PUT/REPORT with ``httpx`` -- no cloud dependency.
    2. Map each appointment to a VEVENT with a stable UID
       (``appointment-{id}@voice-assistant``) and keep the server ETag
       locally for conflict detection.
    3. Push on book/modify, DELETE (or STATUS:CANCELLED) on cancel;
       pull with a sync-token REPORT and reconcile into AppointmentStore,
       local SQLite staying the source of truth for the voice flow.
    4. Credentials from env only (CALDAV_*), TLS required, sync failures
       logged and retried -- never blocking a live call.
    Until then: unconfigured -> CalDavNotConfiguredError (no network);
    configured -> NotImplementedError. ``to_icalendar()`` below already
    produces the exact VEVENT payload such a sync would PUT.
    """

    def __init__(self, config: Optional[CalDavConfig] = None,
                 env: Optional[Mapping[str, str]] = None):
        self.config = config if config is not None else CalDavConfig.from_env(env)

    def _require(self) -> None:
        if not self.config.is_configured:
            raise CalDavNotConfiguredError(
                "CalDAV is not configured; missing env vars: "
                + ", ".join(self.config.missing_fields)
                + ". No network attempt was made. The client's calendar "
                "server is provided in discovery (see CalDavSync docstring).")
        raise NotImplementedError(
            "CalDAV is configured but sync wiring is not implemented yet "
            "(see CalDavSync docstring). No sync was faked.")

    def push(self, appointment: Appointment) -> None:
        self._require()

    def pull(self) -> list:
        self._require()


def to_icalendar(appointment: Appointment, department_name: str = "") -> str:
    """RFC 5545 VEVENT for one appointment (stdlib only, floating local time)."""
    def esc(text: str) -> str:
        return (text.replace("\\", "\\\\").replace(";", "\\;")
                    .replace(",", "\\,").replace("\n", "\\n"))

    fmt = "%Y%m%dT%H%M%S"
    status = "CANCELLED" if appointment.status == "cancelled" else "CONFIRMED"
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0",
        "PRODID:-//voice-assistant//appointments//ES",
        "BEGIN:VEVENT",
        f"UID:appointment-{appointment.id}@voice-assistant",
        f"DTSTAMP:{datetime.now():{fmt}}",
        f"DTSTART:{appointment.starts_at:{fmt}}",
        f"DTEND:{appointment.ends_at:{fmt}}",
        f"SUMMARY:{esc('Cita ' + (department_name or appointment.department))}"
        f" - {esc(appointment.caller_name)}",
        f"DESCRIPTION:{esc(appointment.summary)}",
        f"STATUS:{status}",
        "END:VEVENT", "END:VCALENDAR",
    ]
    return "\r\n".join(lines) + "\r\n"
