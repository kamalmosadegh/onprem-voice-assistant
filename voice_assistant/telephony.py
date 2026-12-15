"""Telephony layer for the on-premise voice AI assistant.

Stdlib-only, zero-budget, English-only. Three adapters share one interface:

- ``FileAdapter``    -- audio file in -> pipeline callback -> audio file out.
- ``ConsoleAdapter`` -- text in -> pipeline callback -> text out.
- ``SipAdapter``     -- config-driven SIP stub (PJSIP / baresip design).
  It never touches the network when unconfigured, never fakes a call, and
  raises an explicit error when configured but the SIP library is missing.

The pipeline (STT -> RAG/LLM -> TTS, owned by teammates) is injected as a
callback, so this module works standalone:

    on_audio(audio_bytes: bytes, session: CallSession) -> bytes | str | Path | None
    on_text(text: str, session: CallSession) -> str | None

A one-argument callback ``on_audio(audio_bytes)`` is also accepted.
Returning ``bytes`` / a path from ``on_audio`` sends that audio back through
``send_audio()``; returning ``None`` sends nothing (e.g. still listening).

See ``docs/telephony.md`` for the full design, ``.env.example`` entries,
barge-in notes, and what a real SIP deployment needs.
"""

from __future__ import annotations

import importlib
import importlib.util
import inspect
import os
import threading
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Callable, Mapping, Optional, Union

__all__ = [
    "CallState",
    "RegistrationState",
    "Turn",
    "CallSession",
    "TelephonyAdapter",
    "FileAdapter",
    "ConsoleAdapter",
    "SipConfig",
    "SipAdapter",
    "TelephonyError",
    "InvalidStateTransition",
    "SipNotConfiguredError",
    "SipLibraryMissingError",
    "SipNotConnectedError",
    "create_adapter",
    "load_pipeline_callback",
]

AudioResponse = Union[bytes, str, os.PathLike, None]
OnAudio = Callable[..., AudioResponse]
OnText = Callable[..., Optional[str]]


# --------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------

class TelephonyError(Exception):
    """Base class for telephony errors."""


class InvalidStateTransition(TelephonyError):
    """A call-state transition that the state machine does not allow."""


class SipNotConfiguredError(TelephonyError):
    """SIP env config is incomplete; no network attempt was made."""


class SipLibraryMissingError(TelephonyError):
    """SIP is configured but the free SIP stack library is not installed."""


class SipNotConnectedError(TelephonyError):
    """Operation needs a registered/active SIP call that does not exist."""


# --------------------------------------------------------------------------
# Session handling
# --------------------------------------------------------------------------

class CallState(str, Enum):
    IDLE = "idle"
    RINGING = "ringing"
    ACTIVE = "active"
    ENDED = "ended"


# idle -> ringing -> active -> ended, with early hang-up from any live state.
# File/console sessions go idle -> active directly (no ringing phone).
_ALLOWED_TRANSITIONS = {
    CallState.IDLE: {CallState.RINGING, CallState.ACTIVE, CallState.ENDED},
    CallState.RINGING: {CallState.ACTIVE, CallState.ENDED},
    CallState.ACTIVE: {CallState.ENDED},
    CallState.ENDED: set(),
}


@dataclass
class Turn:
    """One logged turn. ``text`` is a short preview, never raw audio."""

    timestamp: str  # ISO-8601, UTC
    direction: str  # "inbound" | "outbound" | "system"
    kind: str  # "audio" | "text" | "event"
    size_bytes: int = 0
    text: str = ""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class CallSession:
    """State + timestamped turn log for one call / file / console session."""

    session_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    state: CallState = CallState.IDLE
    caller: str = ""
    started_at: Optional[str] = None
    ended_at: Optional[str] = None
    turns: list = field(default_factory=list)  # list[Turn]
    metadata: dict = field(default_factory=dict)

    def transition(self, to: CallState) -> None:
        if to == self.state:
            return
        if to not in _ALLOWED_TRANSITIONS[self.state]:
            raise InvalidStateTransition(
                f"call state {self.state.value} -> {to.value} is not allowed"
            )
        self.state = to
        if to in (CallState.RINGING, CallState.ACTIVE) and self.started_at is None:
            self.started_at = _now_iso()
        if to == CallState.ENDED:
            self.ended_at = _now_iso()
        self.log_turn("system", "event", text=f"state={to.value}")

    def log_turn(self, direction: str, kind: str, size_bytes: int = 0,
                 text: str = "") -> Turn:
        turn = Turn(
            timestamp=_now_iso(),
            direction=direction,
            kind=kind,
            size_bytes=size_bytes,
            text=text[:200],
        )
        self.turns.append(turn)
        return turn


