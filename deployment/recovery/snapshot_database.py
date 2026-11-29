"""Create and verify an online SQLite backup before making it visible."""
import sqlite3
import shutil
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path


MINIMUM_FREE_BYTES = 1024 * 1024 * 1024


def snapshot(source: Path, destination: Path) -> None:
    required = source.stat().st_size + MINIMUM_FREE_BYTES
    if shutil.disk_usage(destination.parent).free < required:
        raise OSError("Insufficient disk space for backup plus 1 GiB safety reserve; no backup started.")

    def check_space(status, remaining, total):
        # Other processes may consume space after the preflight check.
        if shutil.disk_usage(destination.parent).free < MINIMUM_FREE_BYTES:
            raise OSError("Backup stopped to preserve 1 GiB free disk space.")

    temporary = destination.with_suffix(".partial")
    try:
        with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as live:
            with closing(sqlite3.connect(temporary)) as copy:
                live.backup(copy, pages=256, sleep=0.05, progress=check_space)
                result = copy.execute("PRAGMA integrity_check").fetchall()
                if result != [("ok",)]:
                    raise RuntimeError("SQLite backup failed its integrity check.")
                copy.execute("PRAGMA journal_mode=DELETE")
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    target = Path(sys.argv[2])
    target.mkdir(parents=True, exist_ok=True)
    destination = target / datetime.now().strftime("lms-%Y%m%d-%H%M%S-%f.sqlite3")
    snapshot(Path(sys.argv[1]), destination)
    print(destination.name)
