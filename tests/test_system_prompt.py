
import pytest

from core.identity import AssistantIdentity
from core.system_prompt import build_system_prompt


def create_identity():
    return AssistantIdentity(
        name="ATHENA",
        wake_phrase="ATHENA",
        greeting="At your service.",
        voice_profile="Calm British male synthetic voice",
        language="en-GB",
    )


def test_prompt_uses_configured_identity():
    identity = create_identity()

    prompt = build_system_prompt(identity)

    assert "ATHENA" in prompt
    assert "en-GB" in prompt
    assert "Calm British male synthetic voice" in prompt


def test_prompt_includes_behavioral_instructions():
    identity = create_identity()

    prompt = build_system_prompt(identity)

    assert "calm, precise and professional" in prompt
    assert "Never claim an action was completed" in prompt
    assert "Never attempt to bypass approval requirements" in prompt


def test_prompt_rejects_invalid_identity():
    with pytest.raises(TypeError):
        build_system_prompt("ATHENA")
