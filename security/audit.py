"""One-command security audit of the ATHENA repository.

Usage:  python -m security.audit

It reads the project, asks Git and GitHub a few questions, and runs the pinned
Gitleaks. It never prints secret values, changes visibility, pushes or rewrites
history. Developer tooling only: ATHENA itself never imports this module.
"""

from __future__ import annotations

import fnmatch
import json
import re
import secrets
import shutil
import string
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from security import gitleaks_pin as pin

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_REPOSITORY = "github.com/greatness-debug/athena"
LEAK_EXIT = 10

SENSITIVE_NAMES = {
    "environment file": (".env", ".env.*"),
    "key or certificate": ("*.pem", "*.key", "*.pfx", "*.p12", "*.ppk", "*.crt", "*.cer",
                           "id_rsa*", "id_ed25519*"),
    "credential file": ("credentials.json", "client_secret*.json", "secrets.json", "token.json"),
    "database": ("*.db", "*.sqlite", "*.sqlite3", "*.db-wal", "*.sqlite3-wal"),
    "recording": ("*.wav", "*.mp3", "*.m4a", "*.ogg", "*.flac", "*.mp4"),
    "document": ("*.pdf", "*.docx", "*.xlsx"),
    "log": ("*.log",),
    "local settings": ("*.local.json",),
    "generated cache": ("*.pyc",),
}
SENSITIVE_FOLDERS = {
    ".venv": "virtual environment",
    "venv": "virtual environment",
    "__pycache__": "generated cache",
    ".pytest_cache": "generated cache",
    "recordings": "recording",
    "private": "personal data",
    "notes": "personal data",
}
PERSONAL_PATTERNS = {
    "Windows user folder path": re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+[A-Za-z0-9_.-]+"),
    "email address": re.compile(r"\b[A-Za-z0-9._%+-]+@(?!example\.)[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
}


class AuditError(Exception):
    """A check could not be completed."""


def run(command: list[str], cwd: Path = ROOT, timeout: int = 300) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            command, cwd=cwd, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise AuditError(f"could not run {Path(command[0]).name}: {error}") from error


def git(*arguments: str, cwd: Path = ROOT) -> str:
    result = run(["git", "-c", "core.quotepath=off", *arguments], cwd=cwd)
    if result.returncode != 0:
        raise AuditError(f"git {arguments[0]} failed: {result.stderr.strip()[:300]}")
    return result.stdout


def sanitise_remote(url: str) -> tuple[str, bool]:
    """Remove any user name or token embedded in a remote address."""
    parts = urlsplit(url)
    if parts.scheme in ("http", "https") and "@" in parts.netloc:
        host = parts.netloc.rsplit("@", 1)[1]
        return urlunsplit((parts.scheme, host, parts.path, "", "")), True
    return url, False


def normalise_remote(url: str) -> str:
    clean, _ = sanitise_remote(url.strip())
    clean = re.sub(r"^(https?://|ssh://)?(git@)?", "", clean)
    clean = clean.replace("github.com:", "github.com/")
    return clean.rstrip("/").removesuffix(".git").lower()


def anonymous_lookup(repository: str) -> tuple[int | None, bool | None]:
    """Ask GitHub about the repository without logging in."""
    path = repository.split("/", 1)[1]
    request = urllib.request.Request(
        f"https://api.github.com/repos/{path}", headers={"User-Agent": "athena-audit"}
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status, json.load(response).get("private")
    except urllib.error.HTTPError as error:
        return error.code, None
    except (OSError, ValueError):
        return None, None


def interpret_visibility(status: int | None, private: bool | None, login_works: bool) -> str:
    if status == 200 and private is False:
        return "PUBLIC"
    if status == 404 and login_works:
        return "PRIVATE (hidden from anonymous requests, reachable with your login)"
    return "UNVERIFIED"


def classify_path(path: str) -> str | None:
    parts = path.replace("\\", "/").rstrip("/").split("/")
    for part in parts:
        if part in SENSITIVE_FOLDERS:
            return SENSITIVE_FOLDERS[part]
    name = parts[-1].lower()
    if name == ".env.example":
        return None
    for category, patterns in SENSITIVE_NAMES.items():
        if any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns):
            return category
    return None


def parse_findings(report: str, base: Path | None = None) -> list[str]:
    """Describe findings by rule and place only. Secret and match text are never read."""
    findings = []
    for item in json.loads(report or "[]"):
        file = str(item.get("File", "?")).replace("\\", "/")
        if base is not None:
            for prefix in (base.resolve().as_posix(), base.as_posix()):
                file = file.removeprefix(prefix + "/")
        commit = str(item.get("Commit", ""))[:7]
        where = f"{file}:{item.get('StartLine', '?')}"
        findings.append(f"{item.get('RuleID', '?')} in {where}" + (f" (commit {commit})" if commit else ""))
    return findings


def interpret_scan(returncode: int, log: str) -> str:
    if returncode == LEAK_EXIT:
        return "FINDINGS"
    if returncode == 0 and not re.search(r"\bERR\b|\bFTL\b", log):
        return "CLEAN"
    return "ERROR"


def find_gitleaks() -> Path | None:
    folder = ROOT / ".tools" / f"gitleaks-{pin.VERSION}"
    for name in ("gitleaks.exe", "gitleaks"):
        if (folder / name).is_file():
            return folder / name
    return None


def scan(gitleaks: Path, mode: str, target: Path, extra: tuple[str, ...] = ()) -> tuple[str, list[str], str]:
    with tempfile.TemporaryDirectory() as folder:
        report = Path(folder) / "report.json"
        result = run([
            str(gitleaks), mode, "--redact", "--no-banner", "--no-color",
            "--ignore-gitleaks-allow", "--exit-code", str(LEAK_EXIT),
            "--config", str(ROOT / ".gitleaks.toml"),
            "--report-format", "json", "--report-path", str(report),
            *extra, str(target),
        ])
        log = result.stderr
        outcome = interpret_scan(result.returncode, log)
        text = report.read_text(encoding="utf-8") if report.is_file() else ""
    findings = parse_findings(text, target if mode == "dir" else None) if text else []
    return outcome, findings, log


def project_files() -> list[str]:
    """Tracked files plus new files that Git would be willing to add."""
    listing = git("ls-files", "-z", "--cached", "--others", "--exclude-standard")
    return sorted({name for name in listing.split("\0") if name and (ROOT / name).is_file()})


def scan_current_files(gitleaks: Path, files: list[str]) -> tuple[str, list[str], str]:
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder)
        for name in files:
            (copy / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, copy / name)
        return scan(gitleaks, "dir", copy)


