import threading
import time
from threading import Event, Thread

import pytest

from core.ai_provider import GenerationCancelled
from core.assistant import AssistantEngine
from core.kill_switch import KillSwitch, KillSwitchEngaged
from core.ollama_provider import OllamaResponseError, OllamaSettings
from voice.errors import MicrophoneError, SynthesisError, TranscriptionError, PlaybackError
from voice.session import ANSWERED, NO_SPEECH, VoiceSession, run_cancellable
from tests.voice_fakes import (
    IDENTITY, FakeInput, FakePlayer, FakeRecognizer, FakeSynth, Scripted, quiet, tone,
)

LONG = "This is the first sentence of the reply. This is the second sentence of it. "


class Rig:
    def __init__(self, provider=None, **parts):
        self.switch = KillSwitch()
        self.provider = provider or Scripted(LONG)
        self.engine = AssistantEngine(self.provider, IDENTITY, self.switch)
        self.input = parts.get("input") or FakeInput()
        self.stt = parts.get("stt") or FakeRecognizer()
        self.tts = parts.get("tts") or FakeSynth()
        self.player = parts.get("player") or FakePlayer()
        self.status, self.heard, self.text = [], [], []
        self.session = VoiceSession(
            self.engine, self.input, self.stt, self.tts, self.player,
            on_status=self.status.append, on_heard=self.heard.append, on_text=self.text.append,
            transcribe_timeout=parts.get("timeout", 5.0),
        )

    @property
    def saved(self):
        return len(self.engine.conversation.messages)


def no_helper_threads():
    end = time.monotonic() + 3
    while time.monotonic() < end:
        if not [t for t in threading.enumerate() if t.name.startswith("athena-voice")]:
            return True
        time.sleep(0.02)
    return False


def test_spoken_question_reaches_qwen_and_the_answer_is_spoken():
    rig = Rig(stt=FakeRecognizer("What time is it"))
    assert rig.session.listen_and_reply() == ANSWERED
    assert rig.heard == ["What time is it"]
    assert rig.provider.requests[0][-1] == ("user", "What time is it")
    assert "".join(rig.text).startswith("This is the first")
    assert rig.tts.said == ["This is the first sentence of the reply.", "This is the second sentence of it."]
    assert len(rig.player.played) == 2
    assert rig.saved == 3 and rig.switch.active_count == 0 and no_helper_threads()
    timings = rig.session.last_timings
    assert timings.first_audio is not None and timings.first_text is not None and timings.total >= 0
    assert timings.first_sentence <= timings.first_clip <= timings.total


def test_several_turns_in_a_row_keep_the_conversation():
    rig = Rig()
    for _ in range(3):
        assert rig.session.listen_and_reply() == ANSWERED
    assert rig.saved == 7
    assert len(rig.provider.requests[-1]) == 6


def test_speech_models_are_loaded_up_front():
    rig = Rig()
    rig.session.prepare()
    assert rig.stt.loaded == 1 and rig.tts.loaded == 1


@pytest.mark.parametrize("clip, message", [
    (tone(0.1), "too short"), (quiet(1), "could not hear"),
])
def test_empty_or_unusable_recordings_are_rejected_politely(clip, message):
    rig = Rig(input=FakeInput(clip))
    assert rig.session.listen_and_reply() == NO_SPEECH
    assert message in rig.status[0] and rig.stt.heard == [] and rig.saved == 1
    assert rig.provider.requests == []


def test_a_completely_silent_microphone_is_reported():
    rig = Rig(input=FakeInput(tone(1, amplitude=0)))
    with pytest.raises(MicrophoneError, match="silent"):
        rig.session.listen_and_reply()
    assert rig.switch.active_count == 0


def test_no_words_means_nothing_is_sent_to_qwen():
    rig = Rig(stt=FakeRecognizer("   "))
    assert rig.session.listen_and_reply() == NO_SPEECH
    assert rig.provider.requests == [] and "make out" in rig.status[0]


@pytest.mark.parametrize("parts, error", [
    ({"input": FakeInput(error=MicrophoneError("no microphone"))}, MicrophoneError),
    ({"stt": FakeRecognizer(error=TranscriptionError("failed"))}, TranscriptionError),
])
def test_device_and_recognition_failures_surface_and_save_nothing(parts, error):
    rig = Rig(**parts)
    with pytest.raises(error):
        rig.session.listen_and_reply()
    assert rig.saved == 1 and rig.switch.active_count == 0 and rig.player.played == []


def test_a_stuck_recogniser_times_out_instead_of_hanging():
    rig = Rig(stt=FakeRecognizer(block=True), timeout=0.3)
    started = time.monotonic()
    with pytest.raises(TranscriptionError, match="longer than"):
        rig.session.listen_and_reply()
    assert time.monotonic() - started < 3 and rig.stt.abandoned.wait(3)


@pytest.mark.parametrize("tts, player, error", [
    (FakeSynth(error=SynthesisError("voice broke")), None, SynthesisError),
    (None, FakePlayer(error=PlaybackError("no speaker")), PlaybackError),
])
def test_speech_failures_discard_the_turn(tts, player, error):
    rig = Rig(tts=tts, player=player)
    with pytest.raises(error):
        rig.session.listen_and_reply()
    assert rig.saved == 1 and rig.switch.active_count == 0 and no_helper_threads()


