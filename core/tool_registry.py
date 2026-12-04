from collections.abc import Callable

from core.kill_switch import (
    CENTRAL_KILL_SWITCH,
    KillSwitch,
    KillSwitchEngaged,
)
from core.permissions import PermissionLevel, is_authorized


ToolHandler = Callable[..., str]
ApprovalProvider = Callable[[str], str]

STOPPED_MESSAGE = "Blocked: emergency stop is engaged."


class ToolRegistry:

    def __init__(
        self,
        approval_provider: ApprovalProvider = input,
        kill_switch: KillSwitch | None = None,
    ):
        self._tools: dict[str, tuple[PermissionLevel, ToolHandler]] = {}
        self._approval_provider = approval_provider
        self.kill_switch = (
            kill_switch if kill_switch is not None else CENTRAL_KILL_SWITCH
        )

    def register(
        self,
        name: str,
        permission: PermissionLevel,
        handler: ToolHandler
    ) -> None:

        if not isinstance(name, str) or not name.strip():
            raise ValueError("Tool name must not be empty.")

        if not isinstance(permission, PermissionLevel):
            raise ValueError("Invalid permission level.")

        if not callable(handler):
            raise TypeError("Tool handler must be callable.")

        if name in self._tools:
            raise ValueError(f"Tool '{name}' is already registered.")

        self._tools[name] = (permission, handler)

    def execute(self, name: str, *args, **kwargs) -> str:

        tool = self._tools.get(name)

        if tool is None:
            return f"Blocked: unknown tool '{name}'."

        permission, handler = tool

        try:
            # A running tool cannot be forced to stop. Registering it
            # prevents a reset until it has finished.
            ticket = self.kill_switch.register(lambda: None)
        except KillSwitchEngaged:
            return STOPPED_MESSAGE

        try:
            return self._approve_and_run(name, permission, handler, args, kwargs)
        finally:
            self.kill_switch.unregister(ticket)

    def _approve_and_run(
        self,
        name: str,
        permission: PermissionLevel,
        handler: ToolHandler,
        args: tuple,
        kwargs: dict,
    ) -> str:

        approved = permission == PermissionLevel.INDEPENDENT

        if not approved:
            try:
                answer = self._approval_provider(
                    self._approval_message(name, permission, args, kwargs)
                )
            except (EOFError, KeyboardInterrupt):
                answer = ""

            approved = (
                isinstance(answer, str)
                and answer.strip().lower() == "y"
            )

        # The stop may have been pressed while waiting for an answer.
        if self.kill_switch.is_engaged:
            return STOPPED_MESSAGE

        if not is_authorized(permission, approved=approved):
            return f"Blocked: '{name}' was not approved."

        return handler(*args, **kwargs)

    @staticmethod
    def _approval_message(
        name: str,
        permission: PermissionLevel,
        args: tuple,
        kwargs: dict,
    ) -> str:
        """Show exactly what is about to run before the user decides.

        repr() keeps line breaks and hidden control characters visible,
        so an argument cannot disguise itself as part of the prompt.
        """
        details = [repr(value) for value in args]
        details += [f"{key}={value!r}" for key, value in kwargs.items()]
        shown = "\n".join(f"  - {item}" for item in details) or "  (none)"

        return (
            f"\n'{name}' requires approval ({permission.name}).\n"
            f"Inputs:\n{shown}\n"
            "Approve? (y/n): "
        )
