"""Hear ATHENA in several voices, then pick one.

Run:  python -m voice.audition              (ten voices)
      python -m voice.audition more         (favourites, extra voices and blends)
      python -m voice.audition bf_alice af_nova   (only the ones you name)
Then put the name you like into "voice" in config/voice.json.
"""

import sys
from collections.abc import Callable
from threading import Event

from voice.errors import VoiceError
from voice.settings import load_voice_settings
from voice.voices import parse_voice
from voice.speech_output import AudioPlayer, KokoroSynthesizer, SoundDevicePlayer, SpeechSynthesizer

VOICES = (
    "bf_emma", "bf_isabella", "bf_alice", "bf_lily",                  # British
    "af_heart", "af_nova", "af_bella", "af_sky", "af_sarah", "af_aoede",  # American
)
MORE = (  # the favourites, then others, then blends
    "bf_alice", "af_heart", "af_sky",
    "af_alloy", "af_jessica", "af_kore", "af_nicole", "af_river",
    "bf_alice+af_heart", "bf_alice+af_sky", "af_heart+af_sky",
    "bf_alice+af_heart+af_sky", "bf_alice:2+af_heart", "bf_lily+af_nova",
)
LINE = "Good evening, sir. All systems are online, and I am only slightly smug about it."


def audition(
    synthesizer: SpeechSynthesizer,
    set_voice: Callable[[str], object],
    player: AudioPlayer,
    say: Callable[[str], object] = print,
    voices: tuple[str, ...] = VOICES,
) -> list[str]:
    """Speak one line in each voice. Returns the voices that worked."""
    worked = []

    for name in voices:
        say(f"Voice: {name}")
        set_voice(name)

        try:
            player.play(synthesizer.synthesize(LINE, Event()), Event())
        except VoiceError as error:
            say(f"  skipped: {error}")
            continue

        worked.append(name)

    return worked


def main(names: list[str] | None = None) -> int:
    names = sys.argv[1:] if names is None else names

    if names == ["more"]:
        names = list(MORE)

    try:
        for name in names:
            parse_voice(name)
    except ValueError:
        print("Voice names look like bf_emma, or a blend like bf_alice+af_heart.")
        print("Example: python -m voice.audition bf_alice af_nova")
        return 1

    settings = load_voice_settings()
    synthesizer = KokoroSynthesizer(
        settings.kokoro_model_path, settings.kokoro_voices_path,
        settings.voice, settings.speech_speed,
    )

    try:
        synthesizer.load()
    except VoiceError as error:
        print(error)
        return 1

    def choose(name: str) -> None:
        synthesizer.voice = name

    worked = audition(synthesizer, choose, SoundDevicePlayer(settings.output_device), voices=tuple(names) or VOICES)
    print("\nTo pick one, set \"voice\" in config/voice.json, for example:")
    print(f'  "voice": "{worked[0] if worked else settings.voice}"')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
