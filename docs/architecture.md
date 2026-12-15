# Architecture

Design notes for the on-premise voice AI assistant. The README is the
overview; this document is the contract the component owners code
against and the reasoning behind it.

## Goals and constraints

- **On-premise, zero recurring cost.** Local LLM, local STT/TTS, local
  embeddings/index. No cloud API keys, no per-minute pricing. This is
  the selling point against hosted voice-agent platforms.
- **Free/open-source only.** Core deps: FastAPI, uvicorn, httpx,
  pydantic. Engines are optional extras (faster-whisper, Piper,
  sentence-transformers, FAISS) so the core installs in seconds and
  tests run without model downloads.
- **English-only** public text and UI.
- **No secrets in the repo.** Config from `VA_*` env vars, secrets as
  `SecretStr`, `.env` git-ignored, `.env.example` placeholder-only.
- **Demo first, honest always.** A fake telephony adapter (WAV in,
  WAV out) must be able to drive the whole pipeline, so the demo never
  depends on a customer's PBX being cooperative on the day.

## Turn lifecycle

```
TelephonyAdapter                Pipeline                     Dashboard
      │                            │                            │
      │ on_utterance(call_id, wav) │                            │
      ├───────────────────────────►│ Turn created               │
      │                            │ STT.transcribe()  ──timed  │
      │                            │ RAG.answer()      ──timed  │
      │                            │   retrieve → LLM.chat()    │
      │                            │ TTS.synthesize()  ──timed  │
      │ play_audio(call_id, wav)   │                            │
      │◄───────────────────────────┤ Turn stored ──────────────►│ transcript,
      │                            │                            │ citations,
      │ on_call_ended(call_id)     │                            │ stage latencies
```

1. The telephony adapter detects end-of-utterance (VAD/silence) and
   hands the pipeline a WAV file plus `call_id`. It knows nothing about
   AI; it only moves audio and call events.
2. The pipeline creates a `Turn` and runs STT → RAG → TTS, recording a
   `StageLatency` per stage. CPU-bound stages run via
   `asyncio.to_thread` so the event loop (dashboard, SIP signalling)
   never blocks on inference.
3. `RagEngine.answer()` retrieves document chunks, prompts the local
   LLM with them, and returns text plus `Citation`s. No relevant chunks
   means `grounded=False` and an honest fallback — never a hallucinated
   answer presented as fact.
4. The answer WAV goes back through `play_audio`. The finished `Turn`
   is what the dashboard renders: what the caller said, what was
   answered, what it was based on, and where the milliseconds went.
5. Any stage raising an exception sets `Turn.error`, and the pipeline
   plays a short fallback message instead of leaving silence. Silence
   on a phone call reads as a dropped call.

## Why Protocols, why synchronous

Interfaces are `typing.Protocol` (`voice_assistant/interfaces.py`), not
base classes: implementations satisfy them structurally, fakes in tests
are five-line classes, and swapping an engine (whisper.cpp for
faster-whisper, Coqui for Piper) touches one file.

Methods are synchronous because STT/TTS/embedding inference is CPU/GPU
work, not I/O waiting; making them `async` would invite blocking the
event loop by accident. The one true I/O client (LLM over HTTP) is also
sync for a uniform pipeline, offloaded with `to_thread` the same way.
If streaming/barge-in is added later, it gets new streaming interfaces
alongside these, not a breaking change to them.

## Latency budget (targets, not measurements)

Measured so far only on the dev VM (2026-12-15, 1.5 CPU): STT stage
~4.7 s per short utterance with the `small` Whisper model and
~1.9 s with `tiny` — the STT target below is **not met** on this
hardware, and end-of-speech → first audio adds retrieval, LLM, and
TTS on top. TTS first chunk 542 ms; RAG retrieval ~1–2 ms. The table
remains design targets for a mid-range CPU-only box with small
models, to be replaced by measured median/p95 numbers from
`Turn.latencies` on target hardware before any customer claim is
made (method: `docs/benchmarking.md`):

| Stage | Target | Main lever |
|---|---|---|
| STT (small model, short utterance) | ≤ 1.0 s | model size, GPU |
| Retrieval (embed + FAISS) | ≤ 0.2 s | index size, chunk count |
| LLM first token → full short answer | ≤ 2.0 s | model size, quantization, GPU |
| TTS (Piper, short answer) | ≤ 0.5 s | voice model size |
| **Total turn** | **≤ ~4 s** | answer length discipline |

Answer length is a latency feature: the RAG prompt should ask for
short, spoken-style answers (1–3 sentences), which also reads better
aloud than formatted text.

## Component notes

### STT (`stt.py`, owner: STT engineer)
- `transcribe(audio_path) -> Transcript`, WAV in. Fill `segments` and
  `confidence` when the engine provides them; `language` defaults "en".
- Model/device from `Settings.stt_model` / `stt_device`. Load the model
  once at startup, not per call. Weights are not in the repo
  (expected under `~/workspace/tools/whisper-models` on the dev
  machine); measured on that VM (1.5 CPU): ~4.7 s/utterance `small`,
  ~1.9 s `tiny`.

