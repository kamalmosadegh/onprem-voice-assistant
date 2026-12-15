"""Scaffold smoke entry point: ``python -m voice_assistant``.

Prints the effective (secret-redacted) configuration and which optional
engines are importable, then exits. The real server entry point arrives
with the dashboard component; this exists so the scaffold is runnable
and verifiable before any engine is implemented.
"""

from __future__ import annotations

import importlib.util

from voice_assistant.config import load_settings

_OPTIONAL_MODULES = {
    "stt (faster-whisper)": "faster_whisper",
    "tts (piper)": "piper",
    "embeddings (sentence-transformers)": "sentence_transformers",
    "dashboard api (fastapi)": "fastapi",
}


def main() -> None:
    settings = load_settings()
    print(f"{settings.app_name}: scaffold OK")
    print(f"  dashboard bind : {settings.host}:{settings.port}")
    print(f"  llm            : {settings.llm_model} @ {settings.llm_base_url}")
    print(f"  stt            : {settings.stt_model} on {settings.stt_device}")
    print(f"  tts voice      : {settings.tts_voice}")
    print(f"  embeddings     : {settings.embedding_model}")
    print(f"  telephony      : {'SIP configured' if settings.telephony_enabled else 'disabled (demo/fake mode)'}")
    for label, module in _OPTIONAL_MODULES.items():
        present = importlib.util.find_spec(module) is not None
        print(f"  optional {label}: {'installed' if present else 'not installed'}")


if __name__ == "__main__":
    main()
