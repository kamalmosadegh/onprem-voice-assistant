"""Speech component tests: STT (§2.1), TTS (§2.3/§3/§4), VAD (§2.4/§5).

Fallback tests pass with no models installed. Engine tests skip cleanly
when Piper voices / whisper model cache are absent — nothing is faked.
"""

import array
import math
import os
import wave
from pathlib import Path

import pytest

from voice_assistant.stt import (
    FasterWhisperSTT, STTUnavailableError, UnavailableSTT, create_stt,
    default_model_dir,
)
from voice_assistant.tts import (
    PiperTTS, TTSUnavailableError, UnavailableTTS, create_tts, split_sentences,
)
from voice_assistant.vad import (
    BargeInDetector, Endpointer, EnergyVAD, SileroVAD, create_vad,
)

SR = 16000
FRAME = SR * 30 // 1000 * 2  # 30 ms PCM16 frame bytes


def silence_frame() -> bytes:
    return b"\x00\x00" * (FRAME // 2)


def tone_frame(freq: float = 220.0, amp: float = 0.5) -> bytes:
    samples = array.array("h", [
        int(amp * 32767 * math.sin(2 * math.pi * freq * i / SR))
        for i in range(FRAME // 2)])
    return samples.tobytes()


def read_wav_pcm16_16k(path: Path) -> bytes:
    """Read a mono PCM16 WAV, naive linear resample to 16 kHz."""
    with wave.open(str(path), "rb") as w:
        sr, n = w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    samples = array.array("h")
    samples.frombytes(raw)
    if sr == SR:
        return raw
    ratio = sr / SR
    out = array.array("h", [
        samples[min(int(i * ratio), len(samples) - 1)]
        for i in range(int(len(samples) / ratio))])
    return out.tobytes()


# ---------------- fallback paths (no models needed) ----------------

def test_unavailable_tts_raises_never_fakes(tmp_path):
    tts = UnavailableTTS("test")
    out = tmp_path / "x.wav"
    with pytest.raises(TTSUnavailableError):
        tts.synthesize("Hola.", out)
    assert not out.exists()  # no fake tone/silence file


def test_unavailable_stt_raises_never_fakes(tmp_path):
    wav = tmp_path / "x.wav"
    wav.write_bytes(b"RIFF")
    with pytest.raises(STTUnavailableError):
        UnavailableSTT("test").transcribe(wav)


def test_create_tts_missing_voice_dir_is_explicit(tmp_path):
    tts = create_tts(voices_dir=tmp_path)  # empty dir, no espeak assumed
    if isinstance(tts, UnavailableTTS):
        with pytest.raises(TTSUnavailableError):
            tts.synthesize("Hola.", tmp_path / "x.wav")
    else:  # espeak-ng present on this machine: real engine, must produce audio
        assert tts.synthesize("Hola.", tmp_path / "x.wav").is_file()


def test_split_sentences_for_streaming():
    assert split_sentences("Hola. ¿Cómo está? Muy bien.") == [
        "Hola.", "¿Cómo está?", "Muy bien."]


# ---------------- VAD / endpointing / barge-in ----------------

def test_energy_vad_silence_vs_speech_like():
    vad = EnergyVAD()
    assert not any(vad.is_speech(silence_frame()) for _ in range(10))
    vad.reset()
    assert any(vad.is_speech(tone_frame()) for _ in range(5))
    assert vad.last_latency_ms is not None and vad.last_latency_ms < 30


def test_energy_vad_segments():
    pcm = silence_frame() * 10 + tone_frame() * 20 + silence_frame() * 20
    segs = EnergyVAD().segments(pcm)
    assert len(segs) == 1
    start, end = segs[0]
    assert 0.2 <= start <= 0.4 and end > start + 0.3


def test_endpointer_speech_start_and_end():
    ep = Endpointer(vad=EnergyVAD(), silence_ms=300, min_speech_ms=90)
    events = [ep.process_frame(silence_frame()) for _ in range(5)]
    events += [ep.process_frame(tone_frame()) for _ in range(20)]
    events += [ep.process_frame(silence_frame()) for _ in range(30)]
    events = [e for e in events if e]
    assert events == ["speech_start", "speech_end"]


def test_barge_in_fires_once_on_sustained_speech():
    fired = []
    det = BargeInDetector(on_barge_in=lambda: fired.append(True),
                          vad=EnergyVAD(), min_speech_ms=180)
    for _ in range(5):
        assert det.process_frame(silence_frame()) is False
    results = [det.process_frame(tone_frame()) for _ in range(30)]
    assert results.count(True) == 1 and fired == [True]


def test_silero_vad_if_available():
    if not SileroVAD.is_available():
        pytest.skip("pysilero-vad not installed; energy VAD is the fallback")
    vad = create_vad()
    assert vad.engine_name == "silero"
    assert not any(vad.is_speech(silence_frame()) for _ in range(10))


# ---------------- Piper TTS (skips without voices) ----------------

piper = PiperTTS()
needs_es = pytest.mark.skipif(not piper.is_available("es"),
                              reason="Piper es_ES voice not downloaded")
needs_en = pytest.mark.skipif(not piper.is_available("en"),
                              reason="Piper en_US voice not downloaded")
needs_fr = pytest.mark.skipif(not piper.is_available("fr"),
                              reason="Piper fr_FR voice not downloaded")


@needs_en
def test_piper_english_hello_test(tmp_path):
    result = piper.synthesize_with_result(
        "Hello, this is a test.", tmp_path / "hello.wav", language="en")
    assert result.path.is_file() and result.duration_s > 0
    assert result.latency_ms > 0 and result.first_chunk_ms is not None
    assert result.engine == "piper"


@needs_es
def test_piper_spanish_female_demo(tmp_path):
    result = piper.synthesize_with_result(
        "Hola, buenos días. Gracias por llamar. "
        "¿En qué puedo ayudarle hoy?",
        tmp_path / "demo_es.wav", language="es")
    assert result.voice == "es_ES-sharvard-medium"
    assert result.duration_s > 1.0
    # first-audio stage must fit the 1-1.5 s end-of-speech budget (§5.1)
    assert result.first_chunk_ms < 1500


@needs_fr
def test_piper_french(tmp_path):
    result = piper.synthesize_with_result(
        "Bonjour, comment puis-je vous aider ?",
        tmp_path / "demo_fr.wav", language="fr")
    assert result.duration_s > 0


@needs_es
def test_piper_streaming_and_cancel():
    import threading
    chunks = list(piper.stream("Hola. Buenos días. Hasta luego.", language="es"))
    assert len(chunks) >= 3  # sentence-by-sentence streaming
    assert chunks[0].latency_ms < 1500
    cancel = threading.Event()
    cancel.set()
    assert list(piper.stream("Hola. Buenos días.", language="es",
                             cancel=cancel)) == []


@needs_es
def test_silero_detects_real_spanish_speech(tmp_path):
    if not SileroVAD.is_available():
        pytest.skip("pysilero-vad not installed")
    wav = piper.synthesize("Hola, buenos días, gracias por llamar.",
                           tmp_path / "es.wav", language="es")
    pcm = read_wav_pcm16_16k(wav)
    vad = SileroVAD()
    speech_frames = sum(
        vad.is_speech(pcm[i:i + FRAME])
        for i in range(0, len(pcm) - FRAME, FRAME))
    assert speech_frames > 10  # real speech, not silence


# ---------------- faster-whisper STT round-trip ----------------

def _whisper_cache_has(model: str) -> bool:
    root = default_model_dir()
    return root.is_dir() and any(model in p.name for p in root.rglob("*"))


@pytest.mark.skipif(
    not (FasterWhisperSTT().is_available()
         and (_whisper_cache_has("tiny") or os.environ.get("VA_TEST_STT_DOWNLOAD"))),
    reason="faster-whisper tiny model not cached (set VA_TEST_STT_DOWNLOAD=1)")
@needs_es
def test_stt_spanish_roundtrip(tmp_path):
    wav = piper.synthesize("Hola, buenos días. Gracias por llamar.",
                           tmp_path / "es.wav", language="es")
    stt = FasterWhisperSTT(model_size="tiny")
    result = stt.transcribe_with_result(wav, language="es")
    text = result.transcript.text.lower()
    assert "hola" in text and "gracias" in text
    assert result.language == "es"
    assert result.latency_ms > 0


def test_create_stt_returns_real_or_explicit():
    stt = create_stt()
    assert stt.engine_name in ("faster-whisper", "whisper.cpp", "unavailable")
