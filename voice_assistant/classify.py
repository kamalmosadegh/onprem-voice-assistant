"""Rule-based conversation intelligence (SPEC-CHECKLIST 8.1/8.2/8.4).

Deterministic, offline, zero-dependency first pass over a caller utterance:
enquiry category, urgency, department, missing information, human-escalation
flag and language (Spanish primary, English secondary). Keywords are matched
accent-folded, so "facturación" and "facturacion" behave identically.

This is deliberately a transparent rule layer, not a black box: every result
carries the keywords that fired, so an operator can audit why a call was
routed. Production path: keep these rules as guardrails (urgent/complaint
always escalate) and let the local LLM refine category/department, with the
rule result as the labelled fallback when the LLM is unreachable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

try:  # Sibling module, whether imported as a package or standalone.
    from .llm import fold_accents
except ImportError:  # pragma: no cover
    from llm import fold_accents  # type: ignore

CATEGORIES = ("appointment", "billing", "general", "complaint", "urgent")
URGENCY_LEVELS = ("low", "normal", "high", "urgent")
DEPARTMENTS = (
    "urgencias", "facturacion", "recepcion", "odontologia",
    "pediatria", "administracion", "general",
)

# Keyword tables (accent-folded at match time). Spanish first: it is the
# employer's primary language; English is the preferred second language.
_CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "urgent": (
        "urgente", "urgencia", "emergencia", "dolor fuerte", "dolor intenso",
        "sangrado", "sangra", "fiebre alta", "no puedo respirar", "desmayo",
        "hinchazon", "infeccion", "urgent", "emergency", "severe pain",
        "bleeding", "cannot breathe", "can't breathe", "fainted",
    ),
    "complaint": (
        "queja", "reclamacion", "reclamo", "insatisfecho", "muy mal",
        "pesimo", "inaceptable", "quiero reclamar", "nadie me atiende",
        "complaint", "complain", "unacceptable", "terrible service",
        "very unhappy", "dissatisfied",
    ),
    "billing": (
        "factura", "facturacion", "cobro", "cobrado", "pago", "pagar",
        "precio", "cuanto cuesta", "cuanto vale", "seguro", "seguro medico",
        "reembolso", "presupuesto", "tarjeta", "invoice", "billing",
        "charged", "charge", "payment", "pay", "price", "how much",
        "insurance", "refund", "quote",
    ),
    "appointment": (
        "cita", "reservar", "reserva", "pedir hora", "agendar", "anular",
        "cancelar", "cambiar la cita", "reprogramar", "disponibilidad",
        "hueco libre", "appointment", "book", "booking", "schedule",
        "reschedule", "cancel my", "availability",
    ),
    "general": (
        "horario", "a que hora", "donde esta", "direccion", "telefono de",
        "informacion", "servicios", "abren", "cierran", "opening hours",
        "what time", "where are you", "address", "information", "services",
    ),
}

_HIGH_URGENCY = (
    "hoy mismo", "cuanto antes", "lo antes posible", "esta tarde",
    "esta manana", "no puede esperar", "as soon as possible", "asap",
    "today", "right away", "cannot wait", "can't wait",
)
_HUMAN_REQUEST = (
    "hablar con una persona", "hablar con alguien", "una persona real",
    "un humano", "operador", "paseme con", "talk to a person",
    "speak to someone", "human", "operator", "real person",
)

_DEPARTMENT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "urgencias": _CATEGORY_KEYWORDS["urgent"],
    "facturacion": ("factura", "facturacion", "cobro", "reembolso",
                    "invoice", "billing", "refund"),
    "odontologia": ("diente", "muela", "encia", "dental", "dentista",
                    "ortodoncia", "tooth", "teeth", "dentist"),
    "pediatria": ("nino", "nina", "bebe", "hijo", "hija", "pediatria",
                  "child", "baby", "kid", "pediatric"),
    "administracion": ("certificado", "informe", "documentacion", "papeles",
                       "certificate", "paperwork", "records"),
    "recepcion": ("cita", "horario", "reservar", "appointment", "book",
                  "opening hours"),
}
_CATEGORY_DEPARTMENT = {
    "urgent": "urgencias", "billing": "facturacion",
    "appointment": "recepcion", "complaint": "administracion",
    "general": "recepcion",
}

_ES_MARKERS = frozenset(
    "el la los las de en y que es una un por para con quiero necesito "
    "gracias hola buenos dias cita horario factura".split())
_EN_MARKERS = frozenset(
    "the and i want need please hello thank you appointment hours "
    "invoice book my is are what".split())

_PHONE_RE = re.compile(r"(?:\+?\d[\s.-]?){7,}\d")
_DATE_TIME_RE = re.compile(
    r"\b(lunes|martes|miercoles|jueves|viernes|sabado|domingo|manana|hoy|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow|"
    r"today)\b|\b\d{1,2}[:h]\d{2}\b|\b\d{1,2}/\d{1,2}(/\d{2,4})?\b")
_NAME_RE = re.compile(
    r"(me llamo|mi nombre es|soy|my name is|i am|i'm)\s+[a-z]+", re.IGNORECASE)


@dataclass
class Classification:
    """Structured enquiry classification (dashboard/ticket fields, 11.2/11.3)."""

    category: str = "general"            # one of CATEGORIES
    urgency: str = "normal"              # one of URGENCY_LEVELS
    department: str = "recepcion"        # one of DEPARTMENTS
    language: str = "es"                 # "es" | "en" | "unknown"
    missing_info: list[str] = field(default_factory=list)
    needs_human: bool = False
    matched_keywords: dict[str, list[str]] = field(default_factory=dict)
    confidence: float = 0.0              # rule-score share, 0..1 (auditable)

    def to_dict(self) -> dict[str, Any]:
        return {
            "category": self.category, "urgency": self.urgency,
            "department": self.department, "language": self.language,
            "missing_info": list(self.missing_info),
            "needs_human": self.needs_human,
            "matched_keywords": self.matched_keywords,
            "confidence": self.confidence,
        }


def detect_language(text: str) -> str:
    """Cheap es/en detection from function-word markers; Spanish wins ties."""
    tokens = set(re.findall(r"[a-z]+", fold_accents(text or "")))
    es, en = len(tokens & _ES_MARKERS), len(tokens & _EN_MARKERS)
    if es == 0 and en == 0:
        return "unknown"
    return "es" if es >= en else "en"


_NEGATIONS = frozenset(
    "no not never nunca jamas sin tampoco ni dont doesnt isnt arent".split())


def _hits(folded: str, keywords: Sequence[str],
          negation_aware: bool = False) -> list[str]:
    """Word-boundary keyword hits ("book" must not fire inside "facebook").

    With negation_aware, a hit immediately preceded (<=4 tokens) by a
    negation is dropped: "no es urgente, quiero una cita" is an
    appointment, not an emergency. Keywords that themselves start with a
    negation ("no puedo respirar") still fire -- only text BEFORE the
    match is inspected.
    """
    hits = []
    for kw in keywords:
        pattern = r"\b" + re.escape(fold_accents(kw)) + r"\b"
        for match in re.finditer(pattern, folded):
            if negation_aware:
                before = re.findall(r"[a-z']+", folded[:match.start()])[-4:]
                before = [t.replace("'", "") for t in before]
                if any(t in _NEGATIONS for t in before):
                    continue
            hits.append(kw)
            break
    return hits


def identify_department(text: str, category: Optional[str] = None) -> str:
    """Department from explicit keywords, else the category default."""
    folded = fold_accents(text or "")
    best, best_hits = None, 0
    for dept, keywords in _DEPARTMENT_KEYWORDS.items():
        # Clinical/specialist departments outrank generic reception:
        # "appointment for my child" belongs to pediatría, not recepción.
        hits = len(_hits(folded, keywords,
                         negation_aware=(dept == "urgencias"))) * (
            1 if dept == "recepcion" else 2)
        if hits > best_hits:
            best, best_hits = dept, hits
    return best or _CATEGORY_DEPARTMENT.get(category or "general", "recepcion")


def detect_urgency(text: str, category: Optional[str] = None) -> str:
    folded = fold_accents(text or "")
    if category == "urgent" or _hits(folded, _CATEGORY_KEYWORDS["urgent"],
                                     negation_aware=True):
        return "urgent"
    if _hits(folded, _HIGH_URGENCY):
        return "high"
    if category == "complaint":
        return "high"
    return "normal"


def missing_information(text: str, category: str) -> list[str]:
    """Fields still needed before this enquiry can be actioned.

    Codes are stable identifiers for the dashboard: nombre, telefono,
    fecha_hora, motivo, numero_factura.
    """
    folded = fold_accents(text or "")
    missing: list[str] = []
    if category in {"appointment", "complaint", "urgent"}:
        if not _NAME_RE.search(text or ""):
            missing.append("nombre")
        if not _PHONE_RE.search(text or ""):
            missing.append("telefono")
    if category == "appointment":
        if not _DATE_TIME_RE.search(folded):
            missing.append("fecha_hora")
        if not _hits(folded, ("para", "revision", "limpieza", "dolor",
                               "check", "cleaning", "pain", "consulta")):
            missing.append("motivo")
    if (category == "billing"
            and _hits(folded, ("factura", "invoice", "cobro", "charged"))
            and not re.search(r"\b(factura|invoice)\s*(n|num|#)?\s*\d+", folded)):
        missing.append("numero_factura")
    return missing


def classify_enquiry(text: str) -> Classification:
    """Classify one caller utterance (Spanish or English).

    Urgent always wins over every other category and escalates to a human;
    complaints escalate too. Ties break toward the more actionable category
    (billing/appointment over general).
    """
    folded = fold_accents(text or "")
    matched: dict[str, list[str]] = {}
    scores: dict[str, int] = {}
    for category, keywords in _CATEGORY_KEYWORDS.items():
        hits = _hits(folded, keywords,
                     negation_aware=category in {"urgent", "complaint"})
        if hits:
            matched[category] = hits
            scores[category] = len(hits)
    if scores.get("urgent"):
        category = "urgent"
    elif scores:
        priority = {"complaint": 3, "billing": 2, "appointment": 2, "general": 1}
        category = max(scores, key=lambda c: (scores[c], priority.get(c, 0)))
    else:
        category = "general"
    urgency = detect_urgency(text, category)
    total = sum(scores.values())
    return Classification(
        category=category,
        urgency=urgency,
        department=identify_department(text, category),
        language=detect_language(text),
        missing_info=missing_information(text, category),
        needs_human=bool(
            category in {"urgent", "complaint"}
            or _hits(folded, _HUMAN_REQUEST)),
        matched_keywords=matched,
        confidence=round(scores.get(category, 0) / total, 3) if total else 0.0,
    )


# Short alias for callers that prefer it.
classify = classify_enquiry
