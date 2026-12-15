"""Spec-gap tests: appointments, routing, messaging, concurrency, Spanish.

Covers SPEC-CHECKLIST M4 §10.1-10.5, M2 §8, §1.4/§5.4 (5 simultaneous),
§8/13.3 (no full transcripts in outcome logs). Stdlib unittest only,
synthetic data only, no network.

Run from the project root:  python3 -m unittest tests.test_telephony_spec -v
"""

import sys
import threading
import unittest
from datetime import date, datetime, time, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from voice_assistant.appointments import (  # noqa: E402
    AppointmentStore,
    CalDavNotConfiguredError,
    CalDavSync,
    Department,
    InvalidAppointmentError,
    OutsideBusinessHoursError,
    SlotUnavailableError,
    to_icalendar,
)
from voice_assistant.messaging import (  # noqa: E402
    MessageOutbox,
    NotConfiguredError,
    compute_backoff_seconds,
    render_template,
)
from voice_assistant.routing import (  # noqa: E402
    BusinessHours,
    CallOutcome,
    CallOutcomeLogger,
    CapacityError,
    RoutingAction,
    SessionManager,
    default_router,
    get_prompt,
    handle_disconnect,
)
from voice_assistant.telephony import CallSession, CallState  # noqa: E402

NOW = datetime(2026, 12, 15, 9, 0)          # Tuesday
MONDAY = datetime(2026, 12, 21, 10, 0)      # next Monday, in hours
SATURDAY = datetime(2026, 12, 19, 10, 0)


def make_store(**kwargs):
    store = AppointmentStore(**kwargs)
    store.seed_default_departments()
    return store


