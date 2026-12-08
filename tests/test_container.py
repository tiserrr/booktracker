"""Builds the production image and runs it. Marked `docker`: run with `pytest -m docker`."""
import shutil
import subprocess
import time
import urllib.request
import uuid
from pathlib import Path

import pytest

pytestmark = pytest.mark.docker
ROOT = Path(__file__).resolve().parent.parent


def _docker_ok() -> bool:
    return shutil.which("docker") is not None and subprocess.run(
        ["docker", "info"], check=False, capture_output=True).returncode == 0


@pytest.fixture(scope="module")
def image():
    if not _docker_ok():
        pytest.skip("Docker isn't available")
    tag = "booktracker-test:latest"
    subprocess.run(["docker", "build", "-q", "-t", tag, str(ROOT)], check=True, capture_output=True)
    return tag


def test_image_serves_healthz_and_migrates(image, tmp_path):
    name = f"bt-test-{uuid.uuid4().hex[:8]}"
    volume = f"{name}-data"
    subprocess.run(["docker", "run", "-d", "--name", name, "-e", "BT_SECRET_KEY=x", "-v", f"{volume}:/data",
                    "-p", "127.0.0.1::8000", image], check=True, capture_output=True)
    try:
        port = subprocess.run(["docker", "port", name, "8000/tcp"], check=True, capture_output=True,
                              text=True).stdout.strip().rsplit(":", 1)[1]
        status, deadline = None, time.time() + 20
        while time.time() < deadline:
            try:
                status = urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=2).status
                break
            except OSError:
                time.sleep(0.5)
        assert status == 200
        tables = subprocess.run(
            ["docker", "exec", name, "python", "-c",
             ("import sqlite3; print(sorted(r[0] for r in sqlite3.connect('/data/books.db')"
              ".execute(\"select name from sqlite_master where type='table'\")))")],
            check=True, capture_output=True, text=True).stdout
        assert "alembic_version" in tables and "reading_sessions" in tables
        user = subprocess.run(["docker", "exec", name, "id", "-u"], check=False, capture_output=True, text=True).stdout.strip()
        assert user != "0", "container must not run as root"
    finally:
        subprocess.run(["docker", "rm", "-f", name], check=False, capture_output=True)
        subprocess.run(["docker", "volume", "rm", volume], check=False, capture_output=True)
