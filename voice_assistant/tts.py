"""Local text-to-speech (spec §2.3, §3 voice quality, §4 multilingual, §5 latency).

Provider selection (``VA_TTS_PROVIDER`` env, or ``create_tts(provider=...)``):

- ``auto`` (default): Kokoro when its model files are present, else Piper,
  else espeak-ng, else an explicit ``TTSUnavailableError``. Speech is
  NEVER faked: no tone/silence WAVs.
- ``kokoro`` / ``piper`` / ``espeak``: that provider only. If it is not
  available the result is an explicit unavailable engine — a different
  provider (with a different licence) is never silently substituted.

Licences — read before commercial delivery (this is a licence inventory,
not legal advice):

- **Kokoro (default, clean path)**: Kokoro-82M model weights and the
  ``ef_dora`` Spanish female voice are Apache-2.0 (hexgrad). This module
  runs the ONNX export directly on ``onnxruntime`` (MIT) + ``numpy``
  (BSD-3) with an in-repo rule-based Spanish grapheme-to-phoneme front
  end. It deliberately does NOT use the ``kokoro-onnx`` PyPI package:
  that package imports ``phonemizer`` and ``espeakng-loader`` (espeak-ng)
  at module load, and both are GPL-3.0 — installing it would put GPL code
  back into a commercial bundle even though the model is Apache-2.0.
- **Piper (optional fallback only)**: ``piper-tts`` is GPL-3.0-or-later
  and Piper voice datasets carry per-voice licences; the
  ``es_ES-sharvard`` lineage is NOT cleared for commercial sale. Piper is
  kept so the existing Spanish female voice keeps working, but it is no
  longer the default and must not be bundled/redistributed commercially
  without GPL compliance or a separate licence review. See
  ``PIPER_LICENSE_WARNING``.
- **espeak-ng (last-resort fallback)**: GPL-3.0 binary, used only if
  already present on the machine; same bundling caution as Piper.

Kokoro model files (downloaded once, runtime needs no network) live in
``~/workspace/tools/kokoro/`` or ``$VA_KOKORO_DIR``:
``kokoro-v1.0.int8.onnx`` (~89 MB; fp16/fp32 also accepted) +
``voices-v1.0.bin`` (~27 MB) from the kokoro-onnx ``model-files-v1.0``
GitHub release. ``$VA_KOKORO_MODEL`` / ``$VA_KOKORO_VOICES`` override the
exact paths, ``$VA_KOKORO_VOICE`` the voice (default ``ef_dora``).

Kokoro here is Spanish-only: the clean G2P front end covers ``es`` (the
primary language, spec §1.5). ``en``/``fr`` still resolve to the Piper /
espeak fallbacks in ``auto`` mode until a clean G2P for them exists —
claiming Kokoro for them without one would be false.

Streaming / barge-in (spec §5.2): ``stream()`` yields PCM16 chunks
sentence by sentence, so first audio is ready after the first sentence
instead of the whole reply. The telephony layer plays chunks as they
arrive; on barge-in (see ``vad.BargeInDetector``) it stops pulling the
iterator and/or sets the ``cancel`` event, which is checked between
sentences — playback halts within one sentence chunk.

Every call measures wall-clock ``latency_ms`` (and ``first_chunk_ms`` for
streaming) against the spec §5.1 budget of 1-1.5 s end-of-speech to
first audible response. Measured on the build VM (shared/contended CPU):
Kokoro int8 first sentence ~3-7 s — over budget there; Piper warm first
chunk ~0.6 s. Kokoro is the licence-clean default, Piper the faster
fallback; pick per deployment with ``VA_TTS_PROVIDER`` and re-measure on
the target hardware.

Satisfies ``interfaces.TTSEngine`` (``synthesize(text, out_path) -> Path``)
and works standalone if the scaffold package is absent.
"""

from __future__ import annotations

import importlib.util
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import unicodedata
import wave
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

DEFAULT_LANGUAGE = "es"  # spec §1.5: primary language Spanish (Spain)

# ---------------------------------------------------------------------------
# Licence inventory (see module docstring). Kept as constants so config,
# dashboards and tests can surface the exact warning instead of paraphrasing.
# ---------------------------------------------------------------------------
KOKORO_LICENSE_NOTE = (
    "Kokoro-82M weights + ef_dora voice: Apache-2.0 (hexgrad). Runtime: "
    "onnxruntime (MIT) + numpy (BSD-3) + in-repo Spanish G2P. The "
    "kokoro-onnx/phonemizer/espeak-ng stack is deliberately not used: "
    "phonemizer and espeak-ng are GPL-3.0."
)
PIPER_LICENSE_WARNING = (
    "WARNING: Piper (piper-tts) is GPL-3.0-or-later and Piper voice "
    "datasets carry per-voice licences; the es_ES-sharvard lineage is not "
    "cleared for commercial sale. Optional fallback only — do not bundle "
    "or redistribute commercially without GPL compliance / licence review. "
    "Use the Kokoro provider (Apache-2.0) for commercial delivery."
)
ESPEAK_LICENSE_WARNING = (
    "WARNING: espeak-ng is GPL-3.0. Last-resort fallback only if already "
    "installed; do not bundle commercially without GPL compliance."
)

TTS_PROVIDERS = ("auto", "kokoro", "piper", "espeak")


class TTSUnavailableError(RuntimeError):
    """Raised when no real local TTS engine/voice is available."""


@dataclass(frozen=True)
class TTSResult:
    path: Path
    latency_ms: float
    first_chunk_ms: float | None
    engine: str
    voice: str
    language: str
    duration_s: float
    sample_rate: int


