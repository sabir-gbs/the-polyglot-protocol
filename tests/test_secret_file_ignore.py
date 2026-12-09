"""The ignore file keeps key and login files out of a commit by accident."""

from __future__ import annotations

import shutil
import subprocess

import pytest
from conftest import REPO_ROOT

SECRET_FILES = [
    "auth.json",
    "credentials.json",
    "service/credentials.json",
    ".npmrc",
    ".netrc",
    ".pypirc",
    "server.pem",
    "deploy/server.key",
    "store.p12",
    "store.pfx",
    "id_rsa",
    "keys/id_ed25519",
    ".aws/credentials",
]

ORDINARY_FILES = [
    ".env.example",
    "package.json",
    "docs/auth.md",
    "docs/credentials.md",
    "docs/identity.md",
    "scripts/keys.py",
]


GIT = shutil.which("git") or "git"


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [GIT, "-C", str(REPO_ROOT), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _ignored(path: str) -> bool:
    result = _git("check-ignore", "--no-index", "--quiet", path)
    assert result.returncode in (0, 1), result.stderr
    return result.returncode == 0


@pytest.mark.parametrize("path", SECRET_FILES)
def test_secret_file_is_ignored(path: str) -> None:
    assert _ignored(path), f"{path} could be committed by mistake"


@pytest.mark.parametrize("path", ORDINARY_FILES)
def test_ordinary_file_is_not_ignored(path: str) -> None:
    assert not _ignored(path), f"{path} is a normal file and must stay trackable"


def test_no_tracked_file_matches_an_ignore_rule() -> None:
    result = _git("ls-files", "--cached", "--ignored", "--exclude-standard")

    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == []
