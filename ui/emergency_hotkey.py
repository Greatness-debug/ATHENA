"""Windows-wide keyboard shortcut for ATHENA's emergency stop.

The listener runs on its own thread, so it still hears the shortcut while
the rest of ATHENA is busy. It can only ENGAGE the kill switch.
"""

import ctypes
import json
import sys
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from threading import Event, Thread

from core.kill_switch import CENTRAL_KILL_SWITCH, KillSwitch


# A letter key works without the laptop's Fn key. F12 is not allowed
# because Windows reserves it for debuggers.
DEFAULT_HOTKEY = "ctrl+alt+shift+k"

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "emergency.json"

MODIFIERS = {"alt": 0x0001, "ctrl": 0x0002, "shift": 0x0004}
MOD_NOREPEAT = 0x4000  # holding the keys down counts as one press
WM_QUIT = 0x0012
WM_HOTKEY = 0x0312
PM_NOREMOVE = 0x0000
HOTKEY_ID = 1
ERROR_HOTKEY_ALREADY_REGISTERED = 1409


class HotkeyError(Exception):
    """Raised when the shortcut is invalid or cannot be set up."""


@dataclass(frozen=True)
class Hotkey:
    modifiers: int
    key_code: int
    label: str


def parse_hotkey(text: str) -> Hotkey:
    """Turn text such as 'ctrl+shift+f11' into Windows key numbers."""
    if not isinstance(text, str):
        raise HotkeyError("The shortcut must be text.")

    *modifiers, key = [part.strip().lower() for part in text.split("+")]

    if len(set(modifiers)) != len(modifiers) or any(
        name not in MODIFIERS for name in modifiers
    ):
        raise HotkeyError(f"Use each of ctrl, alt or shift once: '{text}'.")

    if "ctrl" not in modifiers and "alt" not in modifiers:
        raise HotkeyError("The shortcut must include ctrl or alt.")

    function_keys = {f"f{n}": 0x6F + n for n in range(1, 25) if n != 12}

    if key in function_keys:
        key_code = function_keys[key]
    elif len(key) == 1 and key.isascii() and key.isalnum():
        key_code = ord(key.upper())
    else:
        raise HotkeyError(f"Unsupported key '{key}' (F12 is reserved).")

    flags = 0
    for name in modifiers:
        flags |= MODIFIERS[name]

    label = "+".join(part.capitalize() for part in [*modifiers, key])
    return Hotkey(flags, key_code, label)


def load_hotkey(path: Path = CONFIG_PATH) -> tuple[Hotkey, str | None]:
    """Read the configured shortcut. Returns (shortcut, warning).

    A missing or broken setting falls back to the default, so a typing
    mistake never leaves ATHENA without an emergency shortcut.
    """
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        return parse_hotkey(data["emergency_stop_hotkey"]), None
    except FileNotFoundError:
        return parse_hotkey(DEFAULT_HOTKEY), None
    except (OSError, ValueError, KeyError, TypeError, HotkeyError) as error:
        return (
            parse_hotkey(DEFAULT_HOTKEY),
            f"Shortcut setting ignored ({error!r}). Using the default.",
        )


