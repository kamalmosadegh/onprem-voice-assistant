# Competitor benchmark — on-premise voice assistant vs market

**Date accessed:** 2026-12-15 (all vendor pages below fetched/searched this date; secondary checks note their own check dates)
**Method:** Public docs/pricing pages only. No accounts, no signups, no paid anything.
**Rule:** Anything not publicly verifiable = **not public**. Latency/pricing numbers are quoted exactly and labelled vendor-claimed vs independently measured. No invented numbers.

> Note on sources: primary vendor pages are cited first. Where a vendor page is JS-heavy/truncated in text fetch (LiveKit pricing) or a claim lives in an FAQ not directly fetched (Vapi on-prem), a dated secondary check of that vendor page is cited and labelled as such.

---

## Comparison table (key rows)

| Dimension | Vapi | Retell AI | Bland AI | LiveKit Agents | Pipecat |
|---|---|---|---|---|---|
| Type | Hosted orchestration SaaS (developer) | Hosted voice/chat agent SaaS | Hosted full-stack enterprise SaaS (own STT/LLM/TTS) | Open-source framework + optional LiveKit Cloud | Open-source Python framework + optional Pipecat Cloud (Daily) |
| Deployment / on-prem | Cloud only; on-prem **not supported** (vendor FAQ, via secondary) | Cloud; Enterprise dedicated server/RBAC/SSO; on-prem **not public** on pricing page (conflicting secondary claims — verify with sales) | Cloud self-serve; **Enterprise: VPC / on-prem / air-gapped** (vendor docs/pricing) | **Self-hostable** server+agents+SIP; or LiveKit Cloud | **Self-hostable anywhere Python runs**; or Pipecat Cloud; Enterprise in own AWS/Azure/GCP (price not public) |
| Core AI fully local/offline? | No — orchestration + proprietary realtime models on Vapi infra; custom LLM/TTS/transcriber endpoints can be yours, but call loop is cloud | No public fully-local mode; custom LLM over WebSocket possible, voice engine is Retell cloud | Only via Enterprise on-prem/air-gapped deployment (sales-led, price not public); self-serve = Bland cloud, own models, no BYO LLM | **Yes, if you build it**: self-host + local models (e.g. Ollama LLM documented); STT/TTS local depends on plugins you wire — not a turnkey offline product | **Yes, documented local stack**: Whisper STT offline, Ollama LLM, Kokoro TTS offline — framework, you assemble/operate |
| BYO STT/LLM/TTS | Yes — widest choice, BYO API keys, custom LLM (OpenAI-compatible), custom transcriber/TTS endpoints | Partial — choose LLM/voice from Retell list, custom LLM; STT bundled in Voice Infra, no BYO STT/TTS keys public | No — own stack, no third-party/BYO LLM public | Yes — plugins + LiveKit Inference or BYO keys; local Ollama documented | Yes — 80+ providers (Daily pricing page) / 200+ integrations claimed in docs index; local services documented |
| Latency claim (vendor) | "typically around 800 milliseconds" end-to-end (FAQ via secondary); homepage "<500ms average" (via secondary) — **vendor-claimed, conflicting scopes** | "as low as 600ms" / about 600 ms (homepage via secondary) — **vendor-claimed** | "sub-400ms response latency" (vendor docs) — **vendor-claimed** | No single official end-to-end number public; depends on models/region — **not public** as a headline claim | No single official end-to-end number public — **not public** |
| Latency independently measured | Cekura benchmark: Vapi on GPT-4.1 averaged 3.08 s/response (secondary, vendor-chosen settings) | Trustpilot reports 1.5–2.5 s pauses (secondary, anecdotal, not a benchmark) | Independent/user reports ~700–1,500 ms, higher under load (secondary) | Cozzo scripted calls: 1.52 s median reply, 11 calls, 2026-10-20 (secondary) | Not public in sources checked |
| RAG / knowledge base | Yes — knowledge bases + Query tool (not on GPT-Live model); custom KB via server URL | Yes — KB first 10 free, then $8/mo each + $0.005/min usage; auto-refresh/crawl, similarity threshold/chunks tunable | Yes — 10 KB Start / 50 Build / unlimited Enterprise; KB Gaps + Citations Enterprise-only | DIY — RAG/external-data guide, tool calls; no managed KB product public | DIY — pipeline/tool/function calling; no managed KB product public |
| Hallucination / silent-failure controls | Evals/simulations, call logs, observability; no public citation/grounding guarantee — **not public** | Safety Guardrails +$0.005/min; AI QA scores hallucination/KB recall/latency ($0.10/min); prompt guidance to stay in KB; citations **not public** | Guardrails, Citations, KB Gaps, Outcomes — all Enterprise-only per pricing table | Testing/evals/simulations in framework/cloud; grounding is your code — no managed control public | Evals harness (local Ollama judge default); grounding is your code — no managed control public |
| Telephony: SIP / transfers | Vapi SIP free, Twilio/Vonage/Telnyx import; blind + warm transfer (warm not on GPT-Live/browser) | SIP trunking/custom telephony no Retell charge; warm transfer w/ context; Twilio/Telnyx $0.015/min US | SIP trunks (own Twilio/contact-center), warm/live transfers Enterprise-only; transfer $0.05/$0.04/min self-serve | SIP service + LiveKit numbers (US, inbound-only for native numbers per secondary); warm-transfer task documented | Daily PSTN/SIP, Twilio/Telnyx/Plivo/etc. serializers; SIP REFER transfer $0.20/event on Pipecat Cloud |
| Departments / routing | Squads (multi-assistant routing, incl. EN/ES/FR squad example) | Conversation-flow builder, routing/escalation rules, multi-agent handoff public in use-case pages | Conversational Pathways (branching), dispatch/batch | Multi-agent handoffs/tasks in code; departments = your design | Pipecat Flows (structured conversations) in code; departments = your design |
| Appointments / calendar | Tools incl. Google Calendar (GPT-Live docs); book via function/API tools | Native Google Calendar + Cal.com check/book/reschedule/cancel public | Appointment Scheduling Node — Enterprise-only per pricing table; Cal.com integration tool | DIY tool calls; no native calendar product public | DIY tool calls; no native calendar product public |
| Messaging | SMS tool (built-in send SMS), chat/web | SMS $0.01/msg + $20/mo Retell SMS; chat agents from $0.002/msg | SMS & Web Chat, SMS Node, iMessage — Enterprise-only per pricing table | WhatsApp connector (secondary); otherwise DIY | WhatsApp transport public in docs index/secondary; SMS via telephony provider DIY |
| Dashboard / analytics / RBAC | Dashboard, call logs/cost/latency per turn, testing/simulation; RBAC Pro ($999/mo min), Custom RBAC+SSO Premier | Dashboard, call analytics/transcripts, simulation, AI QA; RBAC + Custom SSO Enterprise | Dashboard, conversations, dispositions/outcomes, evaluations; SSO Enterprise; RBAC detail **not public** on pricing page | LiveKit Cloud observability/recordings/simulations; role-based access on Scale (secondary); self-host = DIY | Pipecat Cloud observability; self-host = DIY; RBAC/SSO Enterprise (Daily pricing: SSO, data residency) |
| Pricing model | $0.05/min hosting prepaid + STT/LLM/TTS pass-through at cost + telephony; packages Core $29/mo, Pro 10% hosting $999/mo min, Premier custom | Pay-as-you-go, no platform fee: headline $0.07–$0.44/min on pricing page top (FAQ on same page still says $0.07–$0.31 — see note); $0.055/min Voice Infra + LLM + voice + telephony + add-ons; Enterprise custom | $0.14/min Start ($0 platform), $0.12/min Build ($299/mo platform), Enterprise custom; rate covers LLM+STT+TTS, phone separate pass-through | Self-host $0 licence; Cloud Build $0 (1,000 agent min), Ship from $50/mo (5,000 min), Scale from $500/mo (50,000 min), then $0.01/agent-min + models + telephony | Framework $0; Pipecat Cloud agent-1x $0.01/active min (2x $0.02, 3x $0.03) + PSTN $0.018/min / SIP $0.003–$0.02/min + provider model costs |
| Spanish / English / French | EN/ES/FR squad example; multilingual auto-detect (Deepgram/Google/Gladia), Azure 140+ languages TTS, Vapi voices 40+ | 55+ languages; Spanish es-ES + es-419, French fr-FR + fr-CA, English variants; mid-call switching claimed | 40+ languages claimed; BTTS V2 lists EN, ES, FR (+13 more); "Fluent" multilingual EN/ES/FR/DE switching (changelog) | Depends on STT/TTS/LLM chosen; e.g. Ink Whisper lists es/fr/en among many; turn detector language count secondary | Depends on services; Whisper 99+ languages, Kokoro lists Spanish + French variants, local |
| Spanish voice quality claim | "native voice quality" generic multilingual claim; no Spanish-specific measured quality public | "Natural voices for each language" incl. Spanish LatAm/Spain; no measured Spanish quality public | No Spanish-specific measured quality public | Not public (provider-dependent) | Not public (model-dependent) |
| Licence | Proprietary SaaS | Proprietary SaaS | Proprietary SaaS | **Apache-2.0** framework/server/SIP; turn-detection models under separate LiveKit Model License (use only with LiveKit Agents) | **BSD-2-Clause** framework incl. Smart Turn model |

