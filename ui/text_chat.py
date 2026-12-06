"""A typed conversation with ATHENA in the terminal."""

import sys
import unicodedata
from collections.abc import Callable
from contextlib import closing

from core.ai_provider import GenerationCancelled
from core.assistant import AssistantEngine
from core.kill_switch import KillSwitchEngaged
from core.ollama_provider import OllamaError


STOPPED_HELP = (
    "[Emergency stop is engaged. Type /exit, then choose 4 to reset it.]"
)


def clean(text: str) -> str:
    """Stop model text from sending control codes to the terminal."""
    return "".join(
        c for c in text if c in "\n\t" or unicodedata.category(c) != "Cc"
    )


def run_chat(
    engine: AssistantEngine,
    read: Callable[[str], str] = input,
    out=None,
) -> None:
    out = out if out is not None else sys.stdout
    name = engine.identity.name

    def say(text: str) -> None:
        out.write(text + "\n")
        out.flush()

    say(f"\nTalking to {name}. /new starts fresh, /exit returns to the menu.")
    say("Ctrl+C cancels a reply. The emergency shortcut stops everything.")

    while True:
        try:
            text = read("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            break

        if not text:
            continue

        if text.lower() == "/exit":
            break

        if text.lower() == "/new":
            engine.new_conversation()
            say("Started a fresh conversation.")
        elif text.startswith("/"):
            say("Unknown command. Use /new or /exit.")
        else:
            _answer(engine, text, out, say)


def _answer(engine: AssistantEngine, text: str, out, say) -> None:
    try:
        with closing(engine.stream(text)) as chunks:
            out.write(f"{engine.identity.name}: ")
            out.flush()

            for chunk in chunks:
                out.write(clean(chunk))
                out.flush()

        say("")

        if getattr(engine.provider, "last_metrics", {}).get("done_reason") == "length":
            say("[The reply reached the model's length limit. /new frees space.]")

    except KillSwitchEngaged:
        say(STOPPED_HELP)
    except GenerationCancelled:
        say("\n[Reply stopped. Nothing from this turn was saved.]")

        if engine.kill_switch.is_engaged:
            say(STOPPED_HELP)
    except KeyboardInterrupt:
        say("\n[Reply cancelled. Nothing from this turn was saved.]")
    except OllamaError as error:
        say(f"\n[{error} Nothing from this turn was saved.]")
