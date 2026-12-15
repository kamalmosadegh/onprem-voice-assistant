# onprem-voice-assistant — Self-Hosted AI Phone Agent, On-Prem AI Voice Assistant

**onprem-voice-assistant** is a self-hosted AI phone agent and an
on-prem AI voice assistant: a Spanish voice agent that runs entirely on
the customer's own machine, with local STT, local LLM RAG over the
customer's documents (retrieval with citations), local TTS, SIP
telephony, and a web dashboard. No cloud AI APIs, no per-minute cost,
no caller data leaving the building. Free/open-source components only
(licence inventory below).

Measured so far: 75 vs Bland 67 on my own requirement-fit rubric
(self-scored against one employer spec, not an independent benchmark),
and 245 tests green. If retrieval finds no relevant source, the agent
says so instead of inventing an answer.

- Demo video: [launch-post/demo-video.mp4](launch-post/demo-video.mp4)
- Launch article: [launch-post/devto-article.md](launch-post/devto-article.md)
- Contact: [silentfailureaudit@proton.me](mailto:silentfailureaudit@proton.me)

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

## Bland alternative, self-hosted Vapi alternative, on-prem Retell alternative

People usually search for a Bland alternative, a Vapi alternative
self-hosted, or a Retell alternative on-prem for one reason: the call
data has to stay in their building, or the per-minute bill has to stop
growing with every call. This project is built for that case. It is
not a drop-in replacement for any of the three today, and the table
below says where it loses.

|  | This project | Bland AI | Vapi | Retell AI |
|---|---|---|---|---|
| Where it runs | Your own machine, fully local | Cloud; Enterprise VPC / on-prem / air-gapped, price not public | Cloud only; on-prem not supported per vendor FAQ | Cloud; on-prem not listed on the pricing page (Enterprise dedicated server) |
| Per-minute AI cost | $0. You pay hardware, electricity, and your own SIP trunk | $0.14/min Start, $0.12/min Build plus $299/mo platform; phone separate | $0.05/min hosting plus STT/LLM/TTS and telephony pass-through | $0.055/min voice infra plus LLM, voice, and telephony; calculator presets $0.105–$0.198/min |
| Caller data location | Stays on your machine; no cloud AI APIs in the loop | Bland cloud, unless Enterprise on-prem | Vapi and model-provider infrastructure | Retell cloud |
| Spanish voice | Spanish-first: female es-ES voice (Piper), licence-clean Kokoro `ef_dora` wired in; English/French secondary | Spanish listed among 40+ languages (vendor claim) | Spanish through provider voices, e.g. es-ES in the multilingual squad example | Spanish es-ES and es-419 listed (vendor claim) |
| SIP / telephony | **Stub.** The adapter refuses explicitly; no real call has gone through this code yet | SIP trunks supported; warm/live transfers Enterprise-only | SIP and carrier import supported; transfers supported | SIP trunking supported; warm transfer with context |
| Answers from your documents | RAG with citations; refuses when no source is found | Knowledge bases; citations Enterprise-only | Knowledge bases; no public citation guarantee | Knowledge bases; citations not public |
| Source / licence | Open source (MIT for this codebase; component licences below) | Proprietary | Proprietary | Proprietary |

Vendor rows come from public pricing and docs pages checked
2026-12-15; full notes and source links are in
[`benchmark/competitors.md`](benchmark/competitors.md). Prices change,
so check the vendor page before quoting one.