# --------------------------------------------------------------------------
# Adapter interface
# --------------------------------------------------------------------------

def _call_callback(callback, payload, session):
    """Call a pipeline callback with (payload, session) or (payload,)."""
    try:
        params = [
            p for p in inspect.signature(callback).parameters.values()
            if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD, p.VAR_POSITIONAL)
        ]
        takes_two = len(params) >= 2 or any(
            p.kind == p.VAR_POSITIONAL for p in params
        )
    except (TypeError, ValueError):  # builtin / C callable without signature
        takes_two = True
    return callback(payload, session) if takes_two else callback(payload)


class TelephonyAdapter(ABC):
    """Common interface every transport implements.

    Lifecycle: ``start()`` -> turns flow via the ``on_audio`` callback and
    ``send_audio()`` -> ``stop()``. ``stop()`` is always safe to call twice.
    """

    def __init__(self, on_audio: Optional[OnAudio] = None,
                 on_text: Optional[OnText] = None):
        self.on_audio = on_audio
        self.on_text = on_text
        self.session = CallSession()
        self._running = False
        # Barge-in: set when the caller starts speaking over playback.
        # Real SIP playback must poll/clear this and stop sending RTP.
        self.playback_interrupted = threading.Event()

    @property
    def running(self) -> bool:
        return self._running

    @abstractmethod
    def start(self) -> None:
        """Begin accepting / processing a session. Blocking for console/SIP."""

    @abstractmethod
    def stop(self) -> None:
        """End the session and release resources. Idempotent."""

    @abstractmethod
    def send_audio(self, audio: Union[bytes, str, os.PathLike]) -> None:
        """Send audio (raw bytes, or a path to an audio file) to the caller."""

    # -- shared dispatch ----------------------------------------------------

    def _new_session(self, caller: str = "") -> CallSession:
        self.session = CallSession(caller=caller)
        self.playback_interrupted.clear()
        return self.session

    def _dispatch_audio(self, audio_bytes: bytes) -> AudioResponse:
        """Log inbound audio, run the pipeline callback, send any reply."""
        self.session.log_turn("inbound", "audio", size_bytes=len(audio_bytes))
        if self.on_audio is None:
            raise TelephonyError(
                f"{type(self).__name__} has no on_audio pipeline callback; "
                "refusing to fake a reply"
            )
        response = _call_callback(self.on_audio, audio_bytes, self.session)
        if response is not None:
            self.send_audio(response)
        return response

    def _dispatch_text(self, text: str) -> Optional[str]:
        self.session.log_turn("inbound", "text", size_bytes=len(text.encode()),
                              text=text)
        callback = self.on_text or self.on_audio
        if callback is None:
            raise TelephonyError(
                f"{type(self).__name__} has no on_text/on_audio pipeline "
                "callback; refusing to fake a reply"
            )
        response = _call_callback(callback, text, self.session)
        if response is not None:
            self.send_text(str(response))
        return response

    def send_text(self, text: str) -> None:
        """Text reply channel (console). Audio adapters log and drop it."""
        self.session.log_turn("outbound", "text", size_bytes=len(text.encode()),
                              text=text)

    def interrupt_playback(self, reason: str = "barge-in") -> None:
        """Barge-in hook: caller spoke over the assistant; stop playback."""
        self.playback_interrupted.set()
        self.session.log_turn("system", "event", text=f"playback interrupted: {reason}")

    def _end_session(self) -> None:
        if self.session.state != CallState.ENDED:
            self.session.transition(CallState.ENDED)
        self._running = False


# --------------------------------------------------------------------------
# Local test adapters (no phone needed)
# --------------------------------------------------------------------------

