"""Speech recognition with faster-whisper, running on the processor.

It runs on the CPU on purpose, so it never competes with Qwen for the
graphics card's 4 GB. The model is read from disk only; this module never
downloads anything (python -m voice.setup_models does that, once).
"""

import os
from abc import ABC, abstractmethod
from collections.abc import Callable
from pathlib import Path
from threading import Event

from core.ai_provider import GenerationCancelled
from voice.audio import AudioClip
from voice.errors import TranscriptionError, VoiceUnavailable
from voice.settings import SAMPLE_RATE


class SpeechRecognizer(ABC):

    def load(self) -> None:
        """Get ready. Optional; the first transcription loads if needed."""

    @abstractmethod
    def transcribe(self, clip: AudioClip, cancel: Event) -> str:
        """Return the words in the clip. An empty string means no speech."""


def pcm_to_float32(pcm: bytes):
    try:
        import numpy
    except ImportError as error:
        raise VoiceUnavailable("The numpy package is missing. Run: pip install numpy") from error

    return numpy.frombuffer(pcm, dtype="<i2").astype(numpy.float32) / 32768.0


def _load_whisper_class():
    # Belt and braces: even if a library tried, it may not go online.
    os.environ.setdefault("HF_HUB_OFFLINE", "1")

    try:
        from faster_whisper import WhisperModel
    except ImportError as error:
        raise VoiceUnavailable(
            "Speech recognition is not installed. Run: pip install faster-whisper"
        ) from error

    return WhisperModel


class WhisperRecognizer(SpeechRecognizer):

    def __init__(
        self,
        model_dir: Path,
        model_factory: Callable[..., object] | None = None,
        to_audio: Callable[[bytes], object] = pcm_to_float32,
    ):
        self.model_dir = Path(model_dir)
        self._factory = model_factory
        self._to_audio = to_audio
        self._model = None

    def load(self) -> None:
        if self._model is not None:
            return

        if not self.model_dir.is_dir():
            raise VoiceUnavailable(
                "The speech recognition model is missing. Run: python -m voice.setup_models"
            )

        factory = self._factory if self._factory is not None else _load_whisper_class()

        try:
            self._model = factory(
                str(self.model_dir), device="cpu", compute_type="int8",
                local_files_only=True,
            )
        except VoiceUnavailable:
            raise
        except Exception as error:
            raise VoiceUnavailable(
                f"Could not load the speech recognition model ({type(error).__name__}). "
                "Try running: python -m voice.setup_models"
            ) from error

    def transcribe(self, clip: AudioClip, cancel: Event) -> str:
        if clip.sample_rate != SAMPLE_RATE:
            raise TranscriptionError("The recording has the wrong sample rate.")

        self.load()

        try:
            segments, _ = self._model.transcribe(
                self._to_audio(bytes(clip.pcm)),
                language="en",
                beam_size=5,
                vad_filter=True,                   # ignore silence and noise
                condition_on_previous_text=False,  # avoids repeated phrases
            )
            words = []

            # The work happens while this loop runs, so a stop is noticed
            # between pieces of speech.
            for segment in segments:
                if cancel.is_set():
                    raise GenerationCancelled("Stopped while recognising speech.")

                words.append(segment.text.strip())
        except (GenerationCancelled, VoiceUnavailable):
            raise
        except Exception as error:
            raise TranscriptionError(
                f"Speech recognition failed ({type(error).__name__})."
            ) from error

        return " ".join(word for word in words if word).strip()
