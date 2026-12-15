# RAG production swap path — pgvector/Qdrant + BGE-M3 + Docling

Status: design note for the M3 knowledge-base milestone (SPEC-CHECKLIST §9/§M3).
The demo in `voice_assistant/rag.py` runs with zero installs and zero
downloads (stdlib parsers for txt/md/csv/docx/xlsx/html/URL, optional `pypdf`,
TF-IDF embeddings, JSON persistence). That proves the behaviour contract —
grounded answers, citations, explicit no-source refusal, versioning,
activate/deactivate, per-department retrieval — but it is **not** the
production retrieval stack. This document is the swap path to the employer's
suggested stack (§7) without changing that contract. Everything below is
free/open-source and runs fully on-premise; no cloud AI APIs (§2/§3).

## 1. What stays, what swaps

| Layer | Demo (today) | Production | Seam in code |
|---|---|---|---|
| Parsing | stdlib zipfile/XML (docx/xlsx), csv, html.parser, optional pypdf | **Docling** (PDF/Office/HTML, layout + tables + OCR) | `read_document()` / `fetch_url()` return plain text |
| Embeddings | TF-IDF (pure Python) or cached sentence-transformers | **BGE-M3** local | embedder `fit/embed/state/load_state` protocol |
| Vector store | in-memory list + `data/index.json` | **pgvector** (default) or **Qdrant** | `RagIndex` registry + `retrieve()` |
| Registry | `_doc_meta` dict persisted in JSON | PostgreSQL tables (documents, versions, chunks) | `list_documents()` / `document_info()` shape |
| Answering | local LLM (Ollama-compatible) or labelled extractive fallback | same, larger local model per hardware config | `answer_with_fallback(..., lang=)` |

The threshold gate and silent-failure rule do not move: below-threshold or
empty retrieval still returns the explicit no-source message (Spanish first,
`lang="es"`), and the LLM is never asked to answer without sources.

## 2. Embeddings: BGE-M3

- Multilingual (100+ languages, Spanish/English/French covered — §4/§5),
  1024-dimensional dense vectors, up to 8192-token inputs, and it can also
  emit sparse (lexical) and multi-vector representations from the same model.
- ~568M parameters; roughly 1.2 GB in fp16 — fits alongside the LLM on the
  mid hardware config, or on CPU for the low config at lower throughput
  (ingestion is batch/admin-time; only the query embedding is on the call
  path, and it is one short text).
- Served locally via sentence-transformers or FlagEmbedding, loaded with
  `local_files_only=True` exactly like the current
  `SentenceTransformerEmbedder`, so a missing model fails loudly instead of
  downloading at runtime. Model files are provisioned at install time.
- Re-tune `threshold` on a labelled Spanish/English question set after the
  swap (TF-IDF's 0.08 does not transfer; dense cosine thresholds are
  typically far higher). Measure retrieval accuracy per §14.2 before and
  after; do not ship the new threshold unmeasured.

## 3. Vector store: pgvector default, Qdrant alternative

**Default: PostgreSQL + pgvector.** The system already needs PostgreSQL for
calls, tickets, appointments, users/RBAC and the document registry (§6.2,
§M5), so pgvector keeps one database to back up, secure and operate — the
right default at 40–100 calls/day and a knowledge base of hundreds to
thousands of documents. HNSW index on the embedding column; department,
active flag and version are ordinary columns, so per-department retrieval
and activate/deactivate are `WHERE` clauses with the same semantics the demo
tests pin down. Hybrid search: pgvector cosine + PostgreSQL full-text
(`tsvector`, Spanish configuration) fused with reciprocal-rank fusion.