The honest trade: Bland, Vapi, and Retell answer real phone calls
today, with mature telephony this project does not have yet. What
they do not offer as a self-serve product is a voice agent where
speech recognition, the LLM, retrieval, and speech synthesis all run
on your hardware with no per-minute AI fee. On my own requirement-fit
rubric for one employer spec that required exactly that, this build
scored 75 against Bland's 67 — self-scored, not an independent
benchmark (`benchmark/scorecard.md`). The test suite is 245 tests
green, which proves module behaviour on synthetic data, not a
deployable phone system. Read "Honest gaps" before planning around
any of this.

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
| Dashboard (Spanish UI) | `voice_assistant/dashboard/` | §2.10, M5 | FastAPI app + inline offline UI; metrics/tickets/RBAC/reports implemented over seeded in-memory demo data (see Honest gaps) |
| Docker deployment | `Dockerfile`, `docker-compose.yml` | §2.11, M1, M6 | app + ollama + postgres/pgvector; internal backend network, loopback-only publish |
| VPN remote maintenance | `docs/security-privacy.md` | §2.12, §8 | WireGuard-only design, per-person keys, audit-logged |
| Security / privacy | `docs/security-privacy.md` | §8 | No permanent recordings/transcripts by default; demo-grade RBAC + audit log enforced per endpoint, production hardening still design-only (see Honest gaps) |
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
cd onprem-voice-assistant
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
| Transitive deps (starlette, anyio, numpy, huggingface_hub, tokenizers, certifi, tqdm, …) | Runtime | MIT/BSD/Apache-2.0; certifi MPL-2.0, tqdm MPL-2.0+MIT | From installed venv metadata 2026-12-15; lockfile: requirements.lock.txt (core+stt+tts+vad, pip-audit clean 2026-12-15). `[all]` also pulls torch/transformers via sentence-transformers (BSD/Apache-2.0) |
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

## FAQ

**Does caller data stay local?**
Yes, by design. Speech recognition, the LLM, retrieval over your
documents, and speech synthesis all run on your own machine; there are
no cloud AI APIs in the loop, so caller audio, transcripts, and
documents do not leave the building. The default design stores no
permanent recordings or transcripts. One honest caveat: first-time
setup downloads models/images once, and remote maintenance (if you
enable it) is designed as WireGuard-VPN-only — see
`docs/security-privacy.md`.

**How fast does it answer? What is the latency?**
Honest answer: about 1.9 s to first audio, measured on a weak dev VM
(1.5 CPU) after the 2026-12-15 latency cuts. That is not a promise for
your hardware — latency on client hardware is unproven, there is no
median/p95 or concurrent-call result yet, and a bigger Whisper model
trades speed for Spanish accuracy. Measure it on the target machine
before quoting a number (`docs/benchmarking.md`, "Honest gaps" below).

**Does it connect to our phone system over SIP?**
Not yet. The SIP adapter is a stub: it refuses explicitly instead of
pretending, and no real call has gone through this code. Connecting it
needs your SIP provider / PBX details (trunk, codecs, DTMF, transfer
rules) and a live integration pass against them. The working
transports today are fake/file/console adapters for demo and tests
(`docs/telephony.md`).

**What does it cost to run?**
Zero per-minute cost: no cloud AI minutes, no per-call API fees.
You pay for your own hardware, electricity, and — once SIP is wired —
your SIP trunk/DID fees. Components are free/open-source, with the
licence caveats listed in the inventory below (notably the Piper TTS
GPL fallback; the licence-clean Kokoro path is wired in).

## Honest gaps

Current state as of 2026-12-15. Test suite: 245 passing
(`.venv/bin/python -m pytest tests/ -q`), including adversarial and
boundary regression tests — but green tests here prove module
behaviour on synthetic data, not a deployable phone system. The gaps
below are the blockers, in the order a customer would hit them.

- **Not production-ready.** Demo/scaffold state; M1–M6 in
  `docs/proposal.md` is the build plan, not a description of today.
- **Latency: measured on this dev VM only (2026-12-15, 1.5 CPU), and
  the target is NOT met.** STT stage alone: **~4.7 s with the `small`
  Whisper model, ~1.9 s with `tiny`** per short utterance — before
  retrieval, LLM, and TTS are added, so end-of-speech → first audio
  is worse than either number. The 1–1.5 s target (§6.1) is not met
  on this hardware with `small`, and `tiny` trades Spanish accuracy
  for speed (WER unmeasured). Also measured same VM: TTS first chunk
  542 ms, full sentence 1.8 s; RAG retrieval+extractive answer
  ~1–2 ms. No median/p95, no time-to-first-audio, no WER, no
  voice-quality panel, and no 1/3/5-concurrent result on client
  hardware exists yet (`docs/benchmarking.md`). Do not quote these
  VM numbers as customer-hardware performance.