**Retell price-range note (measured discrepancy, 2026-12-15):** Retell pricing page top says "$0.07-$0.44 min" while its own FAQ lower on the same page says "$0.07 to $0.31 per minute". A secondary tracker also recorded the headline changing $0.31→$0.44 on 2026-12-15. Quote the component rates, not the headline range, in any scorecard.

---

## 1) Vapi

1. **Deployment:** Fully managed cloud platform ("A fully managed platform / No need to build infrastructure"). On-prem: secondary checks quoting Vapi FAQ: "does not support on-premise deployments" / "No, Vapi does not support on-premise deployments". One secondary notes a conflicting AWS Marketplace listing advertising deployment into your AWS account — unresolved publicly, verify before claiming either way. Core AI cannot run fully local/offline: proprietary realtime models "are not customizable and run on Vapi's infrastructure" (docs data-flow page), even though custom LLM/TTS/transcriber endpoints can be yours.
   - https://vapi.ai/pricing
   - https://docs.vapi.ai/security-and-privacy/data-flow
   - https://nextlevel.ai/blog/vapi-vs-bland-ai/ (secondary, checked 2026-10-06, quoting Vapi FAQ)
   - https://bolcho.pro/blog/self-hosted-vapi-retell-alternatives/ (secondary, AWS Marketplace conflict)
