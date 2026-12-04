from collections.abc import Iterator
from threading import Event

from core.ai_provider import AIProvider
from core.conversation import Conversation
from core.identity import AssistantIdentity, load_identity
from core.system_prompt import build_system_prompt


class AssistantEngine:

    def __init__(
        self,
        provider: AIProvider,
        identity: AssistantIdentity | None = None,
    ):
        if not isinstance(provider, AIProvider):
            raise TypeError("provider must implement AIProvider.")

        if identity is None:
            identity = load_identity()

        if not isinstance(identity, AssistantIdentity):
            raise TypeError("identity must be an AssistantIdentity.")

        self.provider = provider
        self.identity = identity

        # Build ATHENA's behavioural instructions.
        self.system_prompt = build_system_prompt(self.identity)

        # Start a conversation with those instructions.
        self.conversation = Conversation(
            self.provider,
            self.system_prompt,
        )

    def stream(
        self,
        message: str,
        cancel_event: Event | None = None,
    ) -> Iterator[str]:
        """Return the reply as chunks of text.

        Input is checked immediately, before any chunk is requested.
        """
        if not isinstance(message, str):
            raise TypeError("Message must be text.")

        if not message.strip():
            raise ValueError("Message cannot be empty.")

        return self.conversation.stream(message.strip(), cancel_event)

    def respond(
        self,
        message: str,
        cancel_event: Event | None = None,
    ) -> str:
        """Return the complete reply as one string."""
        return "".join(self.stream(message, cancel_event))

    def new_conversation(self) -> None:
        self.conversation = Conversation(
            self.provider,
            self.system_prompt,
        )
