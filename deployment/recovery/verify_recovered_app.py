"""Exercise only the restored SQLite copy with an in-process Django client."""
import json
import os
import socket
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

root = Path(sys.argv[1]).resolve()
app = root / "app"
for name, value in json.loads((root / "runtime/environment.json").read_text(encoding="utf-8-sig")).items():
    os.environ[name] = str(value)
os.environ.update(DJANGO_SETTINGS_MODULE="config.settings", DATABASE_URL="", VIDEO_ROOT=str(app / "private-videos"))
os.chdir(app)
sys.path.insert(0, str(app))


def reject_network(*args, **kwargs):
    raise RuntimeError("Network disabled during recovery verification.")


socket.socket.connect = reject_network
socket.socket.connect_ex = reject_network

import django

django.setup()
from django.conf import settings
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client

assert connection.vendor == "sqlite"
assert Path(connection.settings_dict["NAME"]).resolve() == app / "db.sqlite3"
settings.ALLOWED_HOSTS = ["testserver"]
with closing(sqlite3.connect((app / "db.sqlite3").as_uri() + "?mode=ro", uri=True)) as database:
    assert database.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
    assert database.execute("SELECT COUNT(*) FROM auth_user").fetchone()[0] > 0
executor = MigrationExecutor(connection)
assert not executor.migration_plan(executor.loader.graph.leaf_nodes()), "Unapplied migrations"
call_command("check")
response = Client().get("/api/health/", secure=True)
assert response.status_code == 200 and response.json()["status"] == "ok"
assert (app / "frontend/dist/index.html").is_file()
connection.close()
print("Restored database integrity, migration state, Django checks, health route and frontend entry verified.", flush=True)