2. **STT/LLM/TTS:** BYO keys supported for many LLM providers (OpenAI, Anthropic, Azure OpenAI, Gemini, Groq, DeepSeek, OpenRouter, Together, Cerebras, DeepInfra, Perplexity, Anyscale, xAI) and voice providers (ElevenLabs, Cartesia, Deepgram, OpenAI TTS, Azure, LMNT, Rime, Smallest, Neuphonic, WellSaid, Hume); custom LLM via OpenAI-compatible endpoint (your own server possible for the LLM leg only); custom transcriber via WebSocket; custom TTS via audio-streaming endpoint. Spanish quality: no Spanish-specific measured claim public.
   - https://docs.vapi.ai/security-and-privacy/data-flow
   - https://docs.vapi.ai/customization/custom-llm/fine-tuned-openai-models
   - https://docs.vapi.ai/customization/custom-llm/using-your-server
3. **Latency:** Vendor-claimed, two scopes: FAQ "typically around 800 milliseconds" end-to-end; homepage "<500ms average latency" (both via secondary). Vapi docs instead break latency into per-turn stages (transport/transcription/endpointing/model/voice) with no official end-to-end headline (secondary check 2026-12-13). Independently measured: Cekura benchmark Vapi on GPT-4.1 averaged 3.08 s/response, interruption 4.73/5 (secondary; providers chose own models/settings — not comparable to headline claims).
   - https://nextlevel.ai/blog/vapi-vs-bland-ai/
   - http://dev.to/shubhampalriwala/vapi-vs-retell-ai-2026-latency-pricing-per-minute-testing-and-call-analytics-compared-3b2l
   - https://www.cekura.ai/blogs/vapi-vs-bland
4. **RAG/KB:** Knowledge bases + Query tool (searches KB, returns matching content); not available on GPT-Live model — use function/API/MCP retrieval there. Citations/grounding guarantee: **not public**. Hallucination controls: evals/simulations, call logs with Knowledge Base/Transfer/Latency categories, observability — detection, not a public silent-failure guarantee.
   - https://docs.vapi.ai/tools
   - https://docs.vapi.ai/gpt-live/tools
   - https://docs.vapi.ai/observability/logs/call-logs
   - https://vapi.ai/pricing (testing & simulation, critical monitoring included)
5. **Telephony:** Vapi Telephony/SIP free, WebSockets free, Daily WebRTC free; Twilio inbound $0.008/min, outbound $0.014/min, Vonage $0.00814/min, Telnyx $0.0055/min; dedicated SIP on Premier. Transfer Call tool routes to phone number or SIP URI; blind transfers on native Twilio/Vapi SIP; warm transfer exists outside GPT-Live (secondary + GPT-Live docs say warm not supported there). Departments: Squads route between assistants. Appointments: tool-based (incl. Google Calendar tool on GPT-Live). Messaging: built-in send-SMS tool.
   - https://vapi.ai/pricing
   - https://docs.vapi.ai/tools
   - https://docs.vapi.ai/gpt-live/overview
   - https://docs.vapi.ai/squads/examples/multilingual-support
