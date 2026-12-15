#!/usr/bin/env bash
# One-command start (local demo). Usage: ./start.sh [port]
set -euo pipefail
cd "$(dirname "$0")"
PORT="${1:-8000}"
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
  # Light default: dashboard + RAG (TF-IDF) + TTS/VAD. Full engines:
  # VA_INSTALL_EXTRAS=all,dev ./start.sh   (heavy: torch etc.)
  .venv/bin/pip install -e ".[${VA_INSTALL_EXTRAS:-tts,vad}]"
fi
if [ -f .env ]; then set -a; . ./.env; set +a; fi
echo "Dashboard: http://127.0.0.1:${PORT}  (demo logins on the login screen)"
exec .venv/bin/uvicorn voice_assistant.dashboard.app:app \
  --host 127.0.0.1 --port "${PORT}"