@dataclass(frozen=True)
class AudioChunkPCM:
    pcm16: bytes
    sample_rate: int
    latency_ms: float  # time from stream start until this chunk was ready


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?…])\s+", text.strip())
    return [p for p in parts if p]


def split_for_streaming(text: str, max_clause_chars: int = 90,
                        min_clause_chars: int = 28) -> list[str]:
    """Sentences, with long ones further split at clause boundaries.

    Time-to-first-audio is bounded by synthesis of the FIRST chunk, so a
    200-character opening sentence delays first audio even though Piper
    streams sentence-by-sentence. Splitting long sentences at commas /
    semicolons / dashes caps the first chunk at ~``max_clause_chars``.
    Short clauses are merged back to avoid choppy prosody. The joined
    chunks reproduce the input words exactly (only whitespace moves).
    """
    chunks: list[str] = []
    for sentence in split_sentences(text):
        if len(sentence) <= max_clause_chars:
            chunks.append(sentence)
            continue
        pieces = re.split(r"(?<=[,;:—])\s+", sentence)
        current = ""
        for piece in pieces:
            candidate = f"{current} {piece}".strip()
            if current and (len(candidate) > max_clause_chars
                            and len(current) >= min_clause_chars):
                chunks.append(current)
                current = piece
            else:
                current = candidate
        if current:
            if chunks and len(current) < min_clause_chars:
                chunks[-1] = f"{chunks[-1]} {current}"
            else:
                chunks.append(current)
    return chunks


def _wav_duration_s(path: Path) -> tuple[float, int]:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / float(w.getframerate()), w.getframerate()


def _write_wav_pcm16(out: Path, chunks: list[AudioChunkPCM]) -> None:
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(chunks[0].sample_rate)
        for c in chunks:
            w.writeframes(c.pcm16)


# ===========================================================================
# Kokoro provider — Apache-2.0 model, direct ONNX, in-repo Spanish G2P
# ===========================================================================

KOKORO_SAMPLE_RATE = 24000
KOKORO_VOICE_REGISTRY: dict[str, str] = {
    # Only languages with a clean (non-GPL) G2P front end in this repo.
    "es": "ef_dora",  # Spanish female, Apache-2.0
}
_KOKORO_MODEL_CANDIDATES = (
    "kokoro-v1.0.int8.onnx",   # ~89 MB, fastest measured on the build VM
    "kokoro-v1.0.fp16.onnx",   # ~170 MB
    "kokoro-v1.0.onnx",        # ~310 MB fp32
)
_KOKORO_VOICES_FILE = "voices-v1.0.bin"
_KOKORO_MAX_PHONEMES = 510  # style table has one row per phoneme count

# Phoneme -> token id, from the Kokoro-82M model config (hexgrad, Apache-2.0).
KOKORO_VOCAB: dict[str, int] = {
    ";": 1, ":": 2, ",": 3, ".": 4, "!": 5, "?": 6, "—": 9, "…": 10,
    '"': 11, "(": 12, ")": 13, "“": 14, "”": 15, " ": 16, "̃": 17,
    "ʣ": 18, "ʥ": 19, "ʦ": 20, "ʨ": 21, "ᵝ": 22, "ꭧ": 23, "A": 24,
    "I": 25, "O": 31, "Q": 33, "S": 35, "T": 36, "W": 39, "Y": 41,
    "ᵊ": 42, "a": 43, "b": 44, "c": 45, "d": 46, "e": 47, "f": 48,
    "h": 50, "i": 51, "j": 52, "k": 53, "l": 54, "m": 55, "n": 56,
    "o": 57, "p": 58, "q": 59, "r": 60, "s": 61, "t": 62, "u": 63,
    "v": 64, "w": 65, "x": 66, "y": 67, "z": 68, "ɑ": 69, "ɐ": 70,
    "ɒ": 71, "æ": 72, "β": 75, "ɔ": 76, "ɕ": 77, "ç": 78, "ɖ": 80,
    "ð": 81, "ʤ": 82, "ə": 83, "ɚ": 85, "ɛ": 86, "ɜ": 87, "ɟ": 90,
    "ɡ": 92, "ɥ": 99, "ɨ": 101, "ɪ": 102, "ʝ": 103, "ɯ": 110,
    "ɰ": 111, "ŋ": 112, "ɳ": 113, "ɲ": 114, "ɴ": 115, "ø": 116,
    "ɸ": 118, "θ": 119, "œ": 120, "ɹ": 123, "ɾ": 125, "ɻ": 126,
    "ʁ": 128, "ɽ": 129, "ʂ": 130, "ʃ": 131, "ʈ": 132, "ʧ": 133,
    "ʊ": 135, "ʋ": 136, "ʌ": 138, "ɣ": 139, "ɤ": 140, "χ": 142,
    "ʎ": 143, "ʒ": 147, "ʔ": 148, "ˈ": 156, "ˌ": 157, "ː": 158,
    "ʰ": 162, "ʲ": 164, "↓": 169, "→": 171, "↗": 172, "↘": 173,
    "ᵻ": 177,
}


def default_kokoro_dir(environ: Mapping[str, str] | None = None) -> Path:
    env = (os.environ if environ is None else environ).get("VA_KOKORO_DIR")
    if env:
        return Path(env).expanduser()
    return Path.home() / "workspace" / "tools" / "kokoro"


# --- Spanish number expansion (appointments: dates, times, prices) ---------

