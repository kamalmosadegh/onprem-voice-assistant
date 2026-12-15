"""Latency lane tests: dead-Ollama breaker, STT defaults/pinning/partials,
TTS clause streaming + phrase cache, pipeline TTFA/filler/streaming.

Fake-engine tests are deterministic and need no models. Real-engine tests
skip cleanly when the whisper base model / Piper voice are not cached --
nothing is faked, and no test downloads anything.
"""

import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from voice_assistant import llm as llm_module
from voice_assistant.config import Settings
from voice_assistant.llm import (
    DEFAULT_BASE_URL, LLMClient, LLMUnavailableError, _parse_sse_delta,
    answer_with_fallback, reset_probe_cache,
)
from voice_assistant.pipeline import VoicePipeline, sentences_from_deltas
from voice_assistant.stt import (
    FasterWhisperSTT, PartialTranscriber, default_model_dir,
    pcm16_to_float32_16k,
)
from voice_assistant.tts import PiperTTS, split_for_streaming
from voice_assistant.vad import Endpointer, EnergyVAD


@pytest.fixture(autouse=True)
def _clean_probe_cache():
    reset_probe_cache()
    yield
    reset_probe_cache()


# ---------------- dead-Ollama probe / circuit breaker ----------------

def test_default_base_url_avoids_localhost_resolution():
    # Measured: dead probe via "localhost" ~138-200 ms/turn vs ~0.2 ms
    # via 127.0.0.1 on the shared VM.
    assert "127.0.0.1" in DEFAULT_BASE_URL
    assert "localhost" not in DEFAULT_BASE_URL


def test_dead_endpoint_probed_once_per_ttl_across_clients(monkeypatch):
    calls = []

    def failing_request(self, method, path, payload=None):
        # Bypass the real transport but keep the gate/record logic: emulate
        # by calling the gate exactly as _request does.
        self._gate_or_raise()
        calls.append((method, path))
        llm_module._probe_record(self.config.base_url, False)
        raise LLMUnavailableError("connection refused")

    monkeypatch.setattr(LLMClient, "_request", failing_request)
    chunks = [{"text": "El sábado abre de 9:00 a 14:00.",
               "source": "horarios.md", "id": "c1", "score": 0.9}]
    # Three turns, each constructing a FRESH client (dashboard pattern):
    # only the first may touch the network.
    for _ in range(3):
        result = answer_with_fallback("¿horario sábado?", chunks, lang="es")
        assert result.mode == "extractive-fallback"
    assert len(calls) == 1


def test_breaker_reprobes_after_ttl_and_recovers(monkeypatch):
    attempts = {"n": 0}

    def flaky_request(self, method, path, payload=None):
        self._gate_or_raise()
        attempts["n"] += 1
        if attempts["n"] == 1:
            llm_module._probe_record(self.config.base_url, False)
            raise LLMUnavailableError("down")
        llm_module._probe_record(self.config.base_url, True)
        return {"data": []}

    monkeypatch.setattr(LLMClient, "_request", flaky_request)
    client = LLMClient(base_url="http://127.0.0.1:9/v1", probe_ttl_s=0.05)
    assert client.health_check() is False
    assert client.health_check() is False  # cached, no new attempt
    assert attempts["n"] == 1
    time.sleep(0.07)
    assert client.health_check() is True   # half-open probe after TTL
    assert attempts["n"] == 2
    assert client.health_check() is True   # healthy verdict cached briefly
    assert attempts["n"] == 2


def test_breaker_disabled_with_zero_ttl(monkeypatch):
    attempts = {"n": 0}

    def failing_request(self, method, path, payload=None):
        self._gate_or_raise()
        attempts["n"] += 1
        llm_module._probe_record(self.config.base_url, False)
        raise LLMUnavailableError("down")

    monkeypatch.setattr(LLMClient, "_request", failing_request)
    client = LLMClient(base_url="http://127.0.0.1:9/v1", probe_ttl_s=0)
    assert client.health_check() is False
    assert client.health_check() is False
    assert attempts["n"] == 2  # every call really probes


def test_real_dead_endpoint_fails_fast_after_first_probe():
    client = LLMClient(base_url="http://127.0.0.1:9/v1", timeout=2)
    assert client.health_check() is False
    start = time.perf_counter()
    for _ in range(5):
        # Fresh clients, like the dashboard builds per turn.
        assert LLMClient(base_url="http://127.0.0.1:9/v1").health_check() is False
    elapsed_ms = (time.perf_counter() - start) * 1000
    assert elapsed_ms < 50  # cached: no connect attempts at all


def test_parse_sse_delta():
    assert _parse_sse_delta('data: {"choices":[{"delta":{"content":"Hola"}}]}') == "Hola"
    assert _parse_sse_delta("data: [DONE]") == ""
    assert _parse_sse_delta(": keepalive") == ""
    assert _parse_sse_delta("data: not-json") == ""
    assert _parse_sse_delta("") == ""


