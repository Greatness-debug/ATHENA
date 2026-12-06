import pytest
from threading import Event

from voice.errors import SynthesisError
from voice.settings import VoiceSettings
from voice.speech_output import KokoroSynthesizer
from voice.voices import parse_voice


@pytest.mark.parametrize("spec, parts", [
    ("bf_emma", [("bf_emma", 1.0)]),
    ("bf_alice+af_heart", [("bf_alice", 1.0), ("af_heart", 1.0)]),
    ("bf_alice:2+af_sky:0.5", [("bf_alice", 2.0), ("af_sky", 0.5)]),
])
def test_voices_and_blends_are_understood(spec, parts):
    assert parse_voice(spec) == parts
    assert VoiceSettings(voice=spec).voice == spec


@pytest.mark.parametrize("spec", ["", "x", "bf_a+", "+bf_a", "bf_alice:0+af_heart", "../x", "a_b+c_d+e_f+g_h+i_j", "bf_alice af_heart"])
def test_bad_voice_specs_are_refused(spec):
    with pytest.raises(ValueError):
        VoiceSettings(voice=spec)


class Engine:
    def __init__(self, *paths):
        self.calls = []

    def create(self, text, voice, speed, lang):
        self.calls.append(voice)
        return [0.0], 24000


def make(tmp_path, voice):
    for name in ("m.onnx", "v.bin"):
        (tmp_path / name).write_bytes(b"x")
    engine = Engine()
    mixed = []
    synth = KokoroSynthesizer(
        tmp_path / "m.onnx", tmp_path / "v.bin", voice, engine_factory=lambda *a: engine,
        to_pcm=lambda s: b"\x00\x00", load_voices=lambda path: {"bf_alice": 1, "af_heart": 3},
        mix=lambda styles: mixed.append(styles) or ("mix", len(mixed)),
    )
    return synth, engine, mixed


def test_a_blend_mixes_the_voices_once_and_reuses_the_result(tmp_path):
    synth, engine, mixed = make(tmp_path, "bf_alice+af_heart:3")
    synth.synthesize("One.", Event())
    synth.synthesize("Two.", Event())
    assert mixed == [[(1, 1.0), (3, 3.0)]]
    assert engine.calls[-2:] == [("mix", 1), ("mix", 1)]


def test_a_plain_voice_is_passed_by_name_and_unknown_blend_parts_are_reported(tmp_path):
    synth, engine, _ = make(tmp_path, "bf_alice")
    synth.synthesize("Hello.", Event())
    assert engine.calls[-1] == "bf_alice"
    synth.voice = "bf_alice+zz_nobody"
    with pytest.raises(SynthesisError, match="not in the voice file"):
        synth.synthesize("Hello.", Event())
