from core.ai_provider import AIProvider, ChatMessage


class Conversation:
    def __init__(self, provider: AIProvider):
        self.provider = provider
        self.messages: list[ChatMessage] = []

    def add_message(self, role: str, content: str) -> None:
        message = ChatMessage(role=role, content=content)
        self.messages.append(message)

    def send(self, content: str) -> str:
        self.add_message("user", content)

        response = self.provider.generate(self.messages)

        self.add_message("assistant", response)

        return response