import ctypes
import sys
import time
from queue import Queue
from types import SimpleNamespace

import pytest

from core.ai_provider import AIProvider, GenerationCancelled
from core.assistant import AssistantEngine
from core.identity import AssistantIdentity
from core.kill_switch import CENTRAL_KILL_SWITCH, KillSwitch, KillSwitchEngaged
from ui import emergency_hotkey as module
from ui.emergency_hotkey import (
    EmergencyStopListener,
    HotkeyError,
    WindowsHotkeyBackend,
    load_hotkey,
    parse_hotkey,
)


HOTKEY = parse_hotkey("ctrl+alt+shift+k")


class FakeBackend:
    """Stands in for Windows. press() imitates the key combination."""

    def __init__(self, failure=None):
        self.events = Queue()
        self.failure = failure
        self.registered = False

    def register(self, hotkey):
        if self.failure:
            raise HotkeyError(self.failure)
        self.registered = True

    def wait(self):
        event = self.events.get()
        if isinstance(event, Exception):
            raise event
        return event

    def press(self):
        self.events.put(True)

    def wake(self):
        self.events.put(False)

    def unregister(self):
        self.registered = False


class Provider(AIProvider):

    def _stream_chunks(self, messages, cancel_event):
        yield "one"
        yield "two"


def start(switch):
    backend, messages = FakeBackend(), Queue()
    listener = EmergencyStopListener(HOTKEY, switch, backend, messages.put)
    assert listener.start()
    return listener, backend, messages


def test_shortcut_engages_the_central_switch():
    listener, backend, messages = start(None)

    try:
        assert listener.kill_switch is CENTRAL_KILL_SWITCH
        backend.press()
        assert "EMERGENCY STOP ENGAGED" in messages.get(timeout=2)
        assert CENTRAL_KILL_SWITCH.is_engaged
    finally:
        listener.stop()
        CENTRAL_KILL_SWITCH.reset()


def test_stops_active_reply_and_rejects_new_work():
    switch = KillSwitch()
    identity = AssistantIdentity("ATHENA", "ATHENA", "Hi.", "Calm", "en-GB")
    engine = AssistantEngine(Provider(), identity, switch)
    listener, backend, messages = start(switch)

    try:
        stream = engine.stream("Hello")
        next(stream)
        backend.press()
        messages.get(timeout=2)

        with pytest.raises(GenerationCancelled):
            next(stream)

        with pytest.raises(KillSwitchEngaged):
            engine.respond("Again")

        assert len(engine.conversation.messages) == 1
    finally:
        listener.stop()


def test_repeated_presses_never_reset():
    switch = KillSwitch()
    listener, backend, messages = start(switch)

    for _ in range(3):
        backend.press()
        messages.get(timeout=2)
        assert switch.is_engaged

    assert listener.stop()
    assert switch.is_engaged


def test_listener_shuts_down_cleanly_and_can_restart():
    switch = KillSwitch()
    listener, backend, _ = start(switch)

    assert listener.stop()
    assert listener.stop()
    assert not listener.is_listening
    assert not backend.registered
    assert not switch.is_engaged
    assert listener.start()
    assert listener.stop()


def test_registration_failure_is_reported():
    switch = KillSwitch()
    listener = EmergencyStopListener(HOTKEY, switch, FakeBackend("taken"))

    assert not listener.start()
    assert listener.error == "taken"
    assert not listener.is_listening
    assert listener.stop()
    assert not switch.is_engaged


def test_listener_crash_is_announced():
    listener, backend, messages = start(KillSwitch())
    backend.events.put(HotkeyError("lost"))

    assert "stopped working" in messages.get(timeout=2)
    assert listener.stop()
    assert not listener.is_listening


def test_broken_display_does_not_stop_the_listener():
    switch = KillSwitch()

    def broken(message):
        raise OSError("no console")

    backend = FakeBackend()
    listener = EmergencyStopListener(HOTKEY, switch, backend, broken)
    assert listener.start()
    backend.press()
    backend.press()
    time.sleep(0.1)

    assert switch.is_engaged
    assert listener.is_listening
    assert listener.stop()


def test_non_windows_is_handled_safely(monkeypatch):
    monkeypatch.setattr(module.sys, "platform", "linux")
    listener = EmergencyStopListener(HOTKEY, KillSwitch())

    assert not listener.start()
    assert "Windows" in listener.error


