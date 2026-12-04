from threading import Event

import pytest

from core.ai_provider import AIProvider, ChatMessage, GenerationCancelled
from core.conversation import Conversation


class FakeAIProvider(AIProvider):

    def __init__(self):
        self.received_messages = []

    def _stream_chunks(self, messages, cancel_event):
        self.received_messages = list(messages)
        yield "Test response to: "
        yield messages[-1].content


def test_add_message():
    provider = FakeAIProvider()
    conversation = Conversation(provider, "You are ATHENA.")

    conversation.add_message("user", "Hello ATHENA")

    assert len(conversation.messages) == 2
    assert conversation.messages[0].role == "system"
    assert conversation.messages[1].role == "user"
    assert conversation.messages[1].content == "Hello ATHENA"


def test_send_message():
    provider = FakeAIProvider()
    conversation = Conversation(provider, "You are ATHENA.")

    response = conversation.send("How are you?")

    assert response == "Test response to: How are you?"
    assert len(conversation.messages) == 3
    assert conversation.messages[0].role == "system"
    assert conversation.messages[1].role == "user"
    assert conversation.messages[2].role == "assistant"


def test_provider_receives_system_prompt():
    provider = FakeAIProvider()
    conversation = Conversation(provider, "You are ATHENA.")

    conversation.send("Hello")

    assert provider.received_messages[0].role == "system"
    assert provider.received_messages[0].content == "You are ATHENA."


def test_empty_system_prompt_is_rejected():
    provider = FakeAIProvider()

    with pytest.raises(ValueError):
        Conversation(provider, "")


class FailingProvider(AIProvider):

    def _stream_chunks(self, messages, cancel_event):
        yield "Partial"
        raise ConnectionError("Model unavailable.")


def test_context_is_passed_without_duplicates():
    provider = FakeAIProvider()
    conversation = Conversation(provider, "You are ATHENA.")

    conversation.send("First")
    list(conversation.stream("Second"))

    assert [m.role for m in provider.received_messages] == [
        "system", "user", "assistant", "user",
    ]
    assert [m.content for m in provider.received_messages].count("Second") == 1
    assert len(conversation.messages) == 5


def test_streamed_reply_is_saved_once_after_completion():
    conversation = Conversation(FakeAIProvider(), "You are ATHENA.")
    stream = conversation.stream("Hello")

    assert next(stream) == "Test response to: "
    assert len(conversation.messages) == 1

    assert list(stream) == ["Hello"]
    assert conversation.messages[1:] == [
        ChatMessage("user", "Hello"),
        ChatMessage("assistant", "Test response to: Hello"),
    ]


def test_cancelled_turn_is_not_saved():
    conversation = Conversation(FakeAIProvider(), "You are ATHENA.")
    cancel = Event()
    stream = conversation.stream("Hello", cancel)

    next(stream)
    cancel.set()

    with pytest.raises(GenerationCancelled):
        next(stream)

    assert len(conversation.messages) == 1


def test_abandoned_turn_is_not_saved():
    conversation = Conversation(FakeAIProvider(), "You are ATHENA.")
    stream = conversation.stream("Hello")

    next(stream)
    stream.close()

    assert len(conversation.messages) == 1


def test_provider_failure_is_raised_and_not_saved():
    conversation = Conversation(FailingProvider(), "You are ATHENA.")

    with pytest.raises(ConnectionError):
        conversation.send("Hello")

    assert len(conversation.messages) == 1