class TestAppointments(unittest.TestCase):
    def test_book_availability_and_status_fields(self):
        store = make_store()
        slots = store.availability("soporte", MONDAY.date())
        self.assertTrue(slots and all(s.available for s in slots))
        appt = store.book("soporte", "Ana Ejemplo", "+34600000001",
                          MONDAY, now=NOW, summary="Revisión de avería")
        self.assertEqual(appt.status, "booked")
        self.assertEqual(appt.confirmation_status, "pending")
        self.assertEqual(appt.reminder_status, "pending")
        self.assertEqual(appt.duration_minutes, 45)  # department default
        self.assertEqual(appt.ends_at, MONDAY + timedelta(minutes=45))
        # 45-minute slots step 09:00, 09:45, 10:30...; the slot overlapping
        # the 10:00 booking must now be full.
        overlapping = [s for s in store.availability("soporte", MONDAY.date())
                       if s.starts_at < appt.ends_at and s.ends_at > MONDAY]
        self.assertTrue(overlapping)
        self.assertTrue(all(not s.available for s in overlapping))
        # Other departments unaffected (availability is by department).
        self.assertTrue(store.is_available("ventas", MONDAY))
        store.set_confirmation_status(appt.id, "confirmed")
        store.set_reminder_status(appt.id, "sent")
        fresh = store.get(appt.id)
        self.assertEqual((fresh.confirmation_status, fresh.reminder_status),
                         ("confirmed", "sent"))
        with self.assertRaises(InvalidAppointmentError):
            store.set_confirmation_status(appt.id, "maybe")

    def test_duplicate_and_capacity_prevention(self):
        store = make_store()
        store.book("ventas", "Ana Ejemplo", "+34600000001", MONDAY, now=NOW)
        with self.assertRaises(SlotUnavailableError):  # exact duplicate
            store.book("ventas", "Ana Ejemplo", "+34600000001", MONDAY, now=NOW)
        with self.assertRaises(SlotUnavailableError):  # slot at capacity 1
            store.book("ventas", "Luis Ejemplo", "+34600000002", MONDAY, now=NOW)
        with self.assertRaises(SlotUnavailableError):  # overlapping start
            store.book("ventas", "Luis Ejemplo", "+34600000002",
                       MONDAY + timedelta(minutes=15), now=NOW)

    def test_capacity_above_one_and_configurable_duration(self):
        store = make_store()
        store.add_department(Department("clinica", "clínica", "104",
                                        default_duration_minutes=20,
                                        capacity=2))
        a = store.book("clinica", "Ana Ejemplo", "+34600000001", MONDAY, now=NOW)
        store.book("clinica", "Luis Ejemplo", "+34600000002", MONDAY, now=NOW)
        with self.assertRaises(SlotUnavailableError):
            store.book("clinica", "Eva Ejemplo", "+34600000003", MONDAY, now=NOW)
        self.assertEqual(a.duration_minutes, 20)
        long = store.book("clinica", "Eva Ejemplo", "+34600000003",
                          MONDAY + timedelta(hours=2), duration_minutes=60,
                          now=NOW)
        self.assertEqual(long.ends_at - long.starts_at, timedelta(minutes=60))

    def test_business_hours_and_past_rejected(self):
        store = make_store()
        with self.assertRaises(OutsideBusinessHoursError):  # Saturday
            store.book("ventas", "Ana Ejemplo", "+34600000001", SATURDAY, now=NOW)
        with self.assertRaises(OutsideBusinessHoursError):  # ends after close
            store.book("ventas", "Ana Ejemplo", "+34600000001",
                       MONDAY.replace(hour=17, minute=45), now=NOW)
        with self.assertRaises(InvalidAppointmentError):     # in the past
            store.book("ventas", "Ana Ejemplo", "+34600000001", MONDAY,
                       now=MONDAY + timedelta(hours=1))
        self.assertEqual(store.availability("ventas", SATURDAY.date()), [])

    def test_split_shift_hours(self):
        hours = BusinessHours({d: [(time(9), time(14)), (time(16), time(19))]
                               for d in range(5)})
        store = make_store(business_hours=hours)
        with self.assertRaises(OutsideBusinessHoursError):  # siesta gap
            store.book("ventas", "Ana Ejemplo", "+34600000001",
                       MONDAY.replace(hour=15), now=NOW)
        store.book("ventas", "Ana Ejemplo", "+34600000001",
                   MONDAY.replace(hour=16, minute=30), now=NOW)
        self.assertFalse(hours.is_open(MONDAY.replace(hour=15)))
        self.assertEqual(hours.next_opening(SATURDAY),
                         datetime(2026, 12, 21, 9, 0))

    def test_modify_and_cancel_free_the_slot(self):
        store = make_store()
        appt = store.book("ventas", "Ana Ejemplo", "+34600000001", MONDAY, now=NOW)
        store.set_confirmation_status(appt.id, "confirmed")
        moved = store.modify(appt.id, new_starts_at=MONDAY + timedelta(hours=2),
                             now=NOW)
        self.assertEqual(moved.starts_at, MONDAY + timedelta(hours=2))
        self.assertEqual(moved.confirmation_status, "pending")  # reset
        self.assertTrue(store.is_available("ventas", MONDAY))   # old slot free
        cancelled = store.cancel(appt.id)
        self.assertEqual(cancelled.status, "cancelled")
        self.assertEqual(store.cancel(appt.id).status, "cancelled")  # idempotent
        store.book("ventas", "Luis Ejemplo", "+34600000002",
                   MONDAY + timedelta(hours=2), now=NOW)  # rebook freed slot
        with self.assertRaises(InvalidAppointmentError):
            store.modify(appt.id, new_starts_at=MONDAY, now=NOW)

    def test_concurrent_booking_only_one_wins(self):
        store = make_store()
        results, barrier = [], threading.Barrier(5)

        def attempt(i):
            barrier.wait()
            try:
                store.book("ventas", f"Persona {i}", f"+3460000000{i}",
                           MONDAY, now=NOW)
                results.append("booked")
            except SlotUnavailableError:
                results.append("rejected")

        threads = [threading.Thread(target=attempt, args=(i,)) for i in range(5)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sorted(results), ["booked"] + ["rejected"] * 4)

    def test_caldav_stub_and_icalendar_export(self):
        store = make_store()
        appt = store.book("soporte", "Ana Ejemplo", "+34600000001",
                          MONDAY, now=NOW)
        sync = CalDavSync(env={})
        with self.assertRaises(CalDavNotConfiguredError) as ctx:
            sync.push(appt)
        self.assertIn("CALDAV_URL", str(ctx.exception))
        configured = CalDavSync(env={"CALDAV_URL": "https://example.invalid",
                                     "CALDAV_USERNAME": "demo",
                                     "CALDAV_PASSWORD": "not-a-real-secret"})
        with self.assertRaises(NotImplementedError):  # explicit, never fake
            configured.pull()
        self.assertNotIn("not-a-real-secret", repr(configured.config))
        ics = to_icalendar(appt, "soporte técnico")
        self.assertIn("BEGIN:VEVENT", ics)
        self.assertIn("DTSTART:20261221T100000", ics)
        self.assertIn("STATUS:CONFIRMED", ics)