def make_fake_token() -> str:
    """A random value shaped like a GitHub token. It unlocks nothing."""
    alphabet = string.ascii_letters + string.digits
    return "gh" + "p_" + "".join(secrets.choice(alphabet) for _ in range(36))


def canary_test() -> tuple[bool, str]:
    """Try to commit a fake secret in a throwaway repository, using the real hook."""
    hooks = (ROOT / ".githooks").as_posix()
    commit = ("-c", f"core.hooksPath={hooks}", "-c", "commit.gpgsign=false", "commit", "-m", "canary")
    token = make_fake_token()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        repo = Path(folder)
        git("init", "-q", cwd=repo)
        git("config", "user.name", "canary", cwd=repo)
        git("config", "user.email", "canary", cwd=repo)
        sample = repo / "settings.txt"
        sample.write_text(f'github_token = "{token}"\n', encoding="utf-8")
        git("add", "settings.txt", cwd=repo)
        blocked = run(["git", *commit], cwd=repo)
        output = blocked.stdout + blocked.stderr
        if blocked.returncode == 0:
            return False, "the fake secret was committed: protection did NOT work"
        if "possible secret found" not in output:
            return False, "the commit stopped, but not because Gitleaks detected the fake secret"
        if token in output:
            return False, "the fake secret was printed: redaction did NOT work"
        sample.write_text("nothing secret here\n", encoding="utf-8")
        git("add", "settings.txt", cwd=repo)
        if run(["git", *commit], cwd=repo).returncode != 0:
            return False, "a clean commit was also blocked"
    return True, "fake secret blocked and redacted; clean commit allowed"


def personal_details(files: list[str]) -> list[str]:
    notes = []
    for name in files:
        try:
            text = (ROOT / name).read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError):
            notes.append(f"{name}: not a readable text file, check it by hand")
            continue
        for number, line in enumerate(text.splitlines(), start=1):
            for label, pattern in PERSONAL_PATTERNS.items():
                if pattern.search(line):
                    notes.append(f"{name}:{number}: {label}")
    return notes


def show(items: list[str], empty: str = "none") -> None:
    for item in items or [empty]:
        print(f"  - {item}")


