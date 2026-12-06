"""Push-to-talk: hold a shortcut to speak, release to send.

The key is registered with Windows only while voice mode is open. ATHENA
looks at that one key to see whether it is still held. It does not read
anything else you type.
"""

import ctypes
import sys
from abc import ABC, abstractmethod
from threading import Event, Thread

from core.ai_provider import GenerationCancelled
from ui.emergency_hotkey import Hotkey, HotkeyError, WindowsHotkeyBackend
from voice.audio import AudioClip
from voice.audio_input import Microphone, VoiceInput
from voice.errors import VoiceUnavailable


class TalkKey(ABC):
    label: str

    @abstractmethod
    def start(self) -> None: ...

    @abstractmethod
    def stop(self) -> None: ...

    @abstractmethod
    def clear(self) -> None:
        """Forget any earlier press."""

    @abstractmethod
    def wait_pressed(self, timeout: float) -> bool: ...

    @abstractmethod
    def is_down(self) -> bool: ...


def _windows_key_state():
    if sys.platform != "win32":
        raise HotkeyError("Push-to-talk only works on Windows.")

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    return lambda code: bool(user32.GetAsyncKeyState(code) & 0x8000)


class WindowsTalkKey(TalkKey):

    def __init__(self, hotkey: Hotkey, backend=None, key_state=None, timeout: float = 5.0):
        self.hotkey = hotkey
        self.label = hotkey.label
        self.error: str | None = None
        self._backend = backend
        self._key_state = key_state
        self._timeout = timeout
        self._thread: Thread | None = None
        self._ready = Event()
        self._closing = Event()
        self._pressed = Event()

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return

        self.error = None
        self._ready.clear()
        self._closing.clear()
        self._pressed.clear()

        try:
            if self._backend is None:
                self._backend = WindowsHotkeyBackend()

            if self._key_state is None:
                self._key_state = _windows_key_state()
        except (HotkeyError, OSError) as error:
            raise VoiceUnavailable(f"Push-to-talk is unavailable: {error}") from error

        self._thread = Thread(target=self._listen, name="athena-push-to-talk", daemon=True)
        self._thread.start()

        if not self._ready.wait(self._timeout):
            self._closing.set()
            raise VoiceUnavailable("The push-to-talk key did not start in time.")

        if self.error:
            raise VoiceUnavailable(
                f"{self.error} Change push_to_talk_key in config/voice.json."
            )

    def _listen(self) -> None:
        try:
            self._backend.register(self.hotkey)
        except Exception as error:
            self.error = str(error)
            self._ready.set()
            return

        self._ready.set()

        try:
            while not self._closing.is_set() and self._backend.wait():
                self._pressed.set()
        except Exception as error:
            self.error = str(error)
        finally:
            self._backend.unregister()

    def stop(self) -> None:
        """Give the key back to Windows."""
        if self._thread is None:
            return

        self._closing.set()

        if self._thread.is_alive():
            self._backend.wake()
            self._thread.join(2.0)

    def clear(self) -> None:
        self._pressed.clear()

    def wait_pressed(self, timeout: float) -> bool:
        return self._pressed.wait(timeout)

    def is_down(self) -> bool:
        return self._key_state(self.hotkey.key_code)


class PushToTalk(VoiceInput):

    def __init__(self, key: TalkKey, microphone: Microphone):
        self.key = key
        self.microphone = microphone

    def listen(self, cancel: Event) -> AudioClip:
        self.key.clear()

        while not self.key.wait_pressed(0.05):
            if cancel.is_set():
                raise GenerationCancelled("Stopped while waiting to listen.")

        # The microphone opens now, and closes when the key is released.
        return self.microphone.record(self.key.is_down, cancel)