6. **Dashboard/analytics/RBAC:** Dashboard, call logs/cost breakdown, per-turn latency metrics; RBAC on Pro, Custom RBAC+SSO on Premier; no SCIM (secondary quoting SSO docs).
   - https://vapi.ai/pricing
   - https://docs.vapi.ai/observability/logs/call-logs
7. **Pricing:** Pre-paid $0.05/min Vapi hosting, models pass-through at cost (example ranges on pricing page: Deepgram transcriber $0.0095–$0.0099/min, OpenAI model $0.0077–$0.0452/min, ElevenLabs voice $0.0146–$0.0238/min; 1,000-min estimate $82–$129/mo). No package: $5 free credits, 4 concurrent, 1 number, 14-day retention. Core $29/mo (10 concurrent), Pro 10% of hosting, $999/mo minimum (30 concurrent, RBAC), Premier custom. HIPAA add-on $2,000/mo; extra concurrency $10/line/mo.
   - https://vapi.ai/pricing
8. **Multilingual:** EN/ES/FR dedicated-assistant squad example (Spanish voice es-ES-ElviraNeural in example); automatic language detection via Deepgram Nova-3 "Multi", Google STT multilingual, Gladia; Azure TTS 400+ voices / 140+ languages; Vapi Voices 40+ with automatic language selection; OpenAI TTS 50+.
   - https://docs.vapi.ai/customization/multilingual
   - https://docs.vapi.ai/squads/examples/multilingual-support
9. **Licence:** Proprietary SaaS — no open-source licence public.

## 2) Retell AI

1. **Deployment:** Cloud SaaS. Pricing page Enterprise adds Dedicated Stable Server (add-on, +$0.02/min), RBAC, Custom SSO — **no on-prem/self-host offer on the pricing page**. Secondary sources conflict (some claim Enterprise on-prem/VPC/air-gapped, others "no self-hosted edition listed") — treat on-prem as **not public / sales-verify**, do not claim it either way in a scorecard. Fully local/offline core: not public; custom LLM over WebSocket exists (latency docs reference custom-LLM websocket RTT), voice engine remains Retell cloud.
   - https://www.retellai.com/pricing
   - https://docs.retellai.com/reliability/check-actual-latency
   - https://iimagined.ai/blog/best-voice-ai-platforms-2026 (secondary: dedicated server, no self-hosted edition)
   - https://www.testmuai.com/blog/vapi-vs-retell-vs-bland/ (secondary claiming Enterprise on-prem — conflicts with above)
2. **STT/LLM/TTS:** STT bundled in Retell Voice Infra ($0.055/min covers speech recognition, turn taking, linking LLM/voice/tools/phone). LLM choice from Retell list (Tell-1 $0.035/min, OpenAI GPT $0.0016+/min, Anthropic Claude $0.0032+/min, Google Gemini $0.0080+/min, realtime models higher) or custom LLM. Voices: Retell/Cartesia/OpenAI/Minimax/Fish/Inworld $0.015/min, ElevenLabs $0.040+/min. BYO local STT/TTS models: **not public**. Spanish quality: "Natural voices for each language" incl. Spanish (Latin America and Spain) — marketing claim, no measured Spanish quality public.
   - https://www.retellai.com/pricing
   - https://www.retellai.com/use-cases/multilingual-call-center
3. **Latency:** Vendor-claimed "as low as 600ms" from end of caller speech / about 600 ms (homepage via secondary checks 2026-11-17 and 2026-12-13). Retell docs define e2e latency and expose p50/p90/p99 per call; KB retrieval "generally under 100ms" vendor claim. Independently measured: no reproducible benchmark public in sources checked; anecdotal 1.5–2.5 s pauses in reviews (secondary).
   - https://www.cognyx.ai/blog/vapi-vs-retell-vs-elevenlabs-2026
   - http://dev.to/shubhampalriwala/vapi-vs-retell-ai-2026-latency-pricing-per-minute-testing-and-call-analytics-compared-3b2l
   - https://docs.retellai.com/reliability/check-actual-latency
   - https://docs.retellai.com/build/knowledge-base
4. **RAG/KB:** Knowledge bases linked to agent; sources incl. URL/Google Drive/OneDrive/Notion with 24h auto-refresh/crawl; similarity threshold (default 0.6) and chunks-to-retrieve (recommended 3) tunable; first 10 KB free, then $8/mo each, usage +$0.005/min. Hallucination controls: Safety Guardrails +$0.005/min; AI QA measures hallucination rate (fabrication/contradiction/confusion), KB recall, latency — $0.10/min after $10 credits; docs FAQ suggests prompt wording to prevent answering outside KB (i.e. prompt-level, not a hard grounding guarantee). Citations to caller: **not public**.
   - https://www.retellai.com/pricing
   - https://docs.retellai.com/build/knowledge-base
   - https://docs.retellai.com/ai-qa/terminologies
   - https://docs.retellai.com/ai-qa/address-metric-issues
