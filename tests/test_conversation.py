from core.ai_provider import AIProvider, ChatMessage
from core.conversation import Conversation


class FakeAIProvider(AIProvider):
    def generate(self, messages):
        return f"Test response to: {messages[-1].content}"


def test_add_message():
    provider = FakeAIProvider()
    conversation = Conversation(provider)

    conversation.add_message("user", "Hello JARVIS")

    assert len(conversation.messages) == 1
    assert conversation.messages[0].content == "Hello JARVIS"


def test_send_message():
    provider = FakeAIProvider()
    conversation = Conversation(provider)

    response = conversation.send("How are you?")

    assert response == "Test response to: How are you?"
    assert len(conversation.messages) == 2
    assert conversation.messages[0].role == "user"
    assert conversation.messages[1].role == "assistant"