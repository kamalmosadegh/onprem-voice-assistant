#!/usr/bin/env bash
# One-command start (local demo). Usage: ./start.sh [port]
# Fresh machine? Run ./setup.sh first: it installs deps and downloads
# the STT/TTS models into data/models/ (verified, ~689 MB for es+en+fr).
set -euo pipefail
cd "$(dirname "$0")"
PORT="${1:-8000}"
if [ -f .env ]; then set -a; . ./.env; set +a; fi
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
  # Speech engines included: without the stt extra there is no STT.
  # Full engines: VA_INSTALL_EXTRAS=all,dev ./start.sh (heavy: torch etc.)
  .venv/bin/pip install -e ".[${VA_INSTALL_EXTRAS:-stt,tts,vad}]"
fi
# Models downloaded by ./setup.sh into data/models/ (git-ignored).
# Explicit VA_*_DIR in the environment/.env always wins.
MODEL_ROOT="${VA_MODEL_ROOT:-$PWD/data/models}"
if [ -z "${VA_PIPER_VOICES_DIR:-}" ] && [ -d "$MODEL_ROOT/piper" ]; then
  export VA_PIPER_VOICES_DIR="$MODEL_ROOT/piper"
fi
if [ -z "${VA_WHISPER_MODEL_DIR:-}" ] && [ -d "$MODEL_ROOT/whisper" ]; then
  export VA_WHISPER_MODEL_DIR="$MODEL_ROOT/whisper"
fi
# Warn (do not silently auto-download ~689 MB) if models are missing.
if [ ! -f "${VA_PIPER_VOICES_DIR:-$HOME/workspace/tools/piper-voices}/es_ES-sharvard-medium.onnx" ] \
   || [ ! -d "${VA_WHISPER_MODEL_DIR:-$HOME/workspace/tools/whisper-models}/models--Systran--faster-whisper-small" ]; then
  echo "WARNING: STT/TTS models not found -- speech will be unavailable." >&2
  echo "         Run ./setup.sh to download them (free, sha256-verified)." >&2
fi
echo "Dashboard: http://127.0.0.1:${PORT}  (demo logins on the login screen)"
export VA_DEMO_ACCOUNTS="${VA_DEMO_ACCOUNTS:-1}"
exec .venv/bin/uvicorn voice_assistant.dashboard.app:app \
  --host 127.0.0.1 --port "${PORT}"
