"""A short piece of sound held in memory. It is never written to disk."""

import sys
from array import array
from dataclasses import dataclass


@dataclass(frozen=True)
class AudioClip:
    """Mono 16-bit sound. pcm holds little-endian samples."""

    pcm: bytes
    sample_rate: int

    def __post_init__(self) -> None:
        if not isinstance(self.pcm, (bytes, bytearray)) or len(self.pcm) % 2:
            raise ValueError("Audio must be whole 16-bit samples.")

        if type(self.sample_rate) is not int or self.sample_rate <= 0:
            raise ValueError("Sample rate must be a positive whole number.")

    @property
    def sample_count(self) -> int:
        return len(self.pcm) // 2

    @property
    def duration(self) -> float:
        return self.sample_count / self.sample_rate

    def level(self) -> float:
        """Loudness from 0 (silence) to 1 (as loud as possible)."""
        if not self.pcm:
            return 0.0

        samples = array("h")
        samples.frombytes(bytes(self.pcm))

        if sys.byteorder == "big":
            samples.byteswap()

        total = sum(value * value for value in samples)
        return (total / len(samples)) ** 0.5 / 32768
