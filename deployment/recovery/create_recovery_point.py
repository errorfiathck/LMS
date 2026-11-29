"""Capture the Windows LMS and exercise the recovered application in isolation."""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from snapshot_database import snapshot

ROOT = Path(r"C:\LMS")
RECOVERY = ROOT / "recovery"
FOLDERS = (
    "app/config", "app/learning", "app/frontend", "app/staticfiles",
    "app/private-videos", "app/.secrets", "downloads", "nginx/conf",
)
FILES = (
    "app/manage.py", "app/requirements.txt", "app/release-manifest.json",
    "app/release-preflight.py", "runtime/environment.json", "runtime/current-release.txt",
    "runtime/Caddyfile.with-lms", "nginx/nginx.exe", "serve_lms.py",
    "verify-release.py", "run-web.ps1", "run-worker.ps1", "run-nginx.ps1",
    "register-lms.ps1", "DEPLOYMENT.md",
)
EXCLUDED = {"__pycache__", "node_modules", ".git"}


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def collect_files():
    for name in FILES:
        path = ROOT / name
        if not path.is_file():
            raise FileNotFoundError(path)
        yield path
    for name in FOLDERS:
        directory = ROOT / name
        if not directory.is_dir():
            raise FileNotFoundError(directory)
        for current, folders, files in os.walk(directory):
            folders[:] = [folder for folder in folders if folder not in EXCLUDED]
            for file in files:
                yield Path(current) / file


def create():
    files = list(collect_files())
    if shutil.disk_usage(RECOVERY).free < 2 * sum(p.stat().st_size for p in files) + 512 * 1024**2:
        raise RuntimeError("Insufficient storage to create and restore-test the archive.")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    destination = RECOVERY / f"lms-system-{stamp}.zip"
    pending = destination.with_suffix(".partial")
    release_file = ROOT / "runtime/current-release.txt"
    release = release_file.read_bytes()
    try:
        with tempfile.TemporaryDirectory(dir=RECOVERY) as temp:
            scratch = Path(temp)
            database = scratch / "db.sqlite3"
            snapshot(ROOT / "app/db.sqlite3", database)
            with zipfile.ZipFile(pending, "x", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
                archive.write(database, "app/db.sqlite3")
                for path in files:
                    archive.write(path, path.relative_to(ROOT).as_posix())
                for path in (RECOVERY / "tasks").glob("*.xml"):
                    archive.write(path, "tasks/" + path.name)
                for name in ("snapshot_database.py", "backup-lms.ps1", "create_recovery_point.py", "verify_recovered_app.py", "RECOVERY.md"):
                    archive.write(RECOVERY / name, "recovery/" + name)
                archive.writestr("backup-lms.ps1", (RECOVERY / "backup-lms.ps1").read_bytes())
                archive.writestr("python-packages.txt", subprocess.check_output([sys.executable, "-m", "pip", "freeze"]))
                archive.writestr("python-version.txt", sys.version)
            if release_file.read_bytes() != release:
                raise RuntimeError("The live release changed during capture. Retry against a stable release.")
            restored = scratch / "restored"
            with zipfile.ZipFile(pending) as archive:
                archive.extractall(restored)  # Checks the CRC of every recovered file.
            if sha256(database) != sha256(restored / "app/db.sqlite3"):
                raise RuntimeError("Recovered database differs from the verified snapshot.")
            subprocess.run(
                [sys.executable, str(RECOVERY / "verify_recovered_app.py"), str(restored)],
                check=True,
            )
        digest = sha256(pending)
        pending.replace(destination)
        destination.with_suffix(".sha256").write_text(digest + "  " + destination.name + "\n", encoding="ascii")
        print(f"Verified archive: {destination} ({destination.stat().st_size} bytes)", flush=True)
        print(f"SHA-256: {digest}", flush=True)
    finally:
        pending.unlink(missing_ok=True)


if __name__ == "__main__":
    create()
