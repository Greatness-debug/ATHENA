import json
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from security import audit, gitleaks_pin as pin, install_gitleaks as installer

ROOT = Path(__file__).resolve().parents[1]


def test_pin_is_complete_and_consistent():
    assert len(pin.SHA256) == 64
    assert int(pin.SHA256, 16) >= 0
    assert pin.VERSION in pin.URL
    assert pin.URL.startswith("https://github.com/gitleaks/gitleaks/releases/download/")
    hook = (ROOT / ".githooks" / "pre-commit").read_bytes()
    assert f"gitleaks-{pin.VERSION}".encode() in hook
    assert b"\r\n" not in hook


def make_zip(path, names=("gitleaks.exe", "README.md")):
    with zipfile.ZipFile(path, "w") as archive:
        for name in names:
            archive.writestr(name, "pretend " + name)
    return path


def test_installer_refuses_a_wrong_checksum(tmp_path):
    archive = make_zip(tmp_path / "release.zip")
    with pytest.raises(installer.InstallError, match="Checksum mismatch"):
        installer.install_from_zip(archive, tmp_path / "out", "0" * 64)
    assert not (tmp_path / "out").exists()


def test_installer_extracts_only_the_program(tmp_path):
    archive = make_zip(tmp_path / "release.zip")
    installer.install_from_zip(archive, tmp_path / "out", installer.file_sha256(archive))
    assert [item.name for item in (tmp_path / "out").iterdir()] == ["gitleaks.exe"]


@pytest.mark.parametrize("path", [
    ".env", ".env.local", "config/server.pem", "private.key", "id_rsa",
    "memory/assistant_memory.sqlite3", "memory/assistant_memory.sqlite3-wal",
    "credentials.json", "config/settings.local.json", "recordings/me.wav",
    ".tools/gitleaks-8.30.1/gitleaks.exe", "gitleaks-report.json",
])
def test_sensitive_paths_are_ignored_by_git(path):
    result = subprocess.run(["git", "check-ignore", "-q", "--no-index", path], cwd=ROOT)
    assert result.returncode == 0


@pytest.mark.parametrize("path", [
    ".env.example", ".gitleaks.toml", ".githooks/pre-commit", "core/assistant.py",
    "config/identity.json", "config/emergency.json", "docs/SECURITY.md",
    "security/audit.py", "tests/test_security_audit.py",
])
def test_legitimate_files_are_not_ignored(path):
    result = subprocess.run(["git", "check-ignore", "-q", "--no-index", path], cwd=ROOT)
    assert result.returncode == 1


def test_file_name_classification():
    assert audit.classify_path(".env") == "environment file"
    assert audit.classify_path("memory/a.sqlite3") == "database"
    assert audit.classify_path(".venv/") == "virtual environment"
    assert audit.classify_path(".env.example") is None
    assert audit.classify_path("core/kill_switch.py") is None


def test_remote_address_is_sanitised_and_recognised():
    address = "https://someone:pw" + "@" + "github.com/Greatness-debug/ATHENA.git"
    clean, had_credentials = audit.sanitise_remote(address)
    assert had_credentials and "pw" not in clean
    assert audit.normalise_remote(address) == audit.EXPECTED_REPOSITORY
    ssh = "git" + "@" + "github.com:Greatness-debug/ATHENA.git"
    assert audit.normalise_remote(ssh) == audit.EXPECTED_REPOSITORY


def test_visibility_is_never_assumed():
    assert audit.interpret_visibility(200, False, True) == "PUBLIC"
    assert audit.interpret_visibility(404, None, True).startswith("PRIVATE")
    assert audit.interpret_visibility(404, None, False) == "UNVERIFIED"
    assert audit.interpret_visibility(403, None, True) == "UNVERIFIED"
    assert audit.interpret_visibility(None, None, True) == "UNVERIFIED"


def test_scan_errors_are_not_reported_as_clean():
    assert audit.interpret_scan(0, "INF no leaks found") == "CLEAN"
    assert audit.interpret_scan(audit.LEAK_EXIT, "WRN leaks found") == "FINDINGS"
    assert audit.interpret_scan(1, "") == "ERROR"
    assert audit.interpret_scan(126, "") == "ERROR"
    assert audit.interpret_scan(0, "ERR git failed") == "ERROR"


def test_findings_never_include_the_secret():
    report = json.dumps([{"RuleID": "demo", "File": "a.py", "StartLine": 3,
                          "Commit": "abcdef123456", "Secret": "hidden-value", "Match": "hidden-value"}])
    assert audit.parse_findings(report) == ["demo in a.py:3 (commit abcdef1)"]


def test_fake_token_is_new_each_time():
    first, second = audit.make_fake_token(), audit.make_fake_token()
    assert len(first) == 40 and first != second


def try_commit(tmp_path, gitleaks_exit):
    """Run the real hook in a throwaway repository with a stand-in for Gitleaks."""
    (tmp_path / ".githooks").mkdir()
    hook = tmp_path / ".githooks" / "pre-commit"
    shutil.copyfile(ROOT / ".githooks" / "pre-commit", hook)
    hook.chmod(0o755)
    if gitleaks_exit is not None:
        folder = tmp_path / ".tools" / f"gitleaks-{pin.VERSION}"
        folder.mkdir(parents=True)
        stand_in = folder / "gitleaks"
        stand_in.write_bytes(f"#!/bin/sh\nexit {gitleaks_exit}\n".encode())
        stand_in.chmod(0o755)

    def git(*arguments):
        return subprocess.run(["git", *arguments], cwd=tmp_path, capture_output=True, text=True)

    git("init", "-q")
    git("config", "user.name", "test")
    git("config", "user.email", "test")
    (tmp_path / "file.txt").write_text("hello\n")
    git("add", "file.txt")
    return git("-c", "core.hooksPath=.githooks", "-c", "commit.gpgsign=false", "commit", "-m", "test")


def test_hook_allows_a_clean_scan(tmp_path):
    assert try_commit(tmp_path, 0).returncode == 0


@pytest.mark.parametrize("exit_code, message", [
    (10, "possible secret found"),
    (1, "did not complete"),
    (126, "did not complete"),
    (None, "not installed"),
])
def test_hook_blocks_everything_else(tmp_path, exit_code, message):
    result = try_commit(tmp_path, exit_code)
    assert result.returncode != 0
    assert message in result.stderr
