from core.permissions import PermissionLevel
from core.tool_registry import ToolRegistry
from core.identity import load_identity
from core.kill_switch import CENTRAL_KILL_SWITCH
from tools.basic_tools import get_time, simulate_delete_file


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


def main():
    identity = load_identity()
    registry = build_registry()

    print("=" * 40)
    print(f"          {identity.name.upper()} ONLINE")
    print("=" * 40)

    print(f"\n{identity.greeting}")

    while True:
        print("\nAvailable commands:")
        print("1. Get current time")
        print("2. Simulate file deletion")
        print("3. EMERGENCY STOP")
        print("4. Reset emergency stop")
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

        elif choice == "0":
            print(f"{identity.name} shutting down.")
            break

        else:
            print("Invalid command. Try again.")


if __name__ == "__main__":
    main()
