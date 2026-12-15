"""Voice turn pipeline: STT -> answer -> streaming TTS (spec §5 latency).

The 1-1.5 s budget is end-of-speech to FIRST audible response, so this
module optimises and measures time-to-first-audio (TTFA), not time to
finish speaking the whole answer. Parallelism used, and why it is safe:

1. LLM reachability probe runs on a background thread *while* STT decodes.
   With the llm.py circuit breaker a dead endpoint normally costs ~0 ms,
   but the first turn after startup / TTL expiry would otherwise pay the
   probe serially. The probe result is advisory only -- the answer path
   still fails over to the extractive fallback on its own.
2. Answer production runs on a background thread feeding a sentence
   queue. With ``answer_stream_fn`` (e.g. LLMClient.chat_stream) each
   complete sentence goes to TTS while the model generates the rest;
   with a plain ``answer_fn`` the finished answer is sentence-split the
   same way. TTS therefore starts after the first sentence, never after
   the whole answer.
3. If no answer sentence is ready within ``filler_delay_ms`` of the
   transcript, a pre-synthesized filler ("Un momento, por favor.", see
   PiperTTS.warm_up phrase cache) is spoken first. This bounds *perceived*
   latency when a live LLM is slow; it never triggers on the instant
   extractive path. Disable with ``filler_delay_ms=None``.
4. ``warm_up()`` loads STT + TTS + probes the LLM in parallel at startup
   so model-load seconds never land on the first caller.

What is deliberately NOT parallelised: STT and TTS inference on the same
small CPU (they would contend and both slow down), and answering from
partial transcripts (speculative retrieval may use stt.PartialTranscriber,
but the spoken answer always waits for the final transcript).

Timing is reported per turn (TurnTiming) with first-audio split into
filler vs answer audio, so filler can never disguise a slow answer in
the numbers.
"""

from __future__ import annotations

import queue
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

from voice_assistant.tts import split_for_streaming

FILLER_TEXT = {
    "es": "Un momento, por favor.",
    "en": "One moment, please.",
    "fr": "Un instant, s'il vous plaît.",
}

