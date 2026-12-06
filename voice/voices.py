"""Voice names, including blends such as 'bf_alice+af_heart' or 'bf_alice:2+af_sky'."""

import re

_NAME = r"[a-z]{2}_[a-z0-9]+"
_PART = rf"{_NAME}(?::[0-9]+(?:\.[0-9]+)?)?"
VOICE_SPEC = re.compile(rf"{_PART}(?:\+{_PART}){{0,3}}")  # up to four voices mixed


def parse_voice(spec: str) -> list[tuple[str, float]]:
    """Return [(voice name, weight), ...]. Raises ValueError if the text is not valid."""
    if not isinstance(spec, str) or not VOICE_SPEC.fullmatch(spec):
        raise ValueError(
            f"A voice looks like 'bf_emma', or a blend like 'bf_alice+af_heart': {spec!r}"
        )

    parts = []

    for piece in spec.split("+"):
        name, _, weight = piece.partition(":")
        value = float(weight) if weight else 1.0

        if value <= 0:
            raise ValueError(f"Blend weights must be above zero: {spec!r}")

        parts.append((name, value))

    return parts
