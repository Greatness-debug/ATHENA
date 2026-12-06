"""Manual check against the real local model.

Run with:  python -m tests.manual_ollama_check
It takes a few minutes and asks you to press the emergency shortcut once.
"""

import http.client
import json
import time
from threading import Event, Timer

from core.ai_provider import ChatMessage, GenerationCancelled
from core.assistant import AssistantEngine
from core.identity import load_identity
from core.kill_switch import CENTRAL_KILL_SWITCH, KillSwitchEngaged
from core.ollama_provider import (
    LOOPBACK, OllamaError, OllamaProvider, load_settings,
)
from ui.emergency_hotkey import EmergencyStopListener, load_hotkey
from ui.text_chat import clean

RESULTS: list[bool] = []


def check(label: str, passed: bool, detail: str = "") -> None:
    RESULTS.append(passed)
    print(f"{'PASS' if passed else 'FAIL'}: {label}" + (f" ({detail})" if detail else ""))


def unload(provider: OllamaProvider) -> None:
    """Ask Ollama to drop the model, so the next reply is a cold start."""
    connection = http.client.HTTPConnection(LOOPBACK, provider.port, timeout=30)
    try:
        body = json.dumps({"model": provider.settings.model, "keep_alive": 0})
        connection.request("POST", "/api/generate", body)
        connection.getresponse().read()
    except OSError:
        pass  # the next request reports the real problem
    finally:
        connection.close()
    time.sleep(2)


def ask(engine: AssistantEngine, question: str) -> str:
    print(f"\n> {question}\n", end="")
    parts = []
    for chunk in engine.stream(question):
        parts.append(chunk)
        print(clean(chunk), end="", flush=True)
    print()
    return "".join(parts)


def describe(metrics: dict) -> str:
    seconds = metrics.get("eval_duration", 0) / 1e9
    speed = metrics.get("eval_count", 0) / seconds if seconds else 0
    return (f"first words after {metrics.get('first_text_seconds') or 0:.2f}s, "
            f"load {metrics.get('load_duration', 0) / 1e9:.2f}s, "
            f"total {metrics.get('total_duration', 0) / 1e9:.2f}s, "
            f"{metrics.get('eval_count', 0)} tokens at {speed:.2f} tokens/s")


def wait_for_reset() -> None:
    while input("\nType RESET to release the emergency stop: ").strip() != "RESET":
        pass
    CENTRAL_KILL_SWITCH.reset()


def server_stop_check(provider: OllamaProvider) -> None:
    """Cancel a long reply, then see whether the next one has to queue behind it."""
    print("\nCancelling a long reply (automatic)...")
    cancel = Event()
    pieces = 0
    story = [ChatMessage("user", "Write a very long, detailed story about a hill.")]
    try:
        for _ in provider.stream(story, cancel):
            pieces += 1
            if pieces == 20:
                cancel.set()
    except GenerationCancelled:
        pass
    provider.generate([ChatMessage("user", "Reply with the single word ready.")])
    delay = provider.last_metrics["first_text_seconds"]
    check("next reply is not stuck behind a cancelled one",
          cancel.is_set() and delay < 15, f"it started after {delay:.2f}s")


def emergency_stop_check(engine: AssistantEngine, label: str) -> None:
    saved = len(engine.conversation.messages)
    pressed: list[float] = []
    stamp = CENTRAL_KILL_SWITCH.register(lambda: pressed.append(time.monotonic()))
    print(f"\n*** When the numbers start appearing (it takes about two minutes), press {label}. ***")
    try:
        reply = ask(engine, "Write the whole numbers from 1 to 800 in order, "
                            "separated by spaces. Add nothing else.")
        check("emergency stop interrupted a long reply", False,
              f"the reply ended by itself after {len(reply.split())} words; "
              "either the key was not pressed in time or the model refused")
    except GenerationCancelled:
        delay = time.monotonic() - pressed[0] if pressed else -1
        check("emergency stop interrupted a long reply", bool(pressed),
              f"stopped {delay:.2f}s after the press")
    finally:
        CENTRAL_KILL_SWITCH.unregister(stamp)
    check("stopped turn was not saved", len(engine.conversation.messages) == saved)
    try:
        engine.respond("Hello")
        check("new messages rejected while stopped", False)
    except KillSwitchEngaged:
        check("new messages rejected while stopped", True)


def waiting_stop_check(engine: AssistantEngine, provider: OllamaProvider) -> None:
    print("\nStopping while the model is still loading (automatic)...")
    unload(provider)
    saved = len(engine.conversation.messages)
    pressed: list[float] = []

    def press() -> None:
        pressed.append(time.monotonic())
        CENTRAL_KILL_SWITCH.engage()

    timer = Timer(1.0, press)
    timer.start()
    try:
        engine.respond("Say hello.")
        check("stop before the first word", False, "a reply arrived within 1 second")
    except GenerationCancelled:
        delay = time.monotonic() - pressed[0]
        check("stop before the first word", delay < 2, f"returned after {delay:.2f}s")
    finally:
        timer.cancel()
    check("nothing saved", len(engine.conversation.messages) == saved)


def main() -> bool:
    settings = load_settings()
    provider = OllamaProvider(settings)
    engine = AssistantEngine(provider, load_identity())
    hotkey, warning = load_hotkey()
    listener = EmergencyStopListener(hotkey)

    if warning:
        print(f"WARNING: {warning}")
    if not listener.start():
        print(f"FAIL: {listener.error}")
        return False

    try:
        print(f"Model: {settings.model} on {LOOPBACK}:{provider.port}")
        unload(provider)
        reply = ask(engine, "In two sentences, what is a kill switch?")
        cold = dict(provider.last_metrics)
        check("answers a normal prompt", bool(reply.strip()))
        check("reply streams in pieces", cold["text_chunks"] > 1,
              f"{cold['text_chunks']} pieces")
        check("no thinking output", cold["thinking_chunks"] == 0
              and "<think" not in reply.lower(),
              f"{cold['thinking_chunks']} thinking pieces received")

        reply = ask(engine, "What is your name? Answer in one sentence.")
        check("follows ATHENA's instructions", "athena" in reply.lower())

        ask(engine, "My favourite fruit is mango. Reply with just OK.")
        reply = ask(engine, "What is my favourite fruit?")
        check("remembers earlier turns", "mango" in reply.lower())

        ask(engine, "Explain in five sentences why testing software matters.")
        warm = dict(provider.last_metrics)

        server_stop_check(provider)

        emergency_stop_check(engine, hotkey.label)
        wait_for_reset()
        reply = ask(engine, "Reply with the single word ready.")
        check("recovers after reset", bool(reply.strip()))

        waiting_stop_check(engine, provider)
        wait_for_reset()
        check("recovers again", bool(ask(engine, "Say hello.").strip()))

        print("\n=== Timings ===")
        print(f"Cold start: {describe(cold)}")
        print(f"Warm reply: {describe(warm)}")
        print("Earlier benchmark: 16.98 tokens/s, load 9.98s (one short prompt)")
    except OllamaError as error:
        check("local model reachable", False, str(error))
    finally:
        listener.stop()

    return bool(RESULTS) and all(RESULTS)


if __name__ == "__main__":
    print("\nRESULT:", "PASSED" if main() else "FAILED")
