"""Component interfaces every engineer codes against.

Each component is a ``typing.Protocol``: an implementation satisfies it by
having the right methods, with no inheritance required. That keeps fakes
trivial in tests and lets engines be swapped (e.g. faster-whisper vs.
whisper.cpp, Piper vs. Coqui) without touching the pipeline.

Ownership (implementations live in teammate-owned modules, not here):

- ``STTEngine``        -> ``voice_assistant/stt.py``
- ``TTSEngine``        -> ``voice_assistant/tts.py``
- ``LLMClient``        -> ``voice_assistant/llm.py``
- ``RagEngine``        -> ``voice_assistant/rag.py``
- ``TelephonyAdapter`` -> ``voice_assistant/telephony.py``
- dashboard            -> ``voice_assistant/dashboard/``

Conventions for all implementations:

- Synchronous methods. CPU-bound engines (STT/TTS) should be called from
  the pipeline via ``asyncio.to_thread`` so the FastAPI event loop and
  the SIP stack never block on inference.
- Raise on failure; never return an empty/placeholder result silently.
  The pipeline catches, records ``Turn.error``, and plays a fallback.
- No secrets in code or logs. Read credentials from ``Settings`` only.
- English-only user-facing text.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol, runtime_checkable

from voice_assistant.types import ChatMessage, LLMResponse, RagAnswer, Transcript

AudioPath = str | Path

# Called by a TelephonyAdapter when a caller utterance is ready, and when
# a call ends. The pipeline registers these; adapters must not block in
# the callback (hand off to a queue / thread if needed).
OnUtterance = Callable[[str, AudioPath], None]  # (call_id, audio_path)
OnCallEnded = Callable[[str], None]  # (call_id,)


@runtime_checkable
class STTEngine(Protocol):
    """Speech-to-text: caller audio file -> transcript."""

    def transcribe(self, audio_path: AudioPath) -> Transcript:
        """Transcribe the audio file at ``audio_path`` (WAV preferred)."""
        ...


@runtime_checkable
class TTSEngine(Protocol):
    """Text-to-speech: answer text -> audio file."""

    def synthesize(self, text: str, out_path: AudioPath) -> Path:
        """Write speech for ``text`` to ``out_path``; return the path written."""
        ...


@runtime_checkable
class LLMClient(Protocol):
    """Chat client for a local LLM (Ollama / llama.cpp / vLLM, OpenAI-style API)."""

    def chat(self, messages: Sequence[ChatMessage]) -> LLMResponse:
        """Send a conversation and return the model's reply."""
        ...


@runtime_checkable
class RagEngine(Protocol):
    """Retrieval-augmented answering over the customer's documents."""

    def answer(self, question: str) -> RagAnswer:
        """Answer ``question`` grounded in indexed documents, with citations.

        When nothing relevant is retrieved, return ``grounded=False`` with
        an honest fallback text instead of hallucinating an answer.
        """
        ...


@runtime_checkable
class DocumentIndexer(Protocol):
    """Optional companion to ``RagEngine`` for building the index.

    Kept separate so a read-only RAG engine (pre-built index shipped to
    the customer) still satisfies ``RagEngine`` alone.
    """

    def ingest(self, document_path: AudioPath) -> int:
        """Index one document; return the number of chunks added."""
        ...


@runtime_checkable
class TelephonyAdapter(Protocol):
    """SIP telephony boundary: calls in, answer audio out.

    The adapter owns the SIP stack and RTP/media handling. It knows
    nothing about STT/RAG/TTS; it only moves audio files and call events
    across this boundary, which is what makes a fake adapter (WAV files
    in a folder) possible for demos and tests without a PBX.
    """

    def start(self) -> None:
        """Start listening/registering for calls. Non-blocking."""
        ...

    def stop(self) -> None:
        """Stop accepting calls and release the SIP registration."""
        ...

    def on_utterance(self, callback: OnUtterance) -> None:
        """Register the callback fired with (call_id, audio_path) per utterance."""
        ...

    def on_call_ended(self, callback: OnCallEnded) -> None:
        """Register the callback fired with (call_id,) when a call ends."""
        ...

    def play_audio(self, call_id: str, audio_path: AudioPath) -> None:
        """Play an audio file to the caller on ``call_id``."""
        ...

    def hangup(self, call_id: str) -> None:
        """End the call ``call_id``."""
        ...
