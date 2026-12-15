"""Lane 3 (licence) TTS provider tests.

Kokoro (Apache-2.0) is the default-when-available provider, run directly
on onnxruntime with an in-repo Spanish G2P — no kokoro-onnx/phonemizer/
espeak-ng (GPL-3.0) in the stack. Piper (GPL-3.0) is an explicit optional
fallback with a licence warning. Heavy models are mocked here; the real
model was verified separately (synthesis + whisper round-trip).
"""

import threading
import tomllib
import wave
from pathlib import Path

import pytest

from voice_assistant import tts as tts_module
from voice_assistant.config import Settings
from voice_assistant.tts import (
    KOKORO_LICENSE_NOTE,
    KOKORO_VOCAB,
    PIPER_LICENSE_WARNING,
    KokoroTTS,
    PiperTTS,
    TTSUnavailableError,
    UnavailableTTS,
    create_tts,
    phonemize_spanish,
    resolve_provider,
)

REPO = Path(__file__).resolve().parent.parent


# ---------------- Spanish G2P (clean front end) ----------------

@pytest.mark.parametrize("text,expected", [
    ("Hola, buenos días.", "ˈola, bwˈenoz ðˈias."),
    ("Gracias por llamar.", "ɡɾˈaθjas poɾ ʝamˈaɾ."),
    ("¿En qué puedo ayudarle hoy?", "en kˈe pwˈeðo aʝuðˈaɾle ˈoj?"),
    ("quiero", "kjˈeɾo"),          # silent u in qui-
    ("guerra", "ɡˈera"),           # silent u in gue-, rr trill
    ("pingüino", "piŋɡwˈino"),     # gü pronounced, n -> ŋ before g
    ("teléfono", "telˈefono"),     # written accent wins
    ("corazón", "koɾaθˈon"),       # aguda, z -> θ (Castilian)
    ("día", "dˈia"),               # accented weak vowel = hiatus
    ("coche", "kˈoʧe"),
    ("niño", "nˈiɲo"),
    ("muy", "mwˈi"),
    ("agua", "ˈaɣwa"),             # intervocalic g -> ɣ
    ("examen", "eksˈamen"),
])
def test_spanish_g2p(text, expected):
    assert phonemize_spanish(text) == expected


def test_spanish_g2p_numbers_and_times():
    assert phonemize_spanish("Su cita es el martes a las 10:30.") == \
        "su θˈita es el mˈaɾtes a laz ðjˈeθ i mˈeðja."
    assert phonemize_spanish("25 euros") == "bejntiθˈiŋko ˈewɾos"
    # 9-digit phone numbers are read digit by digit, not as a quantity
    assert phonemize_spanish("612345678").startswith("sˈejs ˈuno ðˈos")


def test_g2p_output_always_in_kokoro_vocab():
    text = ("Hola, buenos días. Su cita es el martes a las 10:30 y el "
            "precio es 150 euros. ¿Quiere que le llame mañana?")
    phonemes = phonemize_spanish(text)
    assert phonemes
    assert all(c in KOKORO_VOCAB for c in phonemes)


# ---------------- Kokoro provider (mocked ONNX session) ----------------

np = pytest.importorskip("numpy")


class _FakeInput:
    def __init__(self, name):
        self.name = name


class _FakeSession:
    """Records inference inputs; returns 0.25 s of non-silent float audio."""

    def __init__(self, token_input="tokens"):
        self.token_input = token_input
        self.calls = []

    def get_inputs(self):
        return [_FakeInput(self.token_input), _FakeInput("style"),
                _FakeInput("speed")]

    def run(self, _outputs, inputs):
        self.calls.append(inputs)
        t = np.linspace(0, 0.25, 6000, dtype=np.float32)
        return [(0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)]


@pytest.fixture()
def kokoro_dir(tmp_path):
    (tmp_path / "kokoro-v1.0.int8.onnx").write_bytes(b"fake-model")
    with open(tmp_path / "voices-v1.0.bin", "wb") as fh:  # savez adds .npz
        np.savez(fh, ef_dora=np.zeros((510, 1, 256), dtype=np.float32))
    return tmp_path


def _mock_kokoro(kokoro_dir, session):
    return KokoroTTS(model_dir=kokoro_dir,
                     session_factory=lambda _path: session,
                     environ={})


def test_kokoro_synthesize_with_mock_session(kokoro_dir, tmp_path):
    session = _FakeSession()
    engine = _mock_kokoro(kokoro_dir, session)
    assert engine.is_available("es")
    assert not engine.is_available("en")  # no clean en G2P yet, not faked
    result = engine.synthesize_with_result(
        "Hola, buenos días.", tmp_path / "es.wav", language="es")
    assert result.engine == "kokoro"
    assert result.voice == "ef_dora"  # Spanish female, Apache-2.0
    assert result.sample_rate == 24000
    assert result.duration_s > 0 and result.first_chunk_ms is not None
    with wave.open(str(result.path), "rb") as w:
        assert w.getframerate() == 24000 and w.getnframes() > 0
    # tokens wrapped in 0s, style row is (1, 256), speed passed through
    inputs = session.calls[0]
    assert inputs["tokens"][0, 0] == 0 and inputs["tokens"][0, -1] == 0
    assert inputs["style"].shape == (1, 256)
    assert float(inputs["speed"][0]) == 1.0


