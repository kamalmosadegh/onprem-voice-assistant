# Proposal structure (checklist §11–16)

> **No prices are stated in this document.** Every price, hour, and
> duration field is marked **"to quote"** and must be filled by Kamal
> after discovery (client telephony, calendar/messaging APIs, final
> hardware, and exact scope are client-provided per the posting).
> Inventing a number here would be a false claim.

## Honest demo state (what exists today)

A working architecture scaffold + demo components, **not** a
production-ready system:

- Exists: shared types/interfaces/config; local-LLM client with
  extractive no-source fallback; RAG over local documents (TF-IDF by
  default, sentence-transformers if locally cached) with citations and
  honest "no source" behaviour; STT (faster-whisper, es/en/fr) and TTS
  (Piper, es_ES female voice primary) engine modules; telephony adapter
  layer with file/console fake adapters and a SIP adapter shell;
  classification/routing/appointments/messaging modules; Spanish
  dashboard app; Docker Compose (app + Ollama + PostgreSQL/pgvector);
  automated tests passing (74 at last run — re-verify before quoting).
- Does not exist yet / not proven: end-to-end real SIP call against a
  client PBX, full streaming/barge-in on live calls, production
  appointments/messaging against client APIs, complete M5 dashboard
  (all metrics/tickets/RBAC/reports), auth/RBAC/audit enforcement,
  Spanish voice-quality validation by native listeners, any measured
  latency/accuracy number on target hardware.
- The employer spec is **Spanish (Spain) primary**, natural female
  voice, English/French preferred; STT/TTS/dashboard defaults now point
  at Spanish, while some scaffold config defaults and the sample corpus
  are still English and need the Spanish pass.
- Therefore: sell the milestones below as the build plan, demo the
  grounded-RAG + fake-telephony slice as proof of approach, and never
  claim the 1–1.5 s latency, 5-concurrent capacity, or voice quality
  until measured per `docs/benchmarking.md`.

## Milestone pricing structure (M1–M6)

Fixed price per milestone, paid on acceptance of that milestone's
deliverables. Hours/duration/team size: **to quote** per milestone.

| Milestone | Deliverables (summary) | Acceptance evidence | Price | Hours | Duration |
|---|---|---|---|---|---|
| M1 Architecture | Architecture doc; local models installed/configured; PostgreSQL + pgvector; document storage; containerised services on internal network; GPU allocation; logging/monitoring; credential management; deployment scripts; independently replaceable components | Fresh install from scripts on client hardware; offline smoke test; component-swap demonstration | to quote | to quote | to quote |
| M2 Conversational assistant | Answer calls; understand Spanish speech; context + follow-ups; purpose/department identification; contact capture; enquiry classification; human-intervention recognition; interruptions/barge-in; simultaneous calls; ambiguity handling; confirmations; STT error recovery; structured extraction; never invent information; configurable prompts/rules/KB | Scripted + human Spanish test-call set; groundedness trap set passed; latency report (median/p95) | to quote | to quote | to quote |
| M3 Knowledge base & RAG | PDF/Word/Excel/TXT/CSV/website/internal docs; ingest/extract/classify/embed/retrieve with source ID; versioning; approval workflow; activate/deactivate; update/remove/re-index; per-department KB; verified-KB-first with honest fallback + escalation; non-developer updates | Client documents ingested by non-developer; retrieval accuracy report; unanswerable-question behaviour | to quote | to quote | to quote |
| M4 Integrations | SIP incoming/routing/transfers/department routing/escalation; configurable rules, business/out-of-hours, unavailable + capacity fallbacks; disconnected-call handling + outcome logging; appointments (availability, book/modify/cancel, no duplicates, confirmations, reminders, rules, CalDAV/API); messaging (confirmations/reminders/cancellations/links, delivery logging, retry) | Live test calls through client PBX/trunk; transfer + fallback drills; appointment double-booking test; message delivery log | to quote | to quote | to quote |
| M5 Dashboard (Spanish UI) | Metrics + charts/filters/date range; call history with Spanish summaries, search/filters, Excel/CSV export; tickets; appointments calendar/list; KB admin; departments CRUD; RBAC (5 roles); reports; settings (hours/routing/voice/language/instructions/escalation/retention/notifications/integrations/permissions) | Role-by-role access test; export check; Spanish UI review with client staff | to quote | to quote | to quote |
| M6 Production | Full test programme (functional, E2E phone, SIP, transfer, concurrency 1/3/5, voice quality, latency, interruption, multilingual, retrieval, appointments, messaging, dashboard, access control, failure/recovery, backup/restore, offline, resources); final-server deployment; production config; model optimisation; monitoring; backups; error handling; auto-restart; acceptance testing; technical + admin docs, diagrams, troubleshooting, backup/update procedures, training | Benchmark report (`docs/benchmarking.md`); restore drill; offline drill; signed acceptance checklist | to quote | to quote | to quote |
| **Phase total** | M1–M6 | | **to quote** | **to quote** | **to quote** |

Payment structure (to confirm): fixed price per milestone, invoiced on
milestone acceptance; no payment for unaccepted milestones; change
requests quoted separately before work starts. Team: to quote (roles:
architecture/backend, speech/telephony, dashboard — name who does what
honestly, including if it is one person).

Multilingual pricing: Spanish (Spain) included in M1–M6 as the primary
language. English and French: **to quote** as add-ons (STT/TTS voice
selection + validation, prompts, KB language handling, summaries remain
Spanish), priced per language so the client can phase them.