_UNITS = ["cero", "uno", "dos", "tres", "cuatro", "cinco", "seis",
          "siete", "ocho", "nueve", "diez", "once", "doce", "trece",
          "catorce", "quince", "dieciséis", "diecisiete", "dieciocho",
          "diecinueve", "veinte", "veintiuno", "veintidós", "veintitrés",
          "veinticuatro", "veinticinco", "veintiséis", "veintisiete",
          "veintiocho", "veintinueve"]
_TENS = {30: "treinta", 40: "cuarenta", 50: "cincuenta", 60: "sesenta",
         70: "setenta", 80: "ochenta", 90: "noventa"}
_HUNDREDS = {100: "ciento", 200: "doscientos", 300: "trescientos",
             400: "cuatrocientos", 500: "quinientos", 600: "seiscientos",
             700: "setecientos", 800: "ochocientos", 900: "novecientos"}


def _spanish_number(n: int) -> str:
    if n < 30:
        return _UNITS[n]
    if n < 100:
        tens, unit = divmod(n, 10)
        return _TENS[tens * 10] + (f" y {_UNITS[unit]}" if unit else "")
    if n == 100:
        return "cien"
    if n < 1000:
        hundreds, rest = divmod(n, 100)
        return _HUNDREDS[hundreds * 100] + (
            f" {_spanish_number(rest)}" if rest else "")
    if n < 1_000_000:
        thousands, rest = divmod(n, 1000)
        head = "mil" if thousands == 1 else f"{_spanish_number(thousands)} mil"
        return head + (f" {_spanish_number(rest)}" if rest else "")
    millions, rest = divmod(n, 1_000_000)
    head = "un millón" if millions == 1 else f"{_spanish_number(millions)} millones"
    return head + (f" {_spanish_number(rest)}" if rest else "")


def _expand_numbers(text: str) -> str:
    def time_repl(m: re.Match) -> str:
        hour, minute = int(m.group(1)), int(m.group(2))
        if minute == 0:
            return f"{_spanish_number(hour)} en punto"
        if minute == 15:
            return f"{_spanish_number(hour)} y cuarto"
        if minute == 30:
            return f"{_spanish_number(hour)} y media"
        return f"{_spanish_number(hour)} y {_spanish_number(minute)}"

    text = re.sub(r"\b([0-9]{1,2}):([0-9]{2})\b", time_repl, text)

    def decimal_repl(m: re.Match) -> str:
        whole, frac = m.group(1), m.group(2)
        digits = " ".join(_UNITS[int(d)] for d in frac)
        return f"{_spanish_number(int(whole))} coma {digits}"

    text = re.sub(r"\b([0-9]+)[.,]([0-9]+)\b", decimal_repl, text)
    text = text.replace("%", " por ciento").replace("€", " euros")

    def int_repl(m: re.Match) -> str:
        raw = m.group(0)
        if len(raw) > 6 or (len(raw) > 1 and raw.startswith("0")):
            return " ".join(_UNITS[int(d)] for d in raw)  # phone/code digits
        return _spanish_number(int(raw))

    return re.sub(r"[0-9]+", int_repl, text)


# --- Spanish grapheme-to-phoneme (Castilian, espeak-style phoneme set) -----
#
# Rule-based and deterministic. Spanish orthography is near-phonemic, so
# this covers regular words, written accents, diphthongs/hiatus, stress
# placement, and the b/d/g approximant allophones (β/ð/ɣ). Known limits:
# foreign names/loanwords, silent-letter exceptions (e.g. "México" x->ks),
# and yeísmo is assumed (ll -> ʝ). It is not a copy of espeak-ng rules or
# data (GPL); it is written from standard Spanish phonology.

_STRONG = set("aeoáéó")
_WEAK = set("iuü")
_WEAK_ACCENTED = set("íú")
_VOWELS = _STRONG | _WEAK | _WEAK_ACCENTED
_ACCENTED = set("áéíóú")
_PLAIN_VOWEL = {"á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u", "ü": "u"}
# Function words normally unstressed in a phrase (no ˈ mark).
_UNSTRESSED_WORDS = {
    "a", "al", "con", "de", "del", "e", "el", "en", "es", "la", "las",
    "le", "les", "lo", "los", "me", "mi", "nos", "o", "para", "por",
    "que", "se", "si", "su", "te", "tu", "u", "un", "una", "unos",
    "unas", "y",
}
_VOICED_NEXT = set("bdglmnrv")  # s -> z before these (incl. ll/y below)


def _nuclei(word: str) -> list[list[int]]:
    """Group vowel letter indices into syllable nuclei (diphthong-aware)."""
    nuclei: list[list[int]] = []
    i = 0
    while i < len(word):
        if word[i] not in _VOWELS:
            i += 1
            continue
        run = []
        while i < len(word) and word[i] in _VOWELS:
            run.append(i)
            i += 1
        # Split the vowel run into nuclei.
        j = 0
        while j < len(run):
            cur = word[run[j]]
            if cur in _WEAK_ACCENTED:  # hiatus: own nucleus
                nuclei.append([run[j]])
                j += 1
            elif cur in _STRONG:
                group = [run[j]]
                j += 1
                if j < len(run) and word[run[j]] in _WEAK:
                    group.append(run[j])  # falling diphthong
                    j += 1
                nuclei.append(group)
            else:  # weak vowel
                if j + 1 < len(run) and word[run[j + 1]] in _STRONG:
                    group = [run[j], run[j + 1]]  # rising diphthong
                    j += 2
                    if j < len(run) and word[run[j]] in _WEAK:
                        group.append(run[j])  # triphthong
                        j += 1
                    nuclei.append(group)
                elif j + 1 < len(run) and word[run[j + 1]] in _WEAK:
                    nuclei.append([run[j], run[j + 1]])  # iu / ui
                    j += 2
                else:
                    nuclei.append([run[j]])
                    j += 1
    return nuclei


