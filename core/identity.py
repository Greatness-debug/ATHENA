
import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AssistantIdentity:
    name: str
    wake_phrase: str
    greeting: str
    voice_profile: str
    language: str


def load_identity(
    config_path: str | Path | None = None,
) -> AssistantIdentity:

    if config_path is None:
        project_root = Path(__file__).resolve().parents[1]
        config_path = project_root / "config" / "identity.json"
    else:
        config_path = Path(config_path)

    try:
        with config_path.open("r", encoding="utf-8") as file:
            data = json.load(file)

    except FileNotFoundError:
        raise FileNotFoundError(
            f"Identity configuration not found: {config_path}"
        )

    except json.JSONDecodeError as error:
        raise ValueError(
            f"Identity configuration contains invalid JSON: {error}"
        ) from error

    if not isinstance(data, dict):
        raise ValueError("Identity configuration must be a JSON object.")

    required_fields = (
        "name",
        "wake_phrase",
        "greeting",
        "voice_profile",
        "language",
    )

    for field in required_fields:
        value = data.get(field)

        if not isinstance(value, str) or not value.strip():
            raise ValueError(
                f"Identity field '{field}' must be a non-empty string."
            )

    return AssistantIdentity(
        name=data["name"].strip(),
        wake_phrase=data["wake_phrase"].strip(),
        greeting=data["greeting"].strip(),
        voice_profile=data["voice_profile"].strip(),
        language=data["language"].strip(),
    )