5. **Telephony:** Retell Twilio/Telnyx $0.015/min, US toll-free $0.06/min, SIP trunking/custom telephony no Retell charge; numbers $2/mo, toll-free $5/mo, verified $10/mo; warm transfer with transcript/summary/context; routing to bilingual staff/departments via flow builder. Appointments: native Google Calendar + Cal.com check/book/reschedule/cancel. Messaging: SMS $0.01/msg, Retell SMS $20/mo; chat agents from $0.002/msg.
   - https://www.retellai.com/pricing
   - https://www.retellai.com/use-cases/remote-receptionist
   - https://www.retellai.com/use-cases/bilingual-virtual-receptionist
6. **Dashboard/analytics/RBAC:** Call analytics/transcripts, simulation testing, post-call analysis, AI QA on pay-as-you-go; RBAC + Custom SSO Enterprise only.
   - https://www.retellai.com/pricing
7. **Pricing:** Pay-as-you-go, no platform fee/minimum/contract, $10 free credits, 20 concurrent calls included (extra $8/concurrent/mo). Components: Voice Infra $0.055/min + LLM + voice + telephony + add-ons (KB/guardrails/denoising +$0.005/min each, PII removal +$0.01/min, batch +$0.005/dial, branded +$0.10/outbound). Calculator presets $0.105 / $0.134 / $0.198 per min. Headline range discrepancy on same page: $0.07–$0.44 (top) vs $0.07–$0.31 (FAQ) — quote components. Enterprise custom.
   - https://www.retellai.com/pricing
8. **Multilingual:** 55+ languages/variants claimed; Spanish es-ES + es-419, French fr-FR + fr-CA, English US/UK/India/Australia/NZ; automatic detection + mid-call switching claimed; vendor itself notes mixing language families uses a multilingual pipeline "less accurate per language" (manufacturing page FAQ).
   - https://www.retellai.com/use-cases/multilingual-call-center
   - https://www.retellai.com/industry/manufacturing-distribution
9. **Licence:** Proprietary SaaS.

## 3) Bland AI

1. **Deployment:** Self-serve cloud; Enterprise: isolated infrastructure run by Bland, plus vendor docs/llms index: "Self-hosted and on-premises deployments are available for regulated industries" and "Enterprise customers can run Bland in their own VPC or private cloud, on-premises, or air-gapped." Price/terms for on-prem: **not public** (custom Enterprise). Fully local/offline only in that Enterprise air-gapped mode; self-serve core AI is Bland cloud.
   - https://www.bland.ai/pricing
   - https://docs.bland.ai/llms.txt
   - https://www.bland.ai/llms.txt
2. **STT/LLM/TTS:** Own full stack — "Bland owns the full voice AI stack: telephony, speech-to-text, language model, text-to-speech, and pathway orchestration"; "zero third-party AI" trust claim via secondary. No BYO LLM/STT/TTS public. Spanish quality: no measured Spanish-specific claim public.
   - https://docs.bland.ai/llms.txt
   - https://agentvoice.com/agentvoice-vs-bland/ (secondary)
3. **Latency:** Vendor-claimed "sub-400ms response latency" (docs index), marketed for Turbo mode vs stated 1,240 ms industry average (secondary). Independently measured/reported: real-world ~700–1,500 ms, higher under load (secondary); ~800 ms average in review roundups. No reproducible public benchmark with method found.
   - https://docs.bland.ai/llms.txt
   - https://aipedia.wiki/tools/bland-ai/ (secondary, verified against bland.ai/pricing 2026-07-02)
   - https://www.eesel.ai/blog/bland-ai-review (secondary)
4. **RAG/KB:** Knowledge bases 10 Start / 50 Build / unlimited Enterprise; Knowledge sources attachable/testable in agent builder. Knowledge Base Gaps, Citations, Guardrails (Protected Calls), Outcomes — Enterprise-only in pricing compare table. Citations docs: "How agents cite knowledge base sources during conversations" (Enterprise) + post-call citation schemas (structured extraction). Guard Rails: automated monitoring on every AI response to catch critical failures (docs index) — plan gating per pricing table is Enterprise.
   - https://www.bland.ai/pricing
   - https://docs.bland.ai/llms.txt