def _main_vowel_index(word: str, nucleus: list[int]) -> int:
    """Index of the syllable's main (non-glide) vowel within a nucleus."""
    for idx in nucleus:
        if word[idx] in _STRONG or word[idx] in _WEAK_ACCENTED:
            return idx
    return nucleus[-1]  # iu/ui: stress/main on the second weak vowel


def _stressed_nucleus(word: str, nuclei: list[list[int]]) -> int | None:
    if not nuclei or word in _UNSTRESSED_WORDS:
        return None
    for pos, nucleus in enumerate(nuclei):
        if any(word[idx] in _ACCENTED for idx in nucleus):
            return pos
    if len(nuclei) == 1:
        return 0
    if word[-1] in _VOWELS or word[-1] in "ns":
        return len(nuclei) - 2  # llana
    return len(nuclei) - 1  # aguda


def _phonemize_word(word: str, prev_phoneme: str | None) -> str:
    """One lowercase Spanish word -> phonemes. ``prev_phoneme`` is the last
    phoneme of the previous word (None at a pause) for b/d/g allophones."""
    # Silent u in que/qui/gue/gui must not form a nucleus (quiero, guerra).
    masked = list(word)
    for idx in range(1, len(word) - 1):
        if word[idx] == "u" and word[idx - 1] in "qg" \
                and word[idx + 1] in "eiéí":
            masked[idx] = "#"
    nuclei = _nuclei("".join(masked))
    stressed = _stressed_nucleus(word, nuclei)
    main_of: dict[int, bool] = {}   # vowel index -> is main vowel
    glide_of: dict[int, str] = {}   # vowel index -> glide phoneme
    stressed_main: int | None = None
    for pos, nucleus in enumerate(nuclei):
        main = _main_vowel_index(word, nucleus)
        for idx in nucleus:
            main_of[idx] = idx == main
            if idx != main:
                glide_of[idx] = "j" if word[idx] in "ií" else "w"
        if pos == stressed:
            stressed_main = main

    out: list[str] = []

    def prev() -> str | None:
        return out[-1] if out else prev_phoneme

    i = 0
    while i < len(word):
        ch = word[i]
        nxt = word[i + 1] if i + 1 < len(word) else "\x00"
        nxt2 = word[i + 2] if i + 2 < len(word) else "\x00"
        if ch == "u" and nxt == "y" and i + 2 == len(word):
            out.append("wˈi" if i == stressed_main else "wi")  # muy
            i += 2
        elif ch in _VOWELS:
            if i in glide_of:
                out.append(glide_of[i])
            else:
                if i == stressed_main:
                    out.append("ˈ")
                out.append(_PLAIN_VOWEL.get(ch, ch))
            i += 1
        elif ch == "h":
            i += 1  # silent (ch handled under c)
        elif ch == "c" and nxt == "h":
            out.append("ʧ")
            i += 2
        elif ch == "l" and nxt == "l":
            out.append("ʝ")
            i += 2
        elif ch == "r" and nxt == "r":
            out.append("r")
            i += 2
        elif ch in "bv":
            out.append("b" if prev() is None or prev() in "mnɲ" else "β")
            i += 1
        elif ch == "d":
            out.append("d" if prev() is None or prev() in "nl" else "ð")
            i += 1
        elif ch == "g":
            hard = "ɡ" if prev() is None or prev() in "nŋ" else "ɣ"
            if nxt in "eiéí":
                out.append("x")
                i += 1
            elif nxt == "u" and nxt2 in "eiéí":
                out.append(hard)  # silent u: guerra, guiso
                i += 2
            elif nxt == "ü":
                out.append(hard + "w")  # pingüino
                i += 2
            else:
                out.append(hard)
                i += 1
        elif ch == "q":
            out.append("k")
            i += 2 if nxt == "u" and nxt2 in "eiéí" else 1
            if nxt == "u" and nxt2 not in "eiéí":
                out.append("w")  # quórum
                i += 1
        elif ch == "c":
            out.append("θ" if nxt in "eiéí" else "k")
            i += 1
        elif ch == "z":
            out.append("θ")
            i += 1
        elif ch == "j":
            out.append("x")
            i += 1
        elif ch == "x":
            out.append("s" if i == 0 else "ks")
            i += 1
        elif ch == "ñ":
            out.append("ɲ")
            i += 1
        elif ch == "y":
            if word == "y":
                out.append("i")
            elif nxt in _VOWELS:
                out.append("ʝ")
            elif prev() is not None and prev()[-1] in "aeiou":
                # coda glide: hoy, estoy, muy (u is glide_of, y -> j)
                if out and out[-1] == "w":
                    out.append("ˈi") if stressed_main is None else out.append("i")
                else:
                    out.append("j")
            else:
                out.append("i")
            i += 1
        elif ch == "r":
            out.append("r" if i == 0 or prev() in "nls" else "ɾ")
            i += 1
        elif ch == "n":
            if nxt and nxt in "bpmvf":
                out.append("m")
            elif nxt in "kgj" or (nxt == "c" and nxt2 not in "eiéí") \
                    or (nxt == "g" and nxt2 in "eiéí"):
                out.append("ŋ" if nxt != "g" or nxt2 not in "eiéí" else "n")
            else:
                out.append("n")
            i += 1
        elif ch == "s":
            voiced_next = nxt in _VOICED_NEXT or (
                nxt == "l" and nxt2 == "l") or (
                nxt == "y" and nxt2 in _VOWELS)
            out.append("z" if voiced_next else "s")
            i += 1
        elif ch in "fklmpst":
            out.append(ch)
            i += 1
        elif ch == "w":
            out.append("w")
            i += 1
        else:
            i += 1  # unknown letter: drop, never invent a phoneme
    return "".join(out)