- **SIP is a stub, not an integration.** `SipAdapter`
  (`voice_assistant/telephony.py`) refuses explicitly: unconfigured →
  `SipNotConfiguredError` with no network attempt; configured →
  `NotImplementedError` at the `TODO(sip-integration)` block.
  Registration, RTP media, codecs, DTMF, transfers, NAT traversal,
  and PBX quirks are all unimplemented and unproven — no real call
  has ever gone through this code. Fake/file/console adapters are
  the only working transports, and the tests only pin the refusal
  paths and the call state machine (`docs/telephony.md`).
- **Voice licence risk (Piper GPL) + Kokoro plan.** The maintained
  Piper engine is **GPL-3.0-or-later** (not MIT; the MIT original is
  archived), the `es_ES-sharvard-medium` voice has a reported
  fine-tune lineage from non-commercial Lessac data, and
  `en_US-lessac-*` must not ship commercially (see licence
  inventory). Plan: move TTS to **Kokoro-82M (Apache-2.0)** with the
  `ef_dora` Spanish voice as the licence-clean default. That engine
  is **wired in** (VA_TTS_PROVIDER=auto prefers Kokoro ef_dora; Piper is explicit GPL fallback) — model files download separately, see setup
  this repo — and `ef_dora` is neutral Spanish, not a Spain accent,
  so a native-listener quality test is still required before it can
  replace Piper. Until then, commercial distribution of the Piper
  stack needs legal review; internal client use is the safe scope.
- **Models live outside the repo; a fresh clone cannot speak until
  they are downloaded.** No model weights are tracked in git
  (`.gitignore` excludes `*.onnx`/`*.bin` and `data/models/`).
  Whisper models and Piper voices sit in
  `~/workspace/tools/whisper-models` / `~/workspace/tools/piper-voices`
  on this dev machine (or `$VA_PIPER_VOICES_DIR` / `data/models/`
  when fetched by `setup.sh`), and LLM weights live in the Ollama
  volume. First run on a new machine therefore needs internet once
  (images + several hundred MB of models) before it can speak;
  offline operation starts only after that download. Packaging is
  still thin: no CI, transitive licences were re-checked by hand
  (see inventory), and the wheel/Docker image build is not covered
  by an automated test.
- **Deployment security is demo-grade.** Auth exists and is enforced
  per endpoint (PBKDF2 hashes, 8 h bearer sessions, RBAC, login
  rate-limit 10 failures/5 min, audit log, 401-vs-403 split — all
  test-covered), but accounts are **seeded demo users held in
  memory**, sessions and dashboard data do not survive a restart,
  there is no TLS in the app, no security-headers/CORS middleware,
  no MFA/SSO, and `docker-compose.yml` ships placeholder DB
  passwords that must be replaced. Compose does publish the
  dashboard to host loopback only and keeps ollama/db on an internal
  network — keep it that way: **localhost/VPN only** until production
  identity (client IdP), persistent storage, TLS reverse proxy, and
  secret management land (`docs/security-privacy.md`). No automated
  test guards the compose/Dockerfile invariants (loopback publish,
  internal network, non-root user), so a careless edit could expose
  the demo silently.
- **Streaming/barge-in partial.** Segment/sentence streaming exists in
  engine modules; live-call interruption behaviour is unproven.
- **Spanish defaults aligned, embeddings not.** Code defaults are
  Spanish (`VA_STT_LANGUAGE=es`, `es_ES-sharvard-medium`, qwen2.5:7b);
  the embedding default is still English-centric MiniLM (BGE-M3 is the
  production target) and an English sample corpus ships alongside the
  Spanish one.
- **Appointments/messaging** need the client's calendar/messaging API
  specs (not visible in the posting; discovery item). CalDAV sync and
  real message delivery are explicit stubs that refuse rather than fake.
- **Model quality is hardware-bound.** A 7–14B local model is weaker
  than frontier cloud models; RAG grounding + honest "cannot confirm"
  + human escalation are the mitigation, not a cure. The injection
  filter is a denylist: a false fact planted as a plain sentence in a
  client document is indistinguishable from a true one.
- **Recording/consent law** (GDPR/LOPDGDD, Spain) is the client's legal
  responsibility; default design stores no permanent recordings or
  transcripts.