class FileAdapter(TelephonyAdapter):
    """Audio file in -> ``on_audio`` -> audio file out.

    ``start()`` reads ``input_path`` once, dispatches it to the pipeline,
    and writes the reply to ``output_path`` via ``send_audio()``. This is
    the deterministic end-to-end loop for tests and offline demos.
    """

    def __init__(self, input_path: Union[str, os.PathLike],
                 output_path: Union[str, os.PathLike],
                 on_audio: Optional[OnAudio] = None):
        super().__init__(on_audio=on_audio)
        self.input_path = Path(input_path)
        self.output_path = Path(output_path)
        self._output_started = False

    def start(self) -> None:
        if self._running:
            raise TelephonyError("FileAdapter is already running")
        if not self.input_path.is_file():
            raise TelephonyError(f"input audio file not found: {self.input_path}")
        if self.on_audio is None:
            raise TelephonyError(
                "FileAdapter requires an on_audio pipeline callback; "
                "refusing to fake a reply"
            )
        self._new_session(caller=str(self.input_path))
        self._output_started = False
        self._running = True
        try:
            self.session.transition(CallState.ACTIVE)
            self._dispatch_audio(self.input_path.read_bytes())
        finally:
            self._end_session()

    def stop(self) -> None:
        self._end_session()

    def send_audio(self, audio: Union[bytes, str, os.PathLike]) -> None:
        if isinstance(audio, (bytes, bytearray)):
            data = bytes(audio)
        else:  # path to an audio file
            path = Path(audio)
            if not path.is_file():
                raise TelephonyError(f"send_audio file not found: {path}")
            data = path.read_bytes()
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        # First reply overwrites, later turns append (streaming replies).
        mode = "ab" if self._output_started else "wb"
        with open(self.output_path, mode) as fh:
            fh.write(data)
        self._output_started = True
        self.session.log_turn("outbound", "audio", size_bytes=len(data))


class ConsoleAdapter(TelephonyAdapter):
    """Text in -> ``on_text`` (or ``on_audio``) -> text out.

    ``handle_text()`` runs one turn (used by tests); ``start()`` is the
    interactive REPL reading lines until EOF or ``quit``/``exit``.
    ``input_fn``/``output_fn`` are injectable for testing.
    """

    def __init__(self, on_text: Optional[OnText] = None,
                 on_audio: Optional[OnAudio] = None,
                 input_fn: Callable = input,
                 output_fn: Callable = print):
        super().__init__(on_audio=on_audio, on_text=on_text)
        self.input_fn = input_fn
        self.output_fn = output_fn

    def start(self) -> None:
        if self._running:
            raise TelephonyError("ConsoleAdapter is already running")
        self._new_session(caller="console")
        self._running = True
        try:
            self.session.transition(CallState.ACTIVE)
            while True:
                try:
                    line = self.input_fn("you> ")
                except (EOFError, KeyboardInterrupt, StopIteration):
                    break
                if line is None or line.strip().lower() in ("quit", "exit"):
                    break
                if not line.strip():
                    continue
                self.handle_text(line.strip())
        finally:
            self._end_session()

    def handle_text(self, text: str) -> Optional[str]:
        """Run a single text turn; starts a session if none is active."""
        if self.session.state in (CallState.IDLE, CallState.ENDED):
            self._new_session(caller="console")
            self.session.transition(CallState.ACTIVE)
            self._running = True
        return self._dispatch_text(text)

    def stop(self) -> None:
        self._end_session()

    def send_text(self, text: str) -> None:
        super().send_text(text)
        self.output_fn(text)

    def send_audio(self, audio: Union[bytes, str, os.PathLike]) -> None:
        # A console cannot play audio; surface it explicitly, never silently.
        if isinstance(audio, (bytes, bytearray)):
            data = bytes(audio)
            self.session.log_turn("outbound", "audio", size_bytes=len(data))
            self.output_fn(f"[audio reply: {len(data)} bytes]")
        else:
            path = Path(audio)
            if not path.is_file():
                raise TelephonyError(f"send_audio file not found: {path}")
            self.session.log_turn("outbound", "audio",
                                  size_bytes=path.stat().st_size, text=str(path))
            self.output_fn(f"[audio reply file: {path}]")


# --------------------------------------------------------------------------
# SIP stub (config-driven, no network when unconfigured, never fakes a call)
# --------------------------------------------------------------------------

class RegistrationState(str, Enum):
    UNCONFIGURED = "unconfigured"
    UNREGISTERED = "unregistered"
    REGISTERING = "registering"
    REGISTERED = "registered"
    FAILED = "failed"
    DEREGISTERING = "deregistering"


@dataclass
class SipConfig:
    """SIP account config, from env only. Password is never repr'd/logged."""

    server: str = ""
    username: str = ""
    password: str = field(default="", repr=False)
    port: int = 5060
    transport: str = "udp"  # udp | tcp | tls
    local_port: int = 0  # 0 = stack picks
    display_name: str = ""

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "SipConfig":
        env = os.environ if env is None else env
        return cls(
            server=env.get("SIP_SERVER", "").strip(),
            username=env.get("SIP_USERNAME", "").strip(),
            password=env.get("SIP_PASSWORD", ""),
            port=int(env.get("SIP_PORT", "5060") or 5060),
            transport=env.get("SIP_TRANSPORT", "udp").strip().lower() or "udp",
            local_port=int(env.get("SIP_LOCAL_PORT", "0") or 0),
            display_name=env.get("SIP_DISPLAY_NAME", "").strip(),
        )

    @property
    def missing_fields(self) -> list:
        missing = []
        if not self.server:
            missing.append("SIP_SERVER")
        if not self.username:
            missing.append("SIP_USERNAME")
        if not self.password:
            missing.append("SIP_PASSWORD")
        return missing

    @property
    def is_configured(self) -> bool:
        return not self.missing_fields

    def __repr__(self) -> str:  # belt-and-braces: password never leaks
        return (
            f"SipConfig(server={self.server!r}, username={self.username!r}, "
            f"password={'<set>' if self.password else '<unset>'}, "
            f"port={self.port}, transport={self.transport!r})"
        )


