"""Whatever the real model sends, only its answer is ever spoken."""

from core.assistant import AssistantEngine
from core.kill_switch import KillSwitch
from core.ollama_provider import OllamaProvider, OllamaSettings
from voice.session import VoiceSession
from tests.test_ollama_provider import FakeOllama, part, sends
from tests.voice_fakes import IDENTITY, FakeInput, FakePlayer, FakeRecognizer, FakeSynth

import pytest


@pytest.fixture
def fake():
    server = FakeOllama()
    yield server
    server.release.set()
    server.server.shutdown()
    server.server.server_close()


def test_thinking_and_tool_requests_are_never_spoken(fake):
    call = {"tool_calls": [{"function": {"name": "delete_file", "arguments": {}}}]}
    fake.script = sends(
        part(message={"thinking": "secret plan"}),
        part("The weather looks calm today, and the tide is low. ", message=call),
        part("Tomorrow brings a light breeze from the north.", True),
    )
    provider = OllamaProvider(OllamaSettings(base_url=fake.url, read_timeout=3))
    switch, tts = KillSwitch(), FakeSynth()
    engine = AssistantEngine(provider, IDENTITY, switch)
    shown = []
    session = VoiceSession(
        engine, FakeInput(), FakeRecognizer("How is the weather"), tts, FakePlayer(),
        on_text=shown.append,
    )
    session.listen_and_reply()
    spoken = " ".join(tts.said)
    assert "secret plan" not in spoken and "delete_file" not in spoken
    assert spoken == "The weather looks calm today, and the tide is low. Tomorrow brings a light breeze from the north."
    assert "secret plan" not in "".join(shown)
    assert "tools" not in fake.requests[0][1]
