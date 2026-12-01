
from datetime import datetime


def get_time() -> str:
    """Return the computer's current local time."""
    current_time = datetime.now().astimezone()

    return current_time.strftime(
        "Current local time: %A, %d %B %Y — %I:%M:%S %p"
    )


def simulate_delete_file(file_path: str) -> str:
    """Simulate deleting a file without actually deleting it."""

    if not isinstance(file_path, str) or not file_path.strip():
        return "Error: A valid file path is required."

    return (
        f"SIMULATION ONLY: Would delete this file: {file_path}\n"
        "No file has actually been deleted."
    )
