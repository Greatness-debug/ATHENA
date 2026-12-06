"""Stand-ins for microphones, speakers and speech engines, for tests."""

import struct
import time
from threading import Event

from core.ai_provider import AIProvider, GenerationCancelled
from core.identity import AssistantIdentity
from voice.audio import AudioClip
from voice.audio_input import VoiceInput
from voice.speech_output import AudioPlayer, SpeechSynthesizer
from voice.speech_to_text import SpeechRecognizer

IDENTITY = AssistantIdentity("ATHENA", "ATHENA", "Hi.", "Calm", "en-GB")


def tone(seconds: float = 1.0, amplitude: int = 3000, rate: int = 16000) -> AudioClip:
    count = int(seconds * rate)
    return AudioClip(struct.pack("<h", amplitude) * count, rate)


def quiet(seconds: float = 1.0) -> AudioClip:
    return tone(seconds, amplitude=2)


class FakeInput(VoiceInput):
    def __init__(self, clip=None, error=None, block=False):
        self.clip, self.error, self.block = clip or tone(), error, block
        self.listening = Event()

    def listen(self, cancel):
        self.listening.set()

        if self.error:
            raise self.error

        if self.block:
            while not cancel.wait(0.01):
                pass

            raise GenerationCancelled("Stopped.")

        return self.clip


class FakeRecognizer(SpeechRecognizer):
    def __init__(self, text="Hello there", error=None, block=False):
        self.text, self.error, self.block = text, error, block
        self.heard: list[AudioClip] = []
        self.started = Event()
        self.abandoned = Event()
        self.loaded = 0

    def load(self):
        self.loaded += 1

    def transcribe(self, clip, cancel):
        self.heard.append(clip)
        self.started.set()

        if self.error:
            raise self.error

        if self.block:
            while not cancel.wait(0.01):
                pass

            self.abandoned.set()
            raise GenerationCancelled("Stopped.")

        return self.text


class FakeSynth(SpeechSynthesizer):
    def __init__(self, error=None, seconds: float = 0.2):
        self.error, self.seconds = error, seconds
        self.said: list[str] = []
        self.loaded = 0

    def load(self):
        self.loaded += 1

    def synthesize(self, text, cancel):
        if cancel.is_set():
            raise GenerationCancelled("Stopped.")

        if self.error:
            raise self.error

        self.said.append(text)
        return tone(self.seconds, rate=24000)


class FakePlayer(AudioPlayer):
    def __init__(self, hold: float = 0.0, error=None):
        self.hold, self.error = hold, error
        self.played: list[AudioClip] = []
        self.stops = 0
        self.playing = Event()
        self.interrupted = Event()

    def play(self, clip, cancel):
        if cancel.is_set():
            raise GenerationCancelled("Stopped.")

        if self.error:
            raise self.error

        self.played.append(clip)
        self.playing.set()
        end = time.monotonic() + self.hold

        while time.monotonic() < end:
            if cancel.is_set():
                self.interrupted.set()
                raise GenerationCancelled("Stopped.")

            time.sleep(0.005)

    def stop(self):
        self.stops += 1


class Scripted(AIProvider):
    """Replies with fixed chunks. gate holds the reply back until opened."""

    def __init__(self, *chunks, gate: Event | None = None, error=None, gate_after: int = 0):
        self.chunks, self.gate, self.error, self.gate_after = chunks, gate, error, gate_after
        self.requests = []

    def _stream_chunks(self, messages, cancel_event):
        self.requests.append([(m.role, m.content) for m in messages])

        if self.error:
            raise self.error

        for number, chunk in enumerate(self.chunks):
            if self.gate is not None and number >= self.gate_after:
                while not self.gate.wait(0.01):
                    if cancel_event is not None and cancel_event.is_set():
                        return

            yield chunk
