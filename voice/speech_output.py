"""Speaking: turn text into sound with Kokoro, and play it.

Kokoro runs on the processor through ONNX Runtime, so it never uses the
graphics card's memory.
"""

import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from pathlib import Path
from threading import Event

from core.ai_provider import GenerationCancelled
from voice.audio import AudioClip
from voice.errors import PlaybackError, SynthesisError, VoiceUnavailable
from voice.voices import parse_voice


class SpeechSynthesizer(ABC):

    def load(self) -> None:
        """Get ready. Optional; the first call loads if needed."""

    @abstractmethod
    def synthesize(self, text: str, cancel: Event) -> AudioClip: ...


class AudioPlayer(ABC):

    @abstractmethod
    def play(self, clip: AudioClip, cancel: Event) -> None:
        """Play to the end, or stop and raise GenerationCancelled."""

    @abstractmethod
    def stop(self) -> None:
        """Silence any sound now. Safe to call from any thread."""


def float_to_pcm(samples) -> bytes:
    try:
        import numpy
    except ImportError as error:
        raise VoiceUnavailable("The numpy package is missing. Run: pip install numpy") from error

    clipped = numpy.clip(numpy.asarray(samples, dtype=numpy.float32), -1.0, 1.0)
    return (clipped * 32767).astype("<i2").tobytes()


class KokoroSynthesizer(SpeechSynthesizer):

    def __init__(
        self,
        model_path: Path,
        voices_path: Path,
        voice: str = "bf_emma",
        speed: float = 1.0,
        language: str = "en-gb",
        engine_factory: Callable[[str, str], object] | None = None,
        to_pcm: Callable[[object], bytes] = float_to_pcm,
        load_voices: Callable[[Path], object] | None = None,
        mix: Callable[[list], object] | None = None,
    ):
        self.model_path = Path(model_path)
        self.voices_path = Path(voices_path)
        self.voice = voice
        self.speed = speed
        self.language = language
        self._factory = engine_factory
        self._to_pcm = to_pcm
        self._load_voices = load_voices if load_voices is not None else _load_voice_table
        self._mix = mix if mix is not None else _mix_styles
        self._styles: dict[str, object] = {}
        self._engine = None

    def load(self) -> None:
        if self._engine is not None:
            return

        if not (self.model_path.is_file() and self.voices_path.is_file()):
            raise VoiceUnavailable(
                "ATHENA's voice files are missing. Run: python -m voice.setup_models"
            )

        factory = self._factory

        if factory is None:
            try:
                from kokoro_onnx import Kokoro as factory
            except ImportError as error:
                raise VoiceUnavailable(
                    "Speech output is not installed. Run: pip install kokoro-onnx"
                ) from error

        try:
            engine = factory(str(self.model_path), str(self.voices_path))
        except Exception as error:
            raise VoiceUnavailable(
                f"Could not load ATHENA's voice ({type(error).__name__}). "
                "Try running: python -m voice.setup_models"
            ) from error

        try:
            # A silent practice sentence, so the first real one is not slow.
            engine.create("Ready.", voice=self.voice, speed=self.speed, lang=self.language)
        except Exception:
            pass  # a real problem will be reported when she actually speaks

        self._engine = engine

    def _voice_argument(self):
        """A plain voice name, or a blend of voices mixed into one."""
        try:
            parts = parse_voice(self.voice)
        except ValueError as error:
            raise SynthesisError(str(error)) from error

        if len(parts) == 1:
            return parts[0][0]

        if self.voice not in self._styles:
            table = self._load_voices(self.voices_path)

            try:
                styles = [(table[name], weight) for name, weight in parts]
            except KeyError as error:
                raise SynthesisError(f"This voice is not in the voice file: {error}") from error

            self._styles[self.voice] = self._mix(styles)

        return self._styles[self.voice]

    def synthesize(self, text: str, cancel: Event) -> AudioClip:
        if cancel.is_set():
            raise GenerationCancelled("Stopped before speaking.")

        self.load()

        try:
            samples, rate = self._engine.create(
                text, voice=self._voice_argument(), speed=self.speed, lang=self.language
            )
            pcm = self._to_pcm(samples)
            clip = AudioClip(pcm, int(rate))
        except (GenerationCancelled, VoiceUnavailable, SynthesisError):
            raise
        except Exception as error:
            raise SynthesisError(
                f"Could not turn the reply into speech ({type(error).__name__})."
            ) from error

        if cancel.is_set():
            raise GenerationCancelled("Stopped before speaking.")

        return clip


def _load_voice_table(path: Path):
    try:
        import numpy
    except ImportError as error:
        raise VoiceUnavailable("The numpy package is missing. Run: pip install numpy") from error

    return numpy.load(str(path), allow_pickle=False)


def _mix_styles(styles: list):
    """Weighted average of voice styles."""
    total = sum(weight for _, weight in styles)
    return sum(style * (weight / total) for style, weight in styles)


class SoundDevicePlayer(AudioPlayer):

    def __init__(self, device: int | str | None = None, sounddevice=None, to_array=None):
        self.device = device
        self._sd = sounddevice
        self._to_array = to_array

    def _modules(self):
        from voice.audio_input import load_sounddevice

        return self._sd if self._sd is not None else load_sounddevice()

    def play(self, clip: AudioClip, cancel: Event) -> None:
        if cancel.is_set():
            raise GenerationCancelled("Stopped before playing.")

        sd = self._modules()

        try:
            data = self._to_array(clip.pcm) if self._to_array else _int16_array(clip.pcm)
            sd.play(data, clip.sample_rate, device=self.device)
            stream = sd.get_stream()
        except VoiceUnavailable:
            raise
        except Exception as error:
            raise PlaybackError(
                "Could not play sound. Check your speakers or headphones. "
                f"Details: {type(error).__name__}"
            ) from error

        while stream.active and not cancel.is_set():
            time.sleep(0.01)

        if cancel.is_set():
            self.stop()
            raise GenerationCancelled("Stopped while speaking.")

    def stop(self) -> None:
        try:
            self._modules().stop()
        except Exception:
            pass  # stopping must never raise


def _int16_array(pcm: bytes):
    try:
        import numpy
    except ImportError as error:
        raise VoiceUnavailable("The numpy package is missing. Run: pip install numpy") from error

    return numpy.frombuffer(pcm, dtype="<i2")
