# ATHENA — Action Audit Log

## Location

`logs/athena_audit.sqlite3` inside the project folder, created automatically.
It is ignored by Git and kept separate from conversation memory.

Read the latest records: `python -m core.audit_log`

## What is recorded

Each event has an event ID, UTC timestamp, event type, action name, permission
level, outcome, error type and an operation ID linking related events.

Types: action requested, approval requested, granted and denied, action started,
completed, failed, cancelled and rejected, kill switch activated and reset.

## What is never recorded

Tool inputs, tool results, approval prompts, conversation text and error
messages. Only the error's type is kept. Unregistered tool names that are not
short plain identifiers are stored as `<unrecognised name>`. All text also
passes through a secret-pattern filter as a safety net.

## When writing fails

- The failure is printed.
- No tool runs unless its request, approval and start are recorded first.
- If a tool has already run, the result carries a warning. The outcome is held
  in memory and written before the next successful record.
- The emergency stop always works. Resetting it requires a successful record.

If the file is damaged, close ATHENA, rename the file (keep it as evidence) and
start again. A new log is created.

## Limitations

- Not tamper-proof. Anyone, or any program, with unrestricted access to this
  computer can delete or replace the file or remove its protections.
- Records held in memory after a write failure are lost if ATHENA closes.
- A crash during a tool leaves a start record with no outcome.
- A tool that returns an error message, without raising, counts as completed.
- Model replies and conversation cancellations are not audited.
- Kill switches other than the central one are only logged if given a recorder.
- The log is not encrypted and grows without automatic clean-up.
- A slow or stuck disk can delay the on-screen stop message by a few seconds; the stop itself happens first.
