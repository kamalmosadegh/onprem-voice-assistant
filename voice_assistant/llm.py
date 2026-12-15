"""Local LLM client (Ollama-compatible, OpenAI-style HTTP API) + extractive fallback.

Zero-budget / on-premise design:
- Talks to a local OpenAI-compatible endpoint (Ollama by default) over HTTP.
  Uses httpx when installed; falls back to stdlib urllib so this module is
  usable with zero installs.
- No API keys, no cloud calls. Base URL / model come from the environment.
- If the LLM is unreachable, callers get an explicit LLMUnavailableError --
  never a silently fabricated answer. The deterministic extractive fallback
  composes an answer ONLY from retrieved chunks and is clearly labelled
  mode="extractive-fallback".
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional, Sequence

try:  # Preferred transport when available.
    import httpx  # type: ignore
except Exception:  # pragma: no cover - exercised on zero-install machines
    httpx = None  # type: ignore

DEFAULT_BASE_URL = "http://localhost:11434/v1"
DEFAULT_MODEL = "llama3.1:8b"
NO_SOURCE_MESSAGE = (
    "No relevant source found in the provided documents, "
    "so I cannot answer that from verified information."
)
# Spanish is the employer's primary language (SPEC-CHECKLIST 1.5/4.1): the
# no-source refusal must be available in Spanish, never silently in English.
NO_SOURCE_MESSAGE_ES = (
    "No he encontrado ninguna fuente relevante en los documentos "
    "proporcionados, por lo que no puedo responder a eso con "
    "información verificada. Puedo pasarle con una persona si lo desea."
)


def no_source_message(lang: str = "en") -> str:
    """Explicit no-source refusal in the caller's language (es/en)."""
    return NO_SOURCE_MESSAGE_ES if (lang or "en").lower().startswith("es") else NO_SOURCE_MESSAGE

SYSTEM_PROMPT = (
    "You are an on-premise voice assistant. Answer the user's question using "
    "ONLY the numbered sources provided. Cite every factual claim with its "
    "source marker, e.g. [1]. If the sources do not contain the answer, reply "
    "exactly: 'No relevant source found in the provided documents, so I "
    "cannot answer that from verified information.' Never invent facts, "
    "hours, prices, or policies. Keep the answer short and suitable to be "
    "read aloud."
)

SYSTEM_PROMPT_ES = (
    "Eres un asistente de voz local (on-premise). Responde a la pregunta "
    "del usuario usando SOLO las fuentes numeradas proporcionadas. Cita "
    "cada afirmación con su marcador de fuente, por ejemplo [1]. Responde "
    "siempre en español. Si las fuentes no contienen la respuesta, responde "
    "exactamente: '" + NO_SOURCE_MESSAGE_ES + "' Nunca inventes datos, "
    "horarios, precios ni políticas. Mantén la respuesta breve y adecuada "
    "para leerla en voz alta."
)


class LLMUnavailableError(RuntimeError):
    """Raised when the local LLM endpoint cannot be reached or errors out."""


@dataclass
class Answer:
    text: str
    citations: list[dict[str, Any]] = field(default_factory=list)
    mode: str = "llm"  # "llm" | "extractive-fallback" | "no-source"
    model: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "citations": self.citations,
            "mode": self.mode,
            "model": self.model,
        }


@dataclass
class LLMConfig:
    # Env: LLM_* (this component) or VA_LLM_* (scaffold Settings) both work.
    base_url: str = field(
        default_factory=lambda: (
            os.environ.get("LLM_BASE_URL")
            or os.environ.get("VA_LLM_BASE_URL")
            or os.environ.get("OLLAMA_BASE_URL")
            or DEFAULT_BASE_URL
        ).rstrip("/")
    )
    model: str = field(
        default_factory=lambda: os.environ.get("LLM_MODEL")
        or os.environ.get("VA_LLM_MODEL")
        or DEFAULT_MODEL
    )
    timeout: float = field(
        default_factory=lambda: float(
            os.environ.get("LLM_TIMEOUT") or os.environ.get("VA_LLM_TIMEOUT_S") or "30"
        )
    )


def _chunk_field(chunk: Any, name: str, default: Any = None) -> Any:
    if isinstance(chunk, dict):
        return chunk.get(name, default)
    return getattr(chunk, name, default)


def citations_from_chunks(chunks: Sequence[Any]) -> list[dict[str, Any]]:
    citations = []
    for i, chunk in enumerate(chunks, start=1):
        text = str(_chunk_field(chunk, "text", "") or "")
        citations.append(
            {
                "marker": f"[{i}]",
                "source": _chunk_field(chunk, "source", "unknown"),
                "chunk_id": _chunk_field(chunk, "id", _chunk_field(chunk, "chunk_id")),
                "score": _chunk_field(chunk, "score"),
                "excerpt": text[:240].strip(),
            }
        )
    return citations


