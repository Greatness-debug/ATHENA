from core.assistant import AssistantEngine
from core.ollama_provider import OllamaProvider, load_settings
from core.permissions import PermissionLevel
from core.tool_registry import ToolRegistry
from core.identity import load_identity
from core.kill_switch import CENTRAL_KILL_SWITCH
from tools.basic_tools import get_time, simulate_delete_file
from ui.emergency_hotkey import EmergencyStopListener, load_hotkey
from ui.text_chat import run_chat
from ui.voice_chat import build_voice, run_voice_chat


def build_registry():
    registry = ToolRegistry()

    registry.register(
        "get_time",
        PermissionLevel.INDEPENDENT,
        get_time
    )

    registry.register(
        "delete_file",
        PermissionLevel.EXPLICIT_APPROVAL,
        simulate_delete_file
    )

    return registry


def start_emergency_hotkey() -> EmergencyStopListener:
    hotkey, warning = load_hotkey()
    listener = EmergencyStopListener(hotkey)

    if warning:
        print(f"WARNING: {warning}")

    if listener.start():
        print(f"Emergency stop shortcut: {hotkey.label}")
    else:
        print(f"WARNING: emergency shortcut unavailable. {listener.error}")
        print("Menu option 3 still works.")

    return listener


def build_engine(identity) -> AssistantEngine:
    """ATHENA's brain: the local model, sharing the central kill switch."""
    return AssistantEngine(OllamaProvider(load_settings()), identity)


def main():
    identity = load_identity()
    registry = build_registry()

    print("=" * 40)
    print(f"          {identity.name.upper()} ONLINE")
    print("=" * 40)

    print(f"\n{identity.greeting}")

    listener = start_emergency_hotkey()

    try:
        run_menu(identity, registry)
    finally:
        listener.stop()


def run_menu(identity, registry):
    engine = None  # created on first use, then keeps the conversation

    while True:
        print("\nAvailable commands:")
        print("1. Get current time")
        print("2. Simulate file deletion")
        print("3. EMERGENCY STOP")
        print("4. Reset emergency stop")
        print(f"5. Talk to {identity.name}")
        print(f"6. Talk to {identity.name} by voice")
        print("0. Exit")

        choice = input("\nSelect a command: ").strip()

        if choice == "1":
            print(registry.execute("get_time"))

        elif choice == "2":
            file_path = input(
                "Enter the file path to simulate deletion: "
            ).strip()

            print(registry.execute("delete_file", file_path))

        elif choice == "3":
            CENTRAL_KILL_SWITCH.engage()
            print("Emergency stop engaged. Tools are blocked.")

        elif choice == "4":
            if input("Type RESET to confirm: ").strip() != "RESET":
                print("Reset cancelled.")
                continue

            try:
                CENTRAL_KILL_SWITCH.reset()
                print("Emergency stop reset.")
            except RuntimeError as error:
                print(error)

        elif choice == "5":
            try:
                if engine is None:
                    engine = build_engine(identity)
            except ValueError as error:
                print(f"Chat unavailable: {error}")
                continue

            run_chat(engine)

        elif choice == "6":
            try:
                if engine is None:
                    engine = build_engine(identity)

                session, key = build_voice(engine)
            except ValueError as error:
                print(f"Voice unavailable: {error}")
                continue

            run_voice_chat(session, key)

        elif choice == "0":
            print(f"{identity.name} shutting down.")
            break

        else:
            print("Invalid command. Try again.")


if __name__ == "__main__":
    main()
