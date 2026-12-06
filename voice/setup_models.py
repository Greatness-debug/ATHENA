"""One-time download of ATHENA's speech models.

Run:  python -m voice.setup_models

This is the ONLY part of the voice system that uses the internet, and only
when you run it. After this, speech recognition and speech output work
with no internet connection at all.
"""

import hashlib
import sys
import urllib.request
from pathlib import Path

from voice.settings import load_voice_settings

KOKORO_RELEASE = (
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
)
KOKORO_FILES = {
    "kokoro-v1.0.int8.onnx", "kokoro-v1.0.fp16.onnx", "kokoro-v1.0.onnx",
    "voices-v1.0.bin",
}
PACKAGES = {
    "faster_whisper": "faster-whisper", "kokoro_onnx": "kokoro-onnx",
    "sounddevice": "sounddevice", "numpy": "numpy",
}


def missing_packages() -> list[str]:
    import importlib.util

    return [pip for module, pip in PACKAGES.items() if importlib.util.find_spec(module) is None]


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()

    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)

    return digest.hexdigest()


def download(url: str, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(target.suffix + ".part")

    with urllib.request.urlopen(url, timeout=60) as response, open(partial, "wb") as handle:
        total = int(response.headers.get("Content-Length") or 0)
        done = 0

        while block := response.read(1 << 20):
            handle.write(block)
            done += len(block)
            shown = f"{done / 1e6:.0f} of {total / 1e6:.0f} MB" if total else f"{done / 1e6:.0f} MB"
            print(f"\r  {shown}", end="", flush=True)

    print()
    partial.replace(target)


def main() -> int:
    settings = load_voice_settings()
    missing = missing_packages()

    if missing:
        print("Some voice packages are not installed yet. Run:")
        print(f"  pip install {' '.join(missing)}")
        return 1

    print("This downloads ATHENA's speech models once (about 0.5 GB). It needs the internet.")

    # 1. Speech recognition (Whisper, from Hugging Face)
    target = settings.whisper_path

    if (target / "model.bin").is_file():
        print(f"Speech recognition model already present: {settings.whisper_model}")
    else:
        print(f"Downloading speech recognition model '{settings.whisper_model}'...")
        from faster_whisper.utils import download_model

        target.parent.mkdir(parents=True, exist_ok=True)
        download_model(settings.whisper_model, output_dir=str(target))

    # 2. ATHENA's voice (Kokoro, from the kokoro-onnx GitHub release)
    for path in (settings.kokoro_model_path, settings.kokoro_voices_path):
        if path.is_file():
            print(f"Already present: {path.name}")
            continue

        if path.name not in KOKORO_FILES:
            print(f"Cannot download '{path.name}'. Put the file at {path} yourself.")
            return 1

        print(f"Downloading {path.name}...")
        download(KOKORO_RELEASE + path.name, path)

    print("\nFiles ready. SHA-256 fingerprints (compare with the GitHub release page if you wish):")

    for path in (settings.kokoro_model_path, settings.kokoro_voices_path):
        print(f"  {path.name}: {sha256_of(path)}")

    print("\nDone. Start ATHENA and choose the voice option.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