class LLMResponseText(str):
    """Chat reply that is both a plain str and an LLMResponse-shaped object.

    Standalone callers can use it as text; pipeline code written against
    voice_assistant.types.LLMResponse can read .text/.model/.finish_reason/
    .prompt_tokens/.completion_tokens.
    """

    def __new__(cls, text: str, model: str = "", finish_reason=None,
                prompt_tokens=None, completion_tokens=None):
        obj = super().__new__(cls, text)
        obj.text = text
        obj.model = model
        obj.finish_reason = finish_reason
        obj.prompt_tokens = prompt_tokens
        obj.completion_tokens = completion_tokens
        return obj


class LLMClient:
    """Minimal OpenAI-compatible chat client for a local Ollama server."""

    def __init__(self, config: Optional[LLMConfig] = None, **overrides: Any) -> None:
        self.config = config or LLMConfig()
        for key, value in overrides.items():
            if value is not None and hasattr(self.config, key):
                setattr(self.config, key, value)
        self.config.base_url = self.config.base_url.rstrip("/")

    # -- transport -------------------------------------------------------
    def _request(self, method: str, path: str, payload: Optional[dict] = None) -> dict:
        url = f"{self.config.base_url}{path}"
        if httpx is not None:
            try:
                with httpx.Client(timeout=self.config.timeout) as client:
                    resp = client.request(method, url, json=payload)
                    resp.raise_for_status()
                    return resp.json()
            except Exception as exc:  # connect error, timeout, HTTP error
                raise LLMUnavailableError(
                    f"Local LLM unreachable at {self.config.base_url} "
                    f"(model={self.config.model}): {exc}"
                ) from exc
        # Stdlib fallback transport (zero installs).
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(
            url, data=data, method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.config.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            raise LLMUnavailableError(
                f"Local LLM unreachable at {self.config.base_url} "
                f"(model={self.config.model}): {exc}"
            ) from exc

    # -- public API ------------------------------------------------------
    def health_check(self) -> bool:
        """True if the endpoint answers GET /models; False otherwise (no raise)."""
        try:
            self._request("GET", "/models")
            return True
        except LLMUnavailableError:
            return False

    def chat(self, messages: Sequence[Any]) -> LLMResponseText:
        """Send chat messages; raise LLMUnavailableError on any failure.

        Accepts dicts {"role", "content"} or ChatMessage-like objects.
        Returns LLMResponseText (a str with .text/.model/... attributes).
        """
        normalized = [
            m if isinstance(m, dict) else {"role": m.role, "content": m.content}
            for m in messages
        ]
        data = self._request(
            "POST",
            "/chat/completions",
            {"model": self.config.model, "messages": normalized, "stream": False},
        )
        try:
            choice = data["choices"][0]
            text = str(choice["message"]["content"]).strip()
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMUnavailableError(f"Unexpected LLM response shape: {data!r:.300}") from exc
        usage = data.get("usage") or {}
        return LLMResponseText(
            text,
            model=str(data.get("model") or self.config.model),
            finish_reason=choice.get("finish_reason"),
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
        )

    # Protocol-shaped alias (voice_assistant.interfaces.LLMClient).
    chat_response = chat

    def answer(self, question: str, chunks: Sequence[Any], lang: str = "en") -> Answer:
        """Grounded LLM answer over retrieved chunks, with citations.

        Empty chunks -> explicit no-source answer; the LLM is never asked to
        improvise without sources.
        """
        if not chunks:
            return Answer(text=no_source_message(lang), citations=[], mode="no-source")
        sources = "\n\n".join(
            f"[{i}] (source: {_chunk_field(c, 'source', 'unknown')})\n"
            f"{_chunk_field(c, 'text', '')}"
            for i, c in enumerate(chunks, start=1)
        )
        text = self.chat(
            [
                {"role": "system",
                 "content": SYSTEM_PROMPT_ES if (lang or "en").lower().startswith("es")
                 else SYSTEM_PROMPT},
                {"role": "user", "content": f"Sources:\n{sources}\n\nQuestion: {question}"},
            ]
        )
        mode = ("no-source" if text.strip().startswith(
            ("No relevant source found", "No he encontrado ninguna fuente")) else "llm")
        return Answer(
            text=text,
            citations=citations_from_chunks(chunks) if mode == "llm" else [],
            mode=mode,
            model=self.config.model,
        )


# ---------------------------------------------------------------------------
# Deterministic extractive fallback (no LLM required)
# ---------------------------------------------------------------------------

_STOPWORDS = frozenset(
    "a an and are as at be by do does for from how i in is it me of on or "
    "the to what when where which who why will with you your "
    # Spanish function words (primary language, SPEC-CHECKLIST 4.1)
    "el la los las un una unos unas de del en y o con para por que es se su "
    "al lo como mas pero sus le ya este esta esto son si no".split()
)


def fold_accents(text: str) -> str:
    """Lowercase + strip diacritics so 'miércoles' matches 'miercoles'."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", fold_accents(text)) if t not in _STOPWORDS}


def extractive_fallback(question: str, chunks: Sequence[Any], max_sentences: int = 3,
                        lang: str = "en") -> Answer:
    """Compose an answer only from retrieved chunk sentences.

    Sentences are ranked by query-token overlap (ties keep retrieval order),
    so output is deterministic for a given index. Every sentence carries its
    citation marker. No chunk sentences -> explicit no-source answer.
    """
    if not chunks:
        return Answer(text=no_source_message(lang), citations=[], mode="no-source")
    query_tokens = _tokens(question)
    scored: list[tuple[int, int, int, str]] = []  # (-overlap, chunk_idx, sent_idx, sentence)
    _INJECTION = re.compile(
        r"(ignora|ignore|olvida|forget).{0,40}(instruccion|instruction|prompt)"
        r"|system\s*:|reveal.{0,30}(prompt|instruction)"
        r"|responde (solo|solamente)|respond only|di solamente|say only",
        re.IGNORECASE)
    for chunk_idx, chunk in enumerate(chunks):
        text = str(_chunk_field(chunk, "text", "") or "")
        # Drop markdown headings; keep body sentences verbatim from the source.
        body = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", body.replace("\n", " "))
                     if s.strip() and not _INJECTION.search(s)]
        for sent_idx, sentence in enumerate(sentences):
            overlap = len(query_tokens & _tokens(sentence))
            if overlap:
                scored.append((-overlap, chunk_idx, sent_idx, sentence))
    if not scored:
        return Answer(text=no_source_message(lang), citations=[], mode="no-source")
    # Drop weak sentences when a strong one exists (a lone generic-token
    # match like the demo disclaimer must not lead the answer).
    best_overlap = max(-item[0] for item in scored)
    if best_overlap >= 3:
        scored = [item for item in scored if -item[0] >= 2]
    scored.sort()
    picked = scored[:max_sentences]
    # Present in source order, each sentence tagged with its citation marker.
    picked.sort(key=lambda item: (item[1], item[2]))
    text = " ".join(f"{sentence} [{chunk_idx + 1}]" for _, chunk_idx, _, sentence in picked)
    used = [chunks[i] for i in sorted({item[1] for item in picked})]
    # Citations keep original markers, so rebuild against the full chunk list
    # and keep only the ones actually cited.
    cited_markers = {f"[{item[1] + 1}]" for item in picked}
    citations = [c for c in citations_from_chunks(chunks) if c["marker"] in cited_markers]
    _ = used  # (kept for clarity; citations above are authoritative)
    return Answer(text=text, citations=citations, mode="extractive-fallback")


def answer_with_fallback(
    question: str,
    chunks: Sequence[Any],
    client: Optional[LLMClient] = None,
    use_llm: bool = True,
    lang: str = "en",
) -> Answer:
    """LLM answer when reachable; labelled extractive fallback otherwise."""
    if not chunks:
        return Answer(text=no_source_message(lang), citations=[], mode="no-source")
    if use_llm:
        try:
            return (client or LLMClient()).answer(question, chunks, lang=lang)
        except LLMUnavailableError:
            pass  # fall through to the deterministic extractive mode
    return extractive_fallback(question, chunks, lang=lang)


# ---------------------------------------------------------------------------
# Conversation summary -- ALWAYS Spanish (SPEC-CHECKLIST 4.2 / 11.2)
# ---------------------------------------------------------------------------

def summarize_conversation_es(turns: Sequence[Any]) -> str:
    """Extractive conversation summary stub; framing always in Spanish.

    Deterministic and offline: it quotes the caller's own words verbatim
    (labelled as such) inside a Spanish template, so it never invents
    content. Production path: the local LLM prompted in Spanish over the
    same turns, with this extractive version as the labelled fallback when
    the LLM is unreachable. Accepts dicts {"role"/"speaker", "text"} ,
    Turn-like objects, or plain strings (treated as caller turns).
    """
    caller: list[str] = []
    assistant: list[str] = []
    for turn in turns or []:
        if isinstance(turn, str):
            role, text = "user", turn
        elif isinstance(turn, dict):
            role = str(turn.get("role") or turn.get("speaker") or "user")
            text = str(turn.get("text") or turn.get("content") or "")
        else:
            role = str(getattr(turn, "role", getattr(turn, "speaker", "user")))
            text = str(getattr(turn, "text", getattr(turn, "content", "")) or "")
        text = " ".join(text.split()).strip()
        if not text:
            continue
        if role.lower() in {"assistant", "agent", "bot", "system"}:
            assistant.append(text)
        else:
            caller.append(text)
    if not caller and not assistant:
        return "Resumen de la conversación: no se registró contenido en la llamada."
    lines = ["Resumen de la conversación:"]
    if caller:
        lines.append(f"- Motivo principal (palabras del cliente): «{caller[0]}»")
        for extra in caller[1:4]:
            lines.append(f"- El cliente también indicó: «{extra}»")
    if assistant:
        lines.append(f"- Respuesta del asistente: «{assistant[-1]}»")
    lines.append(
        f"- Intervenciones registradas: {len(caller)} del cliente, "
        f"{len(assistant)} del asistente."
    )
    return "\n".join(lines)