5. **Telephony:** Own Twilio integration, SIP trunks from any contact-center/telephony provider, or Bland built-in Twilio at pass-through; BYOT customers do not pay transfer fees. Transfer time $0.05/min Start, $0.04/min Build; warm/live transfers Enterprise-only. SIP docs cover inbound/outbound/transfers, REFER/new INVITE/warm, 3CX/Bandwidth/Five9/NICE/Telnyx/Twilio integrations. Departments: Conversational Pathways branching. Appointments: Appointment Scheduling Node Enterprise-only; Cal.com integration tool exists. Messaging: SMS & Web Chat, SMS Node, iMessage — Enterprise-only per pricing table.
   - https://www.bland.ai/pricing
   - https://docs.bland.ai/llms.txt
6. **Dashboard/analytics/RBAC:** Dashboard conversations across phone/messaging/web chat, dispositions/outcomes, evaluations/testbed; SSO Enterprise; RBAC specifics **not public** on pricing page.
   - https://www.bland.ai/pricing
   - https://docs.bland.ai/llms.txt
7. **Pricing:** Start $0.14/min, $0 platform fee, no card, 2 credits + inbound number, 10 concurrent, 100 calls/day. Build $0.12/min + $299/mo platform, 50 concurrent, 2,000 calls/day. Enterprise custom. Rate covers LLM+STT+TTS, no token charges/pass-throughs; phone billed separately (own carrier or Bland pass-through). 99.9% uptime SLA all plans per pricing table.
   - https://www.bland.ai/pricing
8. **Multilingual:** "40+ languages out of the box" vendor claim. BTTS V2 supported languages list includes English, Spanish, French, German, Czech, Dutch, Bulgarian, Chinese, Danish, Estonian, Finnish, Korean, Japanese, Norwegian, Italian, Polish, Russian. Changelog: "Fluent" multilingual option, improved switching across English, Spanish, French, German. Inbound language options include es and es-419.
   - https://docs.bland.ai/llms.txt
   - https://docs.bland.ai/changelog/01_20_2026
   - https://www.bland.ai/changelog
   - https://docs.bland.ai/api-v1/post/inbound-number-update
9. **Licence:** Proprietary SaaS.

## 4) LiveKit Agents

1. **Deployment:** Open-source framework (Python + Node.js) + open-source WebRTC media server + SIP service — self-hostable end to end; optional LiveKit Cloud hosting. Fully local/offline core is possible only if you also self-host/localise STT/LLM/TTS (LLM via local Ollama documented; other legs provider/plugin-dependent) — framework, not a turnkey offline assistant. Turn detection: full model on LiveKit Inference; open-weight v1-mini runs locally on CPU free (secondary).
   - https://docs.livekit.io/agents/models/llm/ollama/
   - https://docs.livekit.io/agents/integrations/openai/ (open-source framework, SIP telephony overview)
   - https://agentscamp.com/tools/livekit (secondary)
2. **STT/LLM/TTS:** Plugin architecture for many providers (STT e.g. Deepgram, Whisper, Azure, Google; LLM OpenAI/Anthropic/Google/open models; TTS ElevenLabs/Cartesia/Google/Azure/Deepgram — secondary summary of docs) or LiveKit Inference single-key models. BYO keys billed by provider. Local LLM: Ollama plugin, default base_url http://localhost:11434/v1, default model llama3.1. Spanish quality: provider-dependent, **not public** as a LiveKit claim.
   - https://docs.livekit.io/agents/models/llm/ollama/
   - https://docs.livekit.io/agents/models/stt/
   - https://docs.livekit.io/agents/models/inference/#data-residency
3. **Latency:** No official headline end-to-end number public — **not public**; budget depends on VAD/STT/LLM TTFT/TTS/network (secondary estimate under 800 ms time-to-first-audio on cascading stack, 500–800 ms after tuning). Independently measured: Cozzo scripted test calls 1.52 s median reply (11 calls, 2026-10-20), self-hosted agent; 11/15 receptionist calls passed at 2.00 s median (secondary).
   - https://cozzo.io/compare/livekit-vs-pipecat
   - https://www.forasoft.com/blog/article/livekit-ai-agent-development (secondary estimate)
4. **RAG/KB:** External-data/RAG best-practices guide + tool calls; no managed knowledge-base product, citations, or hallucination control public — you build grounding/evals yourself (framework testing + Cloud simulations exist).
   - https://docs.livekit.io/agents/logic/external-data/