def phonemize_spanish(text: str) -> str:
    """Spanish text -> Kokoro phoneme string (Castilian, stress-marked).

    Numbers/times are expanded to words first. Punctuation ``.,!?;:`` is
    kept for prosody; ``¿¡`` and quotes are dropped.
    """
    text = unicodedata.normalize("NFC", text).lower()
    text = _expand_numbers(text)
    tokens = re.findall(r"[a-záéíóúüñ]+|[.,!?;:]", text)
    parts: list[str] = []
    prev_phoneme: str | None = None
    for pos, token in enumerate(tokens):
        if token in ".,!?;:":
            if parts:
                parts[-1] += token
            prev_phoneme = None  # pause: next b/d/g is a stop
            continue
        phonemes = _phonemize_word(token, prev_phoneme)
        # Cross-word s-voicing: "las diez" -> laz ðjˈeθ
        if phonemes.endswith("s") and pos + 1 < len(tokens):
            following = tokens[pos + 1]
            if following and following[0] in _VOICED_NEXT:
                phonemes = phonemes[:-1] + "z"
        if phonemes:
            parts.append(phonemes)
            prev_phoneme = phonemes[-1]
    return " ".join(parts)


def _kokoro_tokens(phonemes: str) -> list[int]:
    return [KOKORO_VOCAB[c] for c in phonemes if c in KOKORO_VOCAB]


def _split_phonemes(phonemes: str, limit: int = 480) -> list[str]:
    if len(phonemes) <= limit:
        return [phonemes]
    chunks, current = [], ""
    for word in phonemes.split(" "):
        if current and len(current) + 1 + len(word) > limit:
            chunks.append(current)
            current = word
        else:
            current = f"{current} {word}".strip()
    if current:
        chunks.append(current)
    return chunks


