import json
import struct
from pathlib import Path

import pytest

from voice.audio import AudioClip
from voice.sentences import SentenceBuffer, speakable
from voice.voices import parse_voice
from voice.settings import PROJECT_ROOT, VoiceSettings, load_voice_settings


def test_clip_measures_length_and_loudness():
    silent = AudioClip(b"\x00\x00" * 16000, 16000)
    loud = AudioClip(struct.pack("<h", 16384) * 16000, 16000)
    assert silent.duration == 1.0 and silent.level() == 0
    assert loud.level() == pytest.approx(0.5, abs=0.01)
    assert AudioClip(b"", 16000).level() == 0


@pytest.mark.parametrize("pcm, rate", [(b"\x00", 16000), ("text", 16000), (b"\x00\x00", 0), (b"", 1.5)])
def test_invalid_clips_are_refused(pcm, rate):
    with pytest.raises(ValueError):
        AudioClip(pcm, rate)


def test_markdown_is_not_read_aloud():
    assert speakable("**Hello** there, `code` # now") == "Hello there, code now"
    assert speakable("- first item\n- second item") == "first item second item"
    assert speakable("***") == "" and speakable("") == ""
    assert speakable("Smile \U0001F600 please") == "Smile please"


def test_sentences_are_released_as_they_complete():
    buffer = SentenceBuffer()
    assert buffer.push("The first sentence is rather long. The sec") == ["The first sentence is rather long."]
    assert buffer.push("ond one is also quite long!\n") == ["The second one is also quite long!"]
    assert buffer.flush() == []
    buffer.push("An unfinished thought without a full stop")
    assert buffer.flush() == ["An unfinished thought without a full stop"]


def test_short_pieces_join_the_next_sentence():
    buffer = SentenceBuffer()
    got = buffer.push("1. Yes. Then we will carry on with the rest of it. ")
    assert got == ["1. Yes. Then we will carry on with the rest of it."]


def test_decimals_and_very_long_runs_do_not_break_badly():
    buffer = SentenceBuffer()
    assert buffer.push("The value is 3.5") == []
    long = buffer.push(" word" * 120)
    assert long and all(len(piece) <= 400 for piece in long)


def test_shipped_settings_are_local_and_valid():
    settings = load_voice_settings()
    assert settings == VoiceSettings()
    assert parse_voice(settings.voice) and settings.whisper_model == "small.en"
    for path in (settings.whisper_path, settings.kokoro_model_path, settings.kokoro_voices_path):
        assert path.is_relative_to(PROJECT_ROOT / "models")


@pytest.mark.parametrize("text", [
    "{bad", "[]", '{"api_key": "x"}', '{"cloud_url": "https://example.com"}',
    '{"push_to_talk_key": "x"}', '{"push_to_talk_key": "k"}', '{"speech_speed": 9}',
    '{"min_record_seconds": 50}', '{"voice": "../x"}', '{"whisper_model": "../../x"}',
    '{"kokoro_model": "C:/other/model.onnx"}', '{"kokoro_model": "../outside.onnx"}',
    '{"input_device": -1}', '{"silence_level": 2}', '{"transcribe_timeout": true}',
])
def test_bad_settings_are_refused(tmp_path, text):
    (tmp_path / "voice.json").write_text(text)
    with pytest.raises(ValueError):
        load_voice_settings(tmp_path / "voice.json")


def test_missing_settings_use_local_defaults(tmp_path):
    assert load_voice_settings(tmp_path / "none.json") == VoiceSettings()


def test_model_files_can_never_be_committed():
    rules = (PROJECT_ROOT / "models" / ".gitignore").read_text().split()
    assert "*" in rules and "!.gitignore" in rules


def test_voice_code_never_names_an_online_service():
    banned = ("http://", "https://", "openai", "azure", "elevenlabs", "google.cloud", "speech_recognition")
    for path in (PROJECT_ROOT / "voice").glob("*.py"):
        if path.name == "setup_models.py":
            continue  # the one-time, user-run download
        text = path.read_text(encoding="utf-8").lower()
        assert not [word for word in banned if word in text], path.name


def test_the_first_piece_may_start_at_a_comma_so_speech_begins_sooner():
    buffer = SentenceBuffer()
    assert buffer.push("Hello sir, ") == []  # still too short to speak
    assert buffer.push("I am ATHENA, and I am ready. Next") == ["Hello sir, I am ATHENA,"]
    assert buffer.push(" part of the reply goes on and on, with commas, until it ends. ") == [
        "and I am ready. Next part of the reply goes on and on, with commas, until it ends."
    ]
