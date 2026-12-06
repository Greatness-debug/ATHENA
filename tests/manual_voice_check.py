"""Manual check of ATHENA's voice on this laptop.

Run with:  python -m tests.manual_voice_check
You will hear ATHENA speak, speak to her, and press the emergency shortcut once.
"""

import time
from threading import Event, Timer

from core.ai_provider import GenerationCancelled
from core.identity import load_identity
from core.kill_switch import CENTRAL_KILL_SWITCH, KillSwitchEngaged
from core.assistant import AssistantEngine
from core.ollama_provider import OllamaError, OllamaProvider, load_settings
from ui.emergency_hotkey import EmergencyStopListener, load_hotkey
from ui.text_chat import clean
from ui.voice_chat import build_voice
from voice.errors import VoiceError
from voice.setup_models import missing_packages
from voice.speech_output import AudioPlayer

RESULTS: list[bool] = []
INCONCLUSIVE: list[str] = []
SPOKEN_TURNS = []

STOP_DELAY = 1.5  # seconds between the first sound and the check's own stop


def check(label: str, passed: bool, detail: str = "") -> None:
    RESULTS.append(passed)
    print(f"{'PASS' if passed else 'FAIL'}: {label}" + (f" ({detail})" if detail else ""))


def inconclusive(label: str, detail: str) -> None:
    """A check that could not be judged. It is never counted as a pass."""
    INCONCLUSIVE.append(label)
    print(f"INCONCLUSIVE: {label} ({detail})")


def judge_automatic_stop(stamp: list[float], now: float) -> tuple[str, str]:
    """Decide the automatic-stop check, once her speech has been cancelled.

    Only the check's own timer can pass it. If that timer never fired, some
    other stop (for example a key press) cancelled her first, and there is
    nothing to measure, so the answer is INCONCLUSIVE, never PASS or FAIL.
    """
    if not stamp:
        return "INCONCLUSIVE", (
            "the check's own timer did not fire, so another stop event cancelled her first, "
            "such as a key press. Run the check again and touch no key during step 4"
        )

    return "PASS", f"sound stopped {now - stamp[0]:.2f}s after the stop"


def final_verdict(results: list[bool], inconclusive_checks: list[str]) -> str:
    if not results or not all(results):
        return "FAILED"

    return "INCONCLUSIVE" if inconclusive_checks else "PASSED"


def schedule_automatic_stop(started: Event, stamp: list[float], engage, abort: Event, delay: float = STOP_DELAY) -> Timer:
    """After her first sound plus delay, note the time and stop. Does nothing if aborted."""

    def press() -> None:
        give_up = time.monotonic() + 30

        while not started.wait(0.05):
            if abort.is_set():
                return  # the turn ended before she made a sound

            if time.monotonic() >= give_up:
                break

        if abort.wait(delay):
            return  # the turn already ended some other way; never stop a later step

        stamp.append(time.monotonic())
        engage()

    timer = Timer(0, press)
    timer.start()
    return timer


def yes(question: str) -> bool:
    return input(f"{question} (y/n): ").strip().lower().startswith("y")


class Watching(AudioPlayer):
    """Passes sound to the real player and notes when speech starts."""

    def __init__(self, real: AudioPlayer):
        self.real, self.started, self.plays = real, Event(), 0

    def play(self, clip, cancel):
        self.plays += 1
        self.started.set()
        self.real.play(clip, cancel)

    def stop(self):
        self.real.stop()


def wait_for_reset() -> None:
    while input("\nType RESET to release the emergency stop: ").strip() != "RESET":
        pass
    CENTRAL_KILL_SWITCH.reset()


def latency(session) -> str:
    t = session.last_timings
    parts = [f"spoke for {t.recorded:.1f}s", f"recognised in {t.transcribe:.2f}s"]
    if t.first_text is not None:
        parts.append(f"Qwen's first word {t.first_text:.2f}s after the question")
    if t.first_sentence is not None and t.first_clip is not None:
        parts.append(f"first sentence written at {t.first_sentence:.1f}s, turned into sound at {t.first_clip:.1f}s")
    if t.first_audio is not None:
        parts.append(f"first sound {t.first_audio:.2f}s after you let go")
    return ", ".join(parts + [f"total {t.total:.1f}s"])