class KokoroTTS:
    """Kokoro-82M via direct ONNX inference (Apache-2.0 model/voice).

    No ``kokoro-onnx``/``phonemizer``/espeak-ng dependency (GPL-3.0);
    see ``KOKORO_LICENSE_NOTE``. Spanish (``ef_dora``) only for now.
    """

    engine_name = "kokoro"
    license_note = KOKORO_LICENSE_NOTE

    def __init__(self, model_dir: Path | str | None = None,
                 model_path: Path | str | None = None,
                 voices_path: Path | str | None = None,
                 voice: str | None = None, speed: float = 1.0,
                 session_factory=None,
                 environ: Mapping[str, str] | None = None):
        env = os.environ if environ is None else environ
        self.model_dir = (Path(model_dir).expanduser() if model_dir
                          else default_kokoro_dir(env))
        if model_path:
            self.model_path = Path(model_path).expanduser()
        elif env.get("VA_KOKORO_MODEL"):
            self.model_path = Path(env["VA_KOKORO_MODEL"]).expanduser()
        else:
            self.model_path = next(
                (self.model_dir / name for name in _KOKORO_MODEL_CANDIDATES
                 if (self.model_dir / name).is_file()),
                self.model_dir / _KOKORO_MODEL_CANDIDATES[0])
        self.voices_path = (
            Path(voices_path).expanduser() if voices_path
            else Path(env["VA_KOKORO_VOICES"]).expanduser()
            if env.get("VA_KOKORO_VOICES")
            else self.model_dir / _KOKORO_VOICES_FILE)
        self.voice = voice or env.get("VA_KOKORO_VOICE") or "ef_dora"
        self.speed = speed
        self._session_factory = session_factory  # tests inject a fake session
        self._session = None
        self._style = None
        self._lock = threading.Lock()
        self.last_latency_ms: float | None = None
        self.last_first_chunk_ms: float | None = None

    # -- availability -----------------------------------------------------
    def available_languages(self) -> list[str]:
        return [lang for lang in KOKORO_VOICE_REGISTRY
                if self.is_available(lang)]

    def is_available(self, language: str = DEFAULT_LANGUAGE) -> bool:
        if language not in KOKORO_VOICE_REGISTRY:
            return False
        if not (self.model_path.is_file() and self.voices_path.is_file()):
            return False
        if self._session_factory is not None:
            return True
        return (importlib.util.find_spec("onnxruntime") is not None
                and importlib.util.find_spec("numpy") is not None)

    def unavailable_reason(self, language: str = DEFAULT_LANGUAGE) -> str:
        if language not in KOKORO_VOICE_REGISTRY:
            return (f"Kokoro provider has no clean G2P for {language!r} yet "
                    f"(only {sorted(KOKORO_VOICE_REGISTRY)})")
        missing = [str(p) for p in (self.model_path, self.voices_path)
                   if not p.is_file()]
        if missing:
            return (f"Kokoro model files missing: {missing} — download "
                    f"kokoro-v1.0.int8.onnx + voices-v1.0.bin from the "
                    f"kokoro-onnx model-files-v1.0 release into "
                    f"{self.model_dir} (or set VA_KOKORO_DIR)")
        return "onnxruntime/numpy not installed (pip install '.[tts]')"

    def _load(self):
        with self._lock:
            if self._session is None:
                if not self.is_available():
                    raise TTSUnavailableError(
                        f"Kokoro unavailable: {self.unavailable_reason()}")
                import numpy as np
                voices = np.load(str(self.voices_path))
                if self.voice not in voices.files:
                    raise TTSUnavailableError(
                        f"Kokoro voice {self.voice!r} not in "
                        f"{self.voices_path} (have {sorted(voices.files)})")
                self._style = voices[self.voice]
                if self._session_factory is not None:
                    self._session = self._session_factory(str(self.model_path))
                else:
                    import onnxruntime as rt
                    options = rt.SessionOptions()
                    options.graph_optimization_level = (
                        rt.GraphOptimizationLevel.ORT_ENABLE_ALL)
                    self._session = rt.InferenceSession(
                        str(self.model_path), sess_options=options,
                        providers=["CPUExecutionProvider"])
            return self._session, self._style

    def _synthesize_phonemes(self, phonemes: str) -> bytes:
        """One phoneme chunk (<=510) -> PCM16 bytes at 24 kHz."""
        import numpy as np
        session, style = self._load()
        tokens = _kokoro_tokens(phonemes)
        if not tokens:
            raise TTSUnavailableError(
                f"Kokoro: no in-vocabulary phonemes in {phonemes!r}")
        input_names = {i.name for i in session.get_inputs()}
        token_input = "input_ids" if "input_ids" in input_names else "tokens"
        row = style[min(len(tokens), len(style)) - 1]
        audio = session.run(None, {
            token_input: np.array([[0, *tokens, 0]], dtype=np.int64),
            "style": np.asarray(row, dtype=np.float32).reshape(1, -1),
            "speed": np.array([self.speed], dtype=np.float32),
        })[0]
        samples = np.asarray(audio, dtype=np.float32).ravel()
        if samples.size == 0:
            raise TTSUnavailableError("Kokoro produced no audio")
        pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype(np.int16)
        return pcm.tobytes()

    # -- streaming (spec §5.2) ---------------------------------------------
    def stream(self, text: str, language: str = DEFAULT_LANGUAGE,
               cancel: threading.Event | None = None) -> Iterator[AudioChunkPCM]:
        if not text.strip():
            raise ValueError("Cannot synthesize empty text")
        if language not in KOKORO_VOICE_REGISTRY:
            raise TTSUnavailableError(
                f"Kokoro unavailable: {self.unavailable_reason(language)}")
        start = time.perf_counter()
        first = True
        for sentence in split_sentences(text):
            if cancel is not None and cancel.is_set():
                return
            for phonemes in _split_phonemes(phonemize_spanish(sentence)):
                if cancel is not None and cancel.is_set():
                    return
                pcm = self._synthesize_phonemes(phonemes)
                latency = (time.perf_counter() - start) * 1000.0
                if first:
                    self.last_first_chunk_ms = latency
                    first = False
                yield AudioChunkPCM(pcm16=pcm, sample_rate=KOKORO_SAMPLE_RATE,
                                    latency_ms=latency)
        self.last_latency_ms = (time.perf_counter() - start) * 1000.0

    # -- file synthesis (interfaces.TTSEngine) ------------------------------
    def synthesize_with_result(self, text: str, out_path: str | Path,
                               language: str = DEFAULT_LANGUAGE) -> TTSResult:
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        start = time.perf_counter()
        chunks = list(self.stream(text, language=language))
        if not chunks:
            raise TTSUnavailableError("Kokoro produced no audio chunks")
        _write_wav_pcm16(out, chunks)
        latency = (time.perf_counter() - start) * 1000.0
        self.last_latency_ms = latency
        duration, sr = _wav_duration_s(out)
        if duration <= 0:
            raise TTSUnavailableError(f"Kokoro wrote empty WAV: {out}")
        return TTSResult(path=out, latency_ms=latency,
                         first_chunk_ms=self.last_first_chunk_ms,
                         engine=self.engine_name, voice=self.voice,
                         language=language, duration_s=duration, sample_rate=sr)

    def synthesize(self, text: str, out_path: str | Path,
                   language: str = DEFAULT_LANGUAGE) -> Path:
        return self.synthesize_with_result(text, out_path, language).path


# ===========================================================================
# Piper provider — OPTIONAL fallback, GPL-3.0 (see PIPER_LICENSE_WARNING)
# ===========================================================================

# language -> (voice model stem, speaker_id or None)
VOICE_REGISTRY: dict[str, tuple[str, int | None]] = {
    "es": ("es_ES-sharvard-medium", 1),  # Spain Spanish, female speaker "F"
    "en": ("en_US-lessac-low", None),
    "fr": ("fr_FR-siwis-medium", None),
}


def default_voices_dir() -> Path:
    env = os.environ.get("VA_PIPER_VOICES_DIR")
    if env:
        return Path(env).expanduser()
    return Path.home() / "workspace" / "tools" / "piper-voices"