class TestRouting(unittest.TestCase):
    def setUp(self):
        self.router = default_router()

    def test_department_routing_spanish_and_english(self):
        d = self.router.route("Tengo una avería, no funciona internet",
                              when=MONDAY)
        self.assertEqual((d.action, d.extension),
                         (RoutingAction.TRANSFER, "102"))
        d = self.router.route("I have a question about my invoice",
                              when=MONDAY, language="en")
        self.assertEqual(d.extension, "103")
        self.assertIn("Transferring", d.prompt)
        # Accent-insensitive + explicit department wins.
        self.assertEqual(self.router.detect_department(
            "quiero hablar de facturación").department, "facturacion")
        d = self.router.route(department="ventas", when=MONDAY, transfer=False)
        self.assertEqual(d.action, RoutingAction.ANSWER)

    def test_unknown_department_clarifies_in_spanish(self):
        d = self.router.route("Hola, buenas tardes", when=MONDAY)
        self.assertEqual(d.action, RoutingAction.CLARIFY)
        self.assertIn("departamento", d.prompt)

    def test_escalation_triggers(self):
        for kwargs in ({"text": "Quiero hablar con una persona"},
                       {"text": "Esto es urgente, quiero poner una queja"},
                       {"text": "ventas", "confidence": 0.3},
                       {"text": "ventas", "failed_attempts": 2}):
            d = self.router.route(when=MONDAY, **kwargs)
            self.assertEqual(d.action, RoutingAction.ESCALATE_HUMAN, kwargs)
            self.assertIn("persona de nuestro equipo", d.prompt)
        urgent = self.router.route("Es una emergencia", when=MONDAY)
        self.assertEqual(urgent.priority, "urgent")

    def test_out_of_hours_with_next_opening(self):
        d = self.router.route("Quiero comprar", when=SATURDAY)
        self.assertEqual(d.action, RoutingAction.OUT_OF_HOURS)
        self.assertTrue(d.callback_needed)
        self.assertEqual(d.next_opening, datetime(2026, 12, 21, 9, 0))
        self.assertIn("fuera del horario", d.prompt)
        # Urgency is still flagged out of hours (ticket/callback priority).
        d = self.router.route("Es urgente", when=SATURDAY)
        self.assertEqual(d.priority, "urgent")

    def test_staff_unavailable_and_fallback_department(self):
        self.router.routes["soporte"].staff_available = False
        d = self.router.route("soporte técnico", when=MONDAY)
        self.assertEqual(d.action, RoutingAction.STAFF_UNAVAILABLE)
        self.assertTrue(d.callback_needed)
        self.assertIn("no hay nadie disponible", d.prompt)
        self.router.routes["soporte"].fallback_department = "recepcion"
        d = self.router.route("soporte técnico", when=MONDAY)
        self.assertEqual((d.action, d.extension),
                         (RoutingAction.TRANSFER, "100"))

    def test_capacity_fallback(self):
        d = self.router.route("ventas", when=MONDAY, active_calls=5)
        self.assertEqual(d.action, RoutingAction.CAPACITY)
        self.assertTrue(d.callback_needed)
        self.assertIn("líneas están ocupadas", d.prompt)

    def test_spanish_prompts_primary_english_fallback(self):
        self.assertIn("Hola", get_prompt("greeting"))            # default es
        self.assertIn("Hello", get_prompt("greeting", "en"))
        self.assertIn("Hola", get_prompt("greeting", "fr"))      # unknown -> es
        for key in ("greeting", "out_of_hours", "escalation"):
            self.assertTrue(get_prompt(key, "es"))
            self.assertTrue(get_prompt(key, "en"))
            self.assertNotEqual(get_prompt(key, "es"), get_prompt(key, "en"))


