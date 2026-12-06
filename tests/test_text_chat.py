import io

import pytest

import main
from core.ai_provider import AIProvider
from core.assistant import AssistantEngine
from core.identity import AssistantIdentity
from core.kill_switch import CENTRAL_KILL_SWITCH, KillSwitch
from core.ollama_provider import OllamaProvider, OllamaUnavailable
from ui.text_chat import clean, run_chat

IDENTITY = AssistantIdentity("ATHENA", "ATHENA", "Hi.", "Calm", "en-GB")


class Scripted(AIProvider):
    def __init__(self, *replies):
        self.replies = list(replies)

    def _stream_chunks(self, messages, cancel_event):
        reply = self.replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        if callable(reply):
            reply = reply()
        yield reply


def chat(provider, *lines, switch=None):
    engine = AssistantEngine(provider, IDENTITY, switch or KillSwitch())
    typed, out = iter(lines), io.StringIO()

    def read(prompt):
        try:
            return next(typed)
        except StopIteration:
            raise EOFError

    run_chat(engine, read, out)
    return engine, out.getvalue()


def test_several_turns_then_fresh_conversation():
    engine, shown = chat(Scripted("one", "two"), "a", "", "b", "/exit")
    assert "ATHENA: one" in shown and "ATHENA: two" in shown
    assert len(engine.conversation.messages) == 5
    engine, shown = chat(Scripted("one"), "a", "/new", "/what", "/exit")
    assert len(engine.conversation.messages) == 1 and "Unknown command" in shown


@pytest.mark.parametrize("failure, message", [
    (OllamaUnavailable("Cannot reach Ollama."), "Cannot reach Ollama."),
    (KeyboardInterrupt(), "Reply cancelled"),
])
def test_problems_are_shown_and_chat_continues(failure, message):
    engine, shown = chat(Scripted(failure, "fine"), "a", "b")
    assert message in shown and "ATHENA: fine" in shown
    assert len(engine.conversation.messages) == 3


def test_emergency_stop_message():
    switch = KillSwitch()
    engine, shown = chat(
        Scripted(lambda: switch.engage() and "" or "partial"), "a", "b", switch=switch
    )
    assert "Reply stopped" in shown and "choose 4" in shown
    assert len(engine.conversation.messages) == 1


def test_control_codes_are_removed():
    assert clean("a\x1b[2Jb\r\x07\n\tc é ") == "a[2Jb\n\tc é "


def test_menu_uses_the_local_model_and_central_switch():
    engine = main.build_engine(IDENTITY)
    assert isinstance(engine.provider, OllamaProvider)
    assert engine.kill_switch is CENTRAL_KILL_SWITCH


def test_menu_keeps_the_conversation_between_visits(monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(main, "run_chat", seen.append)
    typed = iter(["5", "5", "0"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(typed))
    main.run_menu(IDENTITY, main.build_registry())
    assert len(seen) == 2 and seen[0] is seen[1]
    assert "5. Talk to ATHENA" in capsys.readouterr().out
