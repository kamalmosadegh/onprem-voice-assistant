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
decoded, with time-to-first-segment measured. :class:`PartialTranscriber`
adds partial hypotheses while the caller is still speaking (decode of the
buffer-so-far on a background thread, overlapping speech instead of the
post-speech budget); the final transcript is still a full decode of the
complete utterance -- partials are for speculative retrieval/UI, never
spoken or answered from directly.

Model-size / language defaults (latency lane, measured 2026-12-15 on the
shared 1.5-CPU VM under load, 2.3 s Spanish question, language pinned):
tiny ~1.1 s (mangles words: "igual es el horario de la crínica"),
base ~1.5 s ("cual es el horario de la crínica al sábado" -- keywords
intact, occasional word errors), small ~4.3 s (verbatim). On the 7.2 s
demo utterance base and small were both near-verbatim (2.1 s vs 4.1 s).
Default is therefore ``base``: the only size that can fit the 1-1.5 s
budget on modest CPU while keeping retrieval keywords. Same-conditions
A/B on this VM (2.3 s question, dead Ollama, pipeline TTFA, phrase
cache disabled so repeats cannot flatter the number): before
(small + auto-language + per-turn localhost probe + full-file TTS)
~6.0 s to first audio / ~8.1 s full; after (base + pinned + breaker +
sentence-streamed TTS) ~1.9 s TTFA (STT ~1.42 s + first TTS chunk
~0.48 s); after with small ~3.9 s, tiny ~1.13 s. Add the 500 ms
endpointing hangover for caller-perceived latency from speech end.
This VM is a shared 1.5-CPU box under parallel load, so these are
pessimistic vs dedicated employer hardware -- but on THIS machine the
1.5 s target is met only by tiny, whose Spanish errors are above. Accuracy check on 5 Piper-Spanish questions through the RAG
pipeline: base and small each answered 2/5, tiny 1/5 -- the remaining
refusals were retrieval-threshold failures on near-verbatim transcripts,
not STT errors, so the RAG gate is the bigger correctness bottleneck.
Set ``VA_STT_MODEL=small`` when accuracy beats latency (names, numbers,
appointment details) or on GPU/faster CPU; ``tiny`` only for keyword
routing. Language is pinned to Spanish by default (``VA_STT_LANGUAGE``):
auto-detection cost a measured extra ~0.8 s (tiny) to ~2.6 s (small) per
utterance on this VM. Set ``VA_STT_LANGUAGE=auto`` for genuinely
multilingual lines and pay that cost knowingly, or pass ``language=``
per call when the caller's language is already known.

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
                 download_root: Path | str | None = None,
                 language: str | None = None,
                 cpu_threads: int | None = None):
        # Default "base", not "small": see module docstring for the
        # measured size/latency/accuracy trade-off.
        self.model_size = model_size or os.environ.get("VA_STT_MODEL", "base")
        self.device = device
        self.compute_type = compute_type
        self.download_root = Path(download_root) if download_root else default_model_dir()
        # Pinned language by default ("es"); "auto" restores per-utterance
        # detection at its measured latency cost.
        self.language = language or os.environ.get("VA_STT_LANGUAGE", DEFAULT_LANGUAGE)
        # 0 = CTranslate2 default. Measured on this VM: 1/2/4 threads were
        # within noise of each other for base; exposed for bigger hardware.
        self.cpu_threads = cpu_threads if cpu_threads is not None else int(
            os.environ.get("VA_STT_CPU_THREADS", "0") or 0)
        self._model = None
        self._lock = threading.Lock()
        self.last_latency_ms: float | None = None
        self.last_first_segment_ms: float | None = None

    def _resolve_language(self, language: str | None) -> str | None:
        """Explicit arg wins; else pinned default; "auto" -> detection."""
        chosen = language if language is not None else self.language
        return None if (chosen or "").lower() == "auto" else chosen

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
                    cpu_threads=self.cpu_threads,
                    download_root=str(self.download_root))
            return self._model

    def warm_up(self) -> float:
        """Load the model + run a 0.5 s silent decode; returns elapsed ms.

        First-turn model load measured ~2 s (tiny) to ~10 s (small, under
        load) -- that cost belongs at startup, not on the first caller.
        Safe to call repeatedly; subsequent calls are ~free.
        """
        start = time.perf_counter()
        model = self._load()
        try:
            import numpy as np
            segments, _ = model.transcribe(
                np.zeros(8000, dtype=np.float32),
                language=self._resolve_language(None), beam_size=1,
                **_DECODE_KWARGS)
            for _ in segments:
                pass
        except Exception:
            pass  # load already done; a warm-up decode failure is not fatal
        return (time.perf_counter() - start) * 1000.0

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
            str(path), language=self._resolve_language(language),
            beam_size=1, **_DECODE_KWARGS)
        for seg in segments:
            yield (TranscriptSegment(text=seg.text.strip(),
                                     start_s=float(seg.start),
                                     end_s=float(seg.end),
                                     confidence=None),
                   (time.perf_counter() - start) * 1000.0)

    def _decode(self, audio, language: str | None,
                audio_path: str | None = None) -> STTResult:
        """Shared decode for file paths and in-memory PCM (float32 16 kHz)."""
        model = self._load()
        resolved = self._resolve_language(language)
        start = time.perf_counter()
        segments_iter, info = model.transcribe(
            audio, language=resolved, beam_size=1, **_DECODE_KWARGS)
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
        detected = getattr(info, "language", None) or resolved or DEFAULT_LANGUAGE
        transcript = Transcript(
            text=" ".join(s.text for s in segments).strip(),
            language=detected,
            confidence=getattr(info, "language_probability", None),
            duration_s=getattr(info, "duration", None),
            segments=tuple(segments),
            audio_path=audio_path)
        return STTResult(transcript=transcript, latency_ms=latency,
                         first_segment_ms=first_ms, engine=self.engine_name,
                         language=detected,
                         language_probability=getattr(
                             info, "language_probability", None))

    def transcribe_with_result(self, audio_path: str | Path,
                               language: str | None = None) -> STTResult:
        """Transcribe a file. ``language=None`` uses the pinned default
        (Spanish unless configured otherwise); pass ``"auto"`` for
        per-utterance detection (spec §4.2, measurably slower)."""
        path = Path(audio_path)
        if not path.is_file():
            raise FileNotFoundError(f"Audio file not found: {path}")
        return self._decode(str(path), language, audio_path=str(path))

    def transcribe_pcm16(self, pcm16: bytes, sample_rate: int = 16000,
                         language: str | None = None) -> STTResult:
        """Transcribe in-memory mono PCM16 without a temp file / decode.

        Telephony frames (8 kHz SIP, resampled here) and VAD buffers feed
        straight in; avoids WAV write + PyAV decode on the turn path.
        """
        return self._decode(pcm16_to_float32_16k(pcm16, sample_rate), language)

    def transcribe(self, audio_path: str | Path,
                   language: str | None = None) -> Transcript:
        return self.transcribe_with_result(audio_path, language).transcript


