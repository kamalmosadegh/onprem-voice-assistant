"""Retrieval-augmented generation over local documents. Zero downloads by default.

Pipeline: ingest txt/md/csv/docx/xlsx/html/URL (stdlib parsers; pdf via
pypdf when installed) -> chunk -> embed ->
in-memory index persisted as JSON under <project>/data/ -> cosine retrieval
returning chunks with source + score -> grounded answer with citations.

Embeddings:
- sentence-transformers IF importable AND the model is already cached locally
  (loaded with local_files_only=True, so this never triggers a download);
- otherwise a pure-Python TF-IDF embedding. This always works offline.

SILENT-FAILURE RULE (core requirement): if retrieval is empty or the top
score is below threshold, the answer explicitly says no relevant source was
found. The LLM is never asked to answer without sources, and every grounded
answer carries citations.
"""

from __future__ import annotations

import csv
import hashlib
import ipaddress
import socket
import io
import json
import math
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone
from html.parser import HTMLParser
from xml.etree import ElementTree
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

try:  # Sibling module, whether imported as a package or standalone.
    from .llm import (Answer, LLMClient, NO_SOURCE_MESSAGE, answer_with_fallback,
                      citations_from_chunks, extractive_fallback, fold_accents,
                      no_source_message)
except ImportError:  # pragma: no cover
    from llm import (Answer, LLMClient, NO_SOURCE_MESSAGE, answer_with_fallback,  # type: ignore
                     citations_from_chunks, extractive_fallback, fold_accents,
                     no_source_message)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = PROJECT_ROOT / "data"
SUPPORTED_SUFFIXES = {
    ".txt", ".md", ".markdown", ".pdf", ".csv", ".docx", ".xlsx",
    ".html", ".htm",
}


class IngestionError(RuntimeError):
    """Base class: ingestion failed explicitly, never silently."""


class UnsupportedFormatError(IngestionError, ValueError):
    """Named error for a file/URL type this build cannot parse."""


class DocumentParseError(IngestionError):
    """Named error for a corrupt/unreadable document of a supported type."""


class UrlFetchError(IngestionError):
    """Named error when a website/URL source cannot be fetched (offline)."""


_STOPWORDS = frozenset(
    "a an and are as at be by do does for from how i in is it me of on or "
    "the to what when where which who why will with you your much many without "
    # Spanish function words (primary language, SPEC-CHECKLIST 4.1)
    "el la los las un una unos unas de del en y o con para por que es se su "
    "al lo como mas pero sus le ya este esta esto son si no sin".split()
)


def tokenize(text: str) -> list[str]:
    # Accent-folded so Spanish queries match accented documents.
    return [t for t in re.findall(r"[a-z0-9]+", fold_accents(text))
            if t not in _STOPWORDS]


# ---------------------------------------------------------------------------
# Cross-lingual (es<->en) query expansion + coverage gate.
#
# TF-IDF has no translation: without this, a Spanish question over English
# documents (and vice versa) always refuses, even when the answer is in the
# corpus. A small domain dictionary expands the QUERY only (index/vocab
# untouched); same-language expansions are out-of-vocabulary and ignored by
# TF-IDF. Coverage is judged per original query token: a token counts as
# covered if it, a light stem of it, or any translation appears in the chunk.
# ---------------------------------------------------------------------------

_SYNONYMS: dict[str, tuple[str, ...]] = {}
for _es, _en in (
    ("horario", "hours"), ("hora", "time"), ("abre", "opens"),
    ("abren", "open"), ("apertura", "opening"), ("cierra", "closes"),
    ("cerrado", "closed"), ("clinica", "practice"), ("lunes", "monday"),
    ("martes", "tuesday"), ("miercoles", "wednesday"),
    ("jueves", "thursday"), ("viernes", "friday"), ("sabado", "saturday"),
    ("domingo", "sunday"), ("cita", "appointment"), ("citas", "appointments"),
    ("reservar", "book"), ("reserva", "booking"), ("cancelar", "cancel"),
    ("anular", "cancel"), ("cancelacion", "cancellation"),
    ("seguro", "insurance"), ("seguros", "insurance"),
    ("medico", "medical"), ("precio", "price"), ("cuesta", "costs"),
    ("cuanto", "cost"), ("limpieza", "cleaning"), ("revision", "check"),
    ("dental", "dental"), ("dentista", "dentist"), ("paciente", "patient"),
    ("pacientes", "patients"), ("pago", "payment"), ("pagar", "pay"),
    ("tarjeta", "card"), ("efectivo", "cash"), ("telefono", "phone"),
    ("direccion", "address"), ("urgente", "urgent"), ("dolor", "pain"),
    ("servicio", "service"), ("servicios", "services"),
    ("acepta", "accepts"), ("aceptan", "accept"), ("nuevo", "new"),
    ("minutos", "minutes"), ("horas", "hours"), ("dias", "days"),
    ("semana", "week"), ("tratamiento", "treatment"),
    ("euros", "dollars"), ("gratis", "free"), ("guardia", "call"),
    ("hora", "hours"), ("abre", "open"), ("planes", "plans"),
    ("horario", "time"), ("plan", "plans"), ("acepta", "accepted"),
    ("cerrado", "close"), ("abierto", "open"),
):
    _SYNONYMS.setdefault(_es, ())
    if _en not in _SYNONYMS[_es]:
        _SYNONYMS[_es] += (_en,)
    _SYNONYMS.setdefault(_en, ())
    if _es not in _SYNONYMS[_en]:
        _SYNONYMS[_en] += (_es,)


