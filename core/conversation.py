from collections.abc import Iterator
from contextlib import closing
from threading import Event

from core.ai_provider import AIProvider, ChatMessage, GenerationCancelled
from core.kill_switch import CENTRAL_KILL_SWITCH, KillSwitch


class Conversation:

    def __init__(
        self,
        provider: AIProvider,
        system_prompt: str,
        kill_switch: KillSwitch | None = None,
    ):
        if not isinstance(system_prompt, str) or not system_prompt.strip():
            raise ValueError("System prompt cannot be empty.")

        self.provider = provider
        self.kill_switch = (
            kill_switch if kill_switch is not None else CENTRAL_KILL_SWITCH
        )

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

        # The kill switch stops a reply by setting its cancel flag.
        stop_event = cancel_event if cancel_event is not None else Event()
        ticket = self.kill_switch.register(stop_event.set)

        try:
            with closing(self.provider.stream(request, stop_event)) as chunks:
                for chunk in chunks:
                    received.append(chunk)
                    yield chunk

            # Only reached when the whole reply has arrived.
            reply = ChatMessage(role="assistant", content="".join(received))
            saved = self.kill_switch.run_if_clear(
                lambda: self.messages.extend([user_message, reply])
            )

            if not saved:
                raise GenerationCancelled("Stopped before the turn was saved.")

        finally:
            self.kill_switch.unregister(ticket)

    def send(
        self,
        content: str,
        cancel_event: Event | None = None,
    ) -> str:
        """Return the complete reply as one string."""
        return "".join(self.stream(content, cancel_event))
