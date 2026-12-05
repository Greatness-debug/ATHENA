from collections.abc import Callable
from functools import partial

from core.ai_provider import GenerationCancelled
from core.audit_log import (
    CENTRAL_AUDIT_LOG,
    AuditError,
    AuditLog,
    EventType,
    new_operation_id,
    safe_name,
)
from core.kill_switch import (
    CENTRAL_KILL_SWITCH,
    KillSwitch,
    KillSwitchEngaged,
)
from core.permissions import PermissionLevel, is_authorized


ToolHandler = Callable[..., str]
ApprovalProvider = Callable[[str], str]

STOPPED_MESSAGE = "Blocked: emergency stop is engaged."
AUDIT_BLOCKED_MESSAGE = (
    "Blocked: the audit log could not be written, so nothing was run."
)
AUDIT_OUTCOME_WARNING = (
    "WARNING: the action ran, but its outcome is not yet in the audit log."
)


class _NotRecorded(Exception):
    """A required audit record could not be written."""


class ToolRegistry:

    def __init__(
        self,
        approval_provider: ApprovalProvider = input,
        kill_switch: KillSwitch | None = None,
        audit_log: AuditLog | None = None,
    ):
        self._tools: dict[str, tuple[PermissionLevel, ToolHandler]] = {}
        self._approval_provider = approval_provider
        self.kill_switch = (
            kill_switch if kill_switch is not None else CENTRAL_KILL_SWITCH
        )
        self.audit_log = (
            audit_log if audit_log is not None else CENTRAL_AUDIT_LOG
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

        operation = new_operation_id()
        tool = self._tools.get(name) if isinstance(name, str) else None

        if tool is None:
            self._note(
                EventType.ACTION_REJECTED,
                "unknown tool",
                operation_id=operation,
                action=safe_name(name),
            )
            return f"Blocked: unknown tool '{name}'."

        permission, handler = tool
        details = {
            "operation_id": operation,
            "action": name,
            "permission": permission.name,
        }

        try:
            # A running tool cannot be forced to stop. Registering it
            # prevents a reset until it has finished.
            ticket = self.kill_switch.register(lambda: None)
        except KillSwitchEngaged:
            self._note(
                EventType.ACTION_REJECTED, "emergency stop engaged", **details
            )
            return STOPPED_MESSAGE

        try:
            return self._approve_and_run(
                name, permission, handler, args, kwargs, details
            )
        except _NotRecorded:
            return AUDIT_BLOCKED_MESSAGE
        finally:
            self.kill_switch.unregister(ticket)

    def _approve_and_run(
        self,
        name: str,
        permission: PermissionLevel,
        handler: ToolHandler,
        args: tuple,
        kwargs: dict,
        details: dict,
    ) -> str:

        # require: nothing may continue unless this record is written.
        # note: describes something already decided; kept if writing fails.
        require = partial(self._require, **details)
        note = partial(self._note, **details)

        require(EventType.ACTION_REQUESTED, "received")

        approved = permission == PermissionLevel.INDEPENDENT
        interrupted = False

        if not approved:
            require(EventType.APPROVAL_REQUESTED, "waiting for the user")

            try:
                answer = self._approval_provider(
                    self._approval_message(name, permission, args, kwargs)
                )
            except (EOFError, KeyboardInterrupt):
                answer = ""
                interrupted = True
            except Exception as error:
                note(
                    EventType.ACTION_FAILED,
                    "approval step failed",
                    error=type(error).__name__,
                )
                raise

            approved = (
                isinstance(answer, str)
                and answer.strip().lower() == "y"
            )

        # The stop may have been pressed while waiting for an answer.
        if self.kill_switch.is_engaged:
            note(EventType.ACTION_CANCELLED, "emergency stop before start")
            return STOPPED_MESSAGE

        if not is_authorized(permission, approved=approved):
            note(
                EventType.APPROVAL_DENIED,
                "approval interrupted" if interrupted else "not approved",
            )
            return f"Blocked: '{name}' was not approved."

        if permission != PermissionLevel.INDEPENDENT:
            require(EventType.APPROVAL_GRANTED, "approved by the user")

        require(EventType.ACTION_STARTED, "starting")

        # Writing takes a moment, so check the stop once more.
        if self.kill_switch.is_engaged:
            note(EventType.ACTION_CANCELLED, "emergency stop before start")
            return STOPPED_MESSAGE

        # Only the type of an error is stored: its text may contain inputs.
        try:
            result = handler(*args, **kwargs)
        except (GenerationCancelled, KeyboardInterrupt) as error:
            note(
                EventType.ACTION_CANCELLED,
                "cancelled while running",
                error=type(error).__name__,
            )
            raise
        except BaseException as error:
            note(
                EventType.ACTION_FAILED,
                "raised an error",
                error=type(error).__name__,
            )
            raise

        outcome = "completed"

        if self.kill_switch.is_engaged:
            outcome = "completed, stop pressed while running"

        if not note(EventType.ACTION_COMPLETED, outcome):
            return f"{result}\n{AUDIT_OUTCOME_WARNING}"

        return result

    def _require(self, event_type: EventType, outcome: str, **details) -> None:
        try:
            self.audit_log.record(event_type, outcome, **details)
        except AuditError as error:
            raise _NotRecorded from error

    def _note(self, event_type: EventType, outcome: str, **details) -> bool:
        try:
            self.audit_log.record(
                event_type, outcome, keep_on_failure=True, **details
            )
        except AuditError:
            return False

        return True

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
