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
| ATHENA-AI-001: local Qwen through Ollama (text chat) | `c7bf5e7` |

## Current: ATHENA-VOICE-001, push-to-talk voice

Manual voice check on the laptop: **PASSED**. Windows tests and the security audit
have passed. Outstanding before the commit: a Gitleaks scan of the final staged
files, and the commit itself (see "Verified" and "Outstanding" below).

What it does: hold the push-to-talk key, speak, let go. ATHENA recognises the
speech, sends the text to Qwen through the existing assistant engine, and
speaks the answer sentence by sentence while it is still being written.

| Part | Technology | Notes |
|---|---|---|
| Microphone and speakers | `sounddevice` (MIT) | Opens the microphone only while the key is held |
| Speech recognition | `faster-whisper` (MIT), model `small.en`, int8 on the CPU | English only; never uses the graphics card |
| Voice | `kokoro-onnx` (MIT) with the Kokoro 82M model (Apache 2.0), voice `bf_alice+af_heart` (a blend of two Kokoro voices: British, warm, female), int8 model | On the CPU through ONNX Runtime |
| Push-to-talk key | Ctrl+Alt+V (hold) | Registered with Windows only while voice mode is open |

Code layout (`voice/`): `audio_input.py` (microphone and the `VoiceInput`
interface a wake-word listener will implement later), `push_to_talk.py`,
`speech_to_text.py`, `speech_output.py` (voice and playback interfaces),
`speech_pipeline.py` (sentence-by-sentence speaking), `session.py` (one spoken
turn), `settings.py`, `setup_models.py`. Terminal screen: `ui/voice_chat.py`.
The text chat (menu option 5) is unchanged. Voice is menu option 6.

Installation (needs the internet once):

1. `pip install -r requirements-voice.txt`
2. `python -m voice.setup_models` downloads the speech models (about 0.6 GB)
   into `models/`, which Git ignores.

After that, no internet is needed. The speech engines are loaded from disk only.

Configuration: `config/voice.json` (push-to-talk key, microphone and speaker
choice, model names, voice name, speed, limits). It has no setting for a web
address or account.

Manual verification: `python -m tests.manual_voice_check`. If anything other than
the check's own timer stops her (for example a stray key press), the check reports
INCONCLUSIVE and never counts it as a pass. Press no keys during step 4.

### Verified on the Dell Precision 5560 (2026-12-06)

| Check | Result |
|---|---|
| Manual voice check, controlled run (22:26) | PASSED |
| Approved voice | `bf_alice+af_heart` (female voice heard) |
| Automatic cancellation (the check's own timer, no key pressed) | Sound stopped 0.16 s after the stop |
| Real emergency shortcut, Ctrl+Alt+Shift+K, while she speaks | PASSED; stopped turn not saved; nothing spoken after the stop |
| Three spoken turns, text mode | Understood correctly; text mode still works |
| First sound after letting go of the key, pooled | **6.64 s average over 8 spoken trials** in 3 runs (range 5.08 to 8.88 s). Before the speed fixes: 8.94 s |
| Last controlled run | Recognition 1.77 s, Qwen first word 1.58 s, first sound 6.86 s (average of 3) |
| Qwen after being unloaded (cold start) | 12.45 s and 19.22 s to the first word, once; 1.2 to 1.6 s afterwards |
| Windows test suite, `python -m pytest -v` | 353 passed, 0 failed (26.86 s) |
| `python -m security.audit` | PASS: repository private, no sensitive file names, Gitleaks clean on 78 current files and 16 commits, fake-secret test blocked and redacted |
| Gitleaks 8.30.1 on the staged changes (22:34, before the final file list was fixed) | No leaks found |
| Retention: audio files and spoken sentences | No audio files found in the project; no spoken test sentences found in the audit log |

### Outstanding (not yet done)

- Gitleaks on the final set of files to be committed.
- The commit. Not committed or pushed.

Known limitations:

- Stopping is quick but not instant. Speech recognition cannot be cut in the
  middle of a piece of speech; a stop abandons its result and the turn ends at once.
- If speech is stopped or fails after Qwen finished writing, that turn is
  removed from the conversation, but Qwen has already seen the question.
- Whisper can mishear accents or noisy rooms. Kokoro's int8 model trades some
  voice quality for size and speed.
- Qwen and the speech engines share the processor. The first sound comes about 5 to 9 s after the key is released; a long first sentence takes longer to turn into sound. Speed optimisations are deferred.
- Replies can run 20 to 37 s of speech.
- Whisper can mishear single words; full sentences work better.
- Kokoro's text-to-phoneme step uses espeak-ng, which is GPL-licensed. Fine for
  private use; check before distributing ATHENA.
- Setup download addresses and model fingerprints are not pinned.

## Reference: ATHENA-AI-001 real-model results

Complete.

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

- Wake-word activation and hands-free listening (not started).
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
