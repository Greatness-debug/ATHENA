class VoiceError(Exception):
    """Something went wrong with listening or speaking."""


class VoiceUnavailable(VoiceError):
    """A needed package, model file or shortcut is not set up."""


class MicrophoneError(VoiceError):
    pass


class TranscriptionError(VoiceError):
    pass


class SynthesisError(VoiceError):
    pass


class PlaybackError(VoiceError):
    pass