class TestOutcomeLoggingAndDisconnect(unittest.TestCase):
    def test_structured_log_no_transcript_column(self):
        logger = CallOutcomeLogger()
        self.assertNotIn("transcript", logger.columns())
        self.assertNotIn("recording", logger.columns())
        long_summary = "resumen " * 200
        logger.log(CallOutcome(
            call_id="call-1", outcome="appointment_booked",
            started_at=MONDAY, ended_at=MONDAY + timedelta(minutes=3),
            caller_number="+34600000001", department="soporte",
            category="cita", appointment_id=7, summary_es=long_summary))
        row = logger.get("call-1")
        self.assertEqual(row["duration_s"], 180.0)
        self.assertLessEqual(len(row["summary_es"]), 280)  # truncated
        self.assertEqual(len(logger.list_outcomes(department="soporte")), 1)
        # Configurable retention (§13.2).
        self.assertEqual(logger.purge_older_than(
            30, now=MONDAY + timedelta(days=31)), 1)
        self.assertIsNone(logger.get("call-1"))

    def test_disconnected_call_handling(self):
        logger = CallOutcomeLogger()
        session = CallSession(caller="+34600000001")
        session.transition(CallState.ACTIVE)
        outcome = handle_disconnect(session, logger,
                                    appointment_pending=True,
                                    department="ventas")
        self.assertEqual(session.state, CallState.ENDED)
        self.assertEqual(outcome.outcome, "disconnected")
        self.assertTrue(outcome.callback_needed)  # unfinished booking
        self.assertEqual(logger.get(session.session_id)["outcome"],
                         "disconnected")


class FlakyProvider:
    """Fails the first ``failures`` sends, then succeeds. Test double for
    the client messaging API -- not a real provider."""

    def __init__(self, failures=0):
        self.failures = failures
        self.sent = []

    def send(self, message):
        if self.failures:
            self.failures -= 1
            raise RuntimeError("provider temporarily unavailable")
        self.sent.append(message.id)
        return f"provider-{message.id}"


