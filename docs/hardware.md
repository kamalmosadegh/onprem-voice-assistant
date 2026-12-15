# Hardware configurations (checklist §9)

Three configurations for the employer's capacity target: 40–100 calls/day,
~3 min average, ~300 min/day, up to 5 simultaneous calls, 24/365
(checklist §1.4). Primary language Spanish (Spain); English/French preferred.

## How to read the numbers — estimate vs measured

- **(E) = estimate.** Engineering estimate from model sizes and typical
  inference behaviour. Not measured on this codebase.
- **(M) = measured.** Measured with the method in `docs/benchmarking.md`
  on named hardware. **There are no (M) numbers yet** — nothing in this
  document has been benchmarked on target hardware, and no latency or
  capacity figure here may be quoted to the client as a guarantee until
  it is replaced by an (M) number.
- Costs are rough 2026 EU/Spain street-price estimates (E), ex-VAT
  treatment unknown, excluding installation labour, SIP trunk/DID fees,
  and electricity. Get a dated quote before committing.

## Model footprint (the sizing inputs)

Approximate resident sizes (E), 4-bit quantisation where applicable:

| Component | Candidate | Size (E) | Notes |
|---|---|---|---|
| LLM | Qwen2.5-7B-Instruct Q4 | ~4.7 GB weights | Apache-2.0; strong Spanish |
| LLM | Qwen2.5-14B-Instruct Q4 | ~9 GB weights | Apache-2.0; better reasoning, slower |
| LLM | Llama-3.1-8B Q4 (current code default) | ~4.9 GB weights | Llama Community License, see README |
| STT | faster-whisper `small` int8 | ~0.5 GB | CPU-feasible; Spanish accuracy to verify (M) |
| STT | faster-whisper `medium` / `large-v3-turbo` | ~1.5–1.6 GB | Better Spanish; GPU preferred |
| TTS | Kokoro-82M `ef_dora` (es, female) | ~0.35 GB | Apache-2.0; neutral Spanish, not Spain-specific accent |
| TTS | Piper `es_ES-sharvard-medium` | ~0.08 GB | Spain Spanish; voice licence lineage to verify |
| Embeddings | BGE-M3 | ~2.2 GB | Multilingual es/en/fr; MIT |
| Embeddings | all-MiniLM-L6-v2 (current default) | ~0.1 GB | English-centric; weak for Spanish KB |
| VAD | Silero VAD | <0.05 GB | CPU, negligible |
| KV cache | per concurrent LLM sequence | ~0.3–1 GB (E) | Grows with context length; the hidden concurrency cost |
| App + PostgreSQL/pgvector + dashboard | — | ~1–2 GB RAM (E) | KB-size dependent |

Rule of thumb (E): VRAM/RAM must hold LLM weights + embeddings + STT +
TTS + KV cache × concurrent calls, with ≥25% headroom. Concurrency is
bound by the LLM first, STT second; TTS/VAD/retrieval are comparatively
cheap.

## Configuration A — 2–3 simultaneous calls (entry / pilot)

| Item | Specification |
|---|---|
| CPU | Modern 8-core / 16-thread desktop CPU (e.g. Ryzen 7 / Core i7 class) (E) |
| RAM | 32 GB DDR4/DDR5 (E) |
| GPU | None required (CPU inference), or entry GPU 8–12 GB VRAM if available (E) |
| VRAM | 0–12 GB (E) |
| Storage | 1 TB NVMe SSD (E) |
| OS | Ubuntu Server 24.04 LTS (or Debian 12), Docker + Compose |
| Models | Qwen2.5-7B Q4 (CPU) or 7B on GPU; Whisper `small`; Kokoro/Piper TTS; BGE-M3 on CPU |
| Capacity | 2–3 simultaneous calls (E); 40–100 calls/day easily within daily volume (E) |
| Latency (end of speech → first audio) | ~2–4 s CPU-only (E); ~1.5–2.5 s with entry GPU (E). **The 1–1.5 s target (§6) is unlikely to be met CPU-only** — honest expectation, to confirm by measurement |
| Utilisation | CPU high during simultaneous turns (E); idle most of the day at 300 min/day (E) |
| Estimated cost | €900–1,500 (E), tower/mini-PC class, excl. UPS |
| Upgrades | Add GPU (→ config B behaviour), RAM to 64 GB, second NVMe for backup |
| Benchmark evidence | None yet (M pending) |

Fit: pilot, single department, proving Spanish voice quality and RAG
accuracy before committing to GPU hardware. Risk: latency target missed;
callers notice pauses. Mitigation: streaming pipeline + short answers +
filler/acknowledgement audio, then measure.

