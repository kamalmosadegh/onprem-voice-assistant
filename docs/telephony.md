# Telephony

Transport layer for the on-premise voice AI assistant. It moves audio/text
between a caller and the pipeline (STT → RAG/LLM → TTS, owned by teammates);
it does no speech recognition, reasoning, or synthesis itself.

Constraints honoured: zero budget, free/open-source only, English-only, no
secrets in code, no paid provider, nothing published. Python stdlib only —
this module imports and tests standalone even before the rest of the
project exists.

Code: `voice_assistant/telephony.py` · Tests: `tests/test_telephony.py`

## Interface

Every transport implements `TelephonyAdapter`:

```python
adapter = SomeAdapter(on_audio=pipeline_callback)
adapter.start()                 # begin session (blocks for console/SIP)
adapter.send_audio(b"...")      # raw bytes to the caller
adapter.send_audio("reply.wav") # ...or a path to an audio file
adapter.stop()                  # end session; safe to call twice
```

The pipeline is injected as a callback, so telephony never imports STT/TTS
directly (a defensive lazy loader, `load_pipeline_callback()`, can find
`process_audio`/`handle_audio`/`run_pipeline` in `voice_assistant.pipeline`
if present, and returns `None` otherwise — it never raises):

```python
def on_audio(audio_bytes: bytes, session: CallSession) -> bytes | str | Path | None:
    """One caller utterance in; reply audio (bytes or path) out, or None."""
```

A one-argument callback `on_audio(audio_bytes)` is also accepted. Returning
`None` sends nothing. If no callback is configured, adapters raise
`TelephonyError` — they never fake a reply.

## Local test modes (no phone needed)

### FileAdapter — audio file in → pipeline → audio file out

```python
from voice_assistant.telephony import FileAdapter

adapter = FileAdapter("question.wav", "answer.wav", on_audio=pipeline)
adapter.start()   # reads input, dispatches once, writes the reply, ends
```

First `send_audio()` overwrites the output file; later turns append, so a
streaming pipeline can emit several chunks. This is the deterministic
end-to-end loop for tests and offline demos.

### ConsoleAdapter — text in → pipeline → text out

```python
from voice_assistant.telephony import ConsoleAdapter

ConsoleAdapter(on_text=lambda text, session: reply(text)).start()  # REPL
```

`start()` reads lines until EOF or `quit`/`exit`. `handle_text(text)` runs a
single turn (used by tests); `input_fn`/`output_fn` are injectable.
`send_audio()` on console prints an explicit `[audio reply: N bytes]`
marker instead of silently dropping audio.

## Sessions, call state, turn log

Each session is a `CallSession`: `session_id`, `caller`, `started_at` /
`ended_at` (ISO-8601 UTC), `metadata`, and a `turns` log. Every turn is a
`Turn(timestamp, direction, kind, size_bytes, text)` where direction is
`inbound`/`outbound`/`system`, kind is `audio`/`text`/`event`, and `text`
is a ≤200-char preview (raw audio is never logged).

Call state machine (invalid transitions raise `InvalidStateTransition`):

```
idle ──► ringing ──► active ──► ended
  │                    ▲
  └────────────────────┘        (file/console go idle → active directly)
  └──────────────► ended        (early hang-up from any live state)
```

### Barge-in

`adapter.interrupt_playback(reason)` sets the `playback_interrupted` event
and logs a system turn. On a real SIP call, caller audio arriving while the
assistant is speaking must stop TTS playback immediately — the playback
loop polls this event between 20 ms frames and aborts. Two gotchas the
real wiring must handle:

1. **Self-interruption:** the caller's audio includes echo of our own TTS.
   Gate barge-in on VAD/energy *after* echo cancellation in the SIP stack,
   or the assistant will interrupt itself every turn.
2. **Threading:** stack media callbacks run on the SIP stack's threads.
   Keep them fast — enqueue frames, run STT/pipeline on a worker thread,
   never block the media thread.

In the stub, `_on_media_audio()` already sets the barge-in flag before
dispatching, so the behaviour is exercised by tests.

## SIP layer (stub, by design)

Status 2026-12-15: still a stub. No real call, registration, or RTP
media has ever run through this code; tests pin only the refusal
paths and the state machines below. NAT, codecs, DTMF, transfers,
and PBX quirks remain completely unproven until a stack is wired
and tested against a real PBX/trunk.

`SipAdapter` is config-driven and honest about what it cannot do yet:

| Situation | Behaviour |
|---|---|
| Any of `SIP_SERVER` / `SIP_USERNAME` / `SIP_PASSWORD` missing | `start()` raises `SipNotConfiguredError` listing the missing names. **No network attempt.** |
| Configured, but PJSIP Python bindings (`pjsua2`) not installed | `start()` raises `SipLibraryMissingError` with install guidance. **No fake call.** |
| Configured and library present | Registration/media wiring is the marked `TODO(sip-integration)` block in `SipAdapter.start()`; `start()` raises `NotImplementedError` rather than pretending to register. |
| `send_audio()` / `dial()` / `answer()` without registration or an active call | `SipNotConnectedError`. |