def test_kokoro_streaming_and_cancel(kokoro_dir):
    engine = _mock_kokoro(kokoro_dir, _FakeSession(token_input="input_ids"))
    chunks = list(engine.stream("Hola. Buenos días.", language="es"))
    assert len(chunks) == 2  # sentence by sentence, input_ids export works
    assert all(c.sample_rate == 24000 and c.pcm16 for c in chunks)
    cancel = threading.Event()
    cancel.set()
    assert list(engine.stream("Hola. Buenos días.", language="es",
                              cancel=cancel)) == []


def test_kokoro_missing_files_is_explicit(tmp_path):
    engine = KokoroTTS(model_dir=tmp_path, environ={})
    assert not engine.is_available("es")
    reason = engine.unavailable_reason("es")
    assert "kokoro-v1.0.int8.onnx" in reason and "VA_KOKORO_DIR" in reason
    with pytest.raises(TTSUnavailableError):
        engine.synthesize("Hola.", tmp_path / "x.wav")
    assert not (tmp_path / "x.wav").exists()  # never faked


def test_kokoro_env_overrides(kokoro_dir, tmp_path):
    env = {"VA_KOKORO_DIR": str(kokoro_dir), "VA_KOKORO_VOICE": "ef_dora"}
    engine = KokoroTTS(environ=env)
    assert engine.model_dir == kokoro_dir
    assert engine.model_path.name == "kokoro-v1.0.int8.onnx"
    assert engine.voice == "ef_dora"


# ---------------- provider selection ----------------

def test_resolve_provider_env_and_validation():
    assert resolve_provider(environ={}) == "auto"
    assert resolve_provider(environ={"VA_TTS_PROVIDER": "Kokoro"}) == "kokoro"
    assert resolve_provider("piper", environ={"VA_TTS_PROVIDER": "kokoro"}) \
        == "piper"
    with pytest.raises(ValueError):
        resolve_provider("coqui", environ={})


def test_explicit_provider_never_substitutes_silently(tmp_path):
    # Kokoro explicitly selected but model absent: explicit unavailable,
    # NOT a silent fall-through to GPL Piper/espeak.
    engine = create_tts(provider="kokoro", kokoro_dir=tmp_path, environ={})
    assert isinstance(engine, UnavailableTTS)
    assert "kokoro" in engine.reason
    engine = create_tts(provider="piper", voices_dir=tmp_path, environ={})
    assert isinstance(engine, UnavailableTTS)


def test_auto_prefers_kokoro_then_piper_with_warning(monkeypatch, caplog):
    monkeypatch.setattr(KokoroTTS, "is_available", lambda self, lang="es": True)
    monkeypatch.setattr(PiperTTS, "is_available", lambda self, lang="es": True)
    assert create_tts(environ={}).engine_name == "kokoro"

    monkeypatch.setattr(KokoroTTS, "is_available", lambda self, lang="es": False)
    with caplog.at_level("WARNING"):
        engine = create_tts(environ={})
    assert engine.engine_name == "piper"  # Spanish voice keeps working
    assert "GPL-3.0" in caplog.text  # ...but never silently


def test_auto_legacy_voices_dir_keeps_piper_first(monkeypatch, tmp_path):
    monkeypatch.setattr(KokoroTTS, "is_available", lambda self, lang="es": True)
    monkeypatch.setattr(PiperTTS, "is_available", lambda self, lang="es": True)
    engine = create_tts(voices_dir=tmp_path, environ={})
    assert engine.engine_name == "piper"


def test_auto_nothing_available_is_explicit(tmp_path):
    engine = create_tts(provider="auto", kokoro_dir=tmp_path,
                        voices_dir=tmp_path, environ={})
    # espeak-ng may exist on some machines; kokoro/piper must not be faked
    assert engine.engine_name in ("espeak-ng", "unavailable")


# ---------------- licence state ----------------

def test_license_warnings_are_explicit():
    assert "GPL-3.0" in PIPER_LICENSE_WARNING
    assert "not" in PIPER_LICENSE_WARNING and "commercial" in \
        PIPER_LICENSE_WARNING
    assert PiperTTS.license_warning == PIPER_LICENSE_WARNING
    assert "Apache-2.0" in KOKORO_LICENSE_NOTE
    assert "ef_dora" in KOKORO_LICENSE_NOTE


def test_no_gpl_tts_imports_in_provider():
    source = (REPO / "voice_assistant" / "tts.py").read_text(encoding="utf-8")
    for line in source.splitlines():
        stripped = line.strip()
        if stripped.startswith(("import ", "from ")):
            assert "phonemizer" not in stripped
            assert "espeakng" not in stripped
            assert "kokoro_onnx" not in stripped


def test_packaging_extras_keep_piper_optional():
    data = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    extras = data["project"]["optional-dependencies"]
    assert any(d.startswith("onnxruntime") for d in extras["tts"])
    assert not any("piper" in d for d in extras["tts"])
    assert any("piper" in d for d in extras["tts-piper"])
    assert not any("piper" in d for d in extras["all"])


def test_config_provider_defaults_and_env():
    assert Settings().tts_provider == "auto"
    assert Settings().kokoro_voice == "ef_dora"
    settings = Settings.from_env({"VA_TTS_PROVIDER": "kokoro"})
    assert settings.tts_provider == "kokoro"


def test_piper_spanish_female_fallback_preserved(tmp_path):
    piper = PiperTTS(voices_dir=tmp_path)
    assert piper.registry["es"] == ("es_ES-sharvard-medium", 1)
    assert not piper.is_available("es")  # empty dir: explicit, not faked
    assert tts_module.VOICE_REGISTRY["es"][1] == 1  # female speaker "F"
