from abc import ABC, abstractmethod
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from threading import Event
from typing import Literal


MessageRole = Literal["system", "user", "assistant", "tool"]


@dataclass(frozen=True)
class ChatMessage:
    role: MessageRole
    content: str


class GenerationCancelled(Exception):
    """Raised when a response is cancelled before it finishes."""


def _raise_if_cancelled(cancel_event: Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise GenerationCancelled("Response generation was cancelled.")


class AIProvider(ABC):

    @abstractmethod
    def _stream_chunks(
        self,
        messages: Sequence[ChatMessage],
        cancel_event: Event | None,
    ) -> Iterator[str]:
        """Yield response text from the model, one chunk at a time.

        Each real provider implements this method. Application code
        should call stream() or generate() instead.
        """
        raise NotImplementedError

    def stream(
        self,
        messages: Sequence[ChatMessage],
        cancel_event: Event | None = None,
    ) -> Iterator[str]:
        """Yield response chunks, stopping if cancellation is requested.

        Cancellation is cooperative: it is checked between chunks, so it
        cannot interrupt a provider that is still waiting for one.
        """
        _raise_if_cancelled(cancel_event)

        chunks = self._stream_chunks(messages, cancel_event)

        try:
            for chunk in chunks:
                _raise_if_cancelled(cancel_event)

                if not isinstance(chunk, str):
                    raise TypeError("Provider chunks must be text.")

                if chunk:
                    yield chunk

                    # Check again before asking the model for more.
                    _raise_if_cancelled(cancel_event)

            # A provider may simply stop early when it sees the signal.
            _raise_if_cancelled(cancel_event)

        finally:
            # Let the provider release connections or other resources.
            close = getattr(chunks, "close", None)

            if callable(close):
                close()

    def generate(
        self,
        messages: Sequence[ChatMessage],
        cancel_event: Event | None = None,
    ) -> str:
        """Return the complete response as one string.

        Raises GenerationCancelled rather than returning a partial reply.
        """
        return "".join(self.stream(messages, cancel_event))
