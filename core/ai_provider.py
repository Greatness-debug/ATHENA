from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Literal, Sequence


MessageRole = Literal["system", "user", "assistant", "tool"]


@dataclass(frozen=True)
class ChatMessage:
    role: MessageRole
    content: str


class AIProvider(ABC):

    @abstractmethod
    def generate(self, messages: Sequence[ChatMessage]) -> str:
        """Generate an AI response from conversation messages."""
        raise NotImplementedError