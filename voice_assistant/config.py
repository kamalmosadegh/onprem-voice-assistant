"""Application settings, loaded from environment variables.

Every value can be set via an env var prefixed ``VA_`` (see
``.env.example``). Defaults target a fully local, zero-cost demo:
a local LLM server, local model files, and local directories.
No real secrets belong in this file or in ``.env.example``; secret
fields use ``SecretStr`` so they never print in logs or reprs.

``pydantic-settings`` is deliberately not a dependency (keeps the core
install to fastapi/uvicorn/httpx/pydantic), so env parsing is explicit
in ``Settings.from_env``.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Mapping

from pydantic import BaseModel, Field, SecretStr, field_validator

ENV_PREFIX = "VA_"


class Settings(BaseModel):
    """Runtime configuration for the voice assistant."""

    # App / dashboard API
    app_name: str = "voice-assistant"
    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    log_level: str = "INFO"
    data_dir: Path = Path("data")
    audio_dir: Path = Path("data/audio")

    # Local LLM (OpenAI-compatible endpoint: Ollama, llama.cpp, vLLM, ...)
    llm_base_url: str = "http://127.0.0.1:11434/v1"
    llm_model: str = "qwen2.5:7b"
    llm_api_key: SecretStr | None = None  # local servers usually need none
    llm_timeout_s: float = Field(default=60.0, gt=0)
    llm_temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    # Dead-endpoint circuit breaker: re-probe at most once per TTL instead
    # of paying a failed connect on every turn (0 disables). See llm.py.
    llm_probe_ttl_s: float = Field(default=15.0, ge=0)

    # Speech-to-text. Default "base" is the latency/accuracy compromise
    # measured in stt.py (small = verbatim but ~3x slower on CPU; tiny
    # mangles Spanish words). Language pinned to Spanish: auto-detection
    # ("auto") costs a measured extra ~0.8-2.6 s per utterance on CPU.
    stt_model: str = "base"  # faster-whisper model size/name
    stt_device: str = "cpu"  # "cpu" or "cuda"
    stt_language: str = "es"  # pinned; "auto" = per-utterance detection
    stt_cpu_threads: int = Field(default=0, ge=0)  # 0 = engine default

    # Text-to-speech. Provider: "auto" (Kokoro Apache-2.0 first, then
    # Piper/espeak fallbacks), "kokoro", "piper" or "espeak" — see
    # voice_assistant/tts.py for the licence inventory. Piper is
    # GPL-3.0-or-later with per-voice dataset licences and is an optional
    # fallback only, not cleared for commercial bundling.
    tts_provider: str = "auto"
    kokoro_voice: str = "ef_dora"  # Spanish female, Apache-2.0
    tts_voice: str = "es_ES-sharvard-medium"  # Piper fallback voice name
    tts_model_path: Path | None = None  # set when the voice file is local

    # RAG / embeddings
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    rag_documents_dir: Path = Path("data/documents")
    rag_index_dir: Path = Path("data/index")
    rag_top_k: int = Field(default=4, ge=1, le=50)
    rag_chunk_chars: int = Field(default=1200, ge=100)

    # SIP telephony (empty username = telephony disabled, demo/fake mode)
    sip_domain: str = ""
    sip_username: str = ""
    sip_password: SecretStr | None = None
    sip_port: int = Field(default=5060, ge=1, le=65535)

    @field_validator("log_level")
    @classmethod
    def _upper_log_level(cls, value: str) -> str:
        return value.upper()

    @property
    def telephony_enabled(self) -> bool:
        """True only when SIP credentials are actually configured."""
        return bool(self.sip_domain and self.sip_username)

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "Settings":
        """Build settings from ``VA_*`` environment variables.

        Unknown ``VA_*`` variables are ignored so a shared ``.env`` file
        does not break startup; known fields are type-checked by pydantic.
        Empty values are treated as unset.
        """
        source = os.environ if environ is None else environ
        values: dict[str, str] = {}
        for name in cls.model_fields:
            raw = source.get(ENV_PREFIX + name.upper())
            if raw is not None and raw.strip() != "":
                values[name] = raw
        return cls(**values)


def load_settings() -> Settings:
    """Load settings from the process environment."""
    return Settings.from_env()
