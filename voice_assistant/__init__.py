"""On-premise voice AI assistant: local LLM + RAG + SIP + dashboard.

Architecture and component contracts live in ``voice_assistant.interfaces``
and ``voice_assistant.types``; see ``README.md`` and ``docs/architecture.md``.
"""

from voice_assistant.interfaces import (
    DocumentIndexer,
    LLMClient,
    RagEngine,
    STTEngine,
    TelephonyAdapter,
    TTSEngine,
)
from voice_assistant.types import (
    ChatMessage,
    Citation,
    LLMResponse,
    RagAnswer,
    StageLatency,
    Transcript,
    TranscriptSegment,
    Turn,
)

__version__ = "0.1.0"

__all__ = [
    "ChatMessage",
    "Citation",
    "DocumentIndexer",
    "LLMClient",
    "LLMResponse",
    "RagAnswer",
    "RagEngine",
    "STTEngine",
    "StageLatency",
    "TTSEngine",
    "TelephonyAdapter",
    "Transcript",
    "TranscriptSegment",
    "Turn",
    "__version__",
]