class TestMessaging(unittest.TestCase):
    def test_queue_works_without_provider_send_refuses(self):
        outbox = MessageOutbox()
        msg = outbox.queue_confirmation("+34600000001", "Ana", "soporte técnico",
                                        "21/12/2026 10:00", appointment_id=1)
        self.assertEqual(msg.status, "queued")
        self.assertIn("está confirmada", msg.body)  # Spanish primary
        with self.assertRaises(NotConfiguredError):
            outbox.send_one(msg.id)
        with self.assertRaises(NotConfiguredError):
            outbox.process_due()
        fresh = outbox.get(msg.id)
        self.assertEqual(fresh.status, "queued")    # never marked sent
        self.assertEqual(fresh.attempts, 0)
        log = outbox.delivery_log(msg.id)
        self.assertEqual(log[-1]["result"], "not_configured")

    def test_templates_spanish_english_and_kinds(self):
        outbox = MessageOutbox()
        reminder = outbox.queue_reminder("+34600000001", "Ana", "ventas",
                                         "21/12/2026 10:00", appointment_id=2)
        cancel = outbox.queue_cancellation("+34600000001", "Ana", "ventas",
                                           "21/12/2026 10:00", appointment_id=2)
        self.assertIn("recordamos", reminder.body)
        self.assertIn("cancelada", cancel.body)
        en = render_template("confirmation", "en", name="Ana",
                             department="sales", when="21/12/2026 10:00")
        self.assertIn("confirmed", en)
        fr = render_template("confirmation", "fr", name="Ana",
                             department="ventas", when="21/12/2026 10:00")
        self.assertIn("confirmada", fr)  # fallback chain ends at Spanish

    def test_duplicate_queue_prevented_by_idempotency_key(self):
        outbox = MessageOutbox()
        first = outbox.queue_confirmation("+34600000001", "Ana", "ventas",
                                          "21/12/2026 10:00", appointment_id=3)
        again = outbox.queue_confirmation("+34600000001", "Ana", "ventas",
                                          "21/12/2026 10:00", appointment_id=3)
        self.assertEqual(first.id, again.id)
        self.assertEqual(len(outbox.list_messages()), 1)

    def test_retry_with_backoff_then_success(self):
        provider = FlakyProvider(failures=2)
        outbox = MessageOutbox(provider=provider, max_attempts=3,
                               base_backoff_seconds=60)
        msg = outbox.queue_reminder("+34600000001", "Ana", "ventas",
                                    "21/12/2026 10:00", appointment_id=4)
        t0 = datetime(2026, 12, 21, 9, 0)
        failed = outbox.send_one(msg.id, now=t0)
        self.assertEqual(failed.status, "failed")
        self.assertEqual(failed.next_attempt_at, t0 + timedelta(seconds=60))
        # Not due yet: process_due leaves it alone.
        self.assertEqual(outbox.process_due(now=t0 + timedelta(seconds=30)), [])
        failed2 = outbox.process_due(now=t0 + timedelta(seconds=61))[0]
        self.assertEqual(failed2.attempts, 2)
        self.assertEqual(failed2.next_attempt_at,
                         t0 + timedelta(seconds=61 + 120))  # backoff doubled
        sent = outbox.process_due(now=t0 + timedelta(seconds=200))[0]
        self.assertEqual(sent.status, "sent")
        self.assertEqual(sent.provider_message_id, f"provider-{msg.id}")
        results = [r["result"] for r in outbox.delivery_log(msg.id)]
        self.assertEqual(results, ["failed", "failed", "sent"])

    def test_dead_letter_after_max_attempts(self):
        outbox = MessageOutbox(provider=FlakyProvider(failures=99),
                               max_attempts=2, base_backoff_seconds=10)
        msg = outbox.enqueue("info", "+34600000001", "Información solicitada")
        t0 = datetime(2026, 12, 21, 9, 0)
        outbox.send_one(msg.id, now=t0)
        dead = outbox.send_one(msg.id, now=t0 + timedelta(seconds=20))
        self.assertEqual(dead.status, "dead_letter")
        self.assertIsNone(dead.next_attempt_at)
        self.assertEqual(compute_backoff_seconds(1, 60), 60)
        self.assertEqual(compute_backoff_seconds(3, 60), 240)
        self.assertEqual(compute_backoff_seconds(20, 60), 3600)  # capped


class TestConcurrency(unittest.TestCase):
    def test_five_parallel_sessions_isolated_state(self):
        manager = SessionManager(max_sessions=5)
        histories = {i: [] for i in range(5)}

        def make_callback(i):
            def on_text(text, session):
                histories[i].append(text)
                session.metadata.setdefault("seen", []).append(text)
                return f"session-{i}: {text} (turn {len(histories[i])})"
            return on_text

        sessions = [manager.create_console_session(make_callback(i))
                    for i in range(5)]
        self.assertEqual(manager.active_count, 5)
        with self.assertRaises(CapacityError):  # 6th simultaneous call
            manager.create_console_session(make_callback(99))

        barrier = threading.Barrier(5)
        replies = {i: [] for i in range(5)}

        def run_turns(i):
            barrier.wait()  # all five truly in parallel
            for turn in range(4):
                replies[i].append(manager.handle_text(
                    sessions[i].session_id, f"mensaje-{i}-{turn}"))

        threads = [threading.Thread(target=run_turns, args=(i,))
                   for i in range(5)]
        [t.start() for t in threads]
        [t.join(timeout=10) for t in threads]
        self.assertFalse(any(t.is_alive() for t in threads))

        for i in range(5):
            self.assertEqual(histories[i],
                             [f"mensaje-{i}-{t}" for t in range(4)])
            self.assertEqual(replies[i][-1],
                             f"session-{i}: mensaje-{i}-3 (turn 4)")
            adapter = sessions[i].adapter
            self.assertEqual(adapter.session.metadata["seen"], histories[i])
            inbound = [t.text for t in adapter.session.turns
                       if t.direction == "inbound"]
            self.assertEqual(inbound, histories[i])  # no cross-talk

        manager.close_session(sessions[0].session_id)
        self.assertEqual(manager.active_count, 4)
        manager.create_console_session(make_callback(5))  # slot freed
        manager.close_all()
        self.assertEqual(manager.active_count, 0)


if __name__ == "__main__":
    unittest.main()
