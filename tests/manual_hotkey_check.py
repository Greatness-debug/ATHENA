"""Manual Windows check: press the shortcut while ATHENA is busy.

Run with:  python -m tests.manual_hotkey_check
"""

import time

from core.ai_provider import AIProvider, GenerationCancelled
from core.assistant import AssistantEngine
from core.kill_switch import CENTRAL_KILL_SWITCH, KillSwitchEngaged
from ui.emergency_hotkey import EmergencyStopListener, load_hotkey


class SlowProvider(AIProvider):
    """Pretends to be a model that takes 30 seconds to answer."""

    def _stream_chunks(self, messages, cancel_event):
        for second in range(1, 31):
            time.sleep(1)
            yield f"ATHENA is busy... {second}\n"


def main() -> bool:
    hotkey, warning = load_hotkey()
    listener = EmergencyStopListener(hotkey)

    if warning:
        print(f"WARNING: {warning}")

    if not listener.start():
        print(f"FAIL: {listener.error}")
        return False

    engine = AssistantEngine(SlowProvider())
    passed = False

    try:
        print(f"Wait for a few lines, then press {hotkey.label}.")

        try:
            for chunk in engine.stream("busy test"):
                print(chunk, end="", flush=True)

            print("FAIL: the reply finished without being stopped.")
        except GenerationCancelled:
            print("PASS: the active reply was stopped.")
            saved_nothing = len(engine.conversation.messages) == 1
            print(f"{'PASS' if saved_nothing else 'FAIL'}: nothing was saved.")

            try:
                engine.respond("again")
                print("FAIL: new work was accepted.")
            except KillSwitchEngaged:
                print("PASS: new work was rejected.")
                input(f"Press {hotkey.label} again, then press Enter. ")
                still_stopped = CENTRAL_KILL_SWITCH.is_engaged
                print(f"{'PASS' if still_stopped else 'FAIL'}: still stopped.")
                passed = saved_nothing and still_stopped
    finally:
        closed = listener.stop()
        print(f"{'PASS' if closed else 'FAIL'}: shortcut listener closed.")

    return passed and closed


if __name__ == "__main__":
    print("RESULT:", "PASSED" if main() else "FAILED")
