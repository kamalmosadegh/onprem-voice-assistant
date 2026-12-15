"""Local speech-to-text (spec §2.1, §4 multilingual, §5 latency).

Primary engine: faster-whisper (CTranslate2, MIT, fully local CPU/GPU).
Multilingual model (not ``.en``) so Spanish (primary), English and French
are auto-detected per utterance (spec §4.2); detected language +
probability are returned so the pipeline can switch TTS voice and keep
summaries in Spanish. Pass ``language="es"`` to pin when known — pinning
is also faster and more accurate for the primary language.

Fallback order: faster-whisper -> whisper.cpp binary+model (if present)
-> explicit ``STTUnavailableError``. Transcripts are NEVER faked.

Streaming (spec §5.2): faster-whisper decodes segment-by-segment;
:meth:`FasterWhisperSTT.transcribe_segments` yields each segment as it is
decoded, with time-to-first-segment measured. True word-level streaming
would need a chunked/partial-hypothesis layer on top (documented, not
claimed here).

Every call measures wall-clock ``latency_ms`` against the spec §5.1
budget of 1-1.5 s end-of-speech to first audible response (STT is one
stage of that budget; see tests for measured numbers on this machine).

Satisfies ``interfaces.STTEngine`` (``transcribe(audio_path) -> Transcript``)
and works standalone if the scaffold package is absent.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

try:  # scaffold types (teammate-owned)
    from voice_assistant.types import Transcript, TranscriptSegment
except Exception:  # standalone fallback, same shape
    @dataclass(frozen=True)
    class TranscriptSegment:  # type: ignore[no-redef]
        text: str
        start_s: float
        end_s: float
        confidence: float | None = None

    @dataclass(frozen=True)
    class Transcript:  # type: ignore[no-redef]
        text: str
        language: str = "en"
        confidence: float | None = None
        duration_s: float | None = None
        segments: tuple = ()
        audio_path: str | Path | None = None


SUPPORTED_LANGUAGES = ("es", "en", "fr")  # spec §4.1
DEFAULT_LANGUAGE = "es"

# Measured 2026-12-15 on the 4-core VM (small/int8): with the library
# defaults (vad_filter=False, temperature fallback ladder) 3 s of pure
# white noise took 63-75 s and hallucinated garbage text, and 3 s of
# silence took ~5.5 s. vad.py endpointing gates live calls, but any
# noise burst that passes it must not hang the turn for a minute.
# vad_filter=True (Silero inside faster-whisper) + temperature=0 (no
# fallback retries) + condition_on_previous_text=False: noise 2.8-3.2 s
# empty, silence 2.4-2.7 s empty, real es/en/fr speech transcripts and
# latency unchanged. Endpointing/barge-in remain vad.py's job (§2.4).
_DECODE_KWARGS = dict(vad_filter=True, temperature=0.0,
                      condition_on_previous_text=False)


class STTUnavailableError(RuntimeError):
    """Raised when no real local STT engine/model is available."""


@dataclass(frozen=True)
class STTResult:
    transcript: Transcript
    latency_ms: float
    first_segment_ms: float | None
    engine: str
    language: str
    language_probability: float | None


def default_model_dir() -> Path:
    env = os.environ.get("VA_WHISPER_MODEL_DIR")
    if env:
        return Path(env).expanduser()
    return Path.home() / "workspace" / "tools" / "whisper-models"


class FasterWhisperSTT:
    """faster-whisper engine, lazy model load, int8 CPU by default."""

    engine_name = "faster-whisper"

    def __init__(self, model_size: str | None = None, device: str = "cpu",
                 compute_type: str = "int8",
                 download_root: Path | str | None = None):
        self.model_size = model_size or os.environ.get("VA_STT_MODEL", "small")
        self.device = device
        self.compute_type = compute_type
        self.download_root = Path(download_root) if download_root else default_model_dir()
        self._model = None
        self._lock = threading.Lock()
        self.last_latency_ms: float | None = None
        self.last_first_segment_ms: float | None = None

    def is_available(self) -> bool:
        try:
            import faster_whisper  # noqa: F401
            return True
        except ImportError:
            return False

    def _load(self):
        with self._lock:
            if self._model is None:
                try:
                    from faster_whisper import WhisperModel
                except ImportError as exc:
                    raise STTUnavailableError(
                        "faster-whisper is not installed "
                        "(pip install faster-whisper)") from exc
                self.download_root.mkdir(parents=True, exist_ok=True)
                self._model = WhisperModel(
                    self.model_size, device=self.device,
                    compute_type=self.compute_type,
                    download_root=str(self.download_root))
            return self._model

    def transcribe_segments(self, audio_path: str | Path,
                            language: str | None = None
                            ) -> Iterator[tuple[TranscriptSegment, float]]:
        """Yield (segment, ms_since_start) as segments decode (streaming)."""
        path = Path(audio_path)
        if not path.is_file():
            raise FileNotFoundError(f"Audio file not found: {path}")
        model = self._load()
        start = time.perf_counter()
        segments, _info = model.transcribe(
            str(path), language=language, beam_size=1, **_DECODE_KWARGS)
        for seg in segments:
            yield (TranscriptSegment(text=seg.text.strip(),
                                     start_s=float(seg.start),
                                     end_s=float(seg.end),
                                     confidence=None),
                   (time.perf_counter() - start) * 1000.0)

    def transcribe_with_result(self, audio_path: str | Path,
                               language: str | None = None) -> STTResult:
        """Transcribe; ``language=None`` auto-detects (spec §4.2)."""
        path = Path(audio_path)
        if not path.is_file():
            raise FileNotFoundError(f"Audio file not found: {path}")
        model = self._load()
        start = time.perf_counter()
        segments_iter, info = model.transcribe(
            str(path), language=language, beam_size=1, **_DECODE_KWARGS)
        segments: list[TranscriptSegment] = []
        first_ms: float | None = None
        for seg in segments_iter:
            if first_ms is None:
                first_ms = (time.perf_counter() - start) * 1000.0
            if seg.text.strip():
                segments.append(TranscriptSegment(
                    text=seg.text.strip(), start_s=float(seg.start),
                    end_s=float(seg.end), confidence=None))
        latency = (time.perf_counter() - start) * 1000.0
        self.last_latency_ms = latency
        self.last_first_segment_ms = first_ms
        detected = getattr(info, "language", None) or language or DEFAULT_LANGUAGE
        transcript = Transcript(
            text=" ".join(s.text for s in segments).strip(),
            language=detected,
            confidence=getattr(info, "language_probability", None),
            duration_s=getattr(info, "duration", None),
            segments=tuple(segments),
            audio_path=str(path))
        return STTResult(transcript=transcript, latency_ms=latency,
                         first_segment_ms=first_ms, engine=self.engine_name,
                         language=detected,
                         language_probability=getattr(
                             info, "language_probability", None))

    def transcribe(self, audio_path: str | Path,
                   language: str | None = None) -> Transcript:
        return self.transcribe_with_result(audio_path, language).transcript


class WhisperCppSTT:
    """whisper.cpp binary fallback, only if binary + ggml model exist."""

    engine_name = "whisper.cpp"

    def __init__(self, binary: str | None = None,
                 model_path: Path | str | None = None):
        self.binary = binary or shutil.which("whisper-cli") or shutil.which("whisper.cpp") \
            or shutil.which("main")
        env_model = os.environ.get("VA_WHISPER_CPP_MODEL")
        self.model_path = Path(model_path or env_model) if (model_path or env_model) else None
        self.last_latency_ms: float | None = None

    def is_available(self) -> bool:
        return bool(self.binary) and bool(self.model_path) and self.model_path.is_file()

    def transcribe_with_result(self, audio_path: str | Path,
                               language: str | None = None) -> STTResult:
        if not self.is_available():
            raise STTUnavailableError(
                "whisper.cpp binary/model not present "
                f"(binary={self.binary}, model={self.model_path})")
        path = Path(audio_path)
        if not path.is_file():
            raise FileNotFoundError(f"Audio file not found: {path}")
        start = time.perf_counter()
        cmd = [self.binary, "-m", str(self.model_path), "-f", str(path),
               "-nt", "-l", language or "auto"]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if proc.returncode != 0:
            raise STTUnavailableError(f"whisper.cpp failed: {proc.stderr[-500:]}")
        latency = (time.perf_counter() - start) * 1000.0
        self.last_latency_ms = latency
        text = proc.stdout.strip()
        transcript = Transcript(text=text, language=language or DEFAULT_LANGUAGE,
                                audio_path=str(path))
        return STTResult(transcript=transcript, latency_ms=latency,
                         first_segment_ms=latency, engine=self.engine_name,
                         language=transcript.language, language_probability=None)

    def transcribe(self, audio_path: str | Path,
                   language: str | None = None) -> Transcript:
        return self.transcribe_with_result(audio_path, language).transcript


class UnavailableSTT:
    """Explicit failure — never a fake transcript."""

    engine_name = "unavailable"

    def __init__(self, reason: str):
        self.reason = reason
        self.last_latency_ms: float | None = None

    def is_available(self) -> bool:
        return False

    def transcribe(self, audio_path: str | Path,
                   language: str | None = None) -> Transcript:
        raise STTUnavailableError(f"STT unavailable: {self.reason}")

    transcribe_with_result = transcribe


def create_stt(model_size: str | None = None):
    """Best real engine available: faster-whisper -> whisper.cpp -> error."""
    fw = FasterWhisperSTT(model_size=model_size)
    if fw.is_available():
        return fw
    cpp = WhisperCppSTT()
    if cpp.is_available():
        return cpp
    return UnavailableSTT(
        "faster-whisper not installed and no whisper.cpp binary+model present")
