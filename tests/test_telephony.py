"""Standalone tests for voice_assistant.telephony (stdlib unittest only).

Run from the project root:  python3 -m unittest discover -s tests -v
"""

import io
import math
import struct
import sys
import tempfile
import unittest
import wave
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from voice_assistant.telephony import (  # noqa: E402
    CallSession,
    CallState,
    ConsoleAdapter,
    FileAdapter,
    InvalidStateTransition,
    RegistrationState,
    SipAdapter,
    SipConfig,
    SipLibraryMissingError,
    SipNotConfiguredError,
    SipNotConnectedError,
    TelephonyError,
    create_adapter,
)


def make_wav_bytes(freq=440, seconds=0.25, rate=16000):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        frames = b"".join(
            struct.pack("<h", int(8000 * math.sin(2 * math.pi * freq * i / rate)))
            for i in range(int(rate * seconds))
        )
        wf.writeframes(frames)
    return buf.getvalue()


class TestFileAdapter(unittest.TestCase):
    def test_round_trip_with_generated_wav(self):
        with tempfile.TemporaryDirectory() as tmp:
            in_path = Path(tmp) / "in.wav"
            out_path = Path(tmp) / "out.wav"
            in_path.write_bytes(make_wav_bytes(440))
            reply = make_wav_bytes(880)
            seen = {}

            def pipeline(audio_bytes, session):
                seen["bytes"] = audio_bytes
                seen["state"] = session.state
                return reply

            adapter = FileAdapter(in_path, out_path, on_audio=pipeline)
            adapter.start()

            self.assertEqual(seen["bytes"], in_path.read_bytes())
            self.assertEqual(seen["state"], CallState.ACTIVE)
            self.assertEqual(out_path.read_bytes(), reply)
            self.assertEqual(adapter.session.state, CallState.ENDED)
            self.assertFalse(adapter.running)
            directions = [t.direction for t in adapter.session.turns]
            self.assertIn("inbound", directions)
            self.assertIn("outbound", directions)
            for turn in adapter.session.turns:  # timestamps parse as ISO-8601
                datetime.fromisoformat(turn.timestamp)

    def test_send_audio_accepts_path_and_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "reply.wav"
            src.write_bytes(make_wav_bytes())
            out_path = Path(tmp) / "out.wav"
            adapter = FileAdapter(src, out_path, on_audio=lambda b: str(src))
            adapter.start()  # pipeline returned a path, not bytes
            self.assertEqual(out_path.read_bytes(), src.read_bytes())

    def test_missing_input_and_missing_callback_refuse_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "out.wav"
            with self.assertRaises(TelephonyError):
                FileAdapter(Path(tmp) / "nope.wav", out_path,
                            on_audio=lambda b: b).start()
            in_path = Path(tmp) / "in.wav"
            in_path.write_bytes(make_wav_bytes())
            with self.assertRaises(TelephonyError):  # no fake reply
                FileAdapter(in_path, out_path).start()
            self.assertFalse(out_path.exists())


class TestConsoleAdapter(unittest.TestCase):
    def test_single_turn(self):
        printed = []
        adapter = ConsoleAdapter(
            on_text=lambda text, session: f"echo: {text}",
            output_fn=printed.append,
        )
        self.assertEqual(adapter.handle_text("hello"), "echo: hello")
        self.assertEqual(printed, ["echo: hello"])
        kinds = [(t.direction, t.kind) for t in adapter.session.turns]
        self.assertIn(("inbound", "text"), kinds)
        self.assertIn(("outbound", "text"), kinds)
        adapter.stop()
        self.assertEqual(adapter.session.state, CallState.ENDED)
        adapter.stop()  # idempotent

    def test_interactive_loop_until_quit(self):
        lines = iter(["first", "", "second", "quit", "never read"])
        printed = []
        adapter = ConsoleAdapter(
            on_text=lambda text: text.upper(),  # one-arg callback also works
            input_fn=lambda prompt="": next(lines),
            output_fn=printed.append,
        )
        adapter.start()
        self.assertEqual(printed, ["FIRST", "SECOND"])
        self.assertEqual(adapter.session.state, CallState.ENDED)

    def test_no_callback_refuses_to_fake_a_reply(self):
        adapter = ConsoleAdapter(output_fn=lambda _: None)
        with self.assertRaises(TelephonyError):
            adapter.handle_text("hello")