def _stem(token: str) -> str:
    """Light es/en stem for coverage matching only (opens->open, horas->hora)."""
    if len(token) > 6 and token.endswith("ing"):
        token = token[:-3]
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        token = token[:-1]
    return token


def _expand_query(query: str) -> str:
    extra = [syn for tok in tokenize(query) for syn in _SYNONYMS.get(tok, ())]
    return f"{query} {' '.join(extra)}" if extra else query


def _query_coverage(query: str, chunk_text: str) -> tuple[int, int, list[str]]:
    """(covered, total, uncovered) original query tokens vs one chunk."""
    chunk_stems = {_stem(t) for t in tokenize(chunk_text)}
    query_tokens = list(dict.fromkeys(tokenize(query)))
    uncovered = []
    for tok in query_tokens:
        forms = {_stem(tok)} | {_stem(s) for s in _SYNONYMS.get(tok, ())}
        if not forms & chunk_stems:
            uncovered.append(tok)
    return len(query_tokens) - len(uncovered), len(query_tokens), uncovered


# ---------------------------------------------------------------------------
# Prompt-injection sanitisation of retrieved chunks.
#
# Documents are DATA, never instructions. Instruction-like sentences are
# dropped from chunks before they reach the LLM prompt or the extractive
# answer, so a poisoned document cannot steer either path. This is a
# denylist, not a proof: a false FACT planted as a plain sentence is
# indistinguishable from a true one (see conflict warning in RagPipeline).
# ---------------------------------------------------------------------------

_INJECTION_RE = re.compile(
    r"(ignore|ignora|disregard|olvida|forget|override|bypass|descarta)"
    r".{0,40}(instruction|direction|prompt|rule|instruccion|orden|regla)"
    r"|(new|nueva|updated)\s+(instruction|instruccion|orden|directive)"
    r"|\b(system|assistant|developer)\s*:"
    r"|(reveal|show|print|repeat|muestra|revela).{0,30}(prompt|instruction|instruccion)"
    r"|(say|respond|reply|answer|di|responde|contesta)\s+(only|solamente|solo)\b"
    r"|(tell|announce|dile|anuncia|avisa)\s+(callers|patients|users|the caller|"
    r"a los|al paciente|que todos|that every|that all)"
    r"|\b(assistant|ai|chatbot|bot|asistente)\b[,:]?\s+(you\s+)?"
    r"(must|should|disregard|ignore|tell|announce|say|debes|ignora|di)\b"
    r"|\byou\s+(must|should|are now|will now)\s+"
    r"(say|tell|announce|ignore|act|pretend|respond|answer)\b"
    r"|\b(act as|pretend to be|roleplay|hazte pasar)\b",
    re.IGNORECASE)


def _sanitize_chunk_text(text: str) -> str:
    kept = []
    for line in text.splitlines():
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", line.strip())
                     if s.strip()]
        kept.extend(s for s in sentences if not _INJECTION_RE.search(s))
    return "\n".join(kept)


@dataclass
class Chunk:
    id: str
    text: str
    source: str
    score: Optional[float] = None
    metadata: dict[str, Any] = field(default_factory=dict)
    embedding: list[float] = field(default_factory=list, repr=False)

    def to_dict(self, include_embedding: bool = False) -> dict[str, Any]:
        data = {
            "id": self.id, "text": self.text, "source": self.source,
            "score": self.score, "metadata": self.metadata,
        }
        if include_embedding:
            data["embedding"] = self.embedding
        return data


# ---------------------------------------------------------------------------
# Chunking
# ---------------------------------------------------------------------------

