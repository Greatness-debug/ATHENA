
import json

import pytest

from core.identity import AssistantIdentity, load_identity


def create_config(path, overrides=None):
    data = {
        "name": "ATHENA",
        "wake_phrase": "ATHENA",
        "greeting": "At your service.",
        "voice_profile": "British male synthetic voice",
        "language": "en-GB",
    }

    if overrides:
        data.update(overrides)

    path.write_text(
        json.dumps(data),
        encoding="utf-8",
    )


def test_load_identity(tmp_path):
    config = tmp_path / "identity.json"
    create_config(config)

    identity = load_identity(config)

    assert isinstance(identity, AssistantIdentity)
    assert identity.name == "ATHENA"
    assert identity.wake_phrase == "ATHENA"
    assert identity.language == "en-GB"


def test_identity_can_be_reconfigured(tmp_path):
    config = tmp_path / "identity.json"
    create_config(config, {"name": "ORION"})

    identity = load_identity(config)

    assert identity.name == "ORION"


def test_missing_config_is_rejected(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_identity(tmp_path / "missing.json")


def test_invalid_json_is_rejected(tmp_path):
    config = tmp_path / "identity.json"
    config.write_text("{invalid json}", encoding="utf-8")

    with pytest.raises(ValueError):
        load_identity(config)


def test_missing_identity_field_is_rejected(tmp_path):
    config = tmp_path / "identity.json"

    create_config(config, {"name": ""})

    with pytest.raises(ValueError):
        load_identity(config)