**Alternative: Qdrant** when the corpus or query load outgrows that (large
multi-site KB, heavy concurrent retrieval), or when sparse+dense hybrid in
one engine is wanted (BGE-M3's sparse output maps to Qdrant sparse vectors).
Cost: a second stateful service to back up, monitor and secure. The
`RagIndex.retrieve(query, k, department=)` interface is the only surface
that changes; registry/approval state stays in PostgreSQL either way.

Schema sketch (pgvector):

```sql
CREATE TABLE kb_documents (
  source text PRIMARY KEY, department text, version int NOT NULL,
  active boolean NOT NULL DEFAULT true, origin text,
  updated_at timestamptz NOT NULL, approved_by text, approved_at timestamptz
);
CREATE TABLE kb_chunks (
  id text PRIMARY KEY, source text REFERENCES kb_documents(source),
  department text, version int NOT NULL, text text NOT NULL,
  embedding vector(1024) NOT NULL
);
CREATE INDEX ON kb_chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX ON kb_chunks (department);
```

Re-ingesting a source inserts a new version and deletes/supersedes the old
version's chunks in one transaction; deactivation flips `active` and
excludes the document from retrieval immediately (same rule as the demo:
inactive documents contribute no retrievable chunks).

## 4. Ingestion: Docling

Docling replaces the stdlib parsers for PDF/Word/Excel/HTML in production:
layout-aware extraction, table structure, reading order and OCR for scanned
documents — the cases where the demo's zipfile/XML extraction is explicitly
lossy (no table semantics in docx, no styled dates/formula evaluation in
xlsx, no OCR in PDF). The demo parsers remain as the zero-install fallback
and for CSV/URL text. Ingestion stays an admin-time, offline-capable job:
URL sources are fetched only when an admin adds/refreshes them, with the
same explicit `UrlFetchError` behaviour; the call path never touches the
internet (§1.2).

Approval workflow (§9.3/§11.5) on top of the registry: upload → parsed →
`pending` version → admin approves → active version swaps atomically.
Non-developer updates (§9.5) are the dashboard KB admin over these states;
no code or shell access is needed to add, deactivate or roll back a document
(rollback = re-activate the previous version).

## 5. Migration steps

1. Provision PostgreSQL + pgvector in Docker Compose; create schema above.
2. Download BGE-M3 weights at install time onto the server (documented
   artefact, checksum recorded); set `EMBEDDING_MODEL` to the local path.
3. Implement `PgVectorIndex` behind the current `RagIndex` interface
   (ingest/list/activate/deactivate/remove/reindex/retrieve); keep the JSON
   index as the offline fallback for the smallest deployment.
4. Re-ingest all registered documents through Docling; verify chunk counts
   and spot-check citations against the demo index.
5. Re-tune the relevance threshold on the labelled question set; record
   retrieval accuracy, latency (median/p95) and the no-source rate.
6. Cut over by config flag; keep the old index read-only until acceptance.

## 6. Licence notes (verify at procurement time)

All components are commercially usable open source; no per-seat or
per-request fees, consistent with §6.4/§15.2 (full source delivery, no
vendor lock-in). Licences below are as published by each project and must be
re-verified against the exact versions deployed, and recorded in the
dependency/licence inventory delivered with the source.

| Component | Role | Licence |
|---|---|---|
| PostgreSQL | app DB + registry | PostgreSQL License (permissive) |
| pgvector | vector search in PostgreSQL | PostgreSQL License |
| Qdrant (alternative) | dedicated vector DB | Apache-2.0 |
| BGE-M3 (BAAI) | multilingual embeddings | MIT |
| Docling (IBM) | document parsing/OCR | MIT |
| sentence-transformers / FlagEmbedding | embedding runtime | Apache-2.0 / MIT |
| pypdf (demo fallback) | PDF text extraction | BSD-3-Clause |
| Python stdlib parsers (demo) | csv/docx/xlsx/html/URL | PSF License |

No OpenAI/ElevenLabs/Vapi/Retell or other cloud AI dependency is introduced
at any step (§2.13); the only network use is admin-initiated URL ingestion
and install-time artefact provisioning.
