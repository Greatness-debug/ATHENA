from threading import Event, Thread
import time

import pytest

from core.ai_provider import GenerationCancelled
from voice.audio import AudioClip
from voice.audio_input import SoundDeviceMicrophone
from voice.errors import (
    MicrophoneError, PlaybackError, SynthesisError, TranscriptionError, VoiceUnavailable,
)
from voice.speech_output import KokoroSynthesizer, SoundDevicePlayer
from voice.speech_to_text import WhisperRecognizer
from tests.voice_fakes import tone


class FakeInputStream:
    def __init__(self, owner, **settings):
        self.owner, self.settings = owner, settings
        self.callback = settings["callback"]
        self.events = owner.events

    def start(self):
        if self.owner.fail_open:
            raise OSError("no device")
        self.events.append("start")
        self.callback(b"\x01\x00" * 160, 160, None, None)
        self.callback(b"\x02\x00" * 160, 160, None, None)

    def stop(self):
        self.events.append("stop")

    def close(self):
        self.events.append("close")


class FakeSD:
    def __init__(self, fail_open=False, fail_play=False):
        self.fail_open, self.fail_play = fail_open, fail_play
        self.events, self.plays, self.stops = [], [], 0
        self.stream = type("S", (), {"active": True})()

    def RawInputStream(self, **settings):
        return FakeInputStream(self, **settings)

    def play(self, data, rate, device=None):
        if self.fail_play:
            raise OSError("no speaker")
        self.plays.append((data, rate, device))

    def get_stream(self):
        return self.stream

    def stop(self):
        self.stops += 1
        self.stream.active = False


def test_microphone_records_only_while_held_and_cleans_up():
    sd = FakeSD()
    holds = iter([True, True, False])
    clip = SoundDeviceMicrophone(sd.__class__ and 3, 5.0, sd).record(lambda: next(holds), Event())
    assert clip.sample_rate == 16000 and clip.sample_count == 320
    assert sd.events == ["start", "stop", "close"]


def test_microphone_opens_the_chosen_device_with_the_right_format():
    sd = FakeSD()
    seen = {}
    original = sd.RawInputStream
    sd.RawInputStream = lambda **s: seen.update(s) or original(**s)
    SoundDeviceMicrophone("Headset", 5.0, sd).record(lambda: False, Event())
    assert (seen["device"], seen["samplerate"], seen["channels"], seen["dtype"]) == ("Headset", 16000, 1, "int16")


def test_microphone_failure_is_explained():
    with pytest.raises(MicrophoneError, match="Privacy"):
        SoundDeviceMicrophone(None, 5.0, FakeSD(fail_open=True)).record(lambda: True, Event())


def test_microphone_limits_recording_length_and_stops_on_cancel():
    sd = FakeSD()
    started = time.monotonic()
    SoundDeviceMicrophone(None, 0.2, sd).record(lambda: True, Event())
    assert time.monotonic() - started < 2 and sd.events[-2:] == ["stop", "close"]

    cancel, sd = Event(), FakeSD()
    Thread(target=lambda: (time.sleep(0.1), cancel.set())).start()
    with pytest.raises(GenerationCancelled):
        SoundDeviceMicrophone(None, 30, sd).record(lambda: True, cancel)
    assert sd.events[-2:] == ["stop", "close"]


def test_missing_audio_package_is_explained(monkeypatch):
    import builtins
    real = builtins.__import__
    monkeypatch.setattr(builtins, "__import__", lambda n, *a, **k: (_ for _ in ()).throw(ImportError()) if n == "sounddevice" else real(n, *a, **k))
    with pytest.raises(VoiceUnavailable, match="pip install sounddevice"):
        SoundDeviceMicrophone().record(lambda: False, Event())


def test_player_plays_and_finishes():
    sd = FakeSD()
    sd.stream.active = False
    SoundDevicePlayer("Speakers", sd, to_array=lambda pcm: pcm).play(tone(0.1, rate=24000), Event())
    data, rate, device = sd.plays[0]
    assert rate == 24000 and device == "Speakers" and len(data) == 4800


def test_player_stops_sound_when_cancelled():
    sd, cancel = FakeSD(), Event()
    Thread(target=lambda: (time.sleep(0.1), cancel.set())).start()
    with pytest.raises(GenerationCancelled):
        SoundDevicePlayer(None, sd, to_array=lambda pcm: pcm).play(tone(1, rate=24000), cancel)
    assert sd.stops == 1


