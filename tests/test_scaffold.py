"""Scaffold contract tests: types, interfaces (via fakes), and config.

These run without any engine installed — that is the point of the
protocol-based design. Component owners add their own tests beside
these as implementations land.
"""

from pathlib import Path

from voice_assistant.config import Settings
from voice_assistant.interfaces import (
    LLMClient,
    RagEngine,
    STTEngine,
    TelephonyAdapter,
    TTSEngine,
)
from voice_assistant.types import (
    ChatMessage,
    Citation,
    LLMResponse,
    RagAnswer,
    Transcript,
    Turn,
)


class FakeSTT:
    def transcribe(self, audio_path):
        return Transcript(text="what are your opening hours", confidence=0.95)


class FakeTTS:
    def synthesize(self, text, out_path):
        Path(out_path).write_bytes(b"RIFF-fake")
        return Path(out_path)


class FakeLLM:
    def chat(self, messages):
        return LLMResponse(text="We open at 9.", model="fake")


class FakeRAG:
    def answer(self, question):
        return RagAnswer(
            text="We open at 9.",
            citations=(Citation(source="faq.pdf", chunk_id="c1", text="Open 9-5."),),
            grounded=True,
            question=question,
        )


class FakeTelephony:
    def start(self):
        pass

    def stop(self):
        pass

    def on_utterance(self, callback):
        self._on_utterance = callback

    def on_call_ended(self, callback):
        self._on_call_ended = callback

    def play_audio(self, call_id, audio_path):
        self.played = (call_id, audio_path)

    def hangup(self, call_id):
        self.hung_up = call_id


def test_fakes_satisfy_protocols():
    assert isinstance(FakeSTT(), STTEngine)
    assert isinstance(FakeTTS(), TTSEngine)
    assert isinstance(FakeLLM(), LLMClient)
    assert isinstance(FakeRAG(), RagEngine)
    assert isinstance(FakeTelephony(), TelephonyAdapter)


def test_turn_records_latencies():
    turn = Turn()
    turn.transcript = FakeSTT().transcribe("in.wav")
    turn.record("stt", 120.0)
    turn.record("rag", 800.0)
    turn.record("tts", 200.0)
    assert turn.total_ms == 1120.0
    assert turn.latency_for("rag") == 800.0
    assert turn.latency_for("telephony") is None


def test_rag_answer_carries_citations():
    answer = FakeRAG().answer("opening hours?")
    assert answer.grounded
    assert answer.citations[0].source == "faq.pdf"


def test_llm_chat_round_trip_shape():
    reply = FakeLLM().chat([ChatMessage(role="user", content="hi")])
    assert reply.text


def test_settings_defaults_are_local_and_telephony_off():
    settings = Settings.from_env({})
    assert settings.llm_base_url.startswith("http://127.0.0.1")
    assert settings.telephony_enabled is False
    assert settings.sip_password is None


def test_settings_from_env_and_secret_redaction():
    settings = Settings.from_env(
        {
            "VA_PORT": "9000",
            "VA_SIP_DOMAIN": "pbx.example.com",
            "VA_SIP_USERNAME": "demo",
            "VA_SIP_PASSWORD": "not-a-real-secret",
            "VA_UNRELATED": "ignored",
        }
    )
    assert settings.port == 9000
    assert settings.telephony_enabled is True
    assert "not-a-real-secret" not in repr(settings)
