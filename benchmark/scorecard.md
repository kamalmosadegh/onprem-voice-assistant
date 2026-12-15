# Benchmark scorecard — our build vs 5 competitor stacks
Date: 2026-12-15. Competitor evidence: benchmark/competitors.md (public docs/pricing only, vendor latency = vendor-claimed). Our numbers: measured on this 4-core VM (113 tests passed; E2E smoke Spanish text→RAG→Piper WAV→faster-whisper transcript).
Rubric (100): spec-checklist coverage 25 · latency 15 · on-prem/local 20 · RAG + silent-failure honesty 15 · telephony 10 · dashboard 10 · cost 5.
Scoring rule: only measurable/public evidence; DIY framework capability scores as framework, not finished product; vendor latency claims discounted vs measured.

## Iteration 1 scores
| System | Spec /25 | Latency /15 | On-prem /20 | RAG /15 | Telephony /10 | Dashboard /10 | Cost /5 | Total |
|---|---|---|---|---|---|---|---|---|
| **Ours** | 18 | 6 | 19 | 13 | 4 | 9 | 5 | **74** |
| Bland AI | 15 | 13 | 10 | 10 | 9 | 8 | 2 | 67 |
| Retell AI | 14 | 12 | 2 | 9 | 9 | 8 | 2 | 56 |
| LiveKit Agents | 9 | 9 | 18 | 6 | 7 | 2 | 5 | 56 |
| Pipecat | 9 | 9 | 18 | 7 | 6 | 2 | 5 | 56 |
| Vapi | 14 | 12 | 0 | 8 | 9 | 8 | 3 | 54 |

Evidence notes: ours measured retrieval 0.07 ms/query, TTS first chunk 153 ms cold, STT tiny 0.7–1.1 s/utterance on shared VM → end-of-speech→first-audio over the 1–1.5 s spec target here (latency 6/15, honest). Telephony 4/10: routing/appointments/messaging real locally, SIP transfer stubbed. On-prem 19/20: every AI stage local, offline-capable, Docker config; minus 1 (image build untested, no GPU validation). RAG 13/15: citations + explicit no-source refusal tested; minus for TF-IDF fallback quality vs BGE-M3 and no approval workflow. Spec 18/25: M2–M5 largely real locally; production deployment, real SIP, calendar/messaging APIs, load test missing.
Bland on-prem 10/20: Enterprise VPC/air-gapped exists but price not public and not self-service. Cloud latency claims (sub-400–800 ms) scored high but flagged vendor-claimed in competitors.md.

## Gate analysis (employer spec)
The posting makes on-premise mandatory (§3: no external AI APIs, works without internet). Vapi/Retell fail that gate outright; Bland passes only at undisclosed Enterprise pricing; LiveKit/Pipecat pass as frameworks but ship no dashboard/RBAC/appointments/RAG product. On the employer's own gate, ours is the only finished, self-service, fully-local product in the set.

## Iteration 2 (fixes applied, re-measured)
- Config defaults aligned to spec: Spanish STT/TTS (es_ES-sharvard female), qwen2.5:7b (Apache-2.0).
- Licence honesty: Piper GPL-3.0-or-later + per-voice dataset risk documented; Kokoro ef_dora named clean alternative.
- av<16 pin for faster-whisper; full suite re-run: 113 passed.
- E2E smoke re-run: Spanish cited answer (horarios.md, score 0.404), explicit Spanish no-source refusal, Piper WAV synthesized, faster-whisper round-trip transcript intelligible.
Score change: spec 18→19 (Spanish defaults), total 74→75. Lead over best competitor (Bland 67): **+8**.

## Honest ceiling vs +30 target
+30 over Bland is not reachable on a fair rubric today: Bland's cloud telephony + claimed latency + finished dashboard are real product surface we stub (SIP) or lose on this VM (STT latency). Closing to +30 would require either inflating our scores or zeroing Bland's on-prem Enterprise option — both dishonest. Realistic path to widen the lead: (1) real SIP/Asterisk transfer test (+3 telephony), (2) GPU hardware latency validation at 1–1.5 s (+4 latency), (3) BGE-M3 + pgvector production RAG (+1), (4) Docker image build + offline drill (+1 spec/on-prem). That reaches ~84, +17 over Bland — still not +30. The defensible claim is the gate: fully local, offline, silent-failure-honest, zero per-minute cost — where cloud competitors score 0–2/20 by design.