### TTS (`tts.py`, owner: TTS engineer)
- `synthesize(text, out_path) -> Path`. Strip markdown/citations from
  the text before speaking; citations are for the dashboard, not the
  caller's ear. Match the sample rate the telephony adapter expects
  (agree on 16 kHz WAV mono unless the SIP stack dictates otherwise).
- Licence blocker: the wired engine is Piper, whose maintained
  release is **GPL-3.0-or-later**, and the `es_ES-sharvard-medium`
  voice has a reported non-commercial fine-tune lineage (README
  licence inventory). Plan: add a **Kokoro-82M (Apache-2.0)**
  engine behind the same interface with the `ef_dora` voice as the
  licence-clean default. Not implemented yet — no Kokoro code or
  dependency in the repo — and `ef_dora` is neutral Spanish, not a
  Spain accent, so it needs a native-listener test before replacing
  Piper. Voice/model files live outside the repo
  (`~/workspace/tools/piper-voices`, `$VA_PIPER_VOICES_DIR`); a fresh
  clone has no voices until they are placed manually.

### LLM (`llm.py`, owner: LLM/RAG engineer)
- `chat(messages) -> LLMResponse` against any OpenAI-compatible local
  endpoint (`Settings.llm_base_url`) via httpx, honoring
  `llm_timeout_s`. Report token counts when the server returns them.
- No provider-specific features: portability across Ollama / llama.cpp
  / vLLM is worth more than one server's extras.

### RAG (`rag.py`, owner: LLM/RAG engineer)
- `answer(question) -> RagAnswer` with citations; `ingest(path) -> int`
  via the separate `DocumentIndexer` protocol so a pre-built, read-only
  index can ship without ingestion code.
- Chunking/top-k from `Settings.rag_chunk_chars` / `rag_top_k`. Index
  and documents live under `Settings.rag_index_dir` /
  `rag_documents_dir` on the customer's disk — that is the privacy story.

### Telephony (`telephony.py`, owner: telephony engineer)
- `SipAdapter` is a **stub**: it implements the `TelephonyAdapter`
  shape but refuses explicitly (`SipNotConfiguredError` when
  unconfigured, `NotImplementedError` at the `TODO(sip-integration)`
  block when configured). SIP registration, RTP media, utterance
  capture, playback, DTMF, and hangup are not wired; empty `VA_SIP_*`
  config means disabled and the demo runs on fake/file/console
  adapters feeding WAV files. No real call has gone through it.
- Biggest unknowns: NAT, codecs (G.711 vs Opus), PBX quirks. Test
  against a local Asterisk/FreeSWITCH early; do not discover this at
  the customer site.

### Dashboard (`dashboard/`, owner: dashboard engineer)
- FastAPI app (`voice_assistant.dashboard.app:app`), uvicorn-served,
  localhost by default. Views: live/recent turns with transcript,
  answer, citations, per-stage latency; document upload/list for RAG;
  health/config summary with secrets redacted.
- Demo-grade auth is implemented (PBKDF2, 8 h bearer sessions, RBAC,
  login rate-limit, audit log) over seeded in-memory demo users; it
  is not production identity. Never bind `0.0.0.0` by default, and
  keep the dashboard on localhost/VPN until TLS + client IdP land
  (`docs/security-privacy.md`).

## Failure modes worth designing for

| Failure | Behaviour |
|---|---|
| LLM server down / timeout | `Turn.error` set, fallback audio played, dashboard shows the error |
| No relevant documents | `grounded=False`, honest "I don't know", offer human handoff wording |
| STT returns empty/garbled text | Ask caller to repeat; do not send noise to the LLM |
| SIP registration lost | Adapter logs + dashboard health turns red; calls fail visibly, not silently |
| Disk full of call audio | Audio under `Settings.audio_dir` with a retention/cleanup policy (TODO) |

## Decisions

| Decision | Why | Revisit when |
|---|---|---|
| Protocols over ABCs | Structural typing, trivial fakes, engine swaps | An engine needs shared base behaviour |
| Sync interfaces + `to_thread` | Inference is CPU work; protects event loop | Streaming/barge-in is scoped |
| No `pydantic-settings` | Core deps stay at four free libs | Config grows file/TOML sources |
| OpenAI-compatible LLM API | One client for Ollama/llama.cpp/vLLM | A needed feature is server-specific |
| Utterance-at-a-time turns | Simplest correct demo; measurable stages | Customers demand barge-in |
| Localhost dashboard, demo-grade auth | Demo scope, zero budget; seeded in-memory users, no TLS | Any network exposure is planned (then: client IdP + TLS + persistent store) |

## Testing strategy

- Unit: types, config parsing, interface conformance with fakes
  (`tests/` in this scaffold).
- Component: each owner tests against the protocol with small fixture
  audio/documents; model-download tests marked slow/optional.
- End-to-end: fake telephony adapter + fake or tiny real engines drive
  a full `Turn`; assert transcript, citations, latencies recorded.
- Latency: report percentiles from recorded `StageLatency`s on named
  hardware; never quote a single best run.
