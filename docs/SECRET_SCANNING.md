# ATHENA — Secret Scanning

ATHENA uses [Gitleaks](https://github.com/gitleaks/gitleaks) 8.30.1 to stop passwords,
tokens and private keys from being committed. The version and SHA-256 checksum are
pinned in `security/gitleaks_pin.py`.

## Set up (once per copy of the project)

1. `python -m security.install_gitleaks` downloads the official Windows x64 release,
   checks its SHA-256, and extracts only `gitleaks.exe` into `.tools/` (not committed).
   If the download is difficult, fetch the zip in a browser and use `--zip <path>`.
2. `git config core.hooksPath .githooks` activates the commit check.
3. `python -m security.audit` runs the full audit, including a fake-secret test.

If Gitleaks is missing or a scan fails, the commit is blocked.

## Run the audit

`python -m security.audit` checks the remote, visibility, branch consistency,
sensitive file names, current files, all Git history and the commit hook.
Secret values are never printed.

## If a real secret is found

1. Stop. Do not push.
2. Revoke or rotate the credential at the service that issued it. Assume it is exposed.
3. Deleting the file is not enough: earlier commits still contain the value.
4. History cleanup and force-pushing need the owner's explicit approval.

## False positives

Confirm the value is harmless first. Then add a narrow exception (the finding's
fingerprint in `.gitleaksignore`) and explain it in the commit message.

## Limitations

- The hook only works after `core.hooksPath` is set, and `git commit --no-verify` skips it.
- It checks commits made on this laptop, not edits made on the GitHub website.
- Pattern matching misses some secrets, such as short or ordinary-looking passwords.
- Ignored files are never uploaded by normal Git use, but `git add -f` overrides that.
- Gitleaks is feature complete; its maintainers have said future releases are security fixes only.
- The pinned installer supports Windows x64.

## Updating the pin

Read the new release notes, take the checksum from the official release page, update
`security/gitleaks_pin.py` and the folder name in `.githooks/pre-commit`, then re-run
the tests and the audit.