# ---------------- STT defaults, pinning, PCM, partials ----------------

def test_stt_defaults_are_latency_tuned(monkeypatch):
    monkeypatch.delenv("VA_STT_MODEL", raising=False)
    monkeypatch.delenv("VA_STT_LANGUAGE", raising=False)
    stt = FasterWhisperSTT()
    assert stt.model_size == "base"      # small ~3x slower on CPU (stt.py)
    assert stt.language == "es"          # pinned: detection is expensive
    assert stt._resolve_language(None) == "es"
    assert stt._resolve_language("auto") is None
    assert stt._resolve_language("fr") == "fr"
    settings = Settings.from_env({})
    assert settings.stt_model == "base"
    assert settings.stt_language == "es"
    assert settings.llm_probe_ttl_s == 15.0


def test_pcm16_resample_to_16k():
    import numpy as np
    pcm_8k = (np.sin(np.linspace(0, 20, 8000)) * 16000).astype("<i2").tobytes()
    out = pcm16_to_float32_16k(pcm_8k, sample_rate=8000)
    assert out.dtype == np.float32
    assert abs(len(out) - 16000) <= 1
    assert float(abs(out).max()) <= 1.0
    same = pcm16_to_float32_16k(pcm_8k, sample_rate=16000)
    assert len(same) == 8000


class _FakeSTT:
    """Records decodes; returns text proportional to buffer length."""

    def __init__(self):
        self.calls = []

    def transcribe_pcm16(self, pcm16, sample_rate=16000, language=None):
        self.calls.append(len(pcm16))
        return SimpleNamespace(
            transcript=SimpleNamespace(text=f"[{len(pcm16)} bytes]"),
            latency_ms=1.0)


def test_partial_transcriber_decodes_during_speech_and_final_is_full():
    fake = _FakeSTT()
    partial = PartialTranscriber(fake, sample_rate=16000, min_new_ms=500)
    frame = b"\x00\x00" * 480  # 30 ms
    for _ in range(10):        # 300 ms: below threshold, no decode yet
        partial.feed(frame)
    assert fake.calls == []
    for _ in range(30):        # now 1.2 s total: partial decode fires
        partial.feed(frame)
    deadline = time.monotonic() + 2
    while partial.partial_count == 0 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert partial.partial_count >= 1
    assert partial.latest_partial.startswith("[")
    result = partial.final()
    assert result.transcript.text == f"[{40 * len(frame)} bytes]"


# ---------------- TTS clause streaming + phrase cache ----------------

def test_split_for_streaming_caps_first_chunk_and_preserves_words():
    long_first = ("El sábado la clínica abre de nueve a dos solo con cita "
                  "previa, y el domingo permanece cerrada todo el día, "
                  "incluidos los días festivos del calendario oficial. "
                  "El lunes abre a las ocho.")
    chunks = split_for_streaming(long_first)
    assert len(chunks) >= 3
    assert len(chunks[0]) <= 90
    assert " ".join(chunks).split() == long_first.split()
    assert split_for_streaming("Hola. Buenos días.") == ["Hola.", "Buenos días."]


class _FakeChunk:
    def __init__(self, text):
        self.audio_int16_bytes = text.encode()
        self.sample_rate = 22050


class _FakeVoice:
    def __init__(self):
        self.synthesized = []

    def synthesize(self, sentence, syn_config=None):
        self.synthesized.append(sentence)
        yield _FakeChunk(sentence)


def test_tts_phrase_cache_replays_without_resynthesis(monkeypatch):
    tts = PiperTTS(voices_dir="/nonexistent")
    voice = _FakeVoice()
    monkeypatch.setattr(tts, "_load_voice", lambda language: voice)
    monkeypatch.setattr(tts, "_syn_config", lambda language: None)
    first = list(tts.stream("Un momento, por favor.", language="es"))
    second = list(tts.stream("Un momento, por favor.", language="es"))
    assert [c.pcm16 for c in first] == [c.pcm16 for c in second]
    assert voice.synthesized == ["Un momento, por favor."]  # synthesized once
    assert tts.last_first_chunk_ms is not None and tts.last_first_chunk_ms < 50
    # Long unique answers are never cached.
    long_text = "Respuesta única. " * 20
    list(tts.stream(long_text, language="es"))
    count = len(voice.synthesized)
    list(tts.stream(long_text, language="es"))
    assert len(voice.synthesized) > count


def test_endpointer_default_silence_is_500ms():
    assert Endpointer(vad=EnergyVAD()).silence_ms == 500


# ---------------- pipeline parallelism / TTFA / filler ----------------

class _PipeSTT:
    def transcribe(self, audio_path, language=None):
        return SimpleNamespace(text="¿Cuál es el horario el sábado?")

    def warm_up(self):
        return 1.0


