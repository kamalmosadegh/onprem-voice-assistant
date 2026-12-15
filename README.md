# On-Premise Voice AI Assistant

A voice assistant that runs entirely on the customer's own machine:
local STT, local LLM, retrieval over the customer's documents (RAG),
local TTS, SIP telephony, and a web dashboard. No cloud AI APIs, no
per-minute fees, no caller data leaving the building. Free/open-source
components only (licence inventory below).

**Primary language: Spanish (Spain)** — natural female Spanish voice,
Spanish call summaries, Spanish dashboard UI. English and French are
supported/preferred secondary languages with auto-detection and
switching; summaries always stay in Spanish. (Employer spec §1.5, §4,
§M5; full requirements in `SPEC-CHECKLIST.md`.)

> Status: demo/scaffold, not production-ready. Engine modules, RAG,
> telephony adapters, and a Spanish dashboard exist and tests pass, but
> nothing is yet proven on a real PBX, real calls, or target hardware.
> See "Honest gaps" — do not quote latency, capacity, or voice quality
> to a customer until measured (`docs/benchmarking.md`).

## Architecture

```
                        ┌──────────────────────────────────────────────┐
                        │              Customer's machine              │
                        │                                              │
  Caller ──SIP/RTP──►   │  TelephonyAdapter (telephony.py)             │
                        │        │  utterance WAV + call_id            │
                        │        ▼                                     │
                        │  Pipeline (one Turn per utterance)           │
                        │    1. STT  faster-whisper, es/en/fr (stt.py) │
                        │    2. RAG  retrieve + cite        (rag.py)   │
                        │         └─ LLMClient.chat()       (llm.py)   │
                        │              └─► local LLM server            │
                        │                  (Ollama / llama.cpp / vLLM)│
                        │    3. TTS  Piper es_ES female     (tts.py)   │
                        │        │  answer WAV + citations + latencies │
                        │        ▼                                     │
  Caller ◄──SIP/RTP──   │  TelephonyAdapter.play_audio()               │
                        │                                              │
  Operator ──HTTP───►   │  Dashboard (dashboard/, FastAPI + uvicorn)   │
                        │    Spanish UI; turns, citations, latency     │
                        │                                              │
                        │  PostgreSQL + pgvector (app data + vectors)  │
                        └──────────────────────────────────────────────┘
```

One caller utterance = one `Turn` (`voice_assistant/types.py`), carrying
transcript, grounded answer with citations, answer audio path, and a
`StageLatency` per stage. If retrieval finds no relevant source, the
answer says so explicitly — the LLM is never asked to invent facts.

## Component map vs employer checklist

| Component | File | Checklist | Implementation / candidate |
|---|---|---|---|
| Overview, capacity, Spanish primary | this README, `docs/proposal.md` | §1 | 40–100 calls/day, ≤5 simultaneous target; es-ES primary, en/fr secondary |
| STT (local) | `voice_assistant/stt.py` | §2.1, §4, §6 | faster-whisper, multilingual auto-detect es/en/fr, segment streaming |
| LLM (local) | `voice_assistant/llm.py` | §2.2, §7 | OpenAI-compatible client → Ollama/llama.cpp/vLLM; Qwen2.5:7b default (Apache-2.0) |
| TTS (local) | `voice_assistant/tts.py` | §2.3, §3, §4 | Piper; `es_ES-sharvard-medium` female primary, en/fr voices; Kokoro `ef_dora` licence-clean alternative |
| VAD / barge-in | telephony/speech modules | §2.4, §6 | Silero VAD candidate; sentence-chunk TTS streaming; live barge-in unproven |
| RAG + embeddings + vector DB | `voice_assistant/rag.py` | §2.5–2.7, M3 | TF-IDF default / sentence-transformers if cached; BGE-M3 + pgvector production target |
| App DB + doc storage | `docker-compose.yml` (db service) | §2.8–2.9, M1 | PostgreSQL 16 + pgvector; documents on app volume |
| Telephony / SIP / routing | `voice_assistant/telephony.py`, `routing.py` | M2, M4 | Adapter layer, file/console fakes, SIP shell; Asterisk/LiveKit integration unproven |
| Classification / appointments / messaging | `classify.py`, `appointments.py`, `messaging.py` | M2, M4 | Modules exist; client calendar/messaging APIs still needed |
| Dashboard (Spanish UI) | `voice_assistant/dashboard/` | §2.10, M5 | FastAPI app + inline offline UI; full metrics/tickets/RBAC/reports incomplete |
| Docker deployment | `Dockerfile`, `docker-compose.yml` | §2.11, M1, M6 | app + ollama + postgres/pgvector; internal backend network, loopback-only publish |
| VPN remote maintenance | `docs/security-privacy.md` | §2.12, §8 | WireGuard-only design, per-person keys, audit-logged |
| Security / privacy | `docs/security-privacy.md` | §8 | No permanent recordings/transcripts by default; RBAC + audit-log design (not yet enforced) |
| Hardware A/B/C | `docs/hardware.md` | §9 | 2–3 / 5 / scalable calls; every number labelled estimate vs measured |
| Benchmarking | `docs/benchmarking.md` | §10 | Median/p95 latency, TTFA, STT WER, concurrency 1/3/5, resources |
| Scalability / IP / warranty | `docs/proposal.md` | §11–13 | Modular extensions; full source delivery; ≥60-day warranty structure |
| Quotation / proposal | `docs/proposal.md` | §14–16 | M1–M6 milestone structure, prices "to quote"; 29-question answer skeleton |