5. **Telephony:** SIP support for inbound/outbound via trunks; LiveKit phone numbers US local/toll-free, native numbers inbound-only (secondary, docs-based), outbound via third-party SIP/Twilio connector; WhatsApp connector (secondary). WarmTransferTask prebuilt: agent-assisted warm transfer with SIP dialing, hold music, context handoff. Departments: multi-agent handoffs/tasks in code. Appointments/messaging: DIY tools, no native calendar/SMS product public.
   - https://docs.livekit.io/agents/llms.txt (WarmTransferTask listing)
   - https://dbotmaker.io/review/livekit-agents (secondary)
6. **Dashboard/analytics/RBAC:** LiveKit Cloud: agent deployments, session observability, recordings, simulations; role-based access on Scale, team collaboration on Ship (secondary reading of pricing page); self-hosted = DIY observability/RBAC.
   - https://livekit.com/pricing (text fetch truncated 2026-12-15; figures below from dated secondary reads of this page)
   - https://cozzo.io/guides/livekit-pricing (secondary)
7. **Pricing:** Self-host $0 licence (pay own infra/models). Cloud: Build $0/mo, 1,000 agent session minutes, 5 concurrent, 1 free US number (50 inbound min), $2.50 inference credits, no card. Ship from $50/mo, 5,000 minutes then $0.01/min, 20 concurrent. Scale from $500/mo, 50,000 minutes then $0.01/min, up to 600 concurrent. Enterprise custom. Models/telephony/observability metered on top (e.g. calculator default phone estimate $0.0479/min, secondary). US local inbound $0.01/min after allowance; third-party SIP $0.004/min Ship / $0.003/min Scale after included minutes (secondary).
   - https://livekit.com/pricing
   - https://tradeswithai.com/guides/livekit-pricing/ (secondary, read pricing page 2026-12-02)
   - https://dbotmaker.io/review/livekit-agents (secondary)
8. **Multilingual:** Model-dependent. Example: Cartesia Ink Whisper via Inference lists en, es, fr among ~90 language codes. Turn detector supports 14 languages (secondary). No platform-level ES/EN/FR quality claim public.
   - https://docs.livekit.io/agents/models/stt/
   - https://resources.rework.com/tools/ai-data-infra/livekit-vs-pipecat (secondary)
9. **Licence:** Apache-2.0 (agents framework, server, SIP). Exception: turn-detection models under LiveKit Model License — use only together with LiveKit Agents framework, not standalone/other frameworks (secondary quoting MODEL_LICENSE).
   - https://github.com/livekit/agents
   - https://zian.ai/livekit-agents-vs-pipecat/ (secondary licence asymmetry)

## 5) Pipecat

1. **Deployment:** Open-source Python framework maintained by Daily; self-host anywhere Python runs (own machine/server/on-device), or Pipecat Cloud managed hosting, or Pipecat Enterprise in own AWS/Azure/GCP (price not public, secondary). Fully local/offline core documented as composable: local Whisper STT + Ollama LLM + local Kokoro TTS example pipelines exist (incl. SIPhon serializer example with Whisper + Ollama + Kokoro) — you assemble/operate, not turnkey.
   - https://docs.pipecat.ai/api-reference/server/services/stt/whisper
   - https://docs.pipecat.ai/api-reference/server/services/tts/kokoro
   - https://docs.pipecat.ai/api-reference/server/services/serializers/siphon
   - https://www.launchpadhq.io/platform/pipecat (secondary, Enterprise)
2. **STT/LLM/TTS:** Bring-your-own provider: Daily pricing page "80+ service providers for LLM, STT, and TTS including Anthropic, Cartesia, Deepgram, ElevenLabs, Google, OpenAI" billed to provider. Local: WhisperSTTService offline (Faster Whisper, CPU/CUDA/MLX, no API key, 99+ languages, auto-detect with language=None); Ollama LLM service; KokoroTTSService local offline ONNX, no API key, Spanish Language.ES listed, French region variants. Spanish voice quality measured claim: **not public**.
   - https://www.daily.co/pricing/pipecat-cloud/
   - https://docs.pipecat.ai/api-reference/server/services/stt/whisper
   - https://docs.pipecat.ai/api-reference/server/services/tts/kokoro
   - https://docs.pipecat.ai/pipecat/learn/speech-to-text
   - https://docs.pipecat.ai/api-reference/server/services/supported-services
3. **Latency:** No official headline end-to-end number public — **not public** (depends on pipeline/models/transport). Independently measured figure: not public in sources checked.
4. **RAG/KB:** No managed KB/citations product public; retrieval/grounding is pipeline/tool code you write. Evals harness built in: scripted/simulated scenarios, judge LLM on local Ollama by default (gemma4:12b), local Kokoro/Whisper/Moonshine audio services — testing aid, not a runtime hallucination guarantee.
   - https://docs.pipecat.ai/pipecat/evals/overview
   - https://docs.pipecat.ai:443/pipecat/evals/scenario-configuration
