import io

import pytest

import main
from core.ai_provider import GenerationCancelled
from core.kill_switch import CENTRAL_KILL_SWITCH, KillSwitch, KillSwitchEngaged
from core.ollama_provider import OllamaUnavailable
from ui.voice_chat import build_voice, run_voice_chat
from voice.errors import MicrophoneError, VoiceUnavailable
from voice.session import ANSWERED, NO_SPEECH
from voice.settings import VoiceSettings
from tests.voice_fakes import IDENTITY


class FakeKey:
    label = "Ctrl+Alt+V"

    def __init__(self, error=None):
        self.error, self.started, self.stopped = error, 0, 0

    def start(self):
        self.started += 1
        if self.error:
            raise self.error

    def stop(self):
        self.stopped += 1


class FakeSession:
    def __init__(self, *outcomes, switch=None):
        self.outcomes, self.prepared = list(outcomes), 0
        self.kill_switch = switch or KillSwitch()

    def prepare(self):
        self.prepared += 1

    def listen_and_reply(self):
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def run(session, key=None):
    out = io.StringIO()
    key = key or FakeKey()
    run_voice_chat(session, key, out)
    return out.getvalue(), key


def test_turns_continue_until_the_user_leaves():
    shown, key = run(FakeSession(ANSWERED, NO_SPEECH, ANSWERED, KeyboardInterrupt()))
    assert "Hold Ctrl+Alt+V while you speak" in shown and "Leaving voice mode" in shown
    assert key.started == 1 and key.stopped == 1


def test_recoverable_problems_keep_the_session_going():
    shown, key = run(FakeSession(
        MicrophoneError("Could not open the microphone."), OllamaUnavailable("Cannot reach Ollama."),
        ANSWERED, KeyboardInterrupt(),
    ))
    assert "Could not open the microphone. Nothing from this turn was saved." in shown
    assert "Cannot reach Ollama." in shown and key.stopped == 1


def test_emergency_stop_leaves_voice_mode_with_instructions():
    switch = KillSwitch()
    switch.engage()
    shown, key = run(FakeSession(GenerationCancelled("x"), switch=switch))
    assert "choose 4" in shown and "Nothing from this turn was saved" in shown and key.stopped == 1
    shown, _ = run(FakeSession(KillSwitchEngaged("stopped")))
    assert "choose 4" in shown


def test_missing_setup_ends_voice_mode_clearly():
    shown, key = run(FakeSession(VoiceUnavailable("Run: python -m voice.setup_models")))
    assert "setup_models" in shown and key.stopped == 1
    shown, key = run(FakeSession(), FakeKey(VoiceUnavailable("Key unavailable.")))
    assert "Key unavailable." in shown and key.stopped == 1


def test_real_components_are_assembled_without_loading_anything():
    engine = main.build_engine(IDENTITY)
    session, key = build_voice(engine, VoiceSettings(), io.StringIO())
    assert session.engine is engine and engine.kill_switch is CENTRAL_KILL_SWITCH
    assert key.label == "Ctrl+Alt+V"


def test_voice_key_cannot_clash_with_the_emergency_stop():
    with pytest.raises(ValueError, match="differ"):
        build_voice(main.build_engine(IDENTITY), VoiceSettings(push_to_talk_key="ctrl+alt+shift+k"))


def test_menu_offers_voice_and_keeps_text_chat(monkeypatch, capsys):
    chats, voices = [], []
    monkeypatch.setattr(main, "run_chat", chats.append)
    monkeypatch.setattr(main, "build_voice", lambda engine: ("session", "key"))
    monkeypatch.setattr(main, "run_voice_chat", lambda session, key: voices.append((session, key)))
    typed = iter(["5", "6", "0"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(typed))
    main.run_menu(IDENTITY, main.build_registry())
    assert len(chats) == 1 and voices == [("session", "key")]
    assert "6. Talk to ATHENA by voice" in capsys.readouterr().out


def test_bad_voice_settings_do_not_break_the_menu(monkeypatch, capsys):
    def broken(engine):
        raise ValueError("speech_speed must be between 0.5 and 2.0.")

    monkeypatch.setattr(main, "build_voice", broken)
    typed = iter(["6", "0"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(typed))
    main.run_menu(IDENTITY, main.build_registry())
    assert "Voice unavailable: speech_speed" in capsys.readouterr().out
