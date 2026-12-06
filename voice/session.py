"""Runs one spoken conversation turn.

listen -> recognise -> ask ATHENA -> speak. It uses the existing
AssistantEngine and kill switch, and contains no speech-engine code.
"""

import time
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from threading import Event, Thread

from core.ai_provider import GenerationCancelled
from core.assistant import AssistantEngine
from core.kill_switch import CENTRAL_KILL_SWITCH, KillSwitch
from voice.audio import AudioClip
from voice.audio_input import VoiceInput
from voice.errors import MicrophoneError, TranscriptionError
from voice.speech_output import AudioPlayer, SpeechSynthesizer
from voice.speech_pipeline import SpeechOutput
from voice.speech_to_text import SpeechRecognizer

ANSWERED = "answered"
NO_SPEECH = "no_speech"


@dataclass
class TurnTimings:
    """How long each step took, in seconds. Numbers only, never text."""

    recorded: float = 0.0           # how long the user spoke
    transcribe: float = 0.0         # speech recognition
    first_text: float | None = None  # transcript ready -> first word of reply
    first_audio: float | None = None  # key released -> first sound
    first_sentence: float | None = None  # question -> first sentence ready to speak
    first_clip: float | None = None   # question -> first sentence turned into sound
    total: float = 0.0


def run_cancellable(work: Callable[[Event], object], cancel: Event, timeout: float):
    """Run slow work on a helper thread so a stop is noticed straight away.

    If the turn is stopped, the helper is told to stop at its next
    opportunity and its result is thrown away.
    """
    result: list = []
    failure: list = []
    finished = Event()
    abandon = Event()

    def target() -> None:
        try:
            result.append(work(abandon))
        except BaseException as error:
            failure.append(error)
        finally:
            finished.set()

    Thread(target=target, name="athena-voice-work", daemon=True).start()
    deadline = time.monotonic() + timeout

    while not finished.wait(0.05):
        if cancel.is_set():
            abandon.set()
            raise GenerationCancelled("Stopped.")

        if time.monotonic() >= deadline:
            abandon.set()
            raise TranscriptionError(f"Speech recognition took longer than {timeout:g} seconds.")

    if failure:
        raise failure[0]

    return result[0]


class VoiceSession:

    def __init__(
        self,
        engine: AssistantEngine,
        voice_input: VoiceInput,
        recognizer: SpeechRecognizer,
        synthesizer: SpeechSynthesizer,
        player: AudioPlayer,
        *,
        min_seconds: float = 0.4,
        silence_level: float = 0.004,
        transcribe_timeout: float = 60.0,
        kill_switch: KillSwitch | None = None,
        on_status: Callable[[str], object] = lambda text: None,
        on_heard: Callable[[str], object] = lambda text: None,
        on_text: Callable[[str], object] = lambda text: None,
    ):
        self.engine = engine
        self.voice_input = voice_input
        self.recognizer = recognizer
        self.synthesizer = synthesizer
        self.player = player
        self.min_seconds = min_seconds
        self.silence_level = silence_level
        self.transcribe_timeout = transcribe_timeout
        self.kill_switch = (
            kill_switch if kill_switch is not None else engine.kill_switch
        )
        self.on_status = on_status
        self.on_heard = on_heard
        self.on_text = on_text
        self.last_timings = TurnTimings()
        self._timings = TurnTimings()  # filled in while a turn runs

    def prepare(self) -> None:
        """Load the speech models now, so the first turn is not slow."""
        self.on_status("Loading speech models...")
        self.recognizer.load()
        self.synthesizer.load()

    def listen_and_reply(self) -> str:
        """One full spoken turn. Returns ANSWERED or NO_SPEECH."""
        cancel = Event()
        ticket = self.kill_switch.register(lambda: self._stop(cancel))

        try:
            clip = self.voice_input.listen(cancel)
            released = time.monotonic()
            transcript = self._recognise(clip, cancel)

            if not transcript:
                return NO_SPEECH

            self.on_heard(transcript)
            self._reply(transcript, cancel, clip.duration, released)
            return ANSWERED
        finally:
            self.kill_switch.unregister(ticket)

    def speak_answer_to(self, text: str) -> None:
        """Ask a typed question and speak the answer (used for testing)."""
        cancel = Event()
        ticket = self.kill_switch.register(lambda: self._stop(cancel))

        try:
            self._reply(text, cancel, 0.0, time.monotonic())
        finally:
            self.kill_switch.unregister(ticket)

    def _stop(self, cancel: Event) -> None:
        cancel.set()
        self.player.stop()

    def _recognise(self, clip: AudioClip, cancel: Event) -> str:
        if clip.duration < self.min_seconds:
            self.on_status("That was too short. Hold the key while you speak.")
            return ""

        level = clip.level()

        if level == 0:
            raise MicrophoneError(
                "The microphone is completely silent. Check Windows Settings > "
                "Privacy & security > Microphone, and that the right input is selected."
            )

        if level < self.silence_level:
            self.on_status("I could not hear anything. Try speaking closer to the microphone.")
            return ""

        started = time.monotonic()
        text = run_cancellable(
            lambda abandon: self.recognizer.transcribe(clip, abandon),
            cancel, self.transcribe_timeout,
        )
        self._timings = TurnTimings(transcribe=time.monotonic() - started)

        if not text.strip():
            self.on_status("I could not make out any words.")
            return ""

        return text.strip()

    def _reply(self, text: str, cancel: Event, spoken_for: float, released: float) -> None:
        timings, self._timings = self._timings, TurnTimings()
        timings.recorded = spoken_for
        messages = self.engine.conversation.messages
        before = len(messages)
        speech = SpeechOutput(self.synthesizer, self.player, cancel, self.kill_switch)
        asked = time.monotonic()

        try:
            stream = self.engine.stream(text, cancel)
            speech.start()

            with closing(stream) as chunks:
                for chunk in chunks:
                    if timings.first_text is None:
                        timings.first_text = time.monotonic() - asked

                    self.on_text(chunk)
                    speech.feed(chunk)

            speech.finish()
            speech.wait()
        except BaseException as error:
            speech.stop()

            # The written reply is saved when it finishes. If the speech
            # then failed or was stopped, that turn counts as cancelled.
            if len(messages) == before + 2:
                del messages[before:]

            if speech.error is not None and not isinstance(error, KeyboardInterrupt):
                raise speech.error from None

            raise

        if speech.first_audio_at is not None:
            timings.first_audio = speech.first_audio_at - released

        if speech.first_sentence_at is not None:
            timings.first_sentence = speech.first_sentence_at - asked

        if speech.first_clip_at is not None:
            timings.first_clip = speech.first_clip_at - asked

        timings.total = time.monotonic() - released
        self.last_timings = timings
