# Benchmarking methodology (checklist §10)

Purpose: replace every (E) estimate in `docs/hardware.md` with an (M)
measured number, and validate the spec targets honestly:

- Latency 1–1.5 s, end of caller speech → first audible response (§6.1)
- 5 simultaneous calls validated by load test (§6.4)
- Spanish-first quality: STT accuracy, natural female Spain-Spanish
  voice, names/dates/numbers spoken correctly (§4)

**Current state: stage timings measured on the dev VM only
(2026-12-15, 1.5 CPU); the full method below has not been run.**
STT stage per short utterance: **~4.7 s (`small` Whisper model),
~1.9 s (`tiny`)** — STT alone, before retrieval/LLM/TTS, so
time-to-first-audio is worse than either number and the 1–1.5 s
target is **not met** on this hardware. Also same VM: TTS first
chunk 542 ms, full sentence 1.8 s; RAG retrieval+extractive answer
~1–2 ms. These are single-machine stage timings, not median/p95
TTFA, not WER, not concurrency, and not client hardware — no number
from this project may be presented as customer performance until
produced by this method and recorded with its hardware, models, and
date.

## Definitions (fix these before measuring anything)

| Metric | Definition |
|---|---|
| End-of-speech (t0) | VAD decision timestamp that the caller finished speaking (not last audio sample; the VAD hangover is part of perceived latency and must be counted) |
| Time-to-first-audio (TTFA) | t0 → first answer audio frame sent to the caller (RTP/playout start). **The headline latency metric** |
| End-to-end turn latency | t0 → answer audio fully generated (or fully played, state which) |
| Stage latencies | STT (t0→final transcript), retrieval (embed+search), LLM time-to-first-token, LLM total, TTS time-to-first-chunk, TTS total. The scaffold already models per-stage latency (`StageLatency` in `voice_assistant/types.py`) |
| Barge-in latency | Caller starts speaking over the assistant → assistant audio stops |
| STT accuracy | Word error rate (WER) and character error rate (CER) against human reference transcripts, reported per language (es primary, en/fr secondary) |
| Retrieval accuracy | Recall@k and answer-groundedness: % answers with a correct citation, % honest "cannot confirm" when the KB lacks the answer (must be high; invented answers = failures) |
| Completion rate | % of test calls reaching the intended outcome (answer / booking / transfer) without human rescue |
| Resource use | CPU %, RAM, GPU %, VRAM, sampled during load; report peak and mean |

Report **median and p95** (p99 when n is large) for every latency.
A single best run or a mean alone is not evidence; means hide the tail
callers actually complain about.

## Test material

- **Synthetic first:** scripted Spanish dialogues (greetings, hours,
  prices, booking, transfer request, complaint, out-of-scope question)
  rendered with a *different* TTS than the one under test, plus recorded
  human Spanish speech with consent. Synthetic-only data flatters STT.
- **Real-call conditions:** G.711 8 kHz telephony audio (not clean
  16/44.1 kHz studio audio), background noise variants, mobile-phone
  recordings, fast/slow speakers, interruptions, spelled names, dates,
  phone numbers, prices with decimals.
- **Languages:** es-ES primary set; smaller en and fr sets for the
  preferred-language claim; mixed-language turns for auto-detection and
  switching (§5.2), summaries checked to be in Spanish.
- **KB set:** fixed document corpus with known answers, near-miss
  documents, and questions the KB cannot answer (groundedness traps).
- Version the dataset; every result names the dataset version. Test data
  is synthetic/consented only — never real caller recordings (§8.3).

## Procedure

1. **Freeze the configuration.** Record: hardware (CPU/GPU/RAM), OS,
   Docker image digests, model names + quantisation + sizes, context
   length, concurrency settings (`OLLAMA_NUM_PARALLEL`), pipeline mode
   (streaming vs utterance-at-a-time — the current scaffold is
   utterance-at-a-time, so TTFA today includes full LLM+TTS generation;
   state this in every result until streaming lands).
2. **Warm-up, then measure.** Discard ≥5 warm-up turns (model loading,
   cache fill). Report cold-start time separately; 24/365 operation
   makes cold start rare but restart behaviour matters (M6).
3. **Single-call latency.** ≥50 turns per language/scenario (E: minimum
   for a usable p95), scripted and human audio. Report median/p95 TTFA
   and stage breakdown, so the bottleneck is named, not guessed.
4. **Concurrency load test: 1 / 3 / 5 simultaneous calls** (and beyond
   5 to find the breaking point). Drive calls with a SIP load generator
   (e.g. SIPp) against Asterisk, or the fake/file adapter for pipeline
   load without telephony. Stagger call starts realistically; overlapping
   turns are the stress case, not synchronised ones. Report TTFA
   median/p95 *per concurrency level*, error/timeout rate, and resource
   use. Acceptance is p95 at 5 concurrent, not median at 1.
5. **STT accuracy.** WER/CER per language and audio condition (clean,
   G.711, noisy). Also score the fields that matter operationally:
   names, dates, times, phone numbers, amounts — a low WER with wrong
   digits is still a failed booking.
6. **Voice quality.** Small listening panel (native es-ES speakers)
   rating naturalness/intelligibility 1–5 per candidate voice
   (Kokoro `ef_dora`, Piper `es_ES-sharvard-medium`, Chatterbox if
   proposed), including numbers/dates/names read aloud. Report panel
   size and raw scores; do not average away disagreement.
7. **Barge-in.** Scripted interruptions at several points in the answer;
   measure stop latency and whether context survives the interruption.
   (Requires streaming; until then report as not implemented, not 0 ms.)
8. **Retrieval/groundedness.** Fixed question set over the fixed KB:
   recall@k, citation correctness, refusal correctness on unanswerable
   questions. Any invented fact is listed individually.
9. **Failure/recovery.** Kill the LLM service mid-call, kill the DB,
   disconnect network (offline test, §1.2), restart the stack; measure
   caller-visible behaviour and recovery time.
10. **Resource use.** Sample CPU/RAM/GPU/VRAM at 1 s intervals during
    steps 3–4 (e.g. `nvidia-smi`, `psutil`/cgroup stats); report peak
    vs the hardware config's capacity — this validates `docs/hardware.md`.

## Reporting template (one row per run)

| Date | Hardware | Models (LLM/STT/TTS/embed) | Dataset | Concurrency | TTFA median | TTFA p95 | WER es | Completion | Peak VRAM/RAM | Notes |
|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-15 | Dev VM, 1.5 CPU (not client hardware) | STT `small` / `tiny`; Piper TTS; TF-IDF RAG | ad-hoc short utterance | 1 | _not measured_ | _not measured_ | _not measured_ | _not measured_ | _not measured_ | Stage timings only: STT ~4.7 s (`small`), ~1.9 s (`tiny`); TTS first chunk 542 ms, full sentence 1.8 s; RAG ~1–2 ms. Target 1–1.5 s TTFA not met. |

Rules:

- Every published number is labelled **(M) measured** with this table's
  context, or **(E) estimate**. Never mix the two in one claim.
- Failures and regressions are reported with the successes; a benchmark
  that only shows wins is marketing, not measurement.
- Re-run after any model, quantisation, prompt, or hardware change;
  old numbers do not carry over silently.
- Acceptance gates (proposed, to agree with client): TTFA p95 ≤ 1.5 s
  at 5 concurrent on config B; Spanish WER target set after first
  measurement (do not promise a WER before seeing es-ES telephony
  audio); zero invented answers on the groundedness trap set.