5. **Telephony:** Transports incl. Daily WebRTC, WebSocket, LiveKit, Vonage, WhatsApp (secondary/docs index); telephony via Daily PSTN/SIP and Twilio/Telnyx/Plivo/Exotel/Genesys/Vonage serializers. Pipecat Cloud: Daily PSTN dial-in/out $0.018/min (SIP included), Daily SIP $0.003–$0.02/min, SIP REFER transfer $0.20/event (Daily leaves call after handoff; anchored transfers keep accruing minutes). Departments: Pipecat Flows structured conversations in code. Appointments/messaging: DIY tools; WhatsApp voice transport public, SMS/calendar native product **not public**.
   - https://www.daily.co/pricing/pipecat-cloud/
   - https://docs.pipecat.ai:443/llms.txt (telephony/deployment index)
6. **Dashboard/analytics/RBAC:** Pipecat Cloud observability/autoscaling (secondary + Daily GA post); Enterprise SSO, custom data residency, 24/7 support on Daily pricing page; self-hosted dashboard/RBAC = DIY, **not public** as framework feature.
   - https://www.daily.co/pricing/pipecat-cloud/
   - https://www.daily.co/blog/pipecat-cloud-is-now-generally-available/
7. **Pricing:** Framework $0. Pipecat Cloud: agent-1x (0.5 vCPU, 1 GB) $0.01/active min, reserved $0.0005/min; agent-2x $0.02 / $0.0010; agent-3x $0.03 / $0.0015. Daily WebRTC voice free for 1:1 sessions on Pipecat Cloud; voice+video $0.004/participant-min. PSTN $0.018/min, SIP $0.003–$0.02/min, SIP REFER $0.20/event, audio recording $0.005/min. STT/LLM/TTS billed by your providers on top (enterprise bundled inference by email quote).
   - https://www.daily.co/pricing/pipecat-cloud/
8. **Multilingual:** Service-dependent; Whisper 99+ languages with auto-detection, Kokoro Spanish + French variants local, multilingual STT guidance in docs (many services default English, set language/auto-detect explicitly).
   - https://docs.pipecat.ai/pipecat/learn/speech-to-text
   - https://docs.pipecat.ai/api-reference/server/services/stt/whisper
   - https://docs.pipecat.ai/api-reference/server/services/tts/kokoro
9. **Licence:** BSD-2-Clause framework, incl. Smart Turn model (secondary + repo). Note: Daily acquisition by Deepgram announced 2026-10-29 with Pipecat to remain open source under an independent foundation (secondary) — governance risk to note, licence unchanged publicly.
   - https://github.com/pipecat-ai/pipecat
   - https://www.launchpadhq.io/platform/pipecat (secondary, acquisition)

---

## Scorecard implications (evidence-bound)

- **Only Bland (Enterprise, custom price) publicly offers vendor-run on-prem/VPC/air-gapped as a product.** Vapi explicitly does not; Retell on-prem is not public/conflicting; LiveKit/Pipecat are self-host frameworks (you build/operate the assistant, dashboard, RBAC, RAG, calendar).
- **Fully local/offline core AI is documented only as DIY assembly** (Pipecat Whisper+Ollama+Kokoro; LiveKit Ollama + your STT/TTS choices) or Bland Enterprise air-gapped. No competitor publicly sells a turnkey, self-serve, fully-offline assistant with dashboard/RBAC/calendar — that gap is the defensible wedge, if Kamal's product actually ships those.
- **Latency headlines are vendor claims with different scopes** (Bland sub-400 ms, Retell ~600 ms, Vapi ~800 ms FAQ vs <500 ms homepage) and independent reports run materially higher. A measured p50/p90 with stated method would beat all three claims on evidence tier.
- **Hallucination/silent-failure:** Retell (guardrails + AI QA scoring) and Bland Enterprise (guardrails/citations/KB gaps) are the only managed controls; citations are Enterprise-gated at Bland and not public at Retell/Vapi. A public grounding/citation + silent-failure receipt would be differentiated — and must be measured, not claimed.
- **Price anchor:** hosted all-in roughly $0.07–$0.20/min typical (Retell components, Vapi pass-through estimate $0.082–$0.129/min at 1,000 min, Bland $0.12–$0.14/min + phone); framework cloud hosting $0.01/min + models/telephony. On-prem pricing for Bland/Retell Enterprise is not public — do not invent a comparison number.
