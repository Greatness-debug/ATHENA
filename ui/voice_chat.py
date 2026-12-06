"""Talking to ATHENA with your voice (push-to-talk), in the terminal."""

import sys

from core.ai_provider import GenerationCancelled
from core.assistant import AssistantEngine
from core.kill_switch import KillSwitchEngaged
from core.ollama_provider import OllamaError
from ui.emergency_hotkey import load_hotkey, parse_hotkey
from ui.text_chat import STOPPED_HELP, clean
from voice.audio_input import SoundDeviceMicrophone
from voice.errors import VoiceError, VoiceUnavailable
from voice.push_to_talk import PushToTalk, TalkKey, WindowsTalkKey
from voice.session import NO_SPEECH, VoiceSession
from voice.settings import VoiceSettings, load_voice_settings
from voice.speech_output import KokoroSynthesizer, SoundDevicePlayer
from voice.speech_to_text import WhisperRecognizer


def build_voice(
    engine: AssistantEngine,
    settings: VoiceSettings | None = None,
    out=None,
) -> tuple[VoiceSession, TalkKey]:
    """Put together the real speech components. Raises ValueError if the settings are bad."""
    out = out if out is not None else sys.stdout
    settings = settings if settings is not None else load_voice_settings()
    talk = parse_hotkey(settings.push_to_talk_key)
    emergency, _ = load_hotkey()

    if (talk.modifiers, talk.key_code) == (emergency.modifiers, emergency.key_code):
        raise ValueError("push_to_talk_key must differ from the emergency stop shortcut.")

    key = WindowsTalkKey(talk)
    microphone = SoundDeviceMicrophone(settings.input_device, settings.max_record_seconds)

    def say(text: str) -> None:
        out.write(f"[{text}]\n")
        out.flush()

    def heard(text: str) -> None:
        out.write(f"\nYou said: {clean(text)}\n{engine.identity.name}: ")
        out.flush()

    def write(text: str) -> None:
        out.write(clean(text))
        out.flush()

    session = VoiceSession(
        engine,
        PushToTalk(key, microphone),
        WhisperRecognizer(settings.whisper_path),
        KokoroSynthesizer(
            settings.kokoro_model_path, settings.kokoro_voices_path,
            settings.voice, settings.speech_speed,
        ),
        SoundDevicePlayer(settings.output_device),
        min_seconds=settings.min_record_seconds,
        silence_level=settings.silence_level,
        transcribe_timeout=settings.transcribe_timeout,
        on_status=say, on_heard=heard, on_text=write,
    )
    return session, key


def run_voice_chat(session: VoiceSession, key: TalkKey, out=None) -> None:
    out = out if out is not None else sys.stdout

    def say(text: str) -> None:
        out.write(text + "\n")
        out.flush()

    say(f"\nVoice mode. Hold {key.label} while you speak, then let go.")
    say("The microphone listens only while you hold the key. Ctrl+C returns to the menu.")

    try:
        key.start()
        session.prepare()

        while True:
            say(f"\nHold {key.label} and speak...")

            try:
                if session.listen_and_reply() == NO_SPEECH:
                    continue

                say("")
            except KillSwitchEngaged:
                say(STOPPED_HELP)
                break
            except GenerationCancelled:
                say("\n[Stopped. Nothing from this turn was saved.]")

                if session.kill_switch.is_engaged:
                    say(STOPPED_HELP)
                    break
            except VoiceUnavailable as error:
                say(f"\n[{error}]")
                break
            except (VoiceError, OllamaError) as error:
                say(f"\n[{error} Nothing from this turn was saved.]")
    except VoiceUnavailable as error:
        say(f"[{error}]")
    except KeyboardInterrupt:
        say("\n[Leaving voice mode.]")
    finally:
        key.stop()