## Configuration B — 5 simultaneous calls (the stated target)

| Item | Specification |
|---|---|
| CPU | 12–16-core desktop/workstation CPU (Ryzen 9 / Core i9 / Xeon-W class) (E) |
| RAM | 64 GB (E); ECC preferred for 24/365 |
| GPU | 1× NVIDIA GPU, 16–24 GB VRAM (RTX 4070 Ti Super 16 GB / 4080 16 GB / 4090 24 GB class) (E) |
| VRAM | 16–24 GB (E): 14B Q4 LLM (~9 GB) + Whisper medium/turbo (~1.6 GB) + BGE-M3 (~2.2 GB) + TTS + KV cache × 5 fits 16 GB with care (E); 24 GB comfortable (E) |
| Storage | 2× 2 TB NVMe, RAID-1 (E) |
| OS | Ubuntu Server 24.04 LTS, Docker + Compose, nvidia-container-toolkit |
| Models | Qwen2.5-14B Q4 (or 7B for lower latency); Whisper `medium`/`large-v3-turbo`; Kokoro/Piper; BGE-M3; LLM served by Ollama, vLLM if batching needed |
| Capacity | 5 simultaneous calls (E, to validate by load test §6.4); 100 calls/day is light daily volume (E) |
| Latency | 1–1.5 s target plausible with streaming STT/LLM/TTS (E); not proven — p95 at 5 concurrent is the number that matters, median at 1 call proves little |
| Utilisation | GPU bursty: high during overlapping turns, low between calls (E); plan cooling/power for sustained load |
| Estimated cost | €2,500–4,500 (E) depending on GPU tier, excl. UPS/rack |
| Upgrades | Second GPU (split LLM/STT), 128 GB RAM, vLLM continuous batching, separate DB host |
| Benchmark evidence | None yet (M pending) |

Fit: the production target in the spec. This is the configuration to
benchmark first; A and C are brackets around it.

## Configuration C — scalable (beyond 5 calls / multi-site)

| Item | Specification |
|---|---|
| CPU | Server CPU(s), 24–64 cores total (E); or split app/DB and inference hosts |
| RAM | 128–256 GB ECC (E) |
| GPU | 2–4× 24–48 GB VRAM GPUs (RTX 4090 / RTX 6000 Ada / L40S class) (E), or one inference node per ~5–10 calls (E) |
| VRAM | 48–192 GB total (E) |
| Storage | NVMe RAID-1/10, 4 TB+ usable (E); separate encrypted backup target |
| OS | Ubuntu Server 24.04 LTS; Docker Compose per node, or k3s if multi-node orchestration is actually needed |
| Models | Qwen2.5-32B Q4 (~20 GB, E) or 14B replicated; vLLM with continuous batching; Whisper large-v3-turbo replicated; BGE-M3 |
| Capacity | 10–25+ simultaneous calls (E) by replicating inference workers; telephony/app tier scales horizontally, DB is rarely the bottleneck at this call volume (E) |
| Latency | Same 1–1.5 s target held at higher concurrency (E); queueing, not raw speed, becomes the risk |
| Utilisation | Better GPU packing via vLLM batching (E); watch KV-cache memory per sequence |
| Estimated cost | €8,000–25,000+ (E) depending on GPU count/class |
| Upgrades | Add inference nodes; dedicated SIP/Asterisk host; HA pair for app/DB if 24/365 is contractual |
| Benchmark evidence | None yet (M pending) |

Fit: growth path, not a day-one purchase. The modular design (separate
app / Ollama-or-vLLM / PostgreSQL services, `docker-compose.yml`) is what
makes A → B → C an upgrade rather than a rewrite (checklist §11).

## Cross-cutting notes

- **24/365 reality:** budget a UPS (E: €150–600 depending on runtime),
  watch thermals/dust, enable auto-restart (`restart: unless-stopped` in
  compose), monitoring + alerting, and encrypted backups
  (`docs/security-privacy.md`). A single tower is a single point of
  failure; say so in the proposal.
- **Power/noise:** config B/C GPUs draw several hundred watts under load
  (E); office placement needs acoustic/thermal planning.
- **Offline operation:** after image/model download, core calls need no
  internet (checklist §1.2). Updates are a deliberate maintenance action
  over VPN, not a background phone-home.
- **What would change these estimates:** measured tokens/sec and STT
  real-time factor on the exact CPU/GPU, chosen LLM size/quantisation,
  context length, and whether streaming is implemented. That is exactly
  what `docs/benchmarking.md` measures.
