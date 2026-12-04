from threading import Event

import pytest

from core.ai_provider import AIProvider, GenerationCancelled
from core.assistant import AssistantEngine
from core.identity import AssistantIdentity


class FakeAIProvider(AIProvider):

    def __init__(self):
        self.received_messages = []

    def _stream_chunks(self, messages, cancel_event):
        self.received_messages = list(messages)
        yield "ATHENA received: "
        yield messages[-1].content


def create_identity():
    return AssistantIdentity(
        name="ATHENA",
        wake_phrase="ATHENA",
        greeting="At your service.",
        voice_profile="Calm British male synthetic voice",
        language="en-GB",
    )


def test_engine_initializes_correctly():
    provider = FakeAIProvider()
    identity = create_identity()

    engine = AssistantEngine(provider, identity)

    assert engine.identity.name == "ATHENA"
    assert engine.provider is provider
    assert engine.conversation.messages[0].role == "system"
    assert "ATHENA" in engine.system_prompt


def test_engine_responds_to_messages():
    provider = FakeAIProvider()
    engine = AssistantEngine(provider, create_identity())

    response = engine.respond("Hello ATHENA")

    assert response == "ATHENA received: Hello ATHENA"
    assert len(engine.conversation.messages) == 3


def test_provider_receives_system_instructions():
    provider = FakeAIProvider()
    engine = AssistantEngine(provider, create_identity())

    engine.respond("Good evening.")

    assert provider.received_messages[0].role == "system"
    assert "ATHENA" in provider.received_messages[0].content


def test_new_conversation_resets_history():
    provider = FakeAIProvider()
    engine = AssistantEngine(provider, create_identity())

    engine.respond("Hello")
    engine.new_conversation()

    assert len(engine.conversation.messages) == 1
    assert engine.conversation.messages[0].role == "system"


def test_empty_message_is_rejected():
    provider = FakeAIProvider()
    engine = AssistantEngine(provider, create_identity())

    with pytest.raises(ValueError):
        engine.respond("   ")


def test_invalid_provider_is_rejected():
    with pytest.raises(TypeError):
        AssistantEngine("not a provider", create_identity())


def test_invalid_identity_is_rejected():
    provider = FakeAIProvider()

    with pytest.raises(TypeError):
        AssistantEngine(provider, "ATHENA")


def test_engine_streams_responses():
    engine = AssistantEngine(FakeAIProvider(), create_identity())

    chunks = list(engine.stream("  Hello  "))

    assert chunks == ["ATHENA received: ", "Hello"]
    assert engine.conversation.messages[-1].content == "ATHENA received: Hello"


def test_stream_keeps_system_prompt():
    provider = FakeAIProvider()
    engine = AssistantEngine(provider, create_identity())

    list(engine.stream("Hello"))

    assert provider.received_messages[0].content == engine.system_prompt


@pytest.mark.parametrize("message, error", [("   ", ValueError), (5, TypeError)])
def test_stream_rejects_bad_input_immediately(message, error):
    engine = AssistantEngine(FakeAIProvider(), create_identity())

    with pytest.raises(error):
        engine.stream(message)


def test_engine_propagates_cancellation():
    engine = AssistantEngine(FakeAIProvider(), create_identity())
    cancel = Event()
    stream = engine.stream("Hello", cancel)

    next(stream)
    cancel.set()

    with pytest.raises(GenerationCancelled):
        next(stream)

    assert len(engine.conversation.messages) == 1


def test_respond_honours_cancellation():
    engine = AssistantEngine(FakeAIProvider(), create_identity())
    cancel = Event()
    cancel.set()

    with pytest.raises(GenerationCancelled):
        engine.respond("Hello", cancel)
