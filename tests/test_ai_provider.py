import unittest
from dataclasses import FrozenInstanceError

from core.ai_provider import AIProvider, ChatMessage


class TestAIProvider(unittest.TestCase):

    def test_provider_requires_generate_method(self):
        class IncompleteProvider(AIProvider):
            pass

        with self.assertRaises(TypeError):
            IncompleteProvider()

    def test_provider_can_generate_response(self):
        class DemoProvider(AIProvider):
            def generate(self, messages):
                return f"Received {len(messages)} messages."

        provider = DemoProvider()
        messages = [ChatMessage(role="user", content="Hello")]

        response = provider.generate(messages)

        self.assertEqual(response, "Received 1 messages.")

    def test_chat_message_is_immutable(self):
        message = ChatMessage(role="user", content="Hello")

        with self.assertRaises(FrozenInstanceError):
            message.content = "Changed"


if __name__ == "__main__":
    unittest.main()