class PiperTTS:
    """Piper engine (GPL-3.0, optional fallback) with per-language voices.

    Kept working so the existing Spanish female voice remains available;
    not the default and not cleared for commercial bundling — see
    ``PIPER_LICENSE_WARNING``.
    """

    engine_name = "piper"
    license_warning = PIPER_LICENSE_WARNING

    def __init__(self, voices_dir: Path | str | None = None,
                 registry: dict[str, tuple[str, int | None]] | None = None):
        self.voices_dir = Path(voices_dir) if voices_dir else default_voices_dir()
        self.registry = dict(registry or VOICE_REGISTRY)
        self._voices: dict[str, object] = {}
        self._lock = threading.Lock()
        self.last_latency_ms: float | None = None
        self.last_first_chunk_ms: float | None = None
        # Repeated short phrases (greeting, filler, no-source refusal) are
        # synthesized once and replayed from memory: first audio ~0 ms.
        # Bounded; only short texts qualify so unique answers never evict
        # the phrases that actually repeat.
        self._phrase_cache: dict[tuple[str, str], list[AudioChunkPCM]] = {}
        self._phrase_cache_max = 32
        self._phrase_cache_max_chars = 160

    # -- availability -----------------------------------------------------
    def voice_path(self, language: str) -> Path:
        stem, _ = self.registry[language]
        return self.voices_dir / f"{stem}.onnx"

    def available_languages(self) -> list[str]:
        return [lang for lang in self.registry if self.voice_path(lang).is_file()]

    def is_available(self, language: str = DEFAULT_LANGUAGE) -> bool:
        try:
            import piper_tts  # noqa: F401
        except ImportError:
            try:
                import piper  # noqa: F401
            except ImportError:
                return False
        return language in self.registry and self.voice_path(language).is_file()

    def _load_voice(self, language: str):
        with self._lock:
            if language not in self._voices:
                if language not in self.registry:
                    raise TTSUnavailableError(
                        f"No Piper voice registered for language {language!r}; "
                        f"registered: {sorted(self.registry)}")
                path = self.voice_path(language)
                if not path.is_file():
                    raise TTSUnavailableError(
                        f"Piper voice model missing: {path} "
                        f"(download {self.registry[language][0]}.onnx + .onnx.json "
                        f"from huggingface.co/rhasspy/piper-voices into {self.voices_dir})")
                try:
                    from piper_tts import PiperVoice
                except ImportError:
                    try:
                        from piper import PiperVoice  # older package name
                    except ImportError as exc:
                        raise TTSUnavailableError(
                            "piper-tts is not installed (optional GPL "
                            "fallback: pip install '.[tts-piper]')") from exc
                self._voices[language] = PiperVoice.load(str(path))
            return self._voices[language]

    def _syn_config(self, language: str):
        _, speaker_id = self.registry[language]
        try:
            from piper_tts import SynthesisConfig
        except ImportError:
            from piper import SynthesisConfig
        return SynthesisConfig(speaker_id=speaker_id)

    # -- streaming (spec §5.2) ---------------------------------------------
    def stream(self, text: str, language: str = DEFAULT_LANGUAGE,
               cancel: threading.Event | None = None) -> Iterator[AudioChunkPCM]:
        """Yield PCM16 chunks sentence-by-sentence; stop early if cancelled.

        Barge-in contract: the player stops iterating (or sets ``cancel``)
        and discards buffered audio; synthesis of further sentences never
        starts, so interruption latency is bounded by one sentence chunk.
        """
        if not text.strip():
            raise ValueError("Cannot synthesize empty text")
        start = time.perf_counter()
        cache_key = (language, text.strip())
        cacheable = len(cache_key[1]) <= self._phrase_cache_max_chars
        with self._lock:
            cached = self._phrase_cache.get(cache_key) if cacheable else None
        if cached is not None:
            self.last_first_chunk_ms = (time.perf_counter() - start) * 1000.0
            for chunk in cached:
                if cancel is not None and cancel.is_set():
                    return
                yield AudioChunkPCM(
                    pcm16=chunk.pcm16, sample_rate=chunk.sample_rate,
                    latency_ms=(time.perf_counter() - start) * 1000.0)
            self.last_latency_ms = (time.perf_counter() - start) * 1000.0
            return
        voice = self._load_voice(language)
        config = self._syn_config(language)
        first = True
        produced: list[AudioChunkPCM] = []
        for sentence in split_for_streaming(text):
            if cancel is not None and cancel.is_set():
                return
            for chunk in voice.synthesize(sentence, syn_config=config):
                latency = (time.perf_counter() - start) * 1000.0
                if first:
                    self.last_first_chunk_ms = latency
                    first = False
                audio = AudioChunkPCM(pcm16=chunk.audio_int16_bytes,
                                      sample_rate=chunk.sample_rate,
                                      latency_ms=latency)
                produced.append(audio)
                yield audio
        self.last_latency_ms = (time.perf_counter() - start) * 1000.0
        if cacheable and produced:
            with self._lock:
                if len(self._phrase_cache) >= self._phrase_cache_max:
                    self._phrase_cache.pop(next(iter(self._phrase_cache)))
                self._phrase_cache[cache_key] = produced

    def warm_up(self, language: str = DEFAULT_LANGUAGE) -> float:
        """Load the voice + prime the phrase cache; returns elapsed ms.

        Voice load + first synthesis belong at startup, not on the first
        caller. Also pre-synthesizes the standard filler so a slow answer
        can be covered instantly (see pipeline.py).
        """
        start = time.perf_counter()
        self._load_voice(language)
        filler = {"es": "Un momento, por favor.",
                  "en": "One moment, please.",
                  "fr": "Un instant, s'il vous plaît."}.get(language)
        if filler:
            list(self.stream(filler, language=language))
        return (time.perf_counter() - start) * 1000.0

    # -- file synthesis (interfaces.TTSEngine) ------------------------------
    def synthesize_with_result(self, text: str, out_path: str | Path,
                               language: str = DEFAULT_LANGUAGE) -> TTSResult:
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        start = time.perf_counter()
        chunks = list(self.stream(text, language=language))
        if not chunks:
            raise TTSUnavailableError("Piper produced no audio chunks")
        _write_wav_pcm16(out, chunks)
        latency = (time.perf_counter() - start) * 1000.0
        self.last_latency_ms = latency
        duration, sr = _wav_duration_s(out)
        if duration <= 0:
            raise TTSUnavailableError(f"Piper wrote empty WAV: {out}")
        return TTSResult(path=out, latency_ms=latency,
                         first_chunk_ms=self.last_first_chunk_ms,
                         engine=self.engine_name,
                         voice=self.registry[language][0],
                         language=language, duration_s=duration, sample_rate=sr)

    def synthesize(self, text: str, out_path: str | Path,
                   language: str = DEFAULT_LANGUAGE) -> Path:
        return self.synthesize_with_result(text, out_path, language).path