Interfaces (`voice_assistant/interfaces.py`): `STTEngine.transcribe()`,
`TTSEngine.synthesize()`, `LLMClient.chat()`, `RagEngine.answer()`,
`DocumentIndexer.ingest()`, `TelephonyAdapter` start/stop/callbacks/
play/hangup. Synchronous methods (pipeline offloads via
`asyncio.to_thread`), raise on failure instead of faking results,
secrets only from `Settings`. Rationale: `docs/architecture.md`.

## How to run

Requires Python 3.11+. Everything below is free.

```bash
cd voice-assistant
./start.sh            # one command: venv + light install + dashboard :8000
# manual equivalent:
python3 -m venv .venv && source .venv/bin/activate
pip install -e .            # core (dashboard API deps)
pip install -e ".[all]"     # + speech/RAG engines (models download on first use)
cp .env.example .env        # optional; export VA_* vars, e.g. set -a; source .env; set +a
python -m voice_assistant   # smoke check: effective config (secrets redacted)
pip install -e ".[dev]" && pytest
uvicorn voice_assistant.dashboard.app:app --host 127.0.0.1 --port 8000
```

Local LLM server is a separate free install, e.g. Ollama
(`ollama serve`, `ollama pull qwen2.5:7b`) on
`http://127.0.0.1:11434/v1`. Any OpenAI-compatible local server
(llama.cpp, vLLM) works the same way.

Docker (app + Ollama + PostgreSQL/pgvector, Spanish defaults):

```bash
docker compose up -d db ollama
docker compose exec ollama ollama pull qwen2.5:7b
docker compose up -d app    # dashboard on http://127.0.0.1:8000
```

Set real secrets in a local `.env` first (see compose header); the
placeholder DB password must never reach a real deployment. First run
needs internet for images/models; core operation is offline afterwards.

## Configuration

All settings come from `VA_*` environment variables; see `.env.example`.
Highlights: `VA_LLM_BASE_URL`, `VA_LLM_MODEL`, `VA_STT_MODEL`,
`VA_STT_LANGUAGE` (default `es`, employer spec), `VA_TTS_VOICE`, `VA_RAG_TOP_K`, `VA_SIP_*` (empty =
telephony disabled, demo/fake mode). Secret fields are `SecretStr` and
never printed; never commit a real `.env`.

## Licence inventory (checklist §7.4, §12)

Every component/model proposed or used, with its licence. "Commercial
use" = usable in a paid client deployment, subject to the licence terms
and the notes. Verify the exact version's licence file before delivery;
projects relicense (Piper did).