def main() -> bool:
    missing = missing_packages()
    if missing:
        print(f"FAIL: install the voice packages first: pip install {' '.join(missing)}")
        return False

    engine = AssistantEngine(OllamaProvider(load_settings()), load_identity())
    session, key = build_voice(engine)
    real_player = session.player
    watcher = session.player = Watching(real_player)
    hotkey, _ = load_hotkey()
    listener = EmergencyStopListener(hotkey)

    if not listener.start():
        print(f"FAIL: {listener.error}")
        return False

    try:
        started = time.monotonic()
        session.prepare()
        print(f"Speech models loaded in {time.monotonic() - started:.1f}s")
        key.start()

        print("\n1. Listen for ATHENA's voice...")
        clip = session.synthesizer.synthesize("Good evening. This is ATHENA, speaking from this laptop.", Event())
        real_player.play(clip, Event())
        check("a female voice was heard", yes("Did you hear a calm female voice?"))

        print("\n2. A typed question, answered aloud...")
        session.on_text = lambda text: print(clean(text), end="", flush=True)
        session.speak_answer_to("In two sentences, introduce yourself.")
        print()
        check("Qwen's answer was spoken", yes("Did ATHENA speak the answer she wrote?") and watcher.plays > 0)
        print(f"   {latency(session)}")

        print(f"\n3. Three spoken turns. Hold {key.label}, speak, and let go.")
        session.on_text = lambda text: print(clean(text), end="", flush=True)
        session.on_heard = lambda text: print(f"\nYou said: {clean(text)}\n{engine.identity.name}: ", end="", flush=True)
        for number in (1, 2, 3):
            for attempt in (1, 2):
                print(f"\nTurn {number}: hold {key.label} and say a full sentence, e.g. 'What is mechanical engineering?'")
                try:
                    outcome = session.listen_and_reply()
                except GenerationCancelled:
                    # An emergency stop (a key press) ended the turn. That is not a result either way.
                    inconclusive(f"spoken turn {number}", "an emergency stop interrupted it. Press only the talk key in this step")
                    wait_for_reset()
                    continue
                except (VoiceError, OllamaError) as error:
                    check(f"spoken turn {number}", False, str(error))
                    break
                print()
                if outcome != "answered":
                    check(f"spoken turn {number}", False, "nothing was heard")
                    break
                print(f"   {latency(session)}")
                SPOKEN_TURNS.append(session.last_timings)
                if yes("Was what she heard right?"):
                    check(f"spoken turn {number} understood correctly", True)
                    break
                if attempt == 2:
                    check(f"spoken turn {number} understood correctly", False)
                else:
                    print("Let's try that once more.")

        print("\n4. Emergency stop while she speaks (automatic, 1.5 s after she starts).")
        print("   DO NOT PRESS ANY KEYS in this step. The check stops her by itself.")
        watcher.started.clear()
        saved = len(engine.conversation.messages)
        stamp: list[float] = []

        abort = Event()
        schedule_automatic_stop(watcher.started, stamp, CENTRAL_KILL_SWITCH.engage, abort)
        try:
            session.speak_answer_to("Explain in at least eight sentences how a bicycle works.")
            check("automatic stop interrupted speech", False, "she finished first")
        except GenerationCancelled:
            status, detail = judge_automatic_stop(stamp, time.monotonic())

            if status == "PASS":
                check("automatic stop interrupted speech", True, detail)
            else:
                inconclusive("automatic stop interrupted speech", detail)
        finally:
            abort.set()
        plays = watcher.plays
        time.sleep(1.0)
        check("nothing spoken after the stop", watcher.plays == plays)
        check("stopped turn not saved", len(engine.conversation.messages) == saved)
        try:
            session.speak_answer_to("Hello")
            check("new speech refused while stopped", False)
        except KillSwitchEngaged:
            check("new speech refused while stopped", True)
        wait_for_reset()

        print(f"\n5. Emergency stop with the real shortcut. When she starts speaking, press {hotkey.label}.")
        saved = len(engine.conversation.messages)
        try:
            session.speak_answer_to("Explain in at least eight sentences how an aeroplane flies.")
            check("shortcut interrupted speech", False, "she finished first")
        except GenerationCancelled:
            check("shortcut interrupted speech", True)
        check("stopped turn not saved", len(engine.conversation.messages) == saved)
        wait_for_reset()

        print("\n6. Normal text mode still works...")
        check("text conversation works", bool(engine.respond("Reply with the single word ready.").strip()))

        if SPOKEN_TURNS:
            average = sum(t.first_audio or 0 for t in SPOKEN_TURNS) / len(SPOKEN_TURNS)
            print(f"\n=== Latency over {len(SPOKEN_TURNS)} spoken turns ===")
            print(f"Average time from letting go to first sound: {average:.2f}s")
    except (VoiceError, OllamaError) as error:
        check("voice system ready", False, str(error))
    finally:
        key.stop()
        listener.stop()

    return final_verdict(RESULTS, INCONCLUSIVE) == "PASSED"


if __name__ == "__main__":
    main()
    print("\nRESULT:", final_verdict(RESULTS, INCONCLUSIVE))