class EspeakTTS:
    """Fallback only if the espeak-ng binary is actually present (GPL-3.0)."""

    engine_name = "espeak-ng"
    license_warning = ESPEAK_LICENSE_WARNING
    _VOICES = {"es": "es", "en": "en-us", "fr": "fr"}

    def __init__(self, binary: str | None = None):
        self.binary = binary or shutil.which("espeak-ng") or shutil.which("espeak")
        self.last_latency_ms: float | None = None

    def is_available(self, language: str = DEFAULT_LANGUAGE) -> bool:
        return bool(self.binary) and language in self._VOICES

    def synthesize_with_result(self, text: str, out_path: str | Path,
                               language: str = DEFAULT_LANGUAGE) -> TTSResult:
        if not self.is_available(language):
            raise TTSUnavailableError(
                "espeak-ng binary not found; no TTS fallback available")
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        start = time.perf_counter()
        subprocess.run([self.binary, "-v", self._VOICES[language],
                        "-w", str(out), text], check=True,
                       capture_output=True, text=True, timeout=60)
        latency = (time.perf_counter() - start) * 1000.0
        self.last_latency_ms = latency
        duration, sr = _wav_duration_s(out)
        return TTSResult(path=out, latency_ms=latency, first_chunk_ms=latency,
                         engine=self.engine_name, voice=self._VOICES[language],
                         language=language, duration_s=duration, sample_rate=sr)

    def synthesize(self, text: str, out_path: str | Path,
                   language: str = DEFAULT_LANGUAGE) -> Path:
        return self.synthesize_with_result(text, out_path, language).path


class UnavailableTTS:
    """Explicit failure — never a fake/tone/silence WAV."""

    engine_name = "unavailable"

    def __init__(self, reason: str):
        self.reason = reason
        self.last_latency_ms: float | None = None

    def is_available(self, language: str = DEFAULT_LANGUAGE) -> bool:
        return False

    def synthesize(self, text: str, out_path: str | Path,
                   language: str = DEFAULT_LANGUAGE) -> Path:
        raise TTSUnavailableError(f"TTS unavailable: {self.reason}")

    synthesize_with_result = synthesize


# ===========================================================================
# Provider selection
# ===========================================================================

def resolve_provider(provider: str | None = None,
                     environ: Mapping[str, str] | None = None) -> str:
    """Explicit arg > ``VA_TTS_PROVIDER`` env > ``auto``. Unknown = error."""
    env = os.environ if environ is None else environ
    chosen = (provider or env.get("VA_TTS_PROVIDER") or "auto").strip().lower()
    if chosen not in TTS_PROVIDERS:
        raise ValueError(
            f"Unknown TTS provider {chosen!r}; expected one of {TTS_PROVIDERS}")
    return chosen


def create_tts(voices_dir: Path | str | None = None,
               language: str = DEFAULT_LANGUAGE,
               provider: str | None = None,
               kokoro_dir: Path | str | None = None,
               environ: Mapping[str, str] | None = None):
    """Best real engine available under the selected provider policy.

    ``auto``: Kokoro (Apache-2.0) -> Piper (GPL, logged warning) ->
    espeak-ng (GPL) -> explicit unavailable. An explicit provider never
    falls back to a different-licence engine silently.

    Legacy callers passing ``voices_dir`` (the Piper voices directory)
    keep the legacy Piper-first order in ``auto`` mode, since explicitly
    configuring a Piper directory is an explicit Piper choice; set
    ``VA_TTS_PROVIDER``/``provider=`` to override.
    """
    chosen = resolve_provider(provider, environ)
    kokoro = KokoroTTS(model_dir=kokoro_dir, environ=environ)
    piper = PiperTTS(voices_dir=voices_dir)
    espeak = EspeakTTS()
    engines = {"kokoro": kokoro, "piper": piper, "espeak": espeak}

    if chosen != "auto":
        engine = engines[chosen]
        if engine.is_available(language):
            if chosen == "piper":
                log.warning(PIPER_LICENSE_WARNING)
            elif chosen == "espeak":
                log.warning(ESPEAK_LICENSE_WARNING)
            return engine
        reason = (kokoro.unavailable_reason(language) if chosen == "kokoro"
                  else f"{chosen} not available for {language!r}")
        return UnavailableTTS(f"provider {chosen!r} selected but {reason}")

    order = [piper, kokoro, espeak] if voices_dir is not None \
        else [kokoro, piper, espeak]
    for engine in order:
        if engine.is_available(language):
            if engine is piper:
                log.warning("Kokoro unavailable (%s); falling back to Piper. %s",
                            kokoro.unavailable_reason(language),
                            PIPER_LICENSE_WARNING)
            elif engine is espeak:
                log.warning(ESPEAK_LICENSE_WARNING)
            return engine
    return UnavailableTTS(
        f"no TTS provider available for {language!r}: "
        f"{kokoro.unavailable_reason(language)}; "
        f"piper-tts/voice not available under {piper.voices_dir}; "
        f"no espeak-ng binary on PATH")