| Component / model | Role | Licence | Notes |
|---|---|---|---|
| This codebase | App | MIT (per `pyproject.toml`) | Full source delivered to client (§12) |
| Python | Runtime | PSF License | |
| FastAPI | Dashboard API | MIT | |
| uvicorn | ASGI server | BSD-3-Clause | |
| httpx | LLM HTTP client | BSD-3-Clause | |
| pydantic | Config/types | MIT | |
| pytest / ruff | Dev only | MIT / MIT | Not shipped to client runtime |
| faster-whisper | STT engine | MIT | |
| CTranslate2 | STT inference | MIT | faster-whisper dependency |
| Whisper model weights (OpenAI) | STT models | MIT | |
| Silero VAD / pysilero-vad | Voice activity | MIT / MIT | `vad` extra; onnxruntime MIT |
| PyAV (`av`, `stt` extra) | Audio decode | BSD-3-Clause | **Bundles FFmpeg binaries — the FFmpeg build licence (LGPL, or GPL with GPL components) applies on redistribution; verify the wheel's FFmpeg config before shipping** |
| Transitive deps (starlette, anyio, numpy, huggingface_hub, tokenizers, certifi, tqdm, …) | Runtime | MIT/BSD/Apache-2.0; certifi MPL-2.0, tqdm MPL-2.0+MIT | From installed venv metadata 2026-12-15; no lockfile yet — re-check at delivery. `[all]` also pulls torch/transformers via sentence-transformers (BSD/Apache-2.0) |
| Piper engine (`piper-tts`, OHF-Voice/piper1-gpl) | TTS engine | **GPL-3.0-or-later** | Maintained Piper is GPL; original rhasspy/piper was MIT and is archived. Copyleft obligations apply on distribution — internal client use is fine, reselling a closed product needs legal review. Any "Piper = MIT" comment in code is outdated |
| Piper voice `es_ES-sharvard-medium` | Spanish female TTS | Stated CC BY 3.0 (Sharvard corpus) | **Lineage risk:** reported fine-tuned from the Lessac voice whose data is non-commercial; verify before commercial use, or use Kokoro |
| Piper voice `en_US-lessac-*` | English TTS | Lessac data: non-commercial | **Do not ship commercially** without replacing the voice |
| Piper voice `fr_FR-siwis-medium` | French TTS | CC BY 4.0 (SIWIS) | Attribution required; check fine-tune lineage too |
| Kokoro-82M + `ef_dora`/`ff_siwis` voices | TTS alternative | Apache-2.0 | Licence-clean es (female, neutral Spanish — not Spain-specific accent) + fr voices; recommended if Piper voice lineage cannot be cleared |
| Chatterbox (Resemble) | TTS / cloning candidate | MIT | Voice cloning only with documented voice-owner consent; outputs watermarked |
| eSpeak-NG | Phonemiser / fallback TTS | GPL-3.0 | Copyleft; fallback only |
| Ollama | LLM server | MIT | Model licences are separate (below) |
| llama.cpp | LLM server alternative | MIT | |
| vLLM | LLM server alternative | Apache-2.0 | For batched concurrency (config C) |
| Qwen2.5-7B / 14B / 32B-Instruct | LLM (recommended) | Apache-2.0 | Strong Spanish; note Qwen2.5-3B/72B are under Qwen's own licence — size matters |
| Llama-3.1-8B (alternative, not the default) | LLM | Llama 3.1 Community License | Not OSI; attribution + acceptable-use terms, 700M MAU cap. Prefer Qwen for a clean Apache story |
| sentence-transformers | Embeddings library | Apache-2.0 | |
| BGE-M3 (BAAI) | Embeddings (production target) | MIT | Multilingual es/en/fr |
| all-MiniLM-L6-v2 | Embeddings (current default) | Apache-2.0 | English-centric; weak for Spanish KB |
| FAISS | Vector index (demo extra) | MIT | Production target is pgvector |
| PostgreSQL | App DB | PostgreSQL License | Permissive |
| pgvector | Vector DB | PostgreSQL License | |
| Qdrant | Vector DB alternative | Apache-2.0 | |
| Asterisk | PBX/SIP candidate | GPLv2 (dual-licensed) | Copyleft; commercial licence available from Sangoma |
| FreeSWITCH | PBX alternative | MPL-1.1 | |
| LiveKit | RTC candidate | Apache-2.0 | |
| LlamaIndex | RAG framework candidate | MIT | Not currently a dependency |
| Docling | Document extraction candidate | MIT | For PDF/Word/Excel ingestion (M3) |
| pypdf | PDF extraction (if installed) | BSD-3-Clause | |
| React / Next.js | Dashboard frontend candidate | MIT / MIT | Current dashboard is inline HTML/CSS/JS, no CDN |
| Docker Compose | Deployment | Apache-2.0 | Docker Engine itself: Apache-2.0 |
| n8n | Workflow candidate | **Sustainable Use License (fair-code)** | Not OSI open source; internal-business use only, no reselling as a service. Avoid or get client/legal sign-off before proposing |
| Ubuntu Server / Debian | Host OS | Various free licences | No licence fee |

