import sqlite3
from datetime import datetime
from threading import Thread

import pytest

from core.ai_provider import GenerationCancelled
from core.audit_log import (
    CENTRAL_AUDIT_LOG, REDACTED, AuditError, AuditLog, EventType,
    KillSwitchAudit, new_operation_id, redact, safe_name,
)
from core.kill_switch import CENTRAL_KILL_SWITCH, KillSwitch
from core.permissions import PermissionLevel
from core.tool_registry import (
    AUDIT_BLOCKED_MESSAGE, AUDIT_OUTCOME_WARNING, STOPPED_MESSAGE, ToolRegistry,
)


@pytest.fixture
def messages():
    return []


@pytest.fixture
def log(tmp_path, messages):
    return AuditLog(tmp_path / "audit.sqlite3", messages.append)


def make(log, level=PermissionLevel.CONFIRM, handler=lambda *a, **k: "done", answer="y"):
    switch = KillSwitch(KillSwitchAudit(log))
    registry = ToolRegistry(lambda _: answer, switch, log)
    registry.register("tool", level, handler)
    return registry, switch


def types(log):
    return [event.event_type for event in log.recent(100)]


def block(log):
    """Make the log impossible to write: a folder sits where the file should be."""
    original = log.db_path
    log.db_path = original.parent / "blocked"
    log.db_path.mkdir(exist_ok=True)
    return original


def test_event_has_identifiers_and_timestamp(log):
    operation = new_operation_id()
    first = log.record(EventType.ACTION_REQUESTED, "received", operation_id=operation,
                       action="tool", permission="CONFIRM")
    second = log.record(EventType.ACTION_STARTED, "starting", operation_id=operation)
    events = log.events_for(operation)
    assert [e.event_id for e in events] == [first, second] and first != second
    assert datetime.fromisoformat(events[0].timestamp).utcoffset().total_seconds() == 0
    assert (events[0].action, events[0].permission) == ("tool", "CONFIRM")


def test_records_survive_a_restart(log):
    log.record(EventType.ACTION_REQUESTED, "received", operation_id="one")
    assert len(AuditLog(log.db_path).recent()) == 1


def test_approved_action_can_be_traced_from_start_to_end(log):
    registry, _ = make(log)
    assert registry.execute("tool") == "done"
    assert types(log) == ["action_requested", "approval_requested", "approval_granted",
                          "action_started", "action_completed"]
    assert len({e.operation_id for e in log.recent()}) == 1
    assert {e.permission for e in log.recent()} == {"CONFIRM"}


def test_independent_action_needs_no_approval_events(log):
    registry, _ = make(log, PermissionLevel.INDEPENDENT)
    registry.execute("tool")
    assert types(log) == ["action_requested", "action_started", "action_completed"]


@pytest.mark.parametrize("level", [PermissionLevel.CONFIRM, PermissionLevel.EXPLICIT_APPROVAL])
def test_denied_approval(log, level):
    ran = []
    registry, _ = make(log, level, lambda: ran.append(1), answer="n")
    registry.execute("tool")
    assert types(log) == ["action_requested", "approval_requested", "approval_denied"]
    assert ran == []


def test_failure_records_only_the_error_type(log):
    def broken(value):
        raise ValueError(f"could not use {value}")

    registry, _ = make(log, handler=broken)
    with pytest.raises(ValueError):
        registry.execute("tool", "very private words")
    last = log.recent()[-1]
    assert (last.event_type, last.error) == ("action_failed", "ValueError")
    assert b"very private words" not in log.db_path.read_bytes()


def test_inputs_and_results_are_never_stored(log):
    registry, _ = make(log, handler=lambda *a, **k: "secret diary result")
    registry.execute("tool", "private note", password="open sesame")
    data = log.db_path.read_bytes()
    for text in (b"private note", b"open sesame", b"secret diary result"):
        assert text not in data


@pytest.mark.parametrize("error", [GenerationCancelled, KeyboardInterrupt])
def test_cancelled_while_running(log, error):
    def cancelled():
        raise error()

    registry, switch = make(log, handler=cancelled)
    with pytest.raises(error):
        registry.execute("tool")
    assert types(log)[-1] == "action_cancelled"
    assert switch.active_count == 0


