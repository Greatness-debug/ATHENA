
from core.ai_provider import AIProvider, ChatMessage


class Conversation:

    def __init__(self, provider: AIProvider, system_prompt: str):
        if not isinstance(system_prompt, str) or not system_prompt.strip():
            raise ValueError("System prompt cannot be empty.")

        self.provider = provider

        # ATHENA's instructions stay at the beginning.
        self.messages: list[ChatMessage] = [
            ChatMessage(
                role="system",
                content=system_prompt.strip()
            )
        ]

    def add_message(self, role: str, content: str) -> None:
        message = ChatMessage(role=role, content=content)
        self.messages.append(message)

    def send(self, content: str) -> str:
        self.add_message("user", content)

        response = self.provider.generate(self.messages)

        self.add_message("assistant", response)

        return response
