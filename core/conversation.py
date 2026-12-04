from collections.abc import Iterator
from contextlib import closing
from threading import Event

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

    def stream(
        self,
        content: str,
        cancel_event: Event | None = None,
    ) -> Iterator[str]:
        """Yield the reply in chunks and save the turn once it finishes.

        If the reply is cancelled, fails or is abandoned part-way,
        neither the user message nor the partial reply is saved.
        """
        user_message = ChatMessage(role="user", content=content)
        request = [*self.messages, user_message]
        received: list[str] = []

        with closing(self.provider.stream(request, cancel_event)) as chunks:
            for chunk in chunks:
                received.append(chunk)
                yield chunk

        # Only reached when the whole reply has arrived.
        reply = ChatMessage(role="assistant", content="".join(received))
        self.messages.extend([user_message, reply])

    def send(
        self,
        content: str,
        cancel_event: Event | None = None,
    ) -> str:
        """Return the complete reply as one string."""
        return "".join(self.stream(content, cancel_event))
