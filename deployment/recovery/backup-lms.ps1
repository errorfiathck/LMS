$ErrorActionPreference = 'Stop'
& 'C:\LMS\.venv\Scripts\python.exe' 'C:\LMS\recovery\snapshot_database.py' 'C:\LMS\app\db.sqlite3' 'C:\LMS\backups'
if ($LASTEXITCODE -ne 0) { throw 'LMS database backup failed' }
