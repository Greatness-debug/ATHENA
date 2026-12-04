from collections.abc import Callable

from core.permissions import PermissionLevel, is_authorized


ToolHandler = Callable[..., str]
ApprovalProvider = Callable[[str], str]


class ToolRegistry:

    def __init__(self, approval_provider: ApprovalProvider = input):
        self._tools: dict[str, tuple[PermissionLevel, ToolHandler]] = {}
        self._approval_provider = approval_provider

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
