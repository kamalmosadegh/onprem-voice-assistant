# Demo script (5 minutes, honest)

Start: `./start.sh` → open http://127.0.0.1:8000 → log in with a demo
account shown on the login screen (synthetic data only, labelled demo).

1. **Spanish dashboard** — metrics, calls with Spanish summaries, tickets,
   appointments, KB admin, departments, reports/CSV, RBAC by role.
2. **Ask with citation** — "¿Cuál es el horario de atención al público?"
   Answer cites the source document; latency per stage is shown.
3. **No-source refusal** — "¿Cuál es el precio del bitcoin hoy?"
   The assistant says it cannot confirm instead of inventing (core rule).
4. **Voice** — TTS button speaks the answer in the es-ES female voice
   (needs Piper voice files present — `start.sh` does not download
   them; a fresh clone also lacks the git-ignored `data/audio/demo_*.wav`
   samples). STT auto-detects es/en/fr only with the `[stt]` extra +
   Whisper model; default `./start.sh` installs `[tts,vad]`, so
   `/api/health` reports STT unavailable until then.
5. **Booking + routing** — appointments UI; department routing, business
   hours, escalation-to-human rules in `voice_assistant/routing.py`.
6. **Offline** — core path makes no external calls; only the local LLM
   endpoint (Ollama on 127.0.0.1) is contacted when configured, with a
   labelled extractive fallback when it is absent.

Say out loud what is NOT proven: real SIP/PBX call, 1–1.5 s latency on
client hardware, 5 concurrent calls, Piper voice licence lineage
(Kokoro `ef_dora`, Apache-2.0, is the clean replacement).
