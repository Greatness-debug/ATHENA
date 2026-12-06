"""Speaks a reply sentence by sentence while it is still being written.

Two background threads: one turns sentences into sound, the other plays
the sound. While one sentence plays, the next is already being prepared,
so there is little pause between sentences.
"""

import time
from queue import Empty, Full, Queue
from threading import Event, Thread

from core.ai_provider import GenerationCancelled
from core.kill_switch import KillSwitch, KillSwitchEngaged
from voice.sentences import SentenceBuffer
from voice.speech_output import AudioPlayer, SpeechSynthesizer

_END = object()
_ABORT = object()
_POLL = 0.05


class SpeechOutput:

    def __init__(
        self,
        synthesizer: SpeechSynthesizer,
        player: AudioPlayer,
        cancel: Event,
        kill_switch: KillSwitch,
    ):
        self.synthesizer = synthesizer
        self.player = player
        self.cancel = cancel
        self.kill_switch = kill_switch
        self.error: BaseException | None = None
        self.first_audio_at: float | None = None
        self.first_sentence_at: float | None = None
        self.first_clip_at: float | None = None
        self._buffer = SentenceBuffer()
        self._sentences: Queue = Queue()
        self._clips: Queue = Queue(maxsize=2)
        self._done = Event()
        self._threads = [
            Thread(target=self._synthesize, name="athena-voice-synth", daemon=True),
            Thread(target=self._play, name="athena-voice-play", daemon=True),
        ]

    def start(self) -> None:
        for thread in self._threads:
            thread.start()

    def feed(self, text: str) -> None:
        for sentence in self._buffer.push(text):
            if self.first_sentence_at is None:
                self.first_sentence_at = time.monotonic()

            self._sentences.put(sentence)

    def finish(self) -> None:
        for sentence in self._buffer.flush():
            if self.first_sentence_at is None:
                self.first_sentence_at = time.monotonic()

            self._sentences.put(sentence)

        self._sentences.put(_END)

    def wait(self) -> None:
        """Wait until everything has been spoken, or it was stopped."""
        while not self._done.wait(_POLL):
            if self.cancel.is_set():
                break

        for thread in self._threads:
            thread.join(1.0)

        if self.error is not None:
            raise self.error

        if self.cancel.is_set():
            raise GenerationCancelled("Stopped while speaking.")

    def stop(self) -> None:
        self.cancel.set()
        self.player.stop()

    def _fail(self, error: BaseException) -> None:
        if self.error is None:
            self.error = error

        self.cancel.set()  # also stops the reply that is still being written

    def _get(self, queue: Queue):
        while True:
            try:
                return queue.get(timeout=_POLL)
            except Empty:
                if self.cancel.is_set():
                    return _ABORT

    def _put(self, queue: Queue, item) -> bool:
        while not self.cancel.is_set():
            try:
                queue.put(item, timeout=_POLL)
                return True
            except Full:
                continue

        return False

    def _synthesize(self) -> None:
        try:
            while True:
                sentence = self._get(self._sentences)

                if sentence is _ABORT:
                    return

                if sentence is _END:
                    self._put(self._clips, _END)
                    return

                clip = self.synthesizer.synthesize(sentence, self.cancel)

                if self.first_clip_at is None:
                    self.first_clip_at = time.monotonic()

                self._put(self._clips, clip)
        except GenerationCancelled:
            pass
        except BaseException as error:
            self._fail(error)

    def _play(self) -> None:
        try:
            while True:
                clip = self._get(self._clips)

                if clip is _ABORT or clip is _END:
                    return

                # A stopped ATHENA never starts speaking again.
                self.kill_switch.ensure_clear()

                if self.first_audio_at is None:
                    self.first_audio_at = time.monotonic()

                self.player.play(clip, self.cancel)
        except (GenerationCancelled, KillSwitchEngaged):
            self.cancel.set()
        except BaseException as error:
            self._fail(error)
        finally:
            self._done.set()