## Answers skeleton — 29 qualification questions

The exact wording of the 29 questions is not in this repo; replace each
slot with the posting's exact question before sending, and keep answers
consistent with the honest demo state above. Skeleton stance per slot:

1. Relevant on-premise voice-AI experience — state real projects only; demo described as demo.
2. Local LLM experience (Ollama/vLLM/llama.cpp) — name models actually run; Qwen vs Llama licence point.
3. Local STT experience / faster-whisper — Spanish accuracy approach, WER measurement plan.
4. Local TTS + Spain-Spanish female voice recommendation — Kokoro `ef_dora` (Apache-2.0, neutral Spanish) vs Piper `es_ES-sharvard-medium` (Spain accent, licence lineage to verify) vs Chatterbox cloning (MIT, consent/licensing) — recommend by listening test, not assertion.
5. Voice cloning licensing, if proposed — only with documented voice-owner consent; watermarking; not proposed by default.
6. RAG design + anti-hallucination — verified-KB-first, citations/source IDs, honest fallback, escalation.
7. Embeddings/vector DB choice — BGE-M3 (multilingual) + pgvector rationale; Qdrant alternative.
8. SIP/telephony experience (Asterisk/LiveKit) — honest level; discovery needed on client PBX/trunk.
9. Transfers, routing, escalation design — rules engine, business hours, fallbacks.
10. Appointments integration — CalDAV/API approach; duplicate prevention; client API spec needed.
11. Messaging integration — provider/API needed from client; delivery logging + retry design.
12. Latency approach to 1–1.5 s — streaming STT/LLM/TTS, VAD tuning, short answers, GPU; measured median/p95, no pre-measurement guarantee.
13. Concurrency to 5 calls — sizing (`docs/hardware.md` config B), load test 1/3/5, queueing behaviour.
14. Barge-in/interruption handling — streaming design; current scaffold limitation stated.
15. Multilingual es/en/fr — auto-detection + switching, context retention, Spanish summaries; per-language pricing.
16. Dashboard build (React/Next.js vs FastAPI-served UI) — Spanish UI, RBAC, exports; state actual stack to be used.
17. Hardware recommendation A/B/C — point to `docs/hardware.md`; estimates labelled, benchmark before purchase commitment.
18. Benchmarking methodology — point to `docs/benchmarking.md`.
19. Security/privacy/GDPR approach — point to `docs/security-privacy.md`; no permanent recordings/transcripts by default.
20. Remote maintenance — VPN-only, per-person keys, audit-logged; no backdoor.
21. Deployment approach — Docker Compose, internal network, offline operation, auto-restart, backups.
22. Testing/acceptance approach — M6 test programme; acceptance evidence per milestone.
23. Documentation + training included — technical/admin docs, diagrams, update/backup procedures, staff training.
24. Source code & IP delivery — full source incl. schemas/prompts/configs/dependency + licence inventory, owner-controlled repo, no vendor lock-in (§12).
25. Component licences / commercial use — licence inventory in README; flag Piper GPL + voice lineage, Llama Community License, n8n fair-code if proposed.
26. Third-party costs disclosure — hardware, SIP trunk/DID, electricity, optional UPS; no cloud AI per-minute fees; any paid licence named before use.
27. Warranty — offer ≥60 days (90 if Kamal agrees) defect warranty structure; scope/exclusions defined; price impact to quote.
28. Maintenance after warranty — quoted separately, optional, **no mandatory subscription** (§13); response-time tiers to quote.
29. Availability, timeline, team, communication — start date/duration/team to quote; written-communication preference and timezone stated honestly; milestone cadence + demo checkpoints.

## Assumptions

- Client provides: final hardware (or approves config A/B/C purchase),
  SIP trunk/PBX access and test extensions, calendar + messaging API
  specs/credentials, KB source documents, department/hours/routing
  rules, a Spanish-speaking reviewer for voice/summary acceptance.
- One site, one primary number range, Spanish-first; English/French as
  priced add-ons unless included in the quote.
- Internet available during installation for image/model downloads;
  core operation offline afterwards.
- Client owns legal basis/notice/consent for call handling in Spain.

## Exclusions / limitations

- Hardware purchase, SIP trunk/DID fees, electricity, UPS, network
  cabling/PBX changes: client costs, disclosed, not in milestone prices
  unless explicitly added.
- No cloud AI APIs (OpenAI/ElevenLabs/Vapi/Retell or similar) anywhere
  in the core path; adding one later is a change request with privacy
  implications stated.
- Latency/accuracy/voice-quality figures are targets until measured on
  client hardware with real calls; no guarantee is made from estimates.
- Voice cloning of a real person only with documented consent and
  licence review; not included by default.
- Custom model training/fine-tuning, CRM/ERP integrations beyond the
  named calendar/messaging APIs, and additional languages/sites:
  quoted separately.

## Scalability, IP, warranty (§11–13)

- Modular extensions: departments, languages, concurrency (add
  inference workers/GPU), chat/messaging channels, model swaps behind
  stable interfaces — each an incremental quote, not a rewrite.
- Full source delivery into an owner-controlled repository, including
  schemas, prompts, configs, and the dependency/licence inventory;
  standard open components throughout, no vendor lock-in.
- Warranty ≥60 days preferred (90 valued): defect fixes for delivered
  scope; maintenance/support afterwards quoted separately; no mandatory
  subscription for the system to keep running.
