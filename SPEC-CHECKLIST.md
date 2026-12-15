# SPEC CHECKLIST — Employer's exact requirements
Source: Upwork job "Expert AI Developer – On-Premise Voice AI Assistant, Local LLM, RAG, SIP & Dashboard", $7,000 fixed, posted 2026-12-07. Full description publicly visible (fetched 2026-12-15); nothing marked "not visible" except client-internal items noted below.
Status key: [ ] pending scoring · DONE / PARTIAL / STUB / MISSING filled at integration.

## 1. Overview / operational (§1–2) — owner: Architecture
- [ ] 1.1 Fully self-hosted; automates incoming calls, KB answers, appointments, department transfers, enquiry classification, admin dashboard
- [ ] 1.2 No external AI APIs / cloud AI processing; core works without internet
- [ ] 1.3 Production-ready, modular, scalable, reusable (not a prototype claim)
- [ ] 1.4 Capacity target: 40–100 calls/day, ~3 min avg, 300 min/day, up to 5 simultaneous, 24/365
- [ ] 1.5 Primary language Spanish (Spain), natural female Spanish voice; English+French preferred

## 2. Mandatory on-premise stack (§3) — owners: all
- [ ] 2.1 Local STT · 2.2 Local LLM · 2.3 Local TTS · 2.4 Local VAD · 2.5 Local RAG
- [ ] 2.6 Local embeddings · 2.7 Local vector DB · 2.8 Local app DB · 2.9 Local doc storage
- [ ] 2.10 Local dashboard · 2.11 Docker deployment · 2.12 VPN secure remote maintenance (docs)
- [ ] 2.13 No OpenAI/ElevenLabs/Vapi/Retell dependency; disclose any third-party costs

## 3. Voice quality (§4) — owner: Speech
- [ ] 3.1 Native Spain-Spanish female voice, human intonation/pauses, names/dates/numbers accurate
- [ ] 3.2 Recommend best local TTS; voice-cloning licensing explained if proposed; Spanish voice demo valued

## 4. Multilingual (§5) — owners: Speech + RAG
- [ ] 4.1 Spanish mandatory; English, French preferred
- [ ] 4.2 Auto language detection + switching, context retained, summaries always in Spanish

## 5. Real-time performance (§6) — owners: Speech + Telephony
- [ ] 5.1 Target 1–1.5s latency end-of-speech → first audible response
- [ ] 5.2 Streaming STT / LLM / TTS; efficient VAD; barge-in (rapid interruption)
- [ ] 5.3 Context retention, turn-taking, error recovery, noise handling, speaking-speed tolerance
- [ ] 5.4 Latency measured on real calls; 5 concurrent validated by load test; honest expectations

## 6. Suggested stack (§7, indicative) — owner: Architecture
- [ ] 6.1 Asterisk/SIP/LiveKit · Silero VAD · Faster-Whisper · Qwen/Llama via vLLM/Ollama/llama.cpp
- [ ] 6.2 Chatterbox/Kokoro/Piper TTS · BGE-M3 embeddings · pgvector/Qdrant · PostgreSQL
- [ ] 6.3 LlamaIndex · Docling · FastAPI · React/Next.js · Docker Compose · n8n/workers · monitoring
- [ ] 6.4 All components commercially licensed; licence inventory

## Phase 1 / M1 Architecture (§M1) — owner: Architecture
- [ ] 7.1 Architecture doc, local models installed/configured, DB + vector DB, doc storage
- [ ] 7.2 Containerised services, internal network, GPU allocation, logging/monitoring, credential mgmt
- [ ] 7.3 Deployment scripts; components replaceable independently

## M2 Conversational assistant (§M2) — owners: Telephony + RAG
- [ ] 8.1 Answer calls, understand speech, context, follow-ups, purpose + department identification
- [ ] 8.2 Collect contact info, classify enquiries, human-intervention recognition, interruptions
- [ ] 8.3 Multi simultaneous, ambiguous/incomplete handling, confirmations, STT error recovery
- [ ] 8.4 Structured data extraction; intent/urgency/missing-info/clarify/categorise/escalate
- [ ] 8.5 Never invent information; configurable via prompts/rules/KB

