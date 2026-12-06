"""Voice settings from config/voice.json.

There is deliberately no setting for a web address or an account, so the
voice system cannot be pointed at an online service.
"""

import json
import re
from dataclasses import dataclass, fields
from pathlib import Path, PureWindowsPath

from ui.emergency_hotkey import HotkeyError, parse_hotkey
from voice.voices import parse_voice

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = PROJECT_ROOT / "config" / "voice.json"
SAMPLE_RATE = 16000  # what the speech recogniser expects


def _inside_project(relative: str) -> Path:
    path = (PROJECT_ROOT / relative).resolve()

    if not path.is_relative_to(PROJECT_ROOT):
        raise ValueError(f"Model files must be inside the ATHENA folder: {relative!r}")

    return path


@dataclass(frozen=True)
class VoiceSettings:
    push_to_talk_key: str = "ctrl+alt+v"
    input_device: int | str | None = None
    output_device: int | str | None = None
    max_record_seconds: float = 30.0
    min_record_seconds: float = 0.4
    silence_level: float = 0.004
    transcribe_timeout: float = 60.0
    whisper_model: str = "small.en"
    whisper_dir: str = "models/whisper"
    kokoro_model: str = "models/kokoro/kokoro-v1.0.int8.onnx"
    kokoro_voices: str = "models/kokoro/voices-v1.0.bin"
    voice: str = "bf_alice+af_heart"
    speech_speed: float = 1.0

    def __post_init__(self) -> None:
        try:
            parse_hotkey(self.push_to_talk_key)
        except HotkeyError as error:
            raise ValueError(f"push_to_talk_key: {error}") from error

        for name in ("input_device", "output_device"):
            value = getattr(self, name)
            valid = (
                value is None
                or (type(value) is int and value >= 0)
                or (isinstance(value, str) and value.strip())
            )

            if not valid:
                raise ValueError(f"{name} must be empty, a device number or a name.")

        for name in ("max_record_seconds", "min_record_seconds", "transcribe_timeout"):
            value = getattr(self, name)

            if type(value) not in (int, float) or not 0 < value < 3600:
                raise ValueError(f"{name} must be a positive number of seconds.")

        if self.min_record_seconds >= self.max_record_seconds:
            raise ValueError("min_record_seconds must be below max_record_seconds.")

        if type(self.silence_level) not in (int, float) or not 0 <= self.silence_level < 1:
            raise ValueError("silence_level must be between 0 and 1.")

        if type(self.speech_speed) not in (int, float) or not 0.5 <= self.speech_speed <= 2.0:
            raise ValueError("speech_speed must be between 0.5 and 2.0.")

        if not isinstance(self.whisper_model, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", self.whisper_model):
            raise ValueError("whisper_model must be a model name such as 'small.en'.")

        parse_voice(self.voice)  # raises ValueError if it is not a voice or a blend

        for name in ("whisper_dir", "kokoro_model", "kokoro_voices"):
            value = getattr(self, name)

            if (
                not isinstance(value, str)
                or not value.strip()
                or Path(value).is_absolute()
                or PureWindowsPath(value).anchor  # C:\..., \\server\..., /...
            ):
                raise ValueError(f"{name} must be a path inside the ATHENA folder.")

            _inside_project(value)

    @property
    def whisper_path(self) -> Path:
        return _inside_project(self.whisper_dir) / self.whisper_model

    @property
    def kokoro_model_path(self) -> Path:
        return _inside_project(self.kokoro_model)

    @property
    def kokoro_voices_path(self) -> Path:
        return _inside_project(self.kokoro_voices)


def load_voice_settings(path: str | Path = CONFIG_PATH) -> VoiceSettings:
    """Read config/voice.json. A bad file is an error, never a silent fallback."""
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return VoiceSettings()

    try:
        data = json.loads(text)
    except ValueError as error:
        raise ValueError(f"Voice configuration is not valid JSON: {error}") from error

    known = {field.name for field in fields(VoiceSettings)}

    if not isinstance(data, dict) or not set(data) <= known:
        raise ValueError(f"Voice configuration may only contain: {sorted(known)}")

    return VoiceSettings(**data)
