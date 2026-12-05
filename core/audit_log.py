"""ATHENA's central action audit log.

Ordinary application code: it never asks the AI model for anything and is not
registered as a tool. It can add and read records. It offers no way to change
or delete them, and the database itself rejects both.

Tool inputs, tool results and conversation text are never recorded.

Read the latest records with:  python -m core.audit_log
"""

import logging
import re
import sqlite3
import sys
from collections.abc import Callable
from contextlib import closing
from dataclasses import astuple, dataclass, fields
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from threading import RLock
from uuid import uuid4


logger = logging.getLogger(__name__)

DEFAULT_PATH = Path(__file__).resolve().parents[1] / "logs" / "athena_audit.sqlite3"
REDACTED = "[REDACTED]"
MAX_TEXT = 200
MAX_PENDING = 1000


class EventType(StrEnum):
    ACTION_REQUESTED = "action_requested"
    APPROVAL_REQUESTED = "approval_requested"
    APPROVAL_GRANTED = "approval_granted"
    APPROVAL_DENIED = "approval_denied"
    ACTION_STARTED = "action_started"
    ACTION_COMPLETED = "action_completed"
    ACTION_FAILED = "action_failed"
    ACTION_CANCELLED = "action_cancelled"
    ACTION_REJECTED = "action_rejected"
    KILL_SWITCH_ACTIVATED = "kill_switch_activated"
    KILL_SWITCH_RESET = "kill_switch_reset"


class AuditError(Exception):
    """A record could not be written or read."""


@dataclass(frozen=True)
class AuditEvent:
    event_id: str
    timestamp: str
    event_type: str
    action: str | None
    permission: str | None
    outcome: str
    error: str | None
    operation_id: str


COLUMNS = ", ".join(field.name for field in fields(AuditEvent))
PLACEHOLDERS = ", ".join("?" for _ in fields(AuditEvent))

SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS audit_events (
        sequence INTEGER PRIMARY KEY AUTOINCREMENT,
        event_id TEXT NOT NULL UNIQUE,
        timestamp TEXT NOT NULL,
        event_type TEXT NOT NULL,
        action TEXT,
        permission TEXT,
        outcome TEXT NOT NULL,
        error TEXT,
        operation_id TEXT NOT NULL
    )
    """,
    """
    CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_events
    BEGIN SELECT RAISE(ABORT, 'audit records cannot be changed'); END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_events
    BEGIN SELECT RAISE(ABORT, 'audit records cannot be deleted'); END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS audit_no_replace BEFORE INSERT ON audit_events
    WHEN EXISTS (
        SELECT 1 FROM audit_events
        WHERE event_id = NEW.event_id OR sequence = NEW.sequence
    )
    BEGIN SELECT RAISE(ABORT, 'audit records cannot be replaced'); END
    """,
)

# Safety net only: the main protection is that inputs are never recorded.
SECRET_PATTERNS = (
    re.compile(r"-----BEGIN[A-Z ]*PRIVATE KEY-----.*", re.DOTALL),
    re.compile(
        r"(?i)(password|passwd|pwd|secret|token|api[_-]?key|authorization|cookie)"
        r"[\"']?\s*[:=]\s*(?:bearer\s+|basic\s+)?(\"[^\"]*\"|'[^']*'|[^\s,;&]+)"
    ),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+"),
    re.compile(r"(?<=://)[^/\s:@]+:[^/\s@]+(?=@)"),
    re.compile(r"(gh[pousr]_|github_pat_|sk-|xox[abprs]-|AIza)[A-Za-z0-9_-]{8,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    # Any long run mixing letters and digits is treated as a possible key.
    re.compile(
        r"(?<![A-Za-z0-9+/_-])(?=[A-Za-z0-9+/_-]*\d)(?=[A-Za-z0-9+/_-]*[A-Za-z])"
        r"[A-Za-z0-9+/_-]{24,}={0,2}"
    ),
)
SAFE_NAME = re.compile(r"[A-Za-z0-9_.-]{1,40}")


def redact(text: str | None) -> str | None:
    """Remove anything that looks like a secret, and keep text short."""
    if text is None:
        return None

    cleaned = str(text)

    for pattern in SECRET_PATTERNS:
        cleaned = pattern.sub(REDACTED, cleaned)

    cleaned = "".join(c if c.isprintable() else " " for c in cleaned)
    return cleaned[:MAX_TEXT]


def safe_name(name: object) -> str:
    """Describe a name that did not come from a registered tool.

    Such a name may be written by an AI model, so free text is not stored.
    """
    if isinstance(name, str) and SAFE_NAME.fullmatch(name):
        return redact(name)

    return "<unrecognised name>"


def new_operation_id() -> str:
    """One ID shared by every event belonging to the same operation."""
    return uuid4().hex


def _print_error(message: str) -> None:
    print(message, file=sys.stderr)


class AuditLog:

    def __init__(
        self,
        db_path: str | Path | None = None,
        notify: Callable[[str], object] = _print_error,
    ):
        self.db_path = Path(db_path) if db_path is not None else DEFAULT_PATH
        self._notify = notify
        self._lock = RLock()
        # Outcomes that already happened but could not be written yet.
        self._pending: list[AuditEvent] = []

    @property
    def pending_count(self) -> int:
        with self._lock:
            return len(self._pending)

    def record(
        self,
        event_type: EventType,
        outcome: str,
        *,
        operation_id: str,
        action: str | None = None,
        permission: str | None = None,
        error: str | None = None,
        keep_on_failure: bool = False,
    ) -> str:
        """Write one event and return its ID. Raise AuditError if it fails.

        keep_on_failure is for things that have already happened: the record
        is held in memory and written before any later record.
        """
        event = AuditEvent(
            event_id=uuid4().hex,
            timestamp=datetime.now(timezone.utc).isoformat(timespec="microseconds"),
            event_type=EventType(event_type).value,
            action=redact(action),
            permission=permission,
            outcome=redact(outcome),
            error=redact(error),
            operation_id=operation_id,
        )

        with self._lock:
            try:
                self._write([*self._pending, event])
            except (sqlite3.Error, OSError) as failure:
                if keep_on_failure and len(self._pending) < MAX_PENDING:
                    self._pending.append(event)

                self._report(
                    f"AUDIT LOG ERROR: could not record {event.event_type} "
                    f"({type(failure).__name__}: {failure}). File: {self.db_path}"
                )
                raise AuditError("The audit log could not be written.") from failure

            self._pending.clear()

        return event.event_id

    def recent(self, limit: int = 20) -> list[AuditEvent]:
        """The latest events, oldest first."""
        rows = self._read(
            f"SELECT {COLUMNS} FROM audit_events ORDER BY sequence DESC LIMIT ?",
            (max(0, int(limit)),),
        )
        return rows[::-1]

    def events_for(self, operation_id: str) -> list[AuditEvent]:
        """Every event of one operation, in order."""
        return self._read(
            f"SELECT {COLUMNS} FROM audit_events "
            "WHERE operation_id = ? ORDER BY sequence",
            (operation_id,),
        )

    def _write(self, events: list[AuditEvent]) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        with closing(sqlite3.connect(self.db_path, timeout=2.0)) as connection:
            with connection:  # all or nothing
                for statement in SCHEMA:
                    connection.execute(statement)

                connection.executemany(
                    f"INSERT INTO audit_events ({COLUMNS}) VALUES ({PLACEHOLDERS})",
                    [astuple(event) for event in events],
                )

    def _read(self, query: str, values: tuple) -> list[AuditEvent]:
        if not self.db_path.exists():
            return []

        address = f"{self.db_path.resolve().as_uri()}?mode=ro"

        try:
            with closing(sqlite3.connect(address, uri=True, timeout=2.0)) as connection:
                return [AuditEvent(*row) for row in connection.execute(query, values)]
        except sqlite3.Error as failure:
            self._report(f"AUDIT LOG ERROR: could not read ({failure}).")
            raise AuditError("The audit log could not be read.") from failure

    def _report(self, message: str) -> None:
        try:
            self._notify(message)
        except Exception:  # a broken display must not hide the failure
            logger.error(message)


class KillSwitchAudit:
    """Records what happens to a kill switch."""

    ACTION = "emergency_stop"

    def __init__(self, log: AuditLog):
        self.log = log

    def engaged(self, already: bool) -> None:
        self._keep(
            EventType.KILL_SWITCH_ACTIVATED,
            "already engaged" if already else "engaged",
            new_operation_id(),
        )

    def reset_requested(self) -> str:
        """Must succeed before a reset is allowed, so errors are not caught."""
        operation = new_operation_id()
        self.log.record(
            EventType.KILL_SWITCH_RESET,
            "requested",
            operation_id=operation,
            action=self.ACTION,
        )
        return operation

    def reset_finished(self, operation: str, outcome: str) -> None:
        self._keep(EventType.KILL_SWITCH_RESET, outcome, operation)

    def reset_refused(self, reason: str) -> None:
        self._keep(EventType.KILL_SWITCH_RESET, f"refused: {reason}", new_operation_id())

    def _keep(self, event_type: EventType, outcome: str, operation: str) -> None:
        try:
            self.log.record(
                event_type,
                outcome,
                operation_id=operation,
                action=self.ACTION,
                keep_on_failure=True,
            )
        except AuditError:
            pass  # already reported, and held for the next successful write


# The one log shared by the whole application.
CENTRAL_AUDIT_LOG = AuditLog()


def main() -> int:
    try:
        events = CENTRAL_AUDIT_LOG.recent(30)
    except AuditError:
        return 1

    print(f"Audit log: {CENTRAL_AUDIT_LOG.db_path}")

    if not events:
        print("No events recorded yet.")

    for event in events:
        details = [event.timestamp[:19], event.operation_id[:8], event.event_type,
                   event.action or "-", event.permission or "-", event.outcome]

        if event.error:
            details.append(f"error: {event.error}")

        print(" | ".join(details))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
