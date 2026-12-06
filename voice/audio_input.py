"""Audio input: the microphone, and the interface any activation method uses.

PushToTalk is the first VoiceInput. A wake-word listener can implement the
same interface later without touching speech recognition or speech output.
"""

import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from threading import Event

from core.ai_provider import GenerationCancelled
from voice.audio import AudioClip
from voice.errors import MicrophoneError, VoiceUnavailable
from voice.settings import SAMPLE_RATE


class VoiceInput(ABC):
    """Something that waits for the user to speak and returns what was said."""

    @abstractmethod
    def listen(self, cancel: Event) -> AudioClip:
        """Block until a recording is ready. Raise GenerationCancelled on cancel."""


class Microphone(ABC):

    @abstractmethod
    def record(self, keep_going: Callable[[], bool], cancel: Event) -> AudioClip:
        """Record while keep_going() is true. Raise GenerationCancelled on cancel."""


def load_sounddevice():
    try:
        import sounddevice
    except (ImportError, OSError) as error:
        raise VoiceUnavailable(
            "The audio package is missing. Run: pip install sounddevice"
        ) from error

    return sounddevice


class SoundDeviceMicrophone(Microphone):
    """Records only while record() runs. Nothing is saved to disk."""

    def __init__(
        self,
        device: int | str | None = None,
        max_seconds: float = 30.0,
        sounddevice=None,
    ):
        self.device = device
        self.max_seconds = max_seconds
        self._sd = sounddevice

    def record(self, keep_going: Callable[[], bool], cancel: Event) -> AudioClip:
        sd = self._sd if self._sd is not None else load_sounddevice()
        blocks: list[bytes] = []

        def collect(indata, frames, time_info, status) -> None:
            blocks.append(bytes(indata))

        stream = None

        try:
            stream = sd.RawInputStream(
                samplerate=SAMPLE_RATE, channels=1, dtype="int16",
                device=self.device, callback=collect,
            )
            stream.start()
        except Exception as error:
            if stream is not None:
                _quietly(stream.close)

            raise MicrophoneError(
                "Could not open the microphone. Check that it is connected and that "
                "Windows allows apps to use it (Settings > Privacy & security > "
                f"Microphone). Details: {type(error).__name__}"
            ) from error

        try:
            end = time.monotonic() + self.max_seconds

            while keep_going() and not cancel.is_set() and time.monotonic() < end:
                time.sleep(0.01)
        finally:
            _quietly(stream.stop)
            _quietly(stream.close)

        if cancel.is_set():
            raise GenerationCancelled("Stopped while listening.")

        return AudioClip(b"".join(blocks), SAMPLE_RATE)


def _quietly(action: Callable[[], object]) -> None:
    try:
        action()
    except Exception:
        pass  # cleanup must never hide the real result