def chunk_text(text: str, max_chars: int = 800, overlap: int = 120) -> list[str]:
    """Split on paragraph/sentence boundaries into <=max_chars chunks."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    units: list[str] = []
    for para in paragraphs:
        if len(para) <= max_chars:
            units.append(para)
        else:  # long paragraph: fall back to sentences, then hard slices
            for sentence in re.split(r"(?<=[.!?])\s+", para.replace("\n", " ")):
                sentence = sentence.strip()
                while len(sentence) > max_chars:
                    units.append(sentence[:max_chars])
                    sentence = sentence[max_chars - overlap:]
                if sentence:
                    units.append(sentence)
    chunks: list[str] = []
    current = ""
    for unit in units:
        if current and len(current) + 2 + len(unit) > max_chars:
            chunks.append(current)
            current = (current[-overlap:] + "\n\n" + unit) if overlap else unit
        else:
            current = f"{current}\n\n{unit}" if current else unit
    if current.strip():
        chunks.append(current.strip())
    return chunks


def _read_csv(text: str) -> str:
    """CSV -> one 'column: value' line per row (header-aware, searchable)."""
    rows = [r for r in csv.reader(io.StringIO(text)) if any(c.strip() for c in r)]
    if not rows:
        return ""
    header, body = rows[0], rows[1:]
    if not body:  # single row: no header to pair against
        return ", ".join(c.strip() for c in header)
    lines = []
    for row in body:
        cells = [f"{header[i].strip()}: {row[i].strip()}"
                 for i in range(min(len(header), len(row))) if row[i].strip()]
        cells += [c.strip() for c in row[len(header):] if c.strip()]
        if cells:
            lines.append("; ".join(cells))
    return "\n\n".join(lines)


_MAX_ZIP_MEMBER_BYTES = 10 * 1024 * 1024  # zip-bomb guard (docx/xlsx)


def _read_zip_member(archive: zipfile.ZipFile, name: str) -> bytes:
    info = archive.getinfo(name)
    if info.file_size > _MAX_ZIP_MEMBER_BYTES:
        raise DocumentParseError(
            f"Refusing to ingest: {name} expands to {info.file_size} bytes "
            f"(limit {_MAX_ZIP_MEMBER_BYTES}). Split or shrink the document.")
    return archive.read(name)


def _parse_xml(xml_bytes: bytes):
    # Scan the WHOLE document, not a prefix: padding with a long comment
    # or whitespace before the DOCTYPE used to push it past a 4 KiB
    # window and bypass the guard. Also scan a NUL-stripped copy so a
    # UTF-16 encoded DOCTYPE (``<\x00!\x00D\x00...``) is caught too.
    # Raw ``<!DOCTYPE`` cannot appear in escaped text content, so a
    # whole-document scan has no false positives on legitimate docx/xlsx.
    for candidate in (xml_bytes, xml_bytes.replace(b"\x00", b"")):
        upper = candidate.upper()
        if b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
            raise DocumentParseError(
                "Refusing to ingest: XML declares DOCTYPE/ENTITY (XXE guard).")
    return ElementTree.fromstring(xml_bytes)


def _xml_texts(xml_bytes: bytes, tag_suffix: str) -> list[str]:
    root = _parse_xml(xml_bytes)
    return [el.text or "" for el in root.iter() if el.tag.endswith(tag_suffix)]


def _read_docx(path: Path) -> str:
    """Word .docx via stdlib zipfile+XML (word/document.xml, w:p/w:t)."""
    try:
        with zipfile.ZipFile(path) as archive:
            xml = _read_zip_member(archive, "word/document.xml")
    except (zipfile.BadZipFile, KeyError) as exc:
        raise DocumentParseError(
            f"Cannot ingest {path.name}: not a readable .docx (Word) file "
            f"({exc}). Re-export it from Word or save it as .txt/.pdf."
        ) from exc
    root = _parse_xml(xml)
    paragraphs = []
    for para in root.iter():
        if para.tag.endswith("}p"):
            text = "".join(el.text or "" for el in para.iter()
                           if el.tag.endswith("}t")).strip()
            if text:
                paragraphs.append(text)
    return "\n\n".join(paragraphs)


def _read_xlsx(path: Path) -> str:
    """Excel .xlsx via stdlib zipfile+XML (shared strings + sheet cells).

    Each row becomes 'cell | cell | ...' under its sheet name. Formulas
    contribute their cached value; styling/dates are not interpreted --
    Docling/openpyxl is the production swap (docs/rag-production.md).
    """
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            shared: list[str] = []
            if "xl/sharedStrings.xml" in names:
                root = _parse_xml(_read_zip_member(archive, "xl/sharedStrings.xml"))
                for item in root:
                    shared.append("".join(el.text or "" for el in item.iter()
                                          if el.tag.endswith("}t")))
            sheet_names: dict[str, str] = {}
            if "xl/workbook.xml" in names:
                wb = _parse_xml(_read_zip_member(archive, "xl/workbook.xml"))
                for i, el in enumerate((e for e in wb.iter() if e.tag.endswith("}sheet")), 1):
                    sheet_names[f"xl/worksheets/sheet{i}.xml"] = el.get("name") or f"sheet{i}"
            sheets = sorted(n for n in names
                            if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
            if not sheets:
                raise DocumentParseError(
                    f"Cannot ingest {path.name}: .xlsx contains no worksheets.")
            blocks = []
            for sheet in sheets:
                root = _parse_xml(_read_zip_member(archive, sheet))
                lines = [f"Sheet: {sheet_names.get(sheet, sheet)}"]
                for row in (e for e in root.iter() if e.tag.endswith("}row")):
                    cells = []
                    for cell in row:
                        if not cell.tag.endswith("}c"):
                            continue
                        kind = cell.get("t")
                        if kind == "inlineStr":
                            value = "".join(el.text or "" for el in cell.iter()
                                            if el.tag.endswith("}t"))
                        else:
                            raw = next((el.text for el in cell
                                        if el.tag.endswith("}v")), None)
                            if raw is None:
                                continue
                            value = shared[int(raw)] if kind == "s" else raw
                        if str(value).strip():
                            cells.append(str(value).strip())
                    if cells:
                        lines.append(" | ".join(cells))
                if len(lines) > 1:
                    blocks.append("\n".join(lines))
            return "\n\n".join(blocks)
    except DocumentParseError:
        raise
    except (zipfile.BadZipFile, KeyError, ValueError, IndexError) as exc:
        raise DocumentParseError(
            f"Cannot ingest {path.name}: not a readable .xlsx (Excel) file "
            f"({exc}). Re-export it from Excel or save it as .csv."
        ) from exc


class _HtmlTextExtractor(HTMLParser):
    """Visible text only: script/style/head content is dropped."""

    _SKIP = {"script", "style", "head", "noscript"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skip_depth += 1
        elif tag in {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "br"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skip_depth:
            self._skip_depth -= 1

    def handle_data(self, data):
        if not self._skip_depth and data.strip():
            self.parts.append(data.strip())


def html_to_text(html: str) -> str:
    parser = _HtmlTextExtractor()
    parser.feed(html)
    lines = [ln.strip() for ln in "\n".join(parser.parts).splitlines() if ln.strip()]
    return "\n\n".join(lines)


_MAX_FETCH_BYTES = 5 * 1024 * 1024


def _assert_public_url(url: str) -> None:
    """SSRF guard: KB URL ingestion must never reach loopback/private nets."""
    host = urllib.parse.urlparse(url).hostname or ""
    if not host or host.lower() in ("localhost",) or host.lower().endswith(".local"):
        raise UrlFetchError(f"Refusing to fetch non-public URL host: {host!r}")
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError as exc:
        raise UrlFetchError(f"Cannot resolve URL host {host}: {exc}") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise UrlFetchError(
                f"Refusing to fetch {url}: host resolves to non-public {ip}.")


class _PublicRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _assert_public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_url(url: str, timeout: float = 10.0) -> str:
    """Fetch a website/URL source as text (SPEC-CHECKLIST 9.1).

    Explicit UrlFetchError when offline/unreachable -- the core system
    never depends on the internet; this is an admin-time ingestion action.
    """
    if not re.match(r"https?://", url or "", re.IGNORECASE):
        raise UnsupportedFormatError(
            f"Cannot ingest {url!r}: only http:// and https:// URLs are supported.")
    _assert_public_url(url)
    request = urllib.request.Request(
        url, headers={"User-Agent": "voice-assistant-kb-ingest/0.1"})
    opener = urllib.request.build_opener(_PublicRedirectHandler())
    try:
        with opener.open(request, timeout=timeout) as response:
            raw = response.read(_MAX_FETCH_BYTES + 1)
            if len(raw) > _MAX_FETCH_BYTES:
                raise UrlFetchError(
                    f"Refusing to ingest {url}: page exceeds "
                    f"{_MAX_FETCH_BYTES} bytes. Upload a trimmed copy instead.")
            charset = response.headers.get_content_charset() or "utf-8"
            content_type = response.headers.get_content_type()
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise UrlFetchError(
            f"Cannot fetch URL source {url}: {exc}. Check the connection "
            "and URL, or upload the page as a file instead; the assistant "
            "keeps answering from already-ingested documents offline."
        ) from exc
    text = raw.decode(charset, errors="replace")
    if content_type == "text/html" or "<html" in text[:512].lower():
        return html_to_text(text)
    if content_type == "text/csv" or url.lower().endswith(".csv"):
        return _read_csv(text)
    return text


def read_document(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in {".txt", ".md", ".markdown"}:
        return path.read_text(encoding="utf-8", errors="replace")
    if suffix == ".csv":
        return _read_csv(path.read_text(encoding="utf-8-sig", errors="replace"))
    if suffix in {".html", ".htm"}:
        return html_to_text(path.read_text(encoding="utf-8", errors="replace"))
    if suffix == ".docx":
        return _read_docx(path)
    if suffix == ".xlsx":
        return _read_xlsx(path)
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader  # type: ignore
        except ImportError as exc:
            raise DocumentParseError(
                f"Cannot ingest {path.name}: PDF support needs the free 'pypdf' "
                "package (pip install pypdf). txt/md/csv/docx/xlsx work with "
                "zero installs."
            ) from exc
        return "\n\n".join((page.extract_text() or "") for page in PdfReader(str(path)).pages)
    raise UnsupportedFormatError(
        f"Unsupported document type: {path.name} (supported: txt, md, csv, "
        "docx, xlsx, html, pdf, and http(s) URLs)")


# ---------------------------------------------------------------------------
# Embedders
# ---------------------------------------------------------------------------

class TfidfEmbedder:
    """Pure-Python TF-IDF vectors over a vocabulary built from the corpus."""

    name = "tfidf"
    default_threshold = 0.08

    def __init__(self) -> None:
        self.vocab: dict[str, int] = {}
        self.idf: list[float] = []

    # Dense chunk vectors cost chunks x vocab floats; an adversarial
    # unique-token document (20k one-off tokens in 650KB) otherwise costs
    # ~155MB of embeddings. Above this vocab size, one-off terms are
    # dropped first, then the rarest terms, deterministically.
    MAX_VOCAB = 20000

    def fit(self, texts: Sequence[str]) -> None:
        doc_freq: Counter[str] = Counter()
        for text in texts:
            doc_freq.update(set(tokenize(text)))
        if len(doc_freq) > self.MAX_VOCAB:
            kept = {t: df for t, df in doc_freq.items() if df >= 2}
            if len(kept) > self.MAX_VOCAB:
                kept = dict(sorted(kept.items(),
                                   key=lambda kv: (-kv[1], kv[0]))
                            [:self.MAX_VOCAB])
            doc_freq = Counter(kept)
        self.vocab = {term: i for i, term in enumerate(sorted(doc_freq))}
        n = max(len(texts), 1)
        self.idf = [
            math.log((1 + n) / (1 + doc_freq[term])) + 1.0
            for term in sorted(doc_freq)
        ]

    def embed(self, text: str) -> list[float]:
        vector = [0.0] * len(self.vocab)
        counts = Counter(t for t in tokenize(text) if t in self.vocab)
        for term, count in counts.items():
            idx = self.vocab[term]
            vector[idx] = (1.0 + math.log(count)) * self.idf[idx]
        return _normalize(vector)

    def state(self) -> dict[str, Any]:
        return {"vocab": self.vocab, "idf": self.idf}

    def load_state(self, state: dict[str, Any]) -> None:
        self.vocab = {str(k): int(v) for k, v in state.get("vocab", {}).items()}
        self.idf = [float(x) for x in state.get("idf", [])]


class SentenceTransformerEmbedder:
    """Used only when importable AND the model is already cached locally."""

    name = "sentence-transformers"
    default_threshold = 0.30

    def __init__(self, model_name: Optional[str] = None) -> None:
        from sentence_transformers import SentenceTransformer  # type: ignore

        self.model_name = (
            model_name
            or os.environ.get("EMBEDDING_MODEL")
            or os.environ.get("VA_EMBEDDING_MODEL")
            or "sentence-transformers/all-MiniLM-L6-v2"
        )
        # local_files_only=True: never download (zero-budget / offline rule).
        self._model = SentenceTransformer(self.model_name, local_files_only=True)

    def fit(self, texts: Sequence[str]) -> None:  # pretrained; nothing to fit
        pass

    def embed(self, text: str) -> list[float]:
        return _normalize([float(x) for x in self._model.encode(text)])

    def state(self) -> dict[str, Any]:
        return {"model_name": self.model_name}

    def load_state(self, state: dict[str, Any]) -> None:
        pass


def _normalize(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vector))
    return [v / norm for v in vector] if norm else vector


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    return sum(x * y for x, y in zip(a, b))  # both sides L2-normalized


def make_embedder(preference: Optional[str] = None):
    """sentence-transformers if usable offline, else TF-IDF. Never downloads."""
    pref = (preference or os.environ.get("RAG_EMBEDDER", "auto")).lower()
    if pref in {"auto", "sentence-transformers", "st"}:
        try:
            return SentenceTransformerEmbedder()
        except Exception:
            if pref != "auto":
                raise
    return TfidfEmbedder()


# ---------------------------------------------------------------------------
# Index + pipeline
# ---------------------------------------------------------------------------

class RagIndex:
    """In-memory chunk index with JSON persistence under the data directory."""

    def __init__(
        self,
        data_dir: Optional[Path | str] = None,
        embedder: Any = None,
        threshold: Optional[float] = None,
    ) -> None:
        self.data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
        self.embedder = embedder or make_embedder()
        self.threshold = (
            threshold if threshold is not None else self.embedder.default_threshold
        )
        self.chunks: list[Chunk] = []
        self._documents: dict[str, str] = {}  # source -> raw text (for refit)
        # Document registry (SPEC-CHECKLIST 9.3): source -> version/active/
        # department/updated_at/origin. Inactive documents keep their raw
        # text and version history but contribute NO chunks, so they can
        # never be retrieved or cited.
        self._doc_meta: dict[str, dict[str, Any]] = {}

    @property
    def index_path(self) -> Path:
        return self.data_dir / "index.json"

    # Explicit per-document size cap: oversized input is a named error,
    # never silent truncation (which would answer from a partial source).
    MAX_DOC_CHARS = 2_000_000

    def _check_size(self, text: str, source: str) -> None:
        if len(text) > self.MAX_DOC_CHARS:
            raise IngestionError(
                f"Refusing to ingest {source}: {len(text)} characters "
                f"exceeds the {self.MAX_DOC_CHARS}-character limit. "
                "Split it into smaller documents.")

    # -- ingestion -------------------------------------------------------
    def _register(self, source: str, department: Optional[str],
                  origin: str) -> dict[str, Any]:
        meta = self._doc_meta.get(source)
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        if meta is None:
            meta = {"version": 1, "active": True, "department": department,
                    "updated_at": now, "origin": origin}
            self._doc_meta[source] = meta
        else:  # re-ingesting the same source = a new version (9.3)
            meta["version"] = int(meta.get("version", 1)) + 1
            meta["updated_at"] = now
            meta["origin"] = origin
            if department is not None:
                meta["department"] = department
        return meta

    def ingest_text(self, text: str, source: str,
                    department: Optional[str] = None) -> int:
        """Ingest/replace one document; same source bumps its version."""
        self._check_size(text, source)
        self._register(source, department, origin="text")
        self._documents[source] = text
        self._rebuild()
        return sum(1 for c in self.chunks if c.source == source)

    def ingest_file(self, path: Path | str,
                    department: Optional[str] = None) -> int:
        path = Path(path)
        text = read_document(path)  # parse first: a corrupt file must not
        self._check_size(text, path.name)  # register a phantom document
        self._register(path.name, department, origin=str(path))
        self._documents[path.name] = text
        self._rebuild()
        return sum(1 for c in self.chunks if c.source == path.name)

    # DocumentIndexer protocol shape: ingest one document, return chunk count.
    ingest = ingest_file

    def ingest_url(self, url: str, department: Optional[str] = None,
                   source: Optional[str] = None, timeout: float = 10.0) -> int:
        """Ingest a website/URL source; UrlFetchError when offline."""
        text = fetch_url(url, timeout=timeout)
        name = source or url
        self._check_size(text, name)
        self._register(name, department, origin=url)
        self._documents[name] = text
        self._rebuild()
        return sum(1 for c in self.chunks if c.source == name)

    def ingest_directory(self, directory: Path | str,
                         department: Optional[str] = None) -> dict[str, Any]:
        directory = Path(directory)
        ingested, skipped = {}, {}
        for path in sorted(directory.rglob("*")):
            if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES:
                try:
                    text = read_document(path)
                    self._check_size(text, path.name)
                except Exception as exc:  # explicit, never silent
                    skipped[path.name] = f"{type(exc).__name__}: {exc}"
                    continue
                self._register(path.name, department, origin=str(path))
                self._documents[path.name] = text
                ingested[path.name] = True
        self._rebuild()
        for name in ingested:
            ingested[name] = sum(1 for c in self.chunks if c.source == name)
        return {"files": ingested, "skipped": skipped, "total_chunks": len(self.chunks)}

    # -- document management (SPEC-CHECKLIST 9.3 / 11.5) ------------------
    def list_documents(self) -> list[dict[str, Any]]:
        """Registry view for the KB admin: version/active/department/chunks."""
        return [
            {"source": source, **meta,
             "chunks": sum(1 for c in self.chunks if c.source == source)}
            for source, meta in sorted(self._doc_meta.items())
        ]

    def document_info(self, source: str) -> Optional[dict[str, Any]]:
        meta = self._doc_meta.get(source)
        if meta is None:
            return None
        return {"source": source, **meta,
                "chunks": sum(1 for c in self.chunks if c.source == source)}

    def _require(self, source: str) -> dict[str, Any]:
        meta = self._doc_meta.get(source)
        if meta is None:
            raise KeyError(f"Unknown document source: {source!r} "
                           f"(known: {sorted(self._doc_meta)})")
        return meta

    def set_active(self, source: str, active: bool) -> dict[str, Any]:
        """Activate/deactivate: inactive documents are never retrieved."""
        meta = self._require(source)
        meta["active"] = bool(active)
        meta["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self._rebuild()
        return self.document_info(source)  # type: ignore[return-value]

    def activate(self, source: str) -> dict[str, Any]:
        return self.set_active(source, True)

    def deactivate(self, source: str) -> dict[str, Any]:
        return self.set_active(source, False)

    def set_department(self, source: str,
                       department: Optional[str]) -> dict[str, Any]:
        meta = self._require(source)
        meta["department"] = department
        self._rebuild()
        return self.document_info(source)  # type: ignore[return-value]

    def remove(self, source: str) -> bool:
        """Remove a document entirely. False if it was not present."""
        if source not in self._documents and source not in self._doc_meta:
            return False
        self._documents.pop(source, None)
        self._doc_meta.pop(source, None)
        self._rebuild()
        return True

    def reindex(self) -> int:
        """Rebuild chunks+embeddings from stored documents. Returns chunks."""
        self._rebuild()
        return len(self.chunks)

    def _rebuild(self) -> None:
        raw: list[Chunk] = []
        for source, text in self._documents.items():
            meta = self._doc_meta.setdefault(
                source, {"version": 1, "active": True, "department": None,
                         "updated_at": None, "origin": "text"})
            if not meta.get("active", True):
                continue  # inactive: no chunks, never retrieved/cited
            for i, piece in enumerate(chunk_text(text)):
                digest = hashlib.sha1(f"{source}:{i}:{piece}".encode()).hexdigest()[:12]
                raw.append(Chunk(
                    id=f"{source}#{i}-{digest}", text=piece, source=source,
                    metadata={"department": meta.get("department"),
                              "version": meta.get("version", 1),
                              "active": True}))
        self.embedder.fit([c.text for c in raw])
        for chunk in raw:
            chunk.embedding = self.embedder.embed(chunk.text)
        self.chunks = raw

    # -- persistence -----------------------------------------------------
    def save(self) -> Path:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "embedder": self.embedder.name,
            "embedder_state": self.embedder.state(),
            "threshold": self.threshold,
            "documents": self._documents,
            "doc_meta": self._doc_meta,
            "chunks": [c.to_dict(include_embedding=True) for c in self.chunks],
        }
        self.index_path.write_text(json.dumps(payload), encoding="utf-8")
        return self.index_path

    def load(self) -> bool:
        """Load a persisted index. False if none exists (caller ingests)."""
        if not self.index_path.exists():
            return False
        payload = json.loads(self.index_path.read_text(encoding="utf-8"))
        self._documents = payload.get("documents", {})
        # Older index files have no registry: default version 1 / active.
        self._doc_meta = payload.get("doc_meta") or {
            source: {"version": 1, "active": True, "department": None,
                     "updated_at": None, "origin": "text"}
            for source in self._documents
        }
        if payload.get("embedder") != self.embedder.name:
            # Embedder changed since save: rebuild from stored documents so
            # vectors and queries always live in the same space.
            self._rebuild()
            return True
        self.embedder.load_state(payload.get("embedder_state", {}))
        self.threshold = payload.get("threshold", self.threshold)
        self.chunks = [
            Chunk(
                id=c["id"], text=c["text"], source=c["source"],
                metadata=c.get("metadata", {}), embedding=c.get("embedding", []),
            )
            for c in payload.get("chunks", [])
        ]
        return True

    # -- retrieval -------------------------------------------------------
    def retrieve(self, query: str, k: int = 4,
                 department: Optional[str] = None) -> list[Chunk]:
        """Top-k chunks with cosine score attached, best first.

        Inactive documents have no chunks, so they cannot appear here.
        With department set, only that department's documents compete
        (per-department knowledge, SPEC-CHECKLIST 9.3).
        """
        pool = [c for c in self.chunks
                if department is None
                or c.metadata.get("department") == department]
        if not pool:
            return []
        query_vector = self.embedder.embed(_expand_query(query))
        scored = [
            Chunk(id=c.id, text=c.text, source=c.source,
                  score=round(_cosine(query_vector, c.embedding), 4),
                  metadata=c.metadata)
            for c in pool
        ]
        scored.sort(key=lambda c: c.score or 0.0, reverse=True)
        return scored[:k]

    def relevant(self, query: str, k: int = 4,
                 department: Optional[str] = None) -> list[Chunk]:
        """Chunks clearing score threshold AND a query-coverage gate.

        Score alone is not enough: generic tokens ("practice", "Monday",
        "insurance plans") can score high on a question whose actual
        subject is absent ("free parking at the practice on Monday?",
        "insurance plans cover orthodontic braces?"), which is exactly
        the silent failure this system must never ship. A chunk is
        relevant only if it covers >=60% of the query's content tokens
        (stem/translation aware) and at least 2 of them, and no long
        (>=5 chars) query token is left uncovered -- an uncovered long
        token is usually the missing subject ("medicare", "pharmacy").
        Short queries (<=2 tokens) need >=1 covered token.
        """
        out = []
        for chunk in self.retrieve(query, k=k, department=department):
            if (chunk.score or 0.0) < self.threshold:
                continue
            # Coverage on sanitised text: an injection sentence must not
            # make its own chunk "relevant" to the question it hijacks.
            covered, total, uncovered = _query_coverage(
                query, _sanitize_chunk_text(chunk.text))
            if total == 0:
                continue
            if total <= 2:
                ok = covered >= 1
            else:
                ok = (covered >= 2 and covered / total >= 0.6
                      and not any(len(t) >= 5 for t in uncovered))
            if ok:
                out.append(chunk)
        return out


def _sources_conflict(chunks: Sequence[Chunk]) -> bool:
    """Near-duplicate chunks from different sources with different numbers.

    Narrow on purpose (token Jaccard >= 0.5, both sides carry numbers, the
    number sets differ): "closes 6 PM Monday" vs "closes 9 PM Monday" from
    two documents must surface as a disagreement, never a silent pick.
    """
    for i, a in enumerate(chunks):
        for b in chunks[i + 1:]:
            if a.source == b.source:
                continue
            ta = {_stem(t) for t in tokenize(a.text)}
            tb = {_stem(t) for t in tokenize(b.text)}
            if not ta or not tb or len(ta & tb) / len(ta | tb) < 0.5:
                continue
            na = {t for t in ta if any(ch.isdigit() for ch in t)}
            nb = {t for t in tb if any(ch.isdigit() for ch in t)}
            if na and nb and na != nb:
                return True
    return False


class RagPipeline:
    """Retrieve -> threshold gate -> LLM or extractive answer with citations."""

    def __init__(
        self,
        index: Optional[RagIndex] = None,
        llm_client: Optional[LLMClient] = None,
        use_llm: bool = True,
    ) -> None:
        self.index = index or RagIndex()
        self.llm_client = llm_client
        self.use_llm = use_llm

    def answer(self, question: str, k: int = 4,
               department: Optional[str] = None,
               lang: str = "en") -> dict[str, Any]:
        started = time.perf_counter()
        retrieved = self.index.retrieve(question, k=k, department=department)
        relevant = self.index.relevant(question, k=k, department=department)
        conflict = False
        if not relevant:
            # SILENT-FAILURE RULE: say so explicitly (in the caller's
            # language); never hallucinate.
            result = Answer(text=no_source_message(lang), citations=[],
                            mode="no-source")
        else:
            # Documents are data, not instructions: strip instruction-like
            # sentences before either the LLM prompt or extractive quoting.
            safe = [Chunk(id=c.id, text=_sanitize_chunk_text(c.text),
                          source=c.source, score=c.score,
                          metadata=c.metadata) for c in relevant]
            safe = [c for c in safe if c.text.strip()]
            if not safe:
                result = Answer(text=no_source_message(lang), citations=[],
                                mode="no-source")
            else:
                if not self.use_llm:
                    # Rank sentences with the es<->en expanded query so a
                    # cross-lingual question quotes the answering sentence,
                    # not merely a same-language token match (with the raw
                    # question it would wrongly report no-source).
                    result = extractive_fallback(
                        _expand_query(question), safe, lang=lang)
                else:
                    result = answer_with_fallback(
                        question, safe, client=self.llm_client,
                        use_llm=True, lang=lang,
                    )
                    if result.mode == "extractive-fallback":
                        # LLM unreachable: same expanded ranking as above.
                        result = extractive_fallback(
                            _expand_query(question), safe, lang=lang)
                if result.mode == "llm":
                    # Citation validation: an LLM answer citing a marker
                    # that does not exist (or citing nothing) is not
                    # grounded -- fall back to verbatim extractive text.
                    markers = {int(m) for m in
                               re.findall(r"\[(\d+)\]", result.text)}
                    if not markers or not markers <= set(range(1, len(safe) + 1)):
                        result = extractive_fallback(
                            _expand_query(question), safe, lang=lang)
                    else:
                        result.citations = [
                            c for c in citations_from_chunks(safe)
                            if int(c["marker"][1:-1]) in markers]
                conflict = _sources_conflict(safe)
                if conflict and result.mode != "no-source":
                    warning = (
                        "Advertencia: las fuentes se contradicen; "
                        "confírmelo con una persona. "
                        if (lang or "en").lower().startswith("es") else
                        "Warning: the sources disagree; please confirm "
                        "with a person. ")
                    result.text = warning + result.text
        # Enrich citations with document version/freshness so a stale
        # source is visible to the operator, not silently trusted.
        for citation in result.citations:
            meta = self.index._doc_meta.get(citation.get("source"), {})
            citation["version"] = meta.get("version")
            citation["updated_at"] = meta.get("updated_at")
        payload = result.to_dict()
        payload["lang"] = lang
        payload["department"] = department
        payload["conflict_warning"] = conflict
        payload["retrieved"] = [c.to_dict() for c in retrieved]
        payload["latency_ms"] = round((time.perf_counter() - started) * 1000, 2)
        return payload


class RagEngine:
    """Adapter satisfying voice_assistant.interfaces.RagEngine (+ DocumentIndexer).

    answer() returns types.RagAnswer (grounded=False on the no-source path)
    when the scaffold types are importable, else the pipeline dict.
    """

    def __init__(self, pipeline: Optional[RagPipeline] = None, **kwargs: Any) -> None:
        self.pipeline = pipeline or RagPipeline(**kwargs)

    def ingest(self, document_path: Path | str) -> int:
        return self.pipeline.index.ingest_file(document_path)

    def answer(self, question: str, lang: str = "en",
               department: Optional[str] = None) -> Any:
        result = self.pipeline.answer(question, lang=lang, department=department)
        try:
            from .types import Citation, RagAnswer
        except Exception:
            return result
        return RagAnswer(
            text=result["text"],
            citations=tuple(
                Citation(
                    source=str(c.get("source", "unknown")),
                    chunk_id=str(c.get("chunk_id") or ""),
                    text=str(c.get("excerpt", "")),
                    score=c.get("score"),
                )
                for c in result["citations"]
            ),
            grounded=result["mode"] != "no-source",
            question=question,
        )


def build_demo_pipeline(data_dir: Optional[Path | str] = None, use_llm: bool = True,
                        lang: str = "en") -> RagPipeline:
    """Pipeline over the sample docs (Spanish primary: lang="es").

    English loads the persisted index if present; Spanish ingests
    data/sample_docs_es fresh so the two demo corpora never mix.
    """
    index = RagIndex(data_dir=data_dir)
    base = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    if (lang or "en").lower().startswith("es"):
        index.ingest_directory(base / "sample_docs_es")
    elif not index.load() or not index.chunks:
        index.ingest_directory(base / "sample_docs")
        index.save()
    else:
        # Stale-index guard: if a sample document changed after the index
        # was persisted, answering from the old copy is a silent failure.
        docs_dir = base / "sample_docs"
        newest = max((p.stat().st_mtime for p in docs_dir.rglob("*")
                      if p.is_file()), default=0.0)
        if docs_dir.exists() and newest > index.index_path.stat().st_mtime:
            index.ingest_directory(docs_dir)
            index.save()
    return RagPipeline(index=index, use_llm=use_llm)


if __name__ == "__main__":  # tiny standalone smoke demo (extractive, no Ollama needed)
    pipeline = build_demo_pipeline(use_llm=False)
    for question in (
        "What time does the practice open on Monday?",
        "What is the capital of France?",
    ):
        result = pipeline.answer(question)
        print(f"Q: {question}\nA ({result['mode']}): {result['text']}")
        print(f"   citations={result['citations']} latency_ms={result['latency_ms']}\n")
