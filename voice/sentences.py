"""Cutting a streamed reply into sentences, so speech can start early."""

import re
import unicodedata

MIN_SENTENCE = 25    # shorter pieces are joined to the next one
FIRST_MIN = 20       # the first piece may be shorter, so speech starts sooner
MAX_PENDING = 400    # cut a very long run-on sentence here

_END = re.compile(r"[.!?]+[\"')\]]*\s|\n")
_FIRST_END = re.compile(r"[.!?]+[\"')\]]*\s|\n|[,;:]\s")  # the first piece may end at a comma


def speakable(text: str) -> str:
    """Remove formatting symbols that should not be read aloud."""
    text = re.sub(r"^\s*(?:[-*•]|#+)\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"[*_`#~>|]+", " ", text)
    text = "".join(
        " " if unicodedata.category(c) in ("Cc", "So") else c for c in text
    )
    text = re.sub(r"\s+", " ", text).strip()
    return text if any(c.isalnum() for c in text) else ""


class SentenceBuffer:

    def __init__(self) -> None:
        self._text = ""
        self._first = True

    def push(self, text: str) -> list[str]:
        """Add streamed text. Return any sentences that are now complete."""
        self._text += text
        ready: list[str] = []
        start = 0

        while True:
            pattern = _FIRST_END if self._first else _END
            match = pattern.search(self._text, start)

            if match is None:
                break

            candidate = self._text[:match.end()]
            minimum = FIRST_MIN if self._first else MIN_SENTENCE

            if len(speakable(candidate)) < minimum:
                start = match.end()  # too short on its own; keep reading
                continue

            ready.append(speakable(candidate))
            self._text = self._text[match.end():]
            self._first = False
            start = 0

        if len(self._text) > MAX_PENDING:
            cut = self._text.rfind(" ", 0, MAX_PENDING)
            cut = cut if cut > 0 else MAX_PENDING
            piece, self._text = self._text[:cut], self._text[cut:]

            if speakable(piece):
                ready.append(speakable(piece))
                self._first = False

        return ready

    def flush(self) -> list[str]:
        """Return whatever is left at the end of the reply."""
        rest, self._text = speakable(self._text), ""
        self._first = False
        return [rest] if rest else []