## M3 Knowledge base & RAG (§M3) — owner: RAG
- [ ] 9.1 Formats: PDF, Word, Excel, TXT, CSV, website/URLs, internal docs, procedures, policies, FAQ, departments, hours, services
- [ ] 9.2 Upload/ingest/extract/classify/semantic search/embeddings/retrieval/source ID
- [ ] 9.3 Versioning, approval workflow, activate/deactivate, update/remove, re-index, per-department
- [ ] 9.4 Accuracy: verified KB first; if unavailable → say cannot confirm, ask, offer human, escalate; source traceability
- [ ] 9.5 Non-developer knowledge updates

## M4 Integrations (§M4) — owner: Telephony
- [ ] 10.1 SIP, incoming management, routing, transfers to extensions, department routing, human escalation
- [ ] 10.2 Configurable rules, business hours, out-of-hours, staff-unavailable + capacity fallbacks
- [ ] 10.3 Disconnected-call handling, outcome logging (exact infra: not visible — client provides in discovery)
- [ ] 10.4 Appointments: availability by dept, book/modify/cancel, no duplicates, confirm, reminders, rules, duration, CalDAV/API
- [ ] 10.5 Messaging: confirmations/reminders/cancellations/links/info, delivery logging, retry (API spec: not visible — client provides)

## M5 Dashboard (§M5, primary UI language Spanish) — owner: Dashboard
- [ ] 11.1 Metrics: total/answered/resolved/transferred/missed/pending calls, appointments, avg duration, by dept/day/week/month, peaks, resolution rate, system status, charts/filters/date range
- [ ] 11.2 Call history: ID, datetime, duration, caller number, language, reason, Spanish summary, department, category, priority, actions, appointment, transfer, outcome, status; search + filters + Excel/CSV export
- [ ] 11.3 Tickets: auto-create, IDs, categories, priorities, dept/staff assignment, notes, statuses (Pending/In progress/Resolved/Closed), history
- [ ] 11.4 Appointments UI: calendar + list, dept filter, status, confirmation/reminder status, modify/cancel
- [ ] 11.5 KB admin: upload/manage/update/approve/activate/versions/status/categories/website sources/re-index
- [ ] 11.6 Departments CRUD, extensions, routing, hours, users, dept knowledge + appointment settings
- [ ] 11.7 RBAC roles: super admin/admin/dept manager/operator/read-only; permission scopes
- [ ] 11.8 Reports: volume/department/resolution/appointments/peaks, date range, dept filter, Excel/CSV
- [ ] 11.9 Settings: hours, routing, voice, language, instructions, escalation, retention, notifications, integrations, permissions

## M6 Production (§M6) — owner: Architecture
- [ ] 12.1 Testing: functional, E2E phone, SIP, transfer, concurrency, voice quality, latency, interruption, multilingual, retrieval accuracy, appointments, messaging, dashboard, access control, failure/recovery, backup/restore, offline, resources
- [ ] 12.2 Deployment: final server, Docker, prod config, DB, model optimisation, monitoring, backups, error handling, auto-restart, acceptance testing
- [ ] 12.3 Docs: technical, architecture diagrams, install/deploy/config/API/DB/admin, troubleshooting, backup, update procedures, training

## 8. Privacy/security (§8) — owners: Architecture + Dashboard
- [ ] 13.1 Privacy by design, local processing/storage, restricted outbound, RBAC, secure auth
- [ ] 13.2 Encryption in transit/at rest, credential mgmt, audit logs, configurable retention, controlled remote access, secure backups
- [ ] 13.3 Default: no permanent full recordings/transcripts; summaries + structured data only; synthetic test data

