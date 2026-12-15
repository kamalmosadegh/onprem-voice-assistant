"""Shared data types passed between voice-assistant components.

These dataclasses are the contract between STT, RAG, LLM, TTS, telephony,
and the dashboard. Teammate modules should import from here instead of
inventing their own shapes, so a ``Turn`` can flow end to end unchanged.

All types are plain dataclasses with no third-party dependencies, so they
can be constructed in tests without installing any engine.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

Role = Literal["system", "user", "assistant", "tool"]


@dataclass(frozen=True)
class TranscriptSegment:
    """One timed slice of a transcript (e.g. a Whisper segment)."""

    text: str
    start_s: float
    end_s: float
    confidence: float | None = None


@dataclass(frozen=True)
class Transcript:
    """Result of speech-to-text for one caller utterance."""

    text: str
    language: str = "en"
    confidence: float | None = None
    duration_s: float | None = None
    segments: tuple[TranscriptSegment, ...] = ()
    audio_path: str | Path | None = None


@dataclass(frozen=True)
class ChatMessage:
    """One message in an LLM chat-completions style conversation."""

    role: Role
    content: str


@dataclass(frozen=True)
class LLMResponse:
    """Result of one LLM chat call."""

    text: str
    model: str = ""
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    finish_reason: str | None = None


@dataclass(frozen=True)
class Citation:
    """A source chunk backing (part of) a RAG answer.

    ``source`` is a human-readable document name or path shown in the
    dashboard; ``chunk_id`` is the stable id inside the index.
    """

    source: str
    chunk_id: str
    text: str
    score: float | None = None
    page: int | None = None


@dataclass(frozen=True)
class RagAnswer:
    """Answer to a question, with the citations it is grounded in.

    ``grounded`` is False when retrieval found nothing usable and the
    answer is a fallback (e.g. "I don't know") rather than document-backed.
    """

    text: str
    citations: tuple[Citation, ...] = ()
    grounded: bool = False
    question: str = ""


@dataclass(frozen=True)
class StageLatency:
    """Wall-clock time spent in one pipeline stage, in milliseconds."""

    stage: str  # e.g. "stt", "rag", "llm", "tts", "telephony"
    duration_ms: float
    detail: str = ""


@dataclass
class Turn:
    """One full caller turn: audio in, answer audio out, with timings.

    Mutable on purpose: the pipeline fills fields in as stages complete,
    and the dashboard reads the finished turn for its latency breakdown.
    """

    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: float = field(default_factory=time.time)
    caller_id: str | None = None
    input_audio_path: str | Path | None = None
    transcript: Transcript | None = None
    answer: RagAnswer | None = None
    output_audio_path: str | Path | None = None
    latencies: list[StageLatency] = field(default_factory=list)
    error: str | None = None

    def record(self, stage: str, duration_ms: float, detail: str = "") -> None:
        """Append a stage timing to this turn."""
        self.latencies.append(
            StageLatency(stage=stage, duration_ms=duration_ms, detail=detail)
        )

    @property
    def total_ms(self) -> float:
        """Sum of recorded stage latencies (not wall-clock turn time)."""
        return sum(item.duration_ms for item in self.latencies)

    def latency_for(self, stage: str) -> float | None:
        """Total milliseconds recorded for ``stage``, or None if absent."""
        matches = [item.duration_ms for item in self.latencies if item.stage == stage]
        return sum(matches) if matches else None
