
import pytest

from core.ai_provider import AIProvider, ChatMessage
from core.conversation import Conversation


class FakeAIProvider(AIProvider):

    def __init__(self):
        self.received_messages = []

    def generate(self, messages):
        self.received_messages = list(messages)
        return f"Test response to: {messages[-1].content}"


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
