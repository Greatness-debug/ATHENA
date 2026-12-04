"""ATHENA's emergency stop.

This is ordinary application code. It never asks the AI model for
anything, and it is deliberately not registered as a tool.
"""

import logging
from collections.abc import Callable
from itertools import count
from threading import RLock


logger = logging.getLogger(__name__)

StopCallback = Callable[[], object]


class KillSwitchEngaged(Exception):
    """Raised when new work is requested while the stop is engaged."""


class KillSwitch:

    def __init__(self) -> None:
        self._lock = RLock()
        self._engaged = False
        self._tokens = count(1)
        # One entry per active operation. The value is its stop callback,
        # or None once that callback has been sent.
        self._active: dict[int, StopCallback | None] = {}

    @property
    def is_engaged(self) -> bool:
        with self._lock:
            return self._engaged

    @property
    def active_count(self) -> int:
        with self._lock:
            return len(self._active)

    def ensure_clear(self) -> None:
        """Raise if the emergency stop is engaged."""
        if self.is_engaged:
            raise KillSwitchEngaged("Emergency stop is engaged.")

    def register(self, on_stop: StopCallback) -> int:
        """Record an operation as active and return its ticket number.

        on_stop is called if the switch is engaged. It must return
        quickly. The caller must call unregister() when the work ends.
        """
        if not callable(on_stop):
            raise TypeError("on_stop must be callable.")

        with self._lock:
            self.ensure_clear()
            token = next(self._tokens)
            self._active[token] = on_stop

        return token

    def unregister(self, token: int) -> None:
        with self._lock:
            self._active.pop(token, None)

    def engage(self) -> list[BaseException]:
        """Block new work and tell every active operation to stop.

        Safe to call repeatedly. Returns any errors raised by stop
        callbacks; a failed callback is tried again on the next call.
        """
        with self._lock:
            self._engaged = True
            pending = [
                (token, callback)
                for token, callback in self._active.items()
                if callback is not None
            ]

            for token, _ in pending:
                self._active[token] = None

        errors: list[BaseException] = []

        # Callbacks run outside the lock so one cannot freeze the switch.
        for token, callback in pending:
            try:
                callback()
            except BaseException as error:  # the others must still be told
                logger.exception("A stop callback failed.")
                errors.append(error)

                with self._lock:
                    if token in self._active:
                        self._active[token] = callback

        return errors

    def run_if_clear(self, action: Callable[[], object]) -> bool:
        """Run a very short action only if the stop is not engaged.

        The switch cannot be engaged half-way through the action.
        """
        with self._lock:
            if self._engaged:
                return False

            action()
            return True

    def reset(self) -> None:
        """Allow new work again. Only trusted application code calls this."""
        with self._lock:
            if self._active:
                raise RuntimeError(
                    f"Cannot reset: {len(self._active)} operation(s) "
                    "still active."
                )

            self._engaged = False


# The one switch shared by the whole application. Components use it
# unless another is supplied (tests supply their own).
CENTRAL_KILL_SWITCH = KillSwitch()