def test_stop_during_approval_is_traced(log):
    switch = KillSwitch(KillSwitchAudit(log))
    registry = ToolRegistry(lambda _: switch.engage() and "" or "y", switch, log)
    registry.register("tool", PermissionLevel.CONFIRM, lambda: "done")
    assert registry.execute("tool") == STOPPED_MESSAGE
    assert types(log) == ["action_requested", "approval_requested",
                          "kill_switch_activated", "action_cancelled"]


def test_rejected_attempts(log):
    registry, switch = make(log)
    registry.execute("delete_audit_log")
    switch.engage()
    registry.execute("tool")
    rejected = [e for e in log.recent() if e.event_type == "action_rejected"]
    assert [e.outcome for e in rejected] == ["unknown tool", "emergency stop engaged"]


def test_free_text_tool_names_are_not_stored(log):
    registry, _ = make(log)
    registry.execute("please remember that my pin is 4321")
    registry.execute(["not", "text"])
    assert {e.action for e in log.recent()} == {"<unrecognised name>"}


def test_kill_switch_activation_and_reset(log):
    switch = KillSwitch(KillSwitchAudit(log))
    switch.engage()
    switch.engage()
    switch.reset()
    assert [(e.event_type, e.outcome) for e in log.recent()] == [
        ("kill_switch_activated", "engaged"),
        ("kill_switch_activated", "already engaged"),
        ("kill_switch_reset", "requested"),
        ("kill_switch_reset", "reset"),
    ]


def test_refused_reset_is_recorded(log):
    switch = KillSwitch(KillSwitchAudit(log))
    switch.register(lambda: None)
    switch.engage()
    with pytest.raises(RuntimeError, match="still active"):
        switch.reset()
    assert log.recent()[-1].outcome == "refused: operations active"


def test_central_switch_is_audited():
    CENTRAL_KILL_SWITCH.engage()
    CENTRAL_KILL_SWITCH.reset()
    assert types(CENTRAL_AUDIT_LOG)[0] == "kill_switch_activated"
    assert ToolRegistry().audit_log is CENTRAL_AUDIT_LOG


def test_press_during_reset_keeps_the_stop(log):
    class PressesAgain(KillSwitchAudit):
        def reset_requested(self):
            operation = super().reset_requested()
            switch.engage()
            return operation

    switch = KillSwitch(PressesAgain(log))
    switch.engage()
    with pytest.raises(RuntimeError, match="pressed"):
        switch.reset()
    assert switch.is_engaged


@pytest.mark.parametrize("level", list(PermissionLevel))
def test_nothing_runs_when_the_log_cannot_be_written(log, messages, level):
    ran, asked = [], []
    switch = KillSwitch()
    registry = ToolRegistry(lambda p: asked.append(p) or "y", switch, log)
    registry.register("tool", level, lambda: ran.append(1) or "done")
    block(log)
    assert registry.execute("tool") == AUDIT_BLOCKED_MESSAGE
    assert ran == [] and asked == [] and switch.active_count == 0
    assert "AUDIT LOG ERROR" in messages[0]


@pytest.mark.parametrize("failing", ["approval_granted", "action_started"])
def test_a_failure_just_before_running_blocks(log, monkeypatch, failing):
    ran = []
    write = log._write

    def flaky(events):
        if events[-1].event_type == failing:
            raise sqlite3.OperationalError("disk full")
        write(events)

    monkeypatch.setattr(log, "_write", flaky)
    registry, _ = make(log, handler=lambda: ran.append(1) or "done")
    assert registry.execute("tool") == AUDIT_BLOCKED_MESSAGE
    assert ran == []


def test_lost_outcome_is_reported_then_written_first(log, messages):
    original = log.db_path

    def tool():
        block(log)
        return "done"

    registry, _ = make(log, handler=tool)
    result = registry.execute("tool")
    assert result.startswith("done") and AUDIT_OUTCOME_WARNING in result
    assert log.pending_count == 1 and messages
    assert registry.execute("tool") == AUDIT_BLOCKED_MESSAGE
    log.db_path = original
    log.record(EventType.ACTION_REQUESTED, "received", operation_id="next")
    assert log.pending_count == 0
    assert types(log)[-2:] == ["action_completed", "action_requested"]