_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+(?=[¿¡A-ZÁÉÍÓÚÑ0-9\"«])")


def sentences_from_deltas(deltas: Iterator[str]) -> Iterator[str]:
    """Reassemble a token-delta stream into complete sentences."""
    buffer = ""
    for delta in deltas:
        buffer += delta
        while True:
            match = _SENTENCE_END.search(buffer)
            if match:
                sentence, buffer = buffer[:match.start() + 1], buffer[match.end():]
                if sentence.strip():
                    yield sentence.strip()
                continue
            # Sentence ending exactly at a delta boundary ("...dos. " then
            # the model pauses): emit now instead of waiting for the next
            # delta -- that wait is precisely the latency being removed.
            if re.search(r"[.!?…]\s+$", buffer) and buffer.strip():
                yield buffer.strip()
                buffer = ""
            break
    if buffer.strip():
        yield buffer.strip()


@dataclass
class TurnTiming:
    stt_ms: float | None = None
    answer_first_sentence_ms: float | None = None  # from turn start
    first_audio_ms: float | None = None            # incl. filler
    first_answer_audio_ms: float | None = None     # excl. filler (the §5.1 number)
    total_ms: float | None = None                  # until last chunk yielded
    filler_used: bool = False
    llm_reachable: bool | None = None


@dataclass
class TurnStream:
    """Iterable of audio chunks; metadata fills in as it is consumed."""

    _chunks: Iterator[Any]
    timing: TurnTiming = field(default_factory=TurnTiming)
    transcript: str = ""
    language: str = "es"
    answer_text: str = ""
    answer_mode: str | None = None

    def __iter__(self) -> Iterator[Any]:
        return self._chunks


class VoicePipeline:
    """One caller turn: audio in, streaming audio chunks out.

    ``answer_fn(question, lang)`` returns an Answer-like object / dict /
    str (e.g. RagPipeline.answer adapted, or llm.answer_with_fallback).
    ``answer_stream_fn(question, lang)`` optionally yields text deltas
    (e.g. grounded LLM streaming) and takes precedence when given.
    Engines are duck-typed: stt.transcribe[_pcm16], tts.stream.
    """

    def __init__(self, stt: Any, tts: Any,
                 answer_fn: Optional[Callable[[str, str], Any]] = None,
                 answer_stream_fn: Optional[Callable[[str, str], Iterator[str]]] = None,
                 llm_client: Any = None,
                 filler_delay_ms: float | None = 900.0):
        if answer_fn is None and answer_stream_fn is None:
            raise ValueError("VoicePipeline needs answer_fn or answer_stream_fn")
        self.stt = stt
        self.tts = tts
        self.answer_fn = answer_fn
        self.answer_stream_fn = answer_stream_fn
        self.llm_client = llm_client
        self.filler_delay_ms = filler_delay_ms

    # -- startup ----------------------------------------------------------
    def warm_up(self, language: str = "es") -> dict[str, float]:
        """Parallel warm-up of STT, TTS and the LLM probe; per-stage ms."""
        results: dict[str, float] = {}

        def run(name: str, fn: Callable[[], Any]) -> None:
            start = time.perf_counter()
            try:
                fn()
            except Exception:
                pass  # warm-up failure surfaces properly on the first turn
            results[name] = (time.perf_counter() - start) * 1000.0

        jobs = []
        if hasattr(self.stt, "warm_up"):
            jobs.append(("stt", self.stt.warm_up))
        if hasattr(self.tts, "warm_up"):
            jobs.append(("tts", lambda: self.tts.warm_up(language)))
        if self.llm_client is not None:
            jobs.append(("llm_probe", self.llm_client.health_check))
        threads = [threading.Thread(target=run, args=job, daemon=True)
                   for job in jobs]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        return results

    # -- one turn -----------------------------------------------------------
    def run_turn(self, audio_path: str | Path | None = None,
                 pcm16: bytes | None = None, sample_rate: int = 16000,
                 language: str = "es",
                 cancel: threading.Event | None = None) -> TurnStream:
        stream = TurnStream(_chunks=iter(()), language=language)
        stream._chunks = self._run(stream, audio_path, pcm16, sample_rate,
                                   language, cancel)
        return stream

    def _transcribe(self, audio_path, pcm16, sample_rate, language) -> str:
        if pcm16 is not None and hasattr(self.stt, "transcribe_pcm16"):
            result = self.stt.transcribe_pcm16(pcm16, sample_rate,
                                               language=language)
            return result.transcript.text
        if audio_path is None:
            raise ValueError("run_turn needs audio_path or pcm16")
        transcript = self.stt.transcribe(audio_path, language=language)
        return transcript.text if hasattr(transcript, "text") else str(transcript)

    def _produce_sentences(self, question: str, language: str,
                           out: "queue.Queue[Any]", stream: TurnStream) -> None:
        try:
            if self.answer_stream_fn is not None:
                for sentence in sentences_from_deltas(
                        self.answer_stream_fn(question, language)):
                    stream.answer_text += (" " if stream.answer_text else "") + sentence
                    out.put(sentence)
            else:
                result = self.answer_fn(question, language)  # type: ignore[misc]
                if isinstance(result, dict):
                    text = str(result.get("text") or result.get("answer") or "")
                    stream.answer_mode = result.get("mode")
                elif isinstance(result, str):
                    text = result
                else:
                    text = str(getattr(result, "text", result))
                    stream.answer_mode = getattr(result, "mode", None)
                stream.answer_text = text
                for sentence in split_for_streaming(text):
                    out.put(sentence)
        except Exception as exc:  # surfaced to the consumer, never swallowed
            out.put(exc)
        finally:
            out.put(None)

    def _run(self, stream: TurnStream, audio_path, pcm16, sample_rate,
             language: str, cancel) -> Iterator[Any]:
        timing = stream.timing
        start = time.perf_counter()

        def elapsed_ms() -> float:
            return (time.perf_counter() - start) * 1000.0

        # 1. Probe overlaps STT decode (advisory only).
        if self.llm_client is not None:
            def probe() -> None:
                try:
                    timing.llm_reachable = bool(self.llm_client.health_check())
                except Exception:
                    timing.llm_reachable = False
            threading.Thread(target=probe, daemon=True,
                             name="llm-probe").start()

        # 2. STT (authoritative final transcript).
        stream.transcript = self._transcribe(audio_path, pcm16,
                                             sample_rate, language)
        timing.stt_ms = elapsed_ms()

        # 3. Answer sentences produced concurrently; TTS per sentence.
        sentences: "queue.Queue[Any]" = queue.Queue()
        threading.Thread(
            target=self._produce_sentences,
            args=(stream.transcript, language, sentences, stream),
            daemon=True, name="answer-producer").start()

        filler_deadline = None
        if self.filler_delay_ms is not None:
            filler_deadline = time.monotonic() + self.filler_delay_ms / 1000.0
        while True:
            if cancel is not None and cancel.is_set():
                break
            timeout = None
            if filler_deadline is not None and not timing.filler_used \
                    and timing.first_answer_audio_ms is None:
                timeout = max(0.0, filler_deadline - time.monotonic())
            try:
                item = sentences.get(timeout=timeout)
            except queue.Empty:
                # Answer is slow: cover with the cached filler, once.
                timing.filler_used = True
                for chunk in self.tts.stream(
                        FILLER_TEXT.get(language, FILLER_TEXT["es"]),
                        language=language, cancel=cancel):
                    if timing.first_audio_ms is None:
                        timing.first_audio_ms = elapsed_ms()
                    yield chunk
                continue
            if item is None:
                break
            if isinstance(item, Exception):
                raise item
            if timing.answer_first_sentence_ms is None:
                timing.answer_first_sentence_ms = elapsed_ms()
            for chunk in self.tts.stream(item, language=language,
                                         cancel=cancel):
                if timing.first_audio_ms is None:
                    timing.first_audio_ms = elapsed_ms()
                if timing.first_answer_audio_ms is None:
                    timing.first_answer_audio_ms = elapsed_ms()
                yield chunk
        timing.total_ms = elapsed_ms()
