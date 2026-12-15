"""Local voice activity detection + endpointing + barge-in (spec §2.4, §5).

Two real implementations, no fakes:

- :class:`SileroVAD` — Silero VAD via ``pysilero-vad`` (onnxruntime, MIT,
  fully local; the spec §6 suggested VAD) when importable.
- :class:`EnergyVAD` — pure-stdlib energy/ZCR VAD with adaptive noise
  floor, hangover and minimum-duration rules. Always available, no deps.

Both consume 16 kHz mono PCM16 frames (telephony resamples 8 kHz SIP
audio to 16 kHz before this stage).

Endpointing: :class:`Endpointer` turns per-frame speech/silence into
``speech_start`` / ``speech_end`` events. ``silence_ms`` (default 500 ms)
is a dominant term in end-of-speech -> first-audio latency (spec §5.1
budget 1-1.5 s): 500 ms endpoint + STT + answer + Piper first chunk.
Lower ``silence_ms`` trades premature cut-offs (callers who pause
mid-sentence get interrupted) for latency; 500-700 ms is the usual
telephony sweet spot and 500 is its latency-favouring end, chosen
because every 100 ms here is ~7% of the whole 1.5 s budget. Raise it
per-deployment if cut-off complaints appear; partial STT (stt.py)
overlaps the wait either way.

Barge-in (spec §5.2): :class:`BargeInDetector` runs VAD on the caller
channel while TTS audio is playing; ``min_speech_ms`` of sustained caller
speech fires the interrupt callback once — the pipeline then stops
pulling ``tts.stream()``, flushes the playback buffer, and treats the
caller audio as the next utterance. Echo cancellation (AEC) on the SIP
leg is required in production so the assistant's own voice does not
self-trigger; that lives in the telephony layer, not here.
"""

from __future__ import annotations

import array
import math
import time
from collections.abc import Callable
from dataclasses import dataclass, field

SAMPLE_RATE = 16000
FRAME_MS = 30
FRAME_SAMPLES = SAMPLE_RATE * FRAME_MS // 1000  # 480


def pcm16_rms(frame: bytes) -> float:
    samples = array.array("h")
    samples.frombytes(frame[: len(frame) - (len(frame) % 2)])
    if not samples:
        return 0.0
    return math.sqrt(sum(s * s for s in samples) / len(samples)) / 32768.0


def pcm16_zcr(frame: bytes) -> float:
    samples = array.array("h")
    samples.frombytes(frame[: len(frame) - (len(frame) % 2)])
    if len(samples) < 2:
        return 0.0
    crossings = sum(1 for a, b in zip(samples, samples[1:]) if (a < 0) != (b < 0))
    return crossings / len(samples)


class EnergyVAD:
    """Adaptive energy VAD, pure stdlib.

    Speech when frame RMS exceeds ``max(min_rms, noise_floor * ratio)``
    and ZCR is in a speech-like range; hangover keeps short pauses inside
    an utterance from toggling state.
    """

    engine_name = "energy"

    def __init__(self, min_rms: float = 0.02, ratio: float = 3.0,
                 hangover_frames: int = 5, max_zcr: float = 0.45):
        self.min_rms = min_rms
        self.ratio = ratio
        self.hangover_frames = hangover_frames
        self.max_zcr = max_zcr
        self.noise_floor = min_rms / ratio
        self._hangover = 0
        self.last_latency_ms: float | None = None

    def reset(self) -> None:
        self.noise_floor = self.min_rms / self.ratio
        self._hangover = 0

    def is_speech(self, frame_pcm16: bytes) -> bool:
        start = time.perf_counter()
        rms = pcm16_rms(frame_pcm16)
        threshold = max(self.min_rms, self.noise_floor * self.ratio)
        raw = rms > threshold and pcm16_zcr(frame_pcm16) < self.max_zcr
        if raw:
            self._hangover = self.hangover_frames
            result = True
        elif self._hangover > 0:
            self._hangover -= 1
            result = True
        else:
            # adapt noise floor only on confident non-speech
            self.noise_floor = 0.95 * self.noise_floor + 0.05 * max(rms, 1e-5)
            result = False
        self.last_latency_ms = (time.perf_counter() - start) * 1000.0
        return result

    def segments(self, pcm16: bytes, sample_rate: int = SAMPLE_RATE,
                 frame_ms: int = FRAME_MS) -> list[tuple[float, float]]:
        """Speech segments [(start_s, end_s)] over a whole buffer."""
        self.reset()
        frame_bytes = sample_rate * frame_ms // 1000 * 2
        out: list[tuple[float, float]] = []
        seg_start: float | None = None
        n_frames = len(pcm16) // frame_bytes
        for i in range(n_frames):
            frame = pcm16[i * frame_bytes:(i + 1) * frame_bytes]
            t = i * frame_ms / 1000.0
            if self.is_speech(frame):
                if seg_start is None:
                    seg_start = t
            elif seg_start is not None:
                out.append((seg_start, t))
                seg_start = None
        if seg_start is not None:
            out.append((seg_start, n_frames * frame_ms / 1000.0))
        return out