What *is* real today: the config parsing, the registration state machine
(`unconfigured → unregistered → registering → registered / failed /
deregistering`), the call state machine, the turn log, and the
stack-callback entry points (`_on_registration_state`, `_on_incoming_call`,
`_on_call_answered`, `_on_call_ended`, `_on_media_audio`) that a stack
integration will call. Wiring a stack fills in TODO blocks; it does not
change the interface.

### Configuration (`.env.example` entries)

Add these to the project `.env.example` (values are placeholders only —
real credentials live in a local `.env` that is never committed):

```dotenv
# --- Telephony / SIP (optional; leave blank for file/console mode) ---
# SIP registrar / PBX host, e.g. a self-hosted Asterisk/FreeSWITCH or a
# free SIP account. Blank = SIP disabled, no network attempts.
SIP_SERVER=
# SIP account username / extension.
SIP_USERNAME=
# SIP account password. Local .env only; never commit, never log.
SIP_PASSWORD=
# Optional: registrar port (default 5060; 5061 for TLS).
SIP_PORT=5060
# Optional: udp | tcp | tls (default udp; prefer tls + SRTP in production).
SIP_TRANSPORT=udp
# Optional: local SIP port to bind (default 0 = stack picks).
SIP_LOCAL_PORT=0
# Optional: display name shown to callees.
SIP_DISPLAY_NAME=
```

The password is never included in `repr(SipConfig)`, error messages, or
turn logs.

### Free stack choice: PJSIP vs baresip

- **PJSIP (`pjsua2` Python bindings)** — the design target. Mature,
  cross-platform, built-in echo cancellation, codecs (PCMU/PCMA, Opus),
  TLS/SRTP, NAT helpers (STUN/TURN/ICE). Cost: bindings usually must be
  built from source (`./configure --enable-shared && make`, then the SWIG
  Python module), which is the main deployment friction.
- **baresip** — small, modular, packaged in Debian/Ubuntu
  (`apt install baresip`). Driven as a subprocess: config file for the
  account, control via its `ctrl_tcp` / HTTP module, audio via a module
  (e.g. `aufile`, or a custom module / ALSA loopback to pipe PCM to
  Python). Less Python-native, but far easier to install; a good fallback
  if building PJSIP is a blocker.
- **PBX alternative:** run Asterisk or FreeSWITCH on-premise and let it own
  SIP/RTP; the assistant connects as a local extension or via the PBX's
  audio socket (Asterisk AudioSocket / FreeSWITCH `mod_audio_fork`-style
  streaming). More moving parts, but the best option if real phone numbers
  (a SIP trunk) enter the picture later.

## What a real SIP deployment would need

1. **A SIP endpoint to register to** — self-hosted Asterisk/FreeSWITCH on
   the LAN (free, works today for extension-to-extension calls), or a SIP
   trunk/provider account for real phone numbers (that part is normally
   paid; out of scope under the zero-budget rule).
2. **The stack installed** — PJSIP + `pjsua2` built, or baresip packaged;
   then implement the `TODO(sip-integration)` blocks: endpoint init,
   transport, account registration, incoming-call policy (allowlist?),
   media port capture/playback.
3. **Audio plumbing** — codec negotiation (PCMU/PCMA at 8 kHz, Opus if
   offered), resampling to/from the STT/TTS rate (usually 16 kHz),
   20 ms framing, jitter handling (stack-provided), echo cancellation on.
4. **Turn-taking** — VAD + endpointing (silence timeout) to decide when a
   caller utterance ends; barge-in gating as described above; a max-turn
   and max-call duration so a stuck call cannot run forever.
5. **Network/NAT** — RTP port range opened/forwarded, STUN/TURN or ICE if
   the PBX is not on the LAN, `external_media_address` style settings on
   the PBX side. Most "no audio" SIP bugs live here.
6. **Security** — TLS signalling + SRTP media where the peer supports it,
   strong unique SIP password (toll-fraud bots scan 5060 constantly),
   fail2ban or equivalent on any internet-facing PBX, credentials only in
   a local `.env`.
7. **Operations & legal** — call recording only with consent and a spoken
   notice where required; emergency-call (911/112) limitations of VoIP
   understood and documented; logging without raw audio or secrets;
   reconnect/re-register on network drop; a health check that registration
   is still alive.