class _PipeTTS:
    def __init__(self, chunk_delay=0.0):
        self.chunk_delay = chunk_delay
        self.spoken = []

    def stream(self, text, language="es", cancel=None):
        self.spoken.append(text)
        if self.chunk_delay:
            time.sleep(self.chunk_delay)
        yield SimpleNamespace(pcm16=text.encode(), sample_rate=22050,
                              latency_ms=0.0)

    def warm_up(self, language="es"):
        return 1.0


def test_pipeline_first_audio_after_first_sentence_not_full_answer():
    def slow_stream(question, lang):
        yield "El sábado abre de nueve a dos. "
        time.sleep(0.6)  # model still generating the rest
        yield "El domingo cierra."

    pipe = VoicePipeline(_PipeSTT(), _PipeTTS(),
                         answer_stream_fn=slow_stream, filler_delay_ms=None)
    turn = pipe.run_turn(audio_path="q.wav", language="es")
    start = time.perf_counter()
    chunks = iter(turn)
    first = next(chunks)
    ttfa = time.perf_counter() - start
    assert b"s\xc3\xa1bado" in first.pcm16 or "sábado".encode() in first.pcm16
    assert ttfa < 0.4  # did not wait for the full streamed answer
    rest = list(chunks)
    assert len(rest) == 1
    assert turn.timing.first_answer_audio_ms is not None
    assert turn.timing.total_ms > turn.timing.first_answer_audio_ms
    assert "domingo" in turn.answer_text


def test_pipeline_filler_covers_slow_answer_and_is_labelled():
    def slow_answer(question, lang):
        time.sleep(0.5)
        return SimpleNamespace(text="El sábado abre de nueve a dos.",
                               mode="llm")

    tts = _PipeTTS()
    pipe = VoicePipeline(_PipeSTT(), tts, answer_fn=slow_answer,
                         filler_delay_ms=100)
    turn = pipe.run_turn(audio_path="q.wav", language="es")
    chunks = list(turn)
    assert tts.spoken[0] == "Un momento, por favor."
    assert len(chunks) == 2
    assert turn.timing.filler_used is True
    # Filler must not disguise the slow answer in the §5.1 number.
    assert turn.timing.first_audio_ms < turn.timing.first_answer_audio_ms
    assert turn.timing.first_answer_audio_ms >= 400


def test_pipeline_no_filler_on_instant_extractive_path():
    pipe = VoicePipeline(
        _PipeSTT(), _PipeTTS(),
        answer_fn=lambda q, lang: SimpleNamespace(
            text="El sábado abre de nueve a dos. [1]",
            mode="extractive-fallback"),
        filler_delay_ms=900)
    turn = pipe.run_turn(audio_path="q.wav", language="es")
    assert list(turn)
    assert turn.timing.filler_used is False
    assert turn.answer_mode == "extractive-fallback"
    assert turn.timing.stt_ms is not None


def test_pipeline_warm_up_runs_stages():
    pipe = VoicePipeline(_PipeSTT(), _PipeTTS(),
                         answer_fn=lambda q, lang: "Hola.")
    results = pipe.warm_up()
    assert set(results) == {"stt", "tts"}


def test_sentences_from_deltas():
    deltas = iter(["El sábado ", "abre a las 9:00. ", "El domingo ", "cierra."])
    assert list(sentences_from_deltas(deltas)) == [
        "El sábado abre a las 9:00.", "El domingo cierra."]


# ---------------- real engines (skip without cached models) ----------------

def _whisper_cached(model: str) -> bool:
    root = default_model_dir()
    return root.is_dir() and any(model in p.name for p in root.rglob("*"))


@pytest.mark.skipif(not _whisper_cached("base"),
                    reason="faster-whisper base model not cached")
def test_real_base_stt_spanish_question():
    wav = Path(__file__).parent.parent / "data" / "audio" / "demo_es.wav"
    if not wav.is_file():
        pytest.skip("demo_es.wav missing")
    stt = FasterWhisperSTT()  # defaults: base, pinned es
    stt.warm_up()
    result = stt.transcribe_with_result(wav)
    text = result.transcript.text.lower()
    assert "hola" in text and "gracias" in text
    assert result.language == "es"
    assert result.latency_ms > 0


@pytest.mark.skipif(not PiperTTS().is_available("es"),
                    reason="Piper es_ES voice not downloaded")
def test_real_tts_warm_up_primes_filler_cache():
    tts = PiperTTS()
    tts.warm_up("es")
    start = time.perf_counter()
    chunks = list(tts.stream("Un momento, por favor.", language="es"))
    elapsed_ms = (time.perf_counter() - start) * 1000
    assert chunks and chunks[0].pcm16
    assert elapsed_ms < 100  # replayed from cache, not re-synthesized
