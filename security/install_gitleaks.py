"""Install the pinned Gitleaks release into .tools/, only if its checksum matches.

Usage:  python -m security.install_gitleaks
        python -m security.install_gitleaks --zip <already downloaded zip>
"""

from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from security import gitleaks_pin as pin

ROOT = Path(__file__).resolve().parents[1]
INSTALL_DIR = ROOT / ".tools" / f"gitleaks-{pin.VERSION}"
PROGRAM = "gitleaks.exe"


class InstallError(Exception):
    """The download could not be trusted or installed."""


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def install_from_zip(zip_path: Path, destination: Path, expected_sha256: str) -> Path:
    """Verify the archive, then extract the program and nothing else."""
    actual = file_sha256(zip_path)
    if actual != expected_sha256:
        raise InstallError(
            "Checksum mismatch. Nothing was installed.\n"
            f"  expected: {expected_sha256}\n"
            f"  actual:   {actual}"
        )
    with zipfile.ZipFile(zip_path) as archive:
        if PROGRAM not in archive.namelist():
            raise InstallError(f"{PROGRAM} is not in the archive. Nothing was installed.")
        data = archive.read(PROGRAM)
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / PROGRAM
    target.write_bytes(data)
    return target


def download(url: str, destination: Path) -> None:
    with urllib.request.urlopen(url, timeout=60) as response, open(destination, "wb") as out:
        while block := response.read(256 * 1024):
            out.write(block)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Install the pinned Gitleaks release.")
    parser.add_argument("--zip", type=Path, help="use an already downloaded release zip")
    options = parser.parse_args(argv)

    if os.name != "nt":
        print("This pinned installer is for Windows x64 only.")
        return 1

    try:
        with tempfile.TemporaryDirectory() as folder:
            archive = options.zip
            if archive is None:
                archive = Path(folder) / pin.ASSET
                print(f"Downloading about 8 MB from the official release:\n  {pin.URL}")
                download(pin.URL, archive)
            program = install_from_zip(archive, INSTALL_DIR, pin.SHA256)
        version = subprocess.run(
            [str(program), "version"], capture_output=True, text=True, timeout=30, check=True
        ).stdout.strip()
    except (InstallError, OSError, zipfile.BadZipFile, subprocess.SubprocessError) as error:
        print(f"Install failed: {error}")
        return 1

    if pin.VERSION not in version:
        print(f"Install failed: expected version {pin.VERSION}, program reports {version!r}.")
        return 1

    print("Checksum matched.")
    print(f"Installed Gitleaks {version} to {program}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