class WindowsHotkeyBackend:
    """The only part that talks to Windows.

    register(), wait() and unregister() must run on the same thread.
    """

    def __init__(self, user32=None, kernel32=None):
        if user32 is None or kernel32 is None:
            if sys.platform != "win32":
                raise HotkeyError("The global shortcut only works on Windows.")

            user32 = ctypes.WinDLL("user32", use_last_error=True)
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            self._declare_types(user32, kernel32)

        self._user32 = user32
        self._kernel32 = kernel32
        self._thread_id = 0

    @staticmethod
    def _declare_types(user32, kernel32) -> None:
        message = ctypes.POINTER(wintypes.MSG)
        dword, uint, handle = wintypes.DWORD, wintypes.UINT, wintypes.HWND
        signatures = [
            (user32.RegisterHotKey,
             [handle, ctypes.c_int, uint, uint], wintypes.BOOL),
            (user32.UnregisterHotKey, [handle, ctypes.c_int], wintypes.BOOL),
            (user32.GetMessageW, [message, handle, uint, uint], wintypes.BOOL),
            (user32.PeekMessageW,
             [message, handle, uint, uint, uint], wintypes.BOOL),
            (user32.PostThreadMessageW,
             [dword, uint, wintypes.WPARAM, wintypes.LPARAM], wintypes.BOOL),
            (kernel32.GetCurrentThreadId, [], dword),
        ]

        for function, arguments, result in signatures:
            function.argtypes = arguments
            function.restype = result

    def register(self, hotkey: Hotkey) -> None:
        message = wintypes.MSG()
        # Creates this thread's message queue, so wake() can reach it.
        self._user32.PeekMessageW(
            ctypes.byref(message), None, 0, 0, PM_NOREMOVE
        )
        self._thread_id = self._kernel32.GetCurrentThreadId()

        if not self._user32.RegisterHotKey(
            None, HOTKEY_ID, hotkey.modifiers | MOD_NOREPEAT, hotkey.key_code
        ):
            code = getattr(ctypes, "get_last_error", lambda: 0)()
            reason = (
                "another program (or a second ATHENA) already uses it"
                if code == ERROR_HOTKEY_ALREADY_REGISTERED
                else f"Windows error {code}"
            )
            raise HotkeyError(f"Could not register {hotkey.label}: {reason}.")

    def wait(self) -> bool:
        """Block until the shortcut (True) or a shutdown request (False)."""
        message = wintypes.MSG()

        while True:
            result = self._user32.GetMessageW(
                ctypes.byref(message), None, 0, 0
            )

            if result == 0:
                return False

            if result == -1:
                raise HotkeyError("Windows stopped delivering key messages.")

            if message.message == WM_HOTKEY and message.wParam == HOTKEY_ID:
                return True

    def wake(self) -> bool:
        return bool(
            self._user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        )

    def unregister(self) -> None:
        self._user32.UnregisterHotKey(None, HOTKEY_ID)


class EmergencyStopListener:

    def __init__(
        self,
        hotkey: Hotkey,
        kill_switch: KillSwitch | None = None,
        backend=None,
        notify: Callable[[str], object] = print,
    ):
        self.hotkey = hotkey
        self.kill_switch = (
            kill_switch if kill_switch is not None else CENTRAL_KILL_SWITCH
        )
        self.error: str | None = None
        self._backend = backend
        self._notify = notify
        self._thread: Thread | None = None
        self._ready = Event()
        self._closing = Event()

    @property
    def is_listening(self) -> bool:
        return (
            self._thread is not None
            and self._thread.is_alive()
            and self.error is None
        )

    def start(self, timeout: float = 5.0) -> bool:
        """Register the shortcut. Returns False, with .error set, on failure."""
        if self._thread is not None and self._thread.is_alive():
            return self.is_listening

        self.error = None
        self._ready.clear()
        self._closing.clear()

        if self._backend is None:
            try:
                self._backend = WindowsHotkeyBackend()
            except (HotkeyError, OSError) as error:
                self.error = str(error)
                return False

        self._thread = Thread(
            target=self._listen, name="athena-emergency-stop", daemon=True
        )
        self._thread.start()

        if not self._ready.wait(timeout):
            self._closing.set()
            self.error = "The shortcut listener did not start in time."

        return self.error is None

    def stop(self, timeout: float = 2.0) -> bool:
        """Close the listener. This never resets the kill switch."""
        if self._thread is None:
            return True

        self._closing.set()

        if self._thread.is_alive():
            self._backend.wake()
            self._thread.join(timeout)

        return not self._thread.is_alive()

    def trigger(self) -> None:
        """What a key press does: engage first, then say so."""
        errors = self.kill_switch.engage()
        message = "\n*** EMERGENCY STOP ENGAGED. New work is blocked. ***"

        if errors:
            message += (
                f"\n{len(errors)} operation(s) failed to acknowledge. "
                "Press the shortcut again to retry."
            )

        self._say(message)

    def _say(self, message: str) -> None:
        try:
            self._notify(message)
        except Exception:
            pass  # a broken display must not kill the emergency listener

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
                self.trigger()
        except Exception as error:
            self.error = str(error)
            self._say(
                f"\nWARNING: the emergency shortcut stopped working: {error}"
            )
        finally:
            self._backend.unregister()
