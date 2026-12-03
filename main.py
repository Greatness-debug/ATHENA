
from core.permissions import PermissionLevel
from core.tool_registry import ToolRegistry
from core.identity import load_identity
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
        print("0. Exit")

        choice = input("\nSelect a command: ").strip()

        if choice == "1":
            print(registry.execute("get_time"))

        elif choice == "2":
            file_path = input(
                "Enter the file path to simulate deletion: "
            ).strip()

            print(registry.execute("delete_file", file_path))

        elif choice == "0":
            print(f"{identity.name} shutting down.")
            break

        else:
            print("Invalid command. Try again.")


if __name__ == "__main__":
    main()
