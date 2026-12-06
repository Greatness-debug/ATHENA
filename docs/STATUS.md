# ATHENA — Status

Plans are in `ROADMAP.md`. This file records what has actually been built.

## Completed and committed

| Milestone | Commit |
|---|---|
| Foundation: identity, permissions, tool registry, AI provider interface, conversation manager, memory store, system prompt, assistant engine | up to `13c2e53` |
| ATHENA-CORE-001: streaming replies and cancellation | `d540ced` |
| Approval prompt shows tool inputs | `a93d529` |
| ATHENA-SEC-001: central kill switch | `2b0b921` |
| ATHENA-SEC-001B (also issued as SEC-003): emergency hotkey, Ctrl+Alt+Shift+K | `85f7bed` |
| ATHENA-SEC-002: Gitleaks secret protection and audit | `e78242b` |
| ATHENA-SEC-004: action audit log | `e401433` |

## Current: ATHENA-AI-001, local Qwen through Ollama

Code, automated tests and real-model verification complete. Commit pending.

- Chat: `python main.py`, option 5. Settings: `config/model.json`.
- Real-model check: `python -m tests.manual_ollama_check`.

Verified on the Dell Precision 5560 with Ollama 0.40.19 and `qwen3.5:4b-q4_K_M`
(2026-12-06, final run: PASSED):

- Normal answer, streamed in pieces, no thinking output received.
- Follows ATHENA's system instructions and remembers earlier turns.
- The emergency shortcut stopped a long reply, the turn was not saved, new
  messages were refused, and ATHENA worked again after a manual reset.
- A stop while the model was still loading returned in about 0.2 seconds.
- After a cancelled long reply, the next reply started in about 0.5 seconds,
  so Ollama was not left generating the old one.

Measured speed, compared with the first benchmark (16.98 tokens/s, 9.98 s load):

| | First words | Load | Speed |
|---|---|---|---|
| Cold start | 7.88 s | 7.25 s | 17.55 tokens/s |
| Warm reply | 0.41 s | 0.01 s | 14.21 tokens/s |

Speed varies from reply to reply (12 to 17.5 tokens/s across runs). One earlier
cold start, straight after the first model load, took about 41 s to first
words; later cold starts did not repeat it.

## Pending

- Voice, wake word and speech (not started).
- Desktop interface and orb (not started).
- Memory is not yet connected to conversations.
- The model cannot use tools.

## Known limitations

- A stop closes the connection to Ollama. How quickly Ollama then stops
  generating depends on Ollama.
- Cancellation is checked about 20 times a second; it is not instantaneous.
- Context is 4,096 tokens. In long chats Ollama may drop older messages; use `/new`.
- Conversations are lost when ATHENA closes.
- Model replies are not recorded in the audit log.
- The model can be wrong, and may claim things it cannot do.
- Another program on this computer could pose as Ollama on port 11434.
- Cloud models are refused by name and by response marker. For a second
  safeguard, set `"disable_ollama_cloud": true` in Ollama's `server.json`.
- Names and documents other than this file may still say JARVIS.
