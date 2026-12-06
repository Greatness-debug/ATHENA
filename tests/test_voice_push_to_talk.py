import time
from threading import Event, Thread

import pytest

from core.ai_provider import GenerationCancelled
from ui.emergency_hotkey import HotkeyError, parse_hotkey
from voice.errors import VoiceUnavailable
from voice.push_to_talk import PushToTalk, WindowsTalkKey
from tests.voice_fakes import tone


class FakeBackend:
    def __init__(self, fail=None):
        self.fail, self.registered, self.unregistered = fail, None, 0
        self.presses, self.quit = Event(), Event()
        self.token = Event()

    def register(self, hotkey):
        if self.fail:
            raise HotkeyError(self.fail)
        self.registered = hotkey

    def wait(self):
        while not self.quit.is_set():
            if self.presses.wait(0.01):
                self.presses.clear()
                return True
        return False

    def wake(self):
        self.quit.set()

    def unregister(self):
        self.unregistered += 1


class KeyState:
    def __init__(self):
        self.down = False

    def __call__(self, code):
        return self.down


def make(**backend):
    backend = FakeBackend(**backend)
    state = KeyState()
    key = WindowsTalkKey(parse_hotkey("ctrl+alt+v"), backend, state, timeout=2)
    return key, backend, state


class FakeMic:
    def __init__(self):
        self.recorded = Event()

    def record(self, keep_going, cancel):
        while keep_going() and not cancel.is_set():
            time.sleep(0.005)
        self.recorded.set()
        return tone(0.5)


def test_key_registers_and_is_given_back():
    key, backend, _ = make()
    key.start()
    assert backend.registered.label == "Ctrl+Alt+V" and key.label == "Ctrl+Alt+V"
    key.stop()
    assert backend.unregistered == 1
    key.start()
    key.stop()
    assert backend.unregistered == 2


def test_registration_problem_is_explained():
    key, _, _ = make(fail="Could not register Ctrl+Alt+V: another program uses it.")
    with pytest.raises(VoiceUnavailable, match="voice.json"):
        key.start()


def test_hold_to_listen_records_until_release():
    key, backend, state = make()
    mic = FakeMic()
    voice_input = PushToTalk(key, mic)
    key.start()
    result = []
    worker = Thread(target=lambda: result.append(voice_input.listen(Event())))
    worker.start()
    time.sleep(0.1)
    assert not mic.recorded.is_set()  # the microphone is not open before the press
    state.down = True
    backend.presses.set()
    time.sleep(0.1)
    assert not mic.recorded.is_set()  # still held, still recording
    state.down = False
    worker.join(3)
    assert mic.recorded.is_set() and result[0].duration == 0.5
    key.stop()


def test_cancel_while_waiting_for_the_key_never_opens_the_microphone():
    key, _, _ = make()
    mic = FakeMic()
    cancel = Event()
    key.start()
    Thread(target=lambda: (time.sleep(0.1), cancel.set())).start()
    with pytest.raises(GenerationCancelled):
        PushToTalk(key, mic).listen(cancel)
    assert not mic.recorded.is_set()
    key.stop()


def test_an_old_press_does_not_start_a_new_recording():
    key, backend, state = make()
    mic = FakeMic()
    key.start()
    backend.presses.set()
    time.sleep(0.1)  # pressed while ATHENA was busy
    cancel = Event()
    Thread(target=lambda: (time.sleep(0.2), cancel.set())).start()
    with pytest.raises(GenerationCancelled):
        PushToTalk(key, mic).listen(cancel)
    assert not mic.recorded.is_set()
    key.stop()