def test_player_refuses_to_start_after_cancel_and_reports_failures():
    cancel = Event()
    cancel.set()
    sd = FakeSD()
    with pytest.raises(GenerationCancelled):
        SoundDevicePlayer(None, sd, to_array=lambda p: p).play(tone(0.1), cancel)
    assert sd.plays == []
    with pytest.raises(PlaybackError, match="speakers"):
        SoundDevicePlayer(None, FakeSD(fail_play=True), to_array=lambda p: p).play(tone(0.1), Event())
    SoundDevicePlayer(None, sd, to_array=lambda p: p).stop()
    assert sd.stops == 1


class FakeSegment:
    def __init__(self, text):
        self.text = text


class FakeWhisper:
    def __init__(self, *args, **kwargs):
        self.args, self.kwargs, self.calls = args, kwargs, []
        self.words = [" Hello ", "world "]
        self.error = None

    def transcribe(self, audio, **options):
        self.calls.append((audio, options))
        if self.error:
            raise self.error
        return iter([FakeSegment(w) for w in self.words]), None


def recognizer(tmp_path, model=None, **extra):
    model = model or FakeWhisper()
    (tmp_path / "model").mkdir(exist_ok=True)
    return WhisperRecognizer(tmp_path / "model", lambda *a, **k: (setattr(model, 'args', a), setattr(model, 'kwargs', k), model)[-1], to_audio=lambda pcm: ("audio", len(pcm)), **extra), model


def test_whisper_runs_locally_on_the_cpu(tmp_path):
    engine, model = recognizer(tmp_path)
    assert engine.transcribe(tone(1), Event()) == "Hello world"
    assert model.kwargs == {"device": "cpu", "compute_type": "int8", "local_files_only": True}
    audio, options = model.calls[0]
    assert audio == ("audio", 32000)
    assert options["language"] == "en" and options["vad_filter"] is True


def test_whisper_empty_result_and_cancel_between_segments(tmp_path):
    engine, model = recognizer(tmp_path)
    model.words = ["  ", ""]
    assert engine.transcribe(tone(1), Event()) == ""
    model.words = ["a", "b", "c"]
    cancel = Event()
    cancel.set()
    with pytest.raises(GenerationCancelled):
        engine.transcribe(tone(1), cancel)


def test_whisper_problems_are_explained(tmp_path):
    with pytest.raises(VoiceUnavailable, match="setup_models"):
        WhisperRecognizer(tmp_path / "absent").load()
    engine, model = recognizer(tmp_path)
    model.error = RuntimeError("boom")
    with pytest.raises(TranscriptionError, match="RuntimeError"):
        engine.transcribe(tone(1), Event())
    with pytest.raises(TranscriptionError, match="sample rate"):
        engine.transcribe(tone(1, rate=8000), Event())
    broken = WhisperRecognizer(tmp_path / "model", lambda *a, **k: (_ for _ in ()).throw(OSError("bad")))
    with pytest.raises(VoiceUnavailable, match="Could not load"):
        broken.load()


class FakeKokoro:
    def __init__(self, model, voices):
        self.paths, self.calls, self.error = (model, voices), [], None

    def create(self, text, voice, speed, lang):
        self.calls.append((text, voice, speed, lang))
        if self.error:
            raise self.error
        return [0.1, -0.1], 24000


def synth(tmp_path, **kwargs):
    for name in ("m.onnx", "v.bin"):
        (tmp_path / name).write_bytes(b"x")
    holder = {}
    def factory(model, voices):
        holder["engine"] = FakeKokoro(model, voices)
        return holder["engine"]
    engine = KokoroSynthesizer(tmp_path / "m.onnx", tmp_path / "v.bin", "bf_emma", 1.1, engine_factory=factory,
                               to_pcm=lambda s: b"\x01\x00" * len(s), **kwargs)
    return engine, holder


def test_kokoro_uses_the_configured_voice(tmp_path):
    engine, holder = synth(tmp_path)
    clip = engine.synthesize("Good evening.", Event())
    assert clip.sample_rate == 24000 and clip.sample_count == 2
    calls = holder["engine"].calls
    assert calls[0][0] == "Ready."  # silent warm-up
    assert calls[-1] == ("Good evening.", "bf_emma", 1.1, "en-gb")


def test_kokoro_problems_are_explained(tmp_path):
    with pytest.raises(VoiceUnavailable, match="setup_models"):
        KokoroSynthesizer(tmp_path / "no.onnx", tmp_path / "no.bin").load()
    engine, holder = synth(tmp_path)
    engine.load()
    holder["engine"].error = RuntimeError("boom")
    with pytest.raises(SynthesisError, match="RuntimeError"):
        engine.synthesize("Hello.", Event())
    cancel = Event()
    cancel.set()
    with pytest.raises(GenerationCancelled):
        engine.synthesize("Hello.", cancel)