def test_a_failed_model_reply_saves_nothing_and_speaks_nothing():
    rig = Rig(Scripted(error=OllamaResponseError("broke")))
    with pytest.raises(OllamaResponseError):
        rig.session.listen_and_reply()
    assert rig.saved == 1 and rig.player.played == []


def stop_after(switch, event, delay=0.0):
    def work():
        assert event.wait(5)
        time.sleep(delay)
        switch.engage()
    Thread(target=work, daemon=True).start()


def test_emergency_stop_while_listening():
    rig = Rig(input=FakeInput(block=True))
    stop_after(rig.switch, rig.input.listening)
    with pytest.raises(GenerationCancelled):
        rig.session.listen_and_reply()
    assert rig.saved == 1 and rig.switch.active_count == 0 and rig.stt.heard == []


def test_emergency_stop_while_recognising_returns_quickly():
    rig = Rig(stt=FakeRecognizer(block=True))
    stop_after(rig.switch, rig.stt.started)
    started = time.monotonic()
    with pytest.raises(GenerationCancelled):
        rig.session.listen_and_reply()
    assert time.monotonic() - started < 2 and rig.provider.requests == []
    assert rig.stt.abandoned.wait(3) and rig.switch.active_count == 0


def test_emergency_stop_while_qwen_is_still_writing():
    gate = Event()
    rig = Rig(Scripted("This is the first sentence of the reply. ", "More that never arrives. ", gate=gate, gate_after=1))
    rig.player.hold = 0.1
    stop_after(rig.switch, rig.player.playing)
    with pytest.raises(GenerationCancelled):
        rig.session.listen_and_reply()
    assert rig.saved == 1 and rig.switch.active_count == 0 and no_helper_threads()


def test_emergency_stop_during_speech_silences_it_and_discards_the_turn():
    rig = Rig(player=FakePlayer(hold=5.0))
    stop_after(rig.switch, rig.player.playing, 0.05)
    started = time.monotonic()
    with pytest.raises(GenerationCancelled):
        rig.session.listen_and_reply()
    assert time.monotonic() - started < 2
    assert rig.player.interrupted.is_set() and rig.player.stops >= 1
    assert rig.saved == 1  # the finished text was un-saved because it was never fully spoken
    assert len(rig.player.played) == 1 and rig.switch.active_count == 0 and no_helper_threads()


def test_nothing_speaks_after_a_stop_and_new_turns_are_refused():
    rig = Rig(player=FakePlayer(hold=5.0))
    stop_after(rig.switch, rig.player.playing)
    with pytest.raises(GenerationCancelled):
        rig.session.listen_and_reply()
    spoken = len(rig.player.played)
    time.sleep(0.3)
    assert len(rig.player.played) == spoken
    with pytest.raises(KillSwitchEngaged):
        rig.session.listen_and_reply()
    assert rig.input.listening.is_set() and rig.switch.active_count == 0


def test_voice_recovers_after_a_manual_reset():
    rig = Rig(player=FakePlayer(hold=5.0))
    stop_after(rig.switch, rig.player.playing)
    with pytest.raises(GenerationCancelled):
        rig.session.listen_and_reply()
    rig.switch.reset()
    rig.player.hold = 0.0
    assert rig.session.listen_and_reply() == ANSWERED
    assert rig.saved == 3


def test_stop_engaged_before_the_turn_starts_blocks_everything():
    rig = Rig()
    rig.switch.engage()
    with pytest.raises(KillSwitchEngaged):
        rig.session.listen_and_reply()
    assert not rig.input.listening.is_set() and rig.provider.requests == []


def test_run_cancellable_returns_results_and_passes_errors_on():
    assert run_cancellable(lambda abandon: 42, Event(), 2) == 42
    with pytest.raises(ValueError):
        run_cancellable(lambda abandon: (_ for _ in ()).throw(ValueError("x")), Event(), 2)


def test_typed_question_can_be_spoken():
    rig = Rig()
    rig.session.speak_answer_to("Hello")
    assert rig.provider.requests[0][-1] == ("user", "Hello") and len(rig.player.played) == 2


def test_voices_can_be_auditioned_and_a_missing_one_is_skipped():
    from voice.audition import audition

    class Picky(FakeSynth):
        voice = ""

        def synthesize(self, text, cancel):
            if self.voice == "missing":
                raise SynthesisError("no such voice")
            return super().synthesize(text, cancel)

    synth, player, said = Picky(), FakePlayer(), []
    worked = audition(synth, lambda name: setattr(synth, "voice", name), player, said.append, ("a_one", "missing", "b_two"))
    assert worked == ["a_one", "b_two"] and len(player.played) == 2
    assert any("skipped" in line for line in said)


def test_audition_lists_ten_voices_and_rejects_odd_names(capsys):
    from voice import audition

    assert len(audition.VOICES) == 10 and len(set(audition.VOICES)) == 10
    assert audition.main(["../evil"]) == 1
    assert "Voice names look like" in capsys.readouterr().out
    assert len(audition.MORE) == len(set(audition.MORE))