Third-party costs to disclose (§2.13): hardware, SIP trunk/DID fees,
electricity, optional UPS. No cloud AI per-minute fees; no
OpenAI/ElevenLabs/Vapi/Retell dependency.

## Docs

- `SPEC-CHECKLIST.md` — employer's exact requirements, section by section
- `docs/architecture.md` — design contract and latency budget targets
- `docs/telephony.md` — SIP adapter notes
- `docs/hardware.md` — configs A/B/C, estimates labelled (§9)
- `docs/benchmarking.md` — measurement methodology (§10)
- `docs/security-privacy.md` — §8 design, retention, RBAC, audit log
- `docs/proposal.md` — M1–M6 structure, 29-question skeleton, assumptions (§11–16)

## Honest gaps

- **Not production-ready.** Demo/scaffold state; M1–M6 in
  `docs/proposal.md` is the build plan, not a description of today.
- **Measured on this dev VM only (2026-12-15, 1.5 CPU):** STT warm
  ~5.7 s per ~4 s utterance (small model, int8) — the 1–1.5 s target
  is NOT met here; TTS first chunk 542 ms, full sentence 1.8 s;
  RAG retrieval+extractive answer ~1–2 ms. No median/p95, voice-quality,
  or 5-concurrent result on client hardware exists yet.
- **SIP unproven.** No real call through a client PBX/trunk yet; NAT,
  codecs, DTMF, transfers, and PBX quirks are the riskiest unknowns.
  Fake/file adapters are the demo path.
- **Streaming/barge-in partial.** Segment/sentence streaming exists in
  engine modules; live-call interruption behaviour is unproven.
- **Spanish defaults aligned, embeddings not.** Code defaults are now
  Spanish (`VA_STT_LANGUAGE=es`, `es_ES-sharvard-medium`, qwen2.5:7b);
  the embedding default is still English-centric MiniLM (BGE-M3 is the
  production target) and an English sample corpus ships alongside the
  Spanish one. Piper voice files are not downloaded by `start.sh`
  (expected in `$VA_PIPER_VOICES_DIR`); STT needs the `[stt]` extra.
- **Voice licence risk.** Piper engine is GPL-3.0 (not MIT); the
  es_ES voice's fine-tune lineage and the English Lessac voice are
  commercial-use risks (see inventory). Kokoro `ef_dora` is the clean
  fallback; native-listener quality test still required either way.
- **Auth is demo-grade:** PBKDF2 hashes, bearer sessions (8 h), RBAC
  enforced per endpoint, login rate-limit (10 failures/5 min), audit
  log — but accounts are seeded demo users in memory. Production needs
  the client's IdP (SSO/LDAP) behind VPN and persistent storage;
  dashboard must stay on localhost/VPN until then.
- **Appointments/messaging** need the client's calendar/messaging API
  specs (not visible in the posting; discovery item).
- **Model quality is hardware-bound.** A 7–14B local model is weaker
  than frontier cloud models; RAG grounding + honest "cannot confirm"
  + human escalation are the mitigation, not a cure.
- **Recording/consent law** (GDPR/LOPDGDD, Spain) is the client's legal
  responsibility; default design stores no permanent recordings or
  transcripts.