## 9–10. Hardware + benchmarking (§9–10) — owner: Architecture
- [ ] 14.1 Three hardware configs A (2–3 calls) / B (5 calls) / C (scalable): CPU/cores/RAM/GPU/VRAM/storage/OS/cost/capacity/latency/utilisation/upgrades/benchmark evidence
- [ ] 14.2 Benchmark methodology: E2E/median/p95 latency, time-to-first-audio, STT accuracy, voice quality, barge-in, concurrency 1/3/5, CPU/GPU/VRAM/RAM, retrieval accuracy, completion rate, recovery; estimates vs measured distinguished

## 11–13. Scalability, IP, warranty (§11–13) — owner: Architecture
- [ ] 15.1 Modular extensions (departments/languages/concurrency/chat/messaging/models/GPU)
- [ ] 15.2 Full source delivery incl. schemas, prompts, configs, dependency + licence inventory; owner-controlled repo; no vendor lock-in
- [ ] 15.3 Warranty ≥60 days preferred (90 valued), maintenance quoted separately, no mandatory subscription

## 14–16. Quotation/proposal (§14–16) — owner: Architecture (proposal doc)
- [ ] 16.1 Fixed price by milestone M1–M6 + phase totals, hours, duration, team, payment milestones
- [ ] 16.2 Answers to 29 qualification questions; assumptions/exclusions/limitations; multilingual pricing; availability
- Not visible: client identity/company name, exact telephony infra, calendar/messaging API specs, final hardware — all client-provided in discovery per posting.

## Integration scoring (2026-12-15, measured)
- §1 DONE (demo scope) · §2 DONE except Docker image build untested (PARTIAL 2.11), VPN docs only (STUB 2.12)
- §3 PARTIAL: real es_ES female Piper voice + demo WAV; premium naturalness not claimed; cloning not implemented (documented)
- §4 PARTIAL: es/en/fr voices + auto-detect measured; summaries Spanish extractive stub
- §5 PARTIAL: streaming TTS/STT segments, VAD+barge-in real; 1–1.5s target NOT met on this VM (STT bottleneck), load test pending client hardware
- §6 DONE as design/licences; stack alternatives documented
- M1 PARTIAL: architecture/compose/docs done; GPU allocation + prod install pending hardware
- M2 DONE locally (classify/route/escalate/no-invent tested); real call speech loop pending SIP
- M3 DONE except approval workflow (designed), auto-classification (manual dept tag), PDF needs pypdf
- M4: routing/hours/fallbacks/appointments/messaging-queue DONE locally; SIP transfer + CalDAV + messaging provider STUB (client infra from discovery)
- M5 DONE (Spanish dashboard, RBAC, tickets, KB admin, reports, CSV; synthetic demo data labelled)
- M6 PARTIAL: tests 113 passed; E2E phone/SIP/concurrency-on-hardware/acceptance pending
- §8 DONE design + dashboard enforcement; encryption/backup = design docs
- §9–10 DONE docs (estimates labelled); benchmarks measured only for this VM stages
- §11–13 DONE docs; §14–16 proposal structure done, prices "to quote", 29-question skeleton

## Adversarial audit (2026-12-15, 20 real E2E tests + bug hunt)
- 20/20 after fixes (first run 18/20). Defects found+fixed with regression
  tests (`tests/test_adversarial.py`, 26 tests): RAG single-generic-token
  false-positive relevance; extractive answer quoting weak/injection
  sentences; /api/users leaking demo passwords; SSRF + unbounded fetch in
  URL ingestion; docx/xlsx zip-bomb + XXE; no login rate-limit; expired
  sessions never purged; .gitignore excluding sample data + .env.example;
  Dockerfile missing Spanish corpus + import-only healthcheck; missing
  LICENSE file; pysilero-vad/pypdf missing from extras; start.sh installing
  heavy [all] (torch) by default.
- Full suite: 139 passed. Measured (dev VM): STT warm ~5.7s/utterance
  (1–1.5s target NOT met here), TTS first chunk 542ms, RAG ~1–2ms.
- Compliance estimate vs posting: ~72% met/partial-weighted; blockers are
  employer hardware (latency, concurrency, GPU), PBX/SIP credentials,
  calendar/messaging API specs, and Piper voice licence lineage.
