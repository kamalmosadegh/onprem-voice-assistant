"""Local text-to-speech (spec §2.3, §3 voice quality, §4 multilingual, §5 latency).

Primary engine: Piper TTS (piper-tts GPL-3.0-or-later; voice dataset licences vary per voice - verify before commercial delivery; fully local, CPU real-time).
Voices (downloaded once into ``~/workspace/tools/piper-voices/`` or
``$VA_PIPER_VOICES_DIR``; the runtime itself needs no network):

- ``es`` (PRIMARY, spec §1.5/§3.1): ``es_ES-sharvard-medium``, speaker ``F``
  (speaker_id 1) — native Spain-Spanish female voice.
- ``en``: ``en_US-lessac-low`` (female).
- ``fr``: ``fr_FR-siwis-medium`` (female).

Fallback order: Piper -> espeak-ng binary (if present) -> explicit
``TTSUnavailableError``. Speech is NEVER faked: no tone/silence WAVs.

Streaming / barge-in (spec §5.2): :meth:`PiperTTS.stream` yields PCM16
chunks sentence by sentence, so first audio is ready after the first
sentence instead of the whole reply. The telephony layer plays chunks as
they arrive; on barge-in (see ``vad.BargeInDetector``) it stops pulling
the iterator and/or sets the ``cancel`` event, which is checked between
sentences — playback halts within one sentence chunk.

Every call measures wall-clock ``latency_ms`` (and ``first_chunk_ms`` for
streaming) against the spec §5.1 budget of 1-1.5 s end-of-speech to
first audible response.

Satisfies ``interfaces.TTSEngine`` (``synthesize(text, out_path) -> Path``)
and works standalone if the scaffold package is absent.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time
import wave
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

# language -> (voice model stem, speaker_id or None)
VOICE_REGISTRY: dict[str, tuple[str, int | None]] = {
    "es": ("es_ES-sharvard-medium", 1),  # Spain Spanish, female speaker "F"
    "en": ("en_US-lessac-low", None),
    "fr": ("fr_FR-siwis-medium", None),
}
DEFAULT_LANGUAGE = "es"  # spec §1.5: primary language Spanish (Spain)


class TTSUnavailableError(RuntimeError):
    """Raised when no real local TTS engine/voice is available."""


@dataclass(frozen=True)
class TTSResult:
    path: Path
    latency_ms: float
    first_chunk_ms: float | None
    engine: str
    voice: str
    language: str
    duration_s: float
    sample_rate: int


@dataclass(frozen=True)
class AudioChunkPCM:
    pcm16: bytes
    sample_rate: int
    latency_ms: float  # time from stream start until this chunk was ready


def default_voices_dir() -> Path:
    env = os.environ.get("VA_PIPER_VOICES_DIR")
    if env:
        return Path(env).expanduser()
    return Path.home() / "workspace" / "tools" / "piper-voices"


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?…])\s+", text.strip())
    return [p for p in parts if p]


def _wav_duration_s(path: Path) -> tuple[float, int]:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / float(w.getframerate()), w.getframerate()


class PiperTTS:
    """Piper engine with per-language voices, lazy-loaded and cached."""

    engine_name = "piper"

    def __init__(self, voices_dir: Path | str | None = None,
                 registry: dict[str, tuple[str, int | None]] | None = None):
        self.voices_dir = Path(voices_dir) if voices_dir else default_voices_dir()
        self.registry = dict(registry or VOICE_REGISTRY)
        self._voices: dict[str, object] = {}
        self._lock = threading.Lock()
        self.last_latency_ms: float | None = None
        self.last_first_chunk_ms: float | None = None

    # -- availability -----------------------------------------------------
    def voice_path(self, language: str) -> Path:
        stem, _ = self.registry[language]
        return self.voices_dir / f"{stem}.onnx"

    def available_languages(self) -> list[str]:
        return [lang for lang in self.registry if self.voice_path(lang).is_file()]

    def is_available(self, language: str = DEFAULT_LANGUAGE) -> bool:
        try:
            import piper_tts  # noqa: F401
        except ImportError:
            try:
                import piper  # noqa: F401
            except ImportError:
                return False
        return language in self.registry and self.voice_path(language).is_file()

    def _load_voice(self, language: str):
        with self._lock:
            if language not in self._voices:
                if language not in self.registry:
                    raise TTSUnavailableError(
                        f"No Piper voice registered for language {language!r}; "
                        f"registered: {sorted(self.registry)}")
                path = self.voice_path(language)
                if not path.is_file():
                    raise TTSUnavailableError(
                        f"Piper voice model missing: {path} "
                        f"(download {self.registry[language][0]}.onnx + .onnx.json "
                        f"from huggingface.co/rhasspy/piper-voices into {self.voices_dir})")
                try:
                    from piper_tts import PiperVoice
                except ImportError:
                    try:
                        from piper import PiperVoice  # older package name
                    except ImportError as exc:
                        raise TTSUnavailableError(
                            "piper-tts is not installed (pip install piper-tts)") from exc
                self._voices[language] = PiperVoice.load(str(path))
            return self._voices[language]

    def _syn_config(self, language: str):
        _, speaker_id = self.registry[language]
        try:
            from piper_tts import SynthesisConfig
        except ImportError:
            from piper import SynthesisConfig
        return SynthesisConfig(speaker_id=speaker_id)

    # -- streaming (spec §5.2) ---------------------------------------------
    def stream(self, text: str, language: str = DEFAULT_LANGUAGE,
               cancel: threading.Event | None = None) -> Iterator[AudioChunkPCM]:
        """Yield PCM16 chunks sentence-by-sentence; stop early if cancelled.

        Barge-in contract: the player stops iterating (or sets ``cancel``)
        and discards buffered audio; synthesis of further sentences never
        starts, so interruption latency is bounded by one sentence chunk.
        """
        if not text.strip():
            raise ValueError("Cannot synthesize empty text")
        voice = self._load_voice(language)
        config = self._syn_config(language)
        start = time.perf_counter()
        first = True
        for sentence in split_sentences(text):
            if cancel is not None and cancel.is_set():
                return
            for chunk in voice.synthesize(sentence, syn_config=config):
                latency = (time.perf_counter() - start) * 1000.0
                if first:
                    self.last_first_chunk_ms = latency
                    first = False
                yield AudioChunkPCM(pcm16=chunk.audio_int16_bytes,
                                    sample_rate=chunk.sample_rate,
                                    latency_ms=latency)
        self.last_latency_ms = (time.perf_counter() - start) * 1000.0

    # -- file synthesis (interfaces.TTSEngine) ------------------------------
    def synthesize_with_result(self, text: str, out_path: str | Path,
                               language: str = DEFAULT_LANGUAGE) -> TTSResult:
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        start = time.perf_counter()
        chunks = list(self.stream(text, language=language))
        if not chunks:
            raise TTSUnavailableError("Piper produced no audio chunks")
        sample_rate = chunks[0].sample_rate
        with wave.open(str(out), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sample_rate)
            for c in chunks:
                w.writeframes(c.pcm16)
        latency = (time.perf_counter() - start) * 1000.0
        self.last_latency_ms = latency
        duration, sr = _wav_duration_s(out)
        if duration <= 0:
            raise TTSUnavailableError(f"Piper wrote empty WAV: {out}")
        return TTSResult(path=out, latency_ms=latency,
                         first_chunk_ms=self.last_first_chunk_ms,
                         engine=self.engine_name,
                         voice=self.registry[language][0],
                         language=language, duration_s=duration, sample_rate=sr)

    def synthesize(self, text: str, out_path: str | Path,
                   language: str = DEFAULT_LANGUAGE) -> Path:
        return self.synthesize_with_result(text, out_path, language).path


class EspeakTTS:
    """Fallback only if the espeak-ng binary is actually present."""

    engine_name = "espeak-ng"
    _VOICES = {"es": "es", "en": "en-us", "fr": "fr"}

    def __init__(self, binary: str | None = None):
        self.binary = binary or shutil.which("espeak-ng") or shutil.which("espeak")
        self.last_latency_ms: float | None = None

    def is_available(self, language: str = DEFAULT_LANGUAGE) -> bool:
        return bool(self.binary) and language in self._VOICES

    def synthesize_with_result(self, text: str, out_path: str | Path,
                               language: str = DEFAULT_LANGUAGE) -> TTSResult:
        if not self.is_available(language):
            raise TTSUnavailableError(
                "espeak-ng binary not found; no TTS fallback available")
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        start = time.perf_counter()
        subprocess.run([self.binary, "-v", self._VOICES[language],
                        "-w", str(out), text], check=True,
                       capture_output=True, text=True, timeout=60)
        latency = (time.perf_counter() - start) * 1000.0
        self.last_latency_ms = latency
        duration, sr = _wav_duration_s(out)
        return TTSResult(path=out, latency_ms=latency, first_chunk_ms=latency,
                         engine=self.engine_name, voice=self._VOICES[language],
                         language=language, duration_s=duration, sample_rate=sr)

    def synthesize(self, text: str, out_path: str | Path,
                   language: str = DEFAULT_LANGUAGE) -> Path:
        return self.synthesize_with_result(text, out_path, language).path


class UnavailableTTS:
    """Explicit failure — never a fake/tone/silence WAV."""

    engine_name = "unavailable"

    def __init__(self, reason: str):
        self.reason = reason
        self.last_latency_ms: float | None = None

    def is_available(self, language: str = DEFAULT_LANGUAGE) -> bool:
        return False

    def synthesize(self, text: str, out_path: str | Path,
                   language: str = DEFAULT_LANGUAGE) -> Path:
        raise TTSUnavailableError(f"TTS unavailable: {self.reason}")

    synthesize_with_result = synthesize


def create_tts(voices_dir: Path | str | None = None,
               language: str = DEFAULT_LANGUAGE):
    """Best real engine available: Piper -> espeak-ng -> explicit error."""
    piper = PiperTTS(voices_dir=voices_dir)
    if piper.is_available(language):
        return piper
    espeak = EspeakTTS()
    if espeak.is_available(language):
        return espeak
    return UnavailableTTS(
        f"piper-tts/voice for {language!r} not available under "
        f"{piper.voices_dir} and no espeak-ng binary on PATH")