class SipAdapter(TelephonyAdapter):
    """SIP transport stub designed around a free stack (PJSIP or baresip).

    Current behaviour, by design:
    - Unconfigured (any of SIP_SERVER/SIP_USERNAME/SIP_PASSWORD missing):
      ``start()`` raises :class:`SipNotConfiguredError`. No network attempt.
    - Configured but ``pjsua2`` (PJSIP Python bindings) not installed:
      ``start()`` raises :class:`SipLibraryMissingError`. No fake call.
    - Configured and library present: registration/media wiring is the
      marked TODO below; ``start()`` raises ``NotImplementedError`` rather
      than pretending to register.

    The registration state machine and the stack-callback entry points
    (``_on_incoming_call`` etc.) are real and unit-testable, so wiring a
    stack later only fills in the TODO blocks. See docs/telephony.md.
    """

    #: Python module of the chosen free stack (PJSIP). baresip is the
    #: documented alternative, driven as a subprocess with a control socket.
    STACK_MODULE = "pjsua2"

    def __init__(self, on_audio: Optional[OnAudio] = None,
                 config: Optional[SipConfig] = None,
                 env: Optional[Mapping[str, str]] = None):
        super().__init__(on_audio=on_audio)
        self.config = config if config is not None else SipConfig.from_env(env)
        self.registration_state = (
            RegistrationState.UNREGISTERED if self.config.is_configured
            else RegistrationState.UNCONFIGURED
        )
        self._endpoint = None  # pjsua2.Endpoint once wired (TODO)

    # -- lifecycle ----------------------------------------------------------

    def start(self) -> None:
        if not self.config.is_configured:
            self.registration_state = RegistrationState.UNCONFIGURED
            raise SipNotConfiguredError(
                "SIP is not configured; missing env vars: "
                + ", ".join(self.config.missing_fields)
                + ". No network attempt was made. See docs/telephony.md "
                "for the .env.example entries."
            )
        if importlib.util.find_spec(self.STACK_MODULE) is None:
            self.registration_state = RegistrationState.FAILED
            raise SipLibraryMissingError(
                f"SIP is configured but the free SIP stack "
                f"({self.STACK_MODULE}, the PJSIP Python bindings) is not "
                "installed, so no registration or call was attempted. "
                "Install PJSIP with Python bindings, or use baresip as a "
                "subprocess instead -- see docs/telephony.md."
            )
        # TODO(sip-integration): library present. Wire-up checklist:
        #   1. import pjsua2; ep = pjsua2.Endpoint(); ep.libCreate()
        #      ep.libInit(EpConfig with log/media config, echo canceller on)
        #   2. Create UDP/TCP/TLS transport on config.local_port.
        #   3. ep.libStart(); build AccountConfig(idUri=sip:username@server,
        #      regUri=sip:server:port, AuthCredInfo(realm, username, password))
        #   4. Subclass pjsua2.Account: onRegState -> _on_registration_state,
        #      onIncomingCall -> _on_incoming_call (answer after policy check)
        #   5. Subclass pjsua2.Call: onCallMediaState -> attach AudioMedia;
        #      capture frames via a custom AudioMediaPort (8/16 kHz PCM),
        #      endpoint/VAD, then _on_media_audio(frame_bytes).
        #   6. Playback: write TTS PCM frames to the call's AudioMedia,
        #      polling self.playback_interrupted for barge-in.
        # Until that lands, refuse explicitly instead of faking registration.
        self.registration_state = RegistrationState.FAILED
        raise NotImplementedError(
            "SIP stack is installed but registration/media wiring is not "
            "implemented yet (see TODO in SipAdapter.start and "
            "docs/telephony.md). No call was faked."
        )

    def stop(self) -> None:
        # TODO(sip-integration): hang up active call, delete account
        # (deregister), ep.libDestroy(). Safe no-op while unregistered.
        if self.registration_state == RegistrationState.REGISTERED:
            self.registration_state = RegistrationState.DEREGISTERING
            self.registration_state = RegistrationState.UNREGISTERED
        self._endpoint = None
        self._end_session()

    def send_audio(self, audio: Union[bytes, str, os.PathLike]) -> None:
        if self.session.state != CallState.ACTIVE or self._endpoint is None:
            raise SipNotConnectedError(
                "cannot send audio: no active SIP call "
                f"(call state={self.session.state.value}, "
                f"registration={self.registration_state.value})"
            )
        # TODO(sip-integration): decode/resample to call codec rate
        # (PCMU/PCMA 8 kHz or Opus), frame at 20 ms, write to AudioMedia,
        # aborting early if self.playback_interrupted is set (barge-in).
        raise NotImplementedError("SIP media playback not wired yet; see TODO")

    # -- call control (explicit refusal until wired) -------------------------

    def dial(self, number: str) -> None:
        self._require_registered("dial")
        raise NotImplementedError("outbound SIP dialling not wired yet; see TODO")

    def answer(self) -> None:
        self._require_registered("answer")
        raise NotImplementedError("SIP answer not wired yet; see TODO")

    def hangup(self) -> None:
        if self.session.state in (CallState.RINGING, CallState.ACTIVE):
            # TODO(sip-integration): call.hangup(CallOpParam()) before this.
            self.session.transition(CallState.ENDED)
        self._running = False

    def _require_registered(self, action: str) -> None:
        if self.registration_state != RegistrationState.REGISTERED:
            raise SipNotConnectedError(
                f"cannot {action}: SIP not registered "
                f"(registration={self.registration_state.value})"
            )

    # -- stack callback entry points (called by PJSIP/baresip threads) -------
    # These are real state-machine transitions, exercised by tests without
    # any network. In production they run on stack threads: keep them fast,
    # hand audio to the pipeline via a queue, never block the media thread.

    def _on_registration_state(self, registered: bool, reason: str = "") -> None:
        self.registration_state = (
            RegistrationState.REGISTERED if registered
            else RegistrationState.FAILED
        )
        self.session.log_turn(
            "system", "event",
            text=f"registration={self.registration_state.value} {reason}".strip(),
        )

    def _on_incoming_call(self, caller: str) -> CallSession:
        session = self._new_session(caller=caller)
        session.transition(CallState.RINGING)
        return session

    def _on_call_answered(self) -> None:
        self.session.transition(CallState.ACTIVE)
        self._running = True

    def _on_call_ended(self, reason: str = "") -> None:
        if self.session.state != CallState.ENDED:
            self.session.transition(CallState.ENDED)
        if reason:
            self.session.log_turn("system", "event", text=f"ended: {reason}")
        self._running = False

    def _on_media_audio(self, frame_bytes: bytes) -> AudioResponse:
        """One utterance of caller audio from the stack -> pipeline -> reply."""
        if self.session.state != CallState.ACTIVE:
            raise SipNotConnectedError(
                f"media received with no active call "
                f"(state={self.session.state.value})"
            )
        # Barge-in: caller audio arriving during playback interrupts it.
        # TODO(sip-integration): gate on VAD/energy so echo of our own TTS
        # does not self-interrupt; require echo cancellation in the stack.
        self.interrupt_playback("caller audio during playback")
        return self._dispatch_audio(frame_bytes)