class TestSipAdapter(unittest.TestCase):
    def test_unconfigured_refuses_cleanly_without_network(self):
        adapter = SipAdapter(env={})
        self.assertEqual(adapter.registration_state,
                         RegistrationState.UNCONFIGURED)
        with self.assertRaises(SipNotConfiguredError) as ctx:
            adapter.start()
        for name in ("SIP_SERVER", "SIP_USERNAME", "SIP_PASSWORD"):
            self.assertIn(name, str(ctx.exception))
        self.assertEqual(adapter.registration_state,
                         RegistrationState.UNCONFIGURED)
        with self.assertRaises(SipNotConnectedError):
            adapter.send_audio(b"\x00\x00")
        with self.assertRaises(SipNotConnectedError):
            adapter.dial("1000")
        adapter.stop()  # safe no-op
        self.assertEqual(adapter.session.state, CallState.ENDED)

    def test_partial_config_lists_only_missing(self):
        adapter = SipAdapter(env={"SIP_SERVER": "sip.example.invalid",
                                  "SIP_USERNAME": "assistant"})
        with self.assertRaises(SipNotConfiguredError) as ctx:
            adapter.start()
        self.assertIn("SIP_PASSWORD", str(ctx.exception))
        self.assertNotIn("SIP_SERVER,", str(ctx.exception))

    def test_configured_but_unwired_is_explicit_never_fake(self):
        env = {"SIP_SERVER": "sip.example.invalid",
               "SIP_USERNAME": "assistant",
               "SIP_PASSWORD": "not-a-real-secret"}
        adapter = SipAdapter(env=env)
        self.assertTrue(adapter.config.is_configured)
        self.assertEqual(adapter.registration_state,
                         RegistrationState.UNREGISTERED)
        # Library missing -> SipLibraryMissingError; library present ->
        # NotImplementedError from the marked TODO. Either way: explicit.
        with self.assertRaises((SipLibraryMissingError, NotImplementedError)) as ctx:
            adapter.start()
        self.assertNotIn("not-a-real-secret", str(ctx.exception))
        self.assertNotIn("not-a-real-secret", repr(adapter.config))
        self.assertEqual(adapter.registration_state, RegistrationState.FAILED)

    def test_state_machine_via_stack_callbacks(self):
        adapter = SipAdapter(env={}, on_audio=lambda b, s: b"reply")
        adapter._on_incoming_call("sip:caller@example.invalid")
        self.assertEqual(adapter.session.state, CallState.RINGING)
        adapter._on_call_answered()
        self.assertEqual(adapter.session.state, CallState.ACTIVE)
        # Media with no wired endpoint: dispatch reaches send_audio, which
        # refuses explicitly instead of faking playback.
        with self.assertRaises(SipNotConnectedError):
            adapter._on_media_audio(b"\x01\x02")
        self.assertTrue(adapter.playback_interrupted.is_set())  # barge-in
        adapter._on_call_ended("caller hung up")
        self.assertEqual(adapter.session.state, CallState.ENDED)


class TestSessionAndFactory(unittest.TestCase):
    def test_invalid_transition_rejected(self):
        session = CallSession()
        session.transition(CallState.ACTIVE)
        with self.assertRaises(InvalidStateTransition):
            session.transition(CallState.RINGING)

    def test_factory(self):
        self.assertIsInstance(create_adapter("console"), ConsoleAdapter)
        self.assertIsInstance(create_adapter("sip", env={}), SipAdapter)
        with self.assertRaises(TelephonyError):
            create_adapter("carrier-pigeon")

    def test_sip_config_from_env_defaults(self):
        config = SipConfig.from_env({})
        self.assertEqual((config.port, config.transport), (5060, "udp"))
        self.assertFalse(config.is_configured)


if __name__ == "__main__":
    unittest.main()
