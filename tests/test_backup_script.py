from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "deploy" / "backup.sh"


def test_backup_stamp_has_time():
    # Two imports on one day must not overwrite each other's backup.
    assert "+%Y%m%d-%H%M" in SCRIPT.read_text()
