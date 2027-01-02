"""The Mac-side backup pull: deploy/pull-backups.sh and its launchd installer."""

import os
import plistlib
import shutil
import subprocess
import time
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parents[1] / "deploy"
DAY = 86400

needs_rsync = pytest.mark.skipif(shutil.which("rsync") is None, reason="rsync is not installed")


def _file(folder: Path, name: str, age_days: float = 0) -> Path:
    path = folder / name
    path.write_text(name)
    then = time.time() - age_days * DAY
    os.utime(path, (then, then))
    return path


@pytest.fixture
def pull(tmp_path):
    source, dest, bin_dir = tmp_path / "server", tmp_path / "mac", tmp_path / "bin"
    for folder in (source, dest, bin_dir):
        folder.mkdir()
    # Stand-in for osascript, so a failing pull shows no real notification.
    notifier = bin_dir / "osascript"
    notifier.write_text(f'#!/bin/sh\necho "$@" >> "{tmp_path}/notified"\n')
    notifier.chmod(0o755)
    # macOS rsync runs --rsync-path for local copies too: "sudo -n rsync" becomes plain rsync.
    sudo = bin_dir / "sudo"
    sudo.write_text('#!/bin/sh\nshift\nexec "$@"\n')
    sudo.chmod(0o755)

    def run(source_arg=None):
        env = {
            **os.environ,
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "BACKUP_SOURCE": source_arg or f"{source}/",
            "BACKUP_DEST": str(dest),
        }
        return subprocess.run(["bash", str(DEPLOY / "pull-backups.sh")], env=env, check=False).returncode

    run.source, run.dest, run.notified = source, dest, tmp_path / "notified"
    return run


@needs_rsync
def test_pull_copies_databases_and_covers_only(pull):
    _file(pull.source, "books-20270102-0330.db")
    _file(pull.source, "covers-20270102-0330.tar.gz")
    _file(pull.source, "other.txt")
    assert pull() == 0
    assert {p.name for p in pull.dest.iterdir()} == {
        "books-20270102-0330.db",
        "covers-20270102-0330.tar.gz",
        "pull.log",
    }
    assert pull.dest.stat().st_mode & 0o777 == 0o700
    assert not pull.notified.exists()


@needs_rsync
def test_pull_prunes_copies_older_than_30_days(pull):
    _file(pull.source, "books-20270102-0330.db")
    _file(pull.source, "covers-20270102-0330.tar.gz")
    kept = _file(pull.dest, "books-20261213-0330.db", age_days=20)
    old = [
        _file(pull.dest, "books-20261120-0330.db", age_days=40),
        _file(pull.dest, "covers-20261120-0330.tar.gz", age_days=40),
    ]
    assert pull() == 0
    assert kept.exists()
    assert not any(p.exists() for p in old)


@needs_rsync
@pytest.mark.parametrize("fresh", ["books-20270102-0330.db", "covers-20270102-0330.tar.gz"])
def test_stale_half_fails_and_prunes_nothing(pull, fresh):
    # Only one of the two kinds is recent: the server's backup is broken.
    _file(pull.source, fresh)
    old = _file(pull.dest, "books-20261120-0330.db", age_days=40)
    assert pull() == 1
    assert old.exists()
    assert "stale" in pull.notified.read_text()


@needs_rsync
def test_unreachable_source_fails_and_keeps_copies(pull, tmp_path):
    old = _file(pull.dest, "books-20261120-0330.db", age_days=40)
    assert pull(f"{tmp_path}/missing/") == 1
    assert old.exists()
    assert "pull failed" in pull.notified.read_text()


def _install(*args, home):
    return subprocess.run(
        ["bash", str(DEPLOY / "install-backup-pull.sh"), *args],
        env={**os.environ, "HOME": str(home)},
        capture_output=True,
        check=False,
    )


def test_installer_prints_a_valid_daily_agent(tmp_path):
    result = _install("me@server:/var/backups/books/", "--print", home=tmp_path)
    assert result.returncode == 0
    agent = plistlib.loads(result.stdout)
    assert agent["StartCalendarInterval"] == {"Hour": 9, "Minute": 45}
    assert agent["EnvironmentVariables"] == {"BACKUP_SOURCE": "me@server:/var/backups/books/"}
    # launchd cannot read ~/Desktop, so the agent must run the copy in ~/Library.
    assert agent["ProgramArguments"][1].startswith(f"{tmp_path}/Library/")
    assert list(tmp_path.iterdir()) == []


def test_installer_rejects_a_source_that_is_not_remote(tmp_path):
    assert _install("/var/backups/books/", "--print", home=tmp_path).returncode == 2
