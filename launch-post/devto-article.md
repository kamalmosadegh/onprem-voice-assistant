# Dev.to article draft — on-prem Spanish voice assistant (2026-12-15, NOT published)

## Title (exact)
On-Prem AI Voice Assistant With a Spanish Voice Agent, Local LLM and RAG: 75 vs Bland's 67 on One Real Employer Spec

## Tags
ai, voice, rag, opensource

## Cover image
benchmark-chart.png (1200×627, English only, verified visually 2026-12-15)

## Canonical / GitHub link
[REPO LINK — fill once the GitHub repo is live; never publish the placeholder]

## Article body (exact)

An employer posted a spec for an on-prem AI voice assistant: Spanish voice agent, local LLM, RAG over their own documents, and a hard rule that no data leaves the building.

I built exactly that. This is a real build, not a mockup, and the demo is free.

![Benchmark chart: this build 75, Bland 67, Retell, LiveKit and Pipecat 56, Vapi 54](benchmark-chart.png)

## What it does

Fully local. No cloud calls.
Spanish female voice, plus English and French.
RAG answers carry citations, so you can see which document each answer came from.
No source in the documents? It refuses instead of inventing an answer.
Zero per-minute cost, because nothing leaves the machine.

It also routes calls by department, books appointments with conflict checks, and escalates to a human when the request is out of scope. The dashboard is in Spanish.

## The score, and the honest part

I scored this build against the same employer spec, next to Bland, Retell, LiveKit, Pipecat and Vapi.

This build: 75. Bland: 67. The rest: 54 to 56.

The rubric is mine. Read it as requirement fit, not an independent benchmark. Cloud platforms lose points where the spec says local-only, and on raw telephony they are ahead of me. The chart does not hide that.

The method, so nobody has to trust the chart: every platform scored on the same employer requirements — local-only deployment, Spanish voice quality, RAG with citations, refusal without source, per-minute cost, telephony maturity. Self-scored by me, December 2026. Disagree with a score? Tell me which line and I will re-run it in public.

## Tested like it matters

139 tests green, including prompt injection hidden in documents, booking conflicts, and auth bypass attempts. A voice assistant that answers from your documents is only useful if it refuses when the documents do not contain the answer. That refusal is tested, not promised.

## Try it

The demo is free: [REPO LINK — fill once the GitHub repo is live]

If you run a Spanish-speaking operation and your data cannot leave your building, this is the shape of the answer.

What is your per-minute cost today, in one number?

## Filters check (strict post filters, 2026-12-15)
1. English only incl. image text: PASS (chart viewed 2026-12-15, no Persian, no emoji)
2. No duplicate lead/image/motion: PASS vs prior posts; note the same chart/lead runs on LinkedIn tonight by Kamal's order — cross-platform reuse, disclosed here
3. SEO: PASS (buyer terms in title: on-prem AI voice assistant, Spanish voice agent, local LLM, RAG; tags ai/voice/rag/opensource)
4. Virality honest score: 7.5/10 — below the 8/10 gate. Saveable chart and quotable refusal line help; self-scored benchmark naming five funded competitors invites skepticism, audience is narrow, and it is the second launch surface tonight after the LinkedIn post. Kamal ordered posting knowingly; exact-text approval still pending.
5. Numbers verified: 75/67/56/56/56/54 self-scored rubric (labelled in article and chart), 139 tests green
6. Humanizer pass: done (plain verbs, no triads, no staged run-up, facts unchanged)
7. Exact text approved by Kamal: PENDING — do not publish before his approval and the real repo link

## Risks
- Repo link placeholder must be replaced before publishing; never publish the placeholder.
- Self-scored benchmark: methodology disclosure in article and chart is the shield; never claim independent.
- Free demo offer creates first-hour reply duty; route interested replies privately, no price in thread.