class SileroVAD:
    """Silero VAD via pysilero-vad (onnxruntime). 16 kHz, 512-sample chunks."""

    engine_name = "silero"

    def __init__(self, threshold: float = 0.5):
        from pysilero_vad import SileroVoiceActivityDetector  # may raise
        self._detector = SileroVoiceActivityDetector()
        self.threshold = threshold
        self._buffer = bytearray()
        self._last_prob = 0.0
        self.last_latency_ms: float | None = None

    @classmethod
    def is_available(cls) -> bool:
        try:
            import pysilero_vad  # noqa: F401
            return True
        except ImportError:
            return False

    def reset(self) -> None:
        self._detector.reset()
        self._buffer.clear()
        self._last_prob = 0.0

    def is_speech(self, frame_pcm16: bytes) -> bool:
        start = time.perf_counter()
        self._buffer.extend(frame_pcm16)
        chunk = self._detector.chunk_bytes()  # 512 samples * 2 bytes
        while len(self._buffer) >= chunk:
            self._last_prob = float(
                self._detector(bytes(self._buffer[:chunk])))
            del self._buffer[:chunk]
        self.last_latency_ms = (time.perf_counter() - start) * 1000.0
        return self._last_prob >= self.threshold


def create_vad(prefer_silero: bool = True):
    """Silero if available, else the always-working energy VAD."""
    if prefer_silero and SileroVAD.is_available():
        try:
            return SileroVAD()
        except Exception:
            pass
    return EnergyVAD()


@dataclass
class Endpointer:
    """Frame VAD -> speech_start / speech_end events (endpointing)."""

    vad: object = field(default_factory=create_vad)
    silence_ms: int = 500        # end-of-speech hangover (latency budget)
    min_speech_ms: int = 120     # ignore clicks/coughs shorter than this
    frame_ms: int = FRAME_MS
    _in_speech: bool = False
    _speech_ms: int = 0
    _silence_ms: int = 0

    def reset(self) -> None:
        self._in_speech = False
        self._speech_ms = 0
        self._silence_ms = 0
        if hasattr(self.vad, "reset"):
            self.vad.reset()

    def process_frame(self, frame_pcm16: bytes) -> str | None:
        """Return 'speech_start', 'speech_end', or None for this frame."""
        if self.vad.is_speech(frame_pcm16):
            self._speech_ms += self.frame_ms
            self._silence_ms = 0
            if not self._in_speech and self._speech_ms >= self.min_speech_ms:
                self._in_speech = True
                return "speech_start"
        else:
            if self._in_speech:
                self._silence_ms += self.frame_ms
                if self._silence_ms >= self.silence_ms:
                    self._in_speech = False
                    self._speech_ms = 0
                    self._silence_ms = 0
                    return "speech_end"
            else:
                self._speech_ms = 0
        return None


@dataclass
class BargeInDetector:
    """Fire once when the caller speaks over TTS playback (spec §5.2)."""

    on_barge_in: Callable[[], None]
    vad: object = field(default_factory=create_vad)
    min_speech_ms: int = 200     # sustained speech, not a cough/echo blip
    frame_ms: int = FRAME_MS
    _speech_ms: int = 0
    _fired: bool = False

    def reset(self) -> None:
        self._speech_ms = 0
        self._fired = False
        if hasattr(self.vad, "reset"):
            self.vad.reset()

    def process_frame(self, frame_pcm16: bytes) -> bool:
        """Feed caller-channel frames during playback; True on interrupt."""
        if self._fired:
            return False
        if self.vad.is_speech(frame_pcm16):
            self._speech_ms += self.frame_ms
            if self._speech_ms >= self.min_speech_ms:
                self._fired = True
                self.on_barge_in()
                return True
        else:
            self._speech_ms = 0
        return False