# --------------------------------------------------------------------------
# Factory + defensive teammate-pipeline loading
# --------------------------------------------------------------------------

def create_adapter(kind: str, **kwargs) -> TelephonyAdapter:
    """``kind``: "file" | "console" | "sip" (kwargs go to the adapter)."""
    adapters = {"file": FileAdapter, "console": ConsoleAdapter, "sip": SipAdapter}
    try:
        return adapters[kind.strip().lower()](**kwargs)
    except KeyError:
        raise TelephonyError(
            f"unknown telephony adapter {kind!r}; expected one of {sorted(adapters)}"
        ) from None


def load_pipeline_callback() -> Optional[OnAudio]:
    """Lazily find the teammates' pipeline callback, or return None.

    Defensive by design: this module must import and test standalone while
    scaffold/STT/TTS/RAG are still being built. Looks for a callable named
    ``process_audio`` / ``handle_audio`` / ``run_pipeline`` in
    ``voice_assistant.pipeline`` (then ``.assistant``). Never raises.
    """
    for module_name in ("voice_assistant.pipeline", "voice_assistant.assistant"):
        try:
            module = importlib.import_module(module_name)
        except Exception:
            continue
        for attr in ("process_audio", "handle_audio", "run_pipeline"):
            callback = getattr(module, attr, None)
            if callable(callback):
                return callback
    return None