def main() -> int:
    problems: list[str] = []
    try:
        print("=== 1. Repository ===")
        raw_remote = git("remote", "get-url", "origin").strip()
        remote, had_credentials = sanitise_remote(raw_remote)
        repository = normalise_remote(raw_remote)
        print(f"  Remote: {remote}")
        if had_credentials:
            problems.append("the remote address contains a user name or token")
        if repository != EXPECTED_REPOSITORY:
            problems.append("origin is not the expected ATHENA repository")
        print(f"  Intended ATHENA repository: {'yes' if repository == EXPECTED_REPOSITORY else 'NO'}")

        fetched = run(["git", "fetch", "--tags", "origin"]).returncode == 0
        if repository.startswith("github.com/"):
            status, private = anonymous_lookup(repository)
        else:
            status, private = None, None
        visibility = interpret_visibility(status, private, fetched)
        print(f"  Visibility: {visibility}")
        if not visibility.startswith("PRIVATE"):
            problems.append(f"visibility is {visibility}")

        if fetched:
            ahead, behind = git("rev-list", "--left-right", "--count", "master...origin/master").split()
            print(f"  master vs origin/master: {ahead} ahead, {behind} behind")
            if (ahead, behind) != ("0", "0"):
                problems.append("master and origin/master differ")
        else:
            print("  master vs origin/master: UNVERIFIED (fetch failed)")
            problems.append("could not contact the remote")
        branches = git("for-each-ref", "--format=%(refname:short)", "refs/heads", "refs/remotes", "refs/tags")
        print(f"  Branches and tags: {', '.join(branches.split())}")
        changes = git("status", "--porcelain", "--untracked-files=all").splitlines()
        print(f"  Uncommitted changes: {len(changes)}")
        for line in changes:
            print(f"    {line}")

        print("\n=== 2. Sensitive file names ===")
        files = project_files()
        history = git("log", "--all", "--name-only", "--pretty=format:").splitlines()
        exposed = sorted(
            f"{name}: {classify_path(name)}"
            for name in set(files) | {line for line in history if line}
            if classify_path(name)
        )
        print("  In current files or any commit:")
        show(exposed)
        if exposed:
            problems.append("sensitive-looking files are tracked or in history")
        ignored = git("ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--directory")
        local = sorted(
            f"{name}: {classify_path(name)}" for name in ignored.split("\0") if name and classify_path(name)
        )
        print("  On this laptop only (ignored by Git, not uploaded):")
        show(local)
        details = personal_details(files)
        print("  Personal or machine-specific details to review:")
        show(details)

        print("\n=== 3. Gitleaks ===")
        gitleaks = find_gitleaks()
        if gitleaks is None:
            print("  NOT INSTALLED. Run: python -m security.install_gitleaks")
            problems.append("Gitleaks scans did not run")
        else:
            version = run([str(gitleaks), "version"]).stdout.strip()
            print(f"  Version: {version}")
            if pin.VERSION not in version:
                problems.append("Gitleaks version does not match the pin")
            commits = git("rev-list", "--all", "--count").strip()
            for title, result in (
                (f"Current files ({len(files)})", scan_current_files(gitleaks, files)),
                (f"History (all refs, {commits} commits)", scan(gitleaks, "git", ROOT, ("--log-opts=--all",))),
            ):
                outcome, findings, log = result
                print(f"  {title}: {outcome}")
                scanned = re.search(r"(\d+) commits scanned", log)
                if scanned:
                    print(f"    Gitleaks reports {scanned.group(1)} commits scanned")
                if findings:
                    show(findings)
                if outcome == "ERROR":
                    print("\n".join(f"    {line}" for line in log.strip().splitlines()[-5:]))
                if outcome != "CLEAN":
                    problems.append(f"{title}: {outcome}")

            print("\n=== 4. Fake-secret test of the commit hook ===")
            passed, message = canary_test()
            print(f"  {'PASSED' if passed else 'FAILED'}: {message}")
            if not passed:
                problems.append("commit protection test failed")

        hooks = run(["git", "config", "--get", "core.hooksPath"]).stdout.strip()
        print(f"\n  Commit protection active in this copy: {'yes' if hooks == '.githooks' else 'NO'}")
        if hooks != ".githooks":
            problems.append("commit protection is not activated")
    except (AuditError, ValueError) as error:
        print(f"\nAudit stopped: {error}")
        return 2

    print("\n=== RESULT ===")
    if not problems:
        print("PASS")
        return 0
    print("ATTENTION NEEDED (do not push until reviewed):")
    show(problems)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