def pcm16_to_float32_16k(pcm16: bytes, sample_rate: int = 16000):
    """Mono PCM16 bytes -> float32 numpy array at 16 kHz (linear resample)."""
    import numpy as np
    samples = np.frombuffer(pcm16[: len(pcm16) - (len(pcm16) % 2)],
                            dtype=np.int16).astype(np.float32) / 32768.0
    if sample_rate == 16000 or samples.size == 0:
        return samples
    target = max(1, int(round(samples.size * 16000 / sample_rate)))
    positions = np.linspace(0, samples.size - 1, target)
    return np.interp(positions, np.arange(samples.size), samples).astype(np.float32)


class PartialTranscriber:
    """Partial hypotheses while the caller is still speaking.

    Feed PCM16 frames as they arrive; once at least ``min_new_ms`` of new
    audio has accumulated (and no decode is running), the buffer-so-far is
    decoded on a background thread -- CPU that would otherwise idle during
    speech. ``latest_partial`` is therefore ready for speculative
    retrieval before endpointing fires. Honest limits: each partial
    re-decodes the whole buffer (whisper has no incremental state), so on
    a saturated CPU partials compete with the final decode; keep
    ``min_new_ms`` >= 1000 on small machines. ``final()`` always decodes
    the complete utterance -- partials are never answered from.
    """

    def __init__(self, stt: FasterWhisperSTT, sample_rate: int = 16000,
                 min_new_ms: int = 1000, language: str | None = None):
        self.stt = stt
        self.sample_rate = sample_rate
        self.min_new_bytes = sample_rate * 2 * min_new_ms // 1000
        self.language = language
        self._buffer = bytearray()
        self._decoded_bytes = 0
        self._lock = threading.Lock()
        self._decoding = False
        self.latest_partial: str = ""
        self.partial_count = 0
        self.last_partial_ms: float | None = None

    def feed(self, pcm16: bytes) -> None:
        with self._lock:
            self._buffer.extend(pcm16)
            due = (len(self._buffer) - self._decoded_bytes >= self.min_new_bytes
                   and not self._decoding)
            if due:
                self._decoding = True
                snapshot = bytes(self._buffer)
        if due:
            threading.Thread(target=self._decode_partial, args=(snapshot,),
                             daemon=True, name="stt-partial").start()

    def _decode_partial(self, snapshot: bytes) -> None:
        try:
            result = self.stt.transcribe_pcm16(
                snapshot, self.sample_rate, language=self.language)
            with self._lock:
                self.latest_partial = result.transcript.text
                self._decoded_bytes = len(snapshot)
                self.partial_count += 1
                self.last_partial_ms = result.latency_ms
        except Exception:
            pass  # a failed partial must never break the call; final() decides
        finally:
            with self._lock:
                self._decoding = False

    def final(self) -> STTResult:
        """Full decode of everything fed so far (the authoritative text)."""
        with self._lock:
            snapshot = bytes(self._buffer)
        return self.stt.transcribe_pcm16(
            snapshot, self.sample_rate, language=self.language)

    def reset(self) -> None:
        with self._lock:
            self._buffer.clear()
            self._decoded_bytes = 0
            self.latest_partial = ""
            self.partial_count = 0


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


def create_stt(model_size: str | None = None, language: str | None = None):
    """Best real engine available: faster-whisper -> whisper.cpp -> error."""
    fw = FasterWhisperSTT(model_size=model_size, language=language)
    if fw.is_available():
        return fw
    cpp = WhisperCppSTT()
    if cpp.is_available():
        return cpp
    return UnavailableSTT(
        "faster-whisper not installed and no whisper.cpp binary+model present")