def test_stop_still_works_when_the_log_is_broken_but_reset_is_refused(log, messages):
    stopped = []
    switch = KillSwitch(KillSwitchAudit(log))
    switch.register(lambda: stopped.append(1))
    block(log)
    assert switch.engage() == []
    assert switch.is_engaged and stopped and messages
    switch.unregister(1)
    with pytest.raises(RuntimeError, match="audit log"):
        switch.reset()
    assert switch.is_engaged


def test_corrupt_database_is_reported(log, messages):
    log.db_path.write_bytes(b"this is not a database" * 100)
    with pytest.raises(AuditError):
        log.record(EventType.ACTION_REQUESTED, "received", operation_id="x")
    with pytest.raises(AuditError):
        log.recent()
    assert len(messages) == 2


def test_broken_display_still_raises(tmp_path):
    def broken(_):
        raise RuntimeError("no screen")

    log = AuditLog(tmp_path, broken)
    with pytest.raises(AuditError):
        log.record(EventType.ACTION_REQUESTED, "received", operation_id="x")


@pytest.mark.parametrize("statement", [
    "UPDATE audit_events SET outcome = 'changed'",
    "DELETE FROM audit_events",
    "INSERT OR REPLACE INTO audit_events SELECT * FROM audit_events",
    "INSERT OR REPLACE INTO audit_events "
    "(event_id, timestamp, event_type, outcome, operation_id) "
    "SELECT event_id, 't', 'x', 'changed', 'o' FROM audit_events",
])
def test_database_rejects_changes(log, statement):
    log.record(EventType.ACTION_REQUESTED, "received", operation_id="x")
    before = log.recent()
    connection = sqlite3.connect(log.db_path)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(statement)
    finally:
        connection.close()
    assert log.recent() == before


def test_no_modification_interface():
    public = {name for name in dir(AuditLog) if not name.startswith("_")}
    assert public == {"events_for", "pending_count", "recent", "record"}


def test_query_values_cannot_inject_sql(log):
    log.record(EventType.ACTION_REQUESTED, "x'); DROP TABLE audit_events;--",
               operation_id="a' OR '1'='1")
    assert log.events_for("zzz' OR '1'='1") == []
    assert len(log.recent()) == 1


# Secret-shaped samples are assembled while running, so none sit in this file.
def samples():
    body = "Ab3d" * 9
    return [
        ("gh" + "p_" + body, body),
        ("pass" + "word=" + "open-sesame", "open-sesame"),
        ('api_' + 'key: "' + "two words here" + '"', "two words here"),
        ("Authorization: Bear" + "er abc.def.ghi", "abc.def.ghi"),
        ("https://me:letmein" + "@" + "host.test/x", "letmein"),
        ("AK" + "IA" + "ABCDEFGH12345678", "ABCDEFGH12345678"),
        ("-----BEGIN " + "PRIVATE KEY-----\nxyzzy", "xyzzy"),
        ("value " + "q9Z" * 12, "q9Z" * 12),
    ]


@pytest.mark.parametrize("index", range(len(samples())))
def test_secrets_are_redacted_before_storage(log, index):
    text, secret = samples()[index]
    assert secret not in redact(text) and REDACTED in redact(text)
    log.record(EventType.ACTION_FAILED, text, operation_id="x", action=text, error=text)
    assert secret.encode() not in log.db_path.read_bytes()


def test_ordinary_text_is_kept():
    for text in ("get_time", "delete_file", "emergency stop before start", "ValueError"):
        assert redact(text) == text
    assert safe_name("send_email") == "send_email"
    assert len(redact("word " * 100)) == 200


def test_many_threads_can_record(log):
    workers = [Thread(target=lambda: [log.record(
        EventType.ACTION_REQUESTED, "received", operation_id="t") for _ in range(10)])
        for _ in range(5)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    assert len(log.events_for("t")) == 50