def test_parse_default_shortcut():
    default = parse_hotkey(module.DEFAULT_HOTKEY)

    assert default == HOTKEY
    assert (default.modifiers, default.key_code) == (0x0007, 0x4B)
    assert default.label == "Ctrl+Alt+Shift+K"


@pytest.mark.parametrize(
    "text", ["", "k", "shift+k", "ctrl+shift+f12", "ctrl+ctrl+k", "win+k", 5]
)
def test_invalid_shortcuts_are_rejected(text):
    with pytest.raises(HotkeyError):
        parse_hotkey(text)


def test_shortcut_can_be_configured(tmp_path):
    path = tmp_path / "emergency.json"
    path.write_text('{"emergency_stop_hotkey": "ctrl+alt+k"}')

    hotkey, warning = load_hotkey(path)

    assert hotkey.label == "Ctrl+Alt+K"
    assert warning is None


@pytest.mark.parametrize(
    "content", ["{bad", "[]", "{}", '{"emergency_stop_hotkey": "k"}']
)
def test_broken_setting_falls_back_to_default(tmp_path, content):
    path = tmp_path / "emergency.json"
    path.write_text(content)

    hotkey, warning = load_hotkey(path)

    assert hotkey == HOTKEY
    assert warning


def fake_windows(messages, register_result=1):
    """Imitate the few Windows functions the backend calls."""
    calls = []

    def get_message(reference, *args):
        result, number, ident = messages.pop(0)
        reference._obj.message = number
        reference._obj.wParam = ident
        return result

    user32 = SimpleNamespace(
        PeekMessageW=lambda *a: 0,
        RegisterHotKey=lambda *a: calls.append(a) or register_result,
        UnregisterHotKey=lambda *a: 1,
        GetMessageW=get_message,
        PostThreadMessageW=lambda *a: calls.append(a) or 1,
    )
    kernel32 = SimpleNamespace(GetCurrentThreadId=lambda: 42)
    return WindowsHotkeyBackend(user32, kernel32), calls


def test_windows_backend_reads_messages():
    backend, calls = fake_windows(
        [(1, 0x0100, 0), (1, 0x0312, 1), (0, 0x0012, 0)]
    )
    backend.register(HOTKEY)

    assert backend.wait() is True
    assert backend.wait() is False
    assert backend.wake()
    assert calls == [(None, 1, 0x4007, 0x4B), (42, 0x0012, 0, 0)]


def test_windows_backend_reports_registration_failure():
    backend, _ = fake_windows([], register_result=0)

    with pytest.raises(HotkeyError, match="Could not register"):
        backend.register(HOTKEY)


def test_windows_setup_works_with_real_ctypes_functions(monkeypatch):
    def library(*names):
        prototype = ctypes.CFUNCTYPE(ctypes.c_int)
        return SimpleNamespace(**{n: prototype(lambda: 1) for n in names})

    libraries = {
        "user32": library(
            "RegisterHotKey", "UnregisterHotKey", "GetMessageW",
            "PeekMessageW", "PostThreadMessageW",
        ),
        "kernel32": library("GetCurrentThreadId"),
    }
    monkeypatch.setattr(module.sys, "platform", "win32")
    monkeypatch.setattr(
        module.ctypes, "WinDLL", lambda name, **_: libraries[name],
        raising=False,
    )

    WindowsHotkeyBackend()

    assert len(libraries["user32"].RegisterHotKey.argtypes) == 4


@pytest.mark.skipif(sys.platform != "win32", reason="needs real Windows")
def test_real_windows_listener_receives_and_releases():
    hotkey = parse_hotkey("ctrl+alt+shift+f9")
    switch, backend = KillSwitch(), WindowsHotkeyBackend()
    listener = EmergencyStopListener(hotkey, switch, backend, lambda _: None)
    assert listener.start(), listener.error

    try:
        # Deliver the same message Windows sends when the keys are pressed.
        assert backend._user32.PostThreadMessageW(
            backend._thread_id, 0x0312, 1, 0
        )
        deadline = time.monotonic() + 2

        while not switch.is_engaged and time.monotonic() < deadline:
            time.sleep(0.01)

        assert switch.is_engaged
    finally:
        assert listener.stop()

    second = EmergencyStopListener(hotkey, KillSwitch())
    assert second.start(), second.error
    assert second.stop()