8. **Testing** — a free softphone (Linphone, baresip, MicroSIP) registered
   as a second extension on the local PBX, calling the assistant
   extension; then the FileAdapter tests keep covering the pipeline loop
   in CI without any network.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Covers: FileAdapter round-trip with a generated WAV (bytes and path
replies, turn log, timestamps), missing-file / missing-callback refusal,
ConsoleAdapter single turn + REPL loop, SIP unconfigured refusal (no
network, missing names listed), configured-but-unwired explicit error with
no password leakage, SIP state machine via stack callbacks incl. barge-in
flag, invalid state transitions, and the adapter factory.

## M4 integrations: routing, appointments, messaging

Code: `voice_assistant/routing.py`, `voice_assistant/appointments.py`,
`voice_assistant/messaging.py` · Tests: `tests/test_telephony_spec.py`
(23 tests). Stdlib only, SQLite local storage, Spanish primary with
English fallback. Nothing here touches the network or a paid provider.

### Routing (`routing.py`) — §10.1-10.3, §8

`Router.route(text, department=..., when=..., active_calls=...,
confidence=..., failed_attempts=...)` returns a `RoutingDecision`
(action, department, extension, Spanish prompt, priority,
callback flag). Decision order: capacity (5 simultaneous) →
out-of-hours (with next opening) → human escalation (explicit human
request, urgent/complaint keywords, low confidence, repeated
failures) → department keyword match (accent-insensitive, Spanish +
English) with transfer to extension, staff-unavailable fallback
(alternate department, else message/callback) → clarify question.
`BusinessHours` supports split shifts and holidays. Spoken prompts
(greeting, out-of-hours, escalation, transfer, staff-unavailable,
capacity, clarify, callback, goodbye) live in `PROMPTS`; fallback
chain is requested language → Spanish → English.

`CallOutcomeLogger` stores structured outcomes in SQLite (call id,
times, duration, caller, language, department, category, priority,
outcome, transfer target, appointment id, short Spanish summary,
callback flag). Per §8/13.3 there is **no transcript or recording
column**, summaries are truncated to 280 chars, and
`purge_older_than(days)` implements configurable retention.
`handle_disconnect()` ends the session, logs a `disconnected`
outcome, and flags a callback when work was left unfinished.

`SessionManager(max_sessions=5)` runs up to 5 simultaneous console
sessions, each with isolated adapter/session state; a 6th raises
`CapacityError`, which the router turns into the spoken
capacity/callback prompt. Verified with 5 parallel threads.

### Appointments (`appointments.py`) — §10.4

`AppointmentStore` (SQLite): departments with per-department default
duration and parallel capacity, `availability(department, day)` slot
listing, `book` / `modify` / `cancel`, duplicate prevention (partial
unique index + overlap/capacity check inside `BEGIN IMMEDIATE`, so
concurrent calls cannot double-book the last place), business-hours
and past-time enforcement, and `confirmation_status` /
`reminder_status` fields for the dashboard (§11.4). Modify resets
confirmation/reminder to `pending`; cancel frees the slot.

CalDAV is a documented stub (`CalDavSync`): the client's calendar
server is provided in discovery, so unconfigured raises
`CalDavNotConfiguredError` (no network) and configured-but-unwired
raises `NotImplementedError` — never a fake sync. Config via env only
(`CALDAV_URL`, `CALDAV_USERNAME`, `CALDAV_PASSWORD`, `CALDAV_CALENDAR`;
password never repr'd/logged). `to_icalendar()` already generates the
RFC 5545 VEVENT a sync would PUT, so `.ics` hand-off works today.

### Messaging (`messaging.py`) — §10.5

`MessageOutbox` (SQLite): queues confirmation / reminder /
cancellation / info messages from Spanish-first templates (English
fallback, links only if actually provided), deduplicates via
idempotency keys, logs every delivery attempt, and retries provider
failures with exponential backoff (`compute_backoff_seconds`, capped)
up to `max_attempts`, then dead-letters for a human. There is **no
real provider**: the client's messaging API is provided in discovery
and paid SMS/WhatsApp is out of scope, so sending with no provider
raises `NotConfiguredError` and the message stays queued — never
marked sent, never dropped. Wiring a provider means implementing
`send(message) -> provider_message_id`, credentials from env only.

### Honest status vs the checklist

Real and tested locally: §10.1 routing/transfer decisions/escalation,
§10.2 rules/hours/fallbacks, §10.3 disconnect + outcome logging,
§10.4 appointments end-to-end in SQLite, §10.5 outbox/queue/retry/log,
5-session concurrency, Spanish prompts. Stubbed pending
client-provided infrastructure: actual SIP call transfer (existing
`SipAdapter` stub), CalDAV sync, and message delivery through a real
provider. Not claimed: production readiness, real-phone behaviour, or
latency under load — those need the client's PBX/calendar/messaging
systems and hardware (§9-§10 benchmarking).
