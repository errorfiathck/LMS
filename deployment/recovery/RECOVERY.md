# LMS recovery

The recovery ZIP contains the Windows LMS application, compiled frontend, a verified SQLite snapshot, local private media and downloads, runtime settings, Nginx files, and scheduled task definitions. Keep the ZIP and its SHA-256 file together. The archive contains personnel data and credentials and belongs in administrator-only storage.

## If a release breaks the application

1. Identify the failing component using the logs in C:\LMS\logs and the local health route at http://127.0.0.1:8086/api/health/. Check Nginx separately on port 8085.
2. If the application code is the cause, take a fresh database backup before making changes. Restore code and frontend from a known good release only after confirming that it supports the current database schema. Preserve the live database for a code-only rollback.
3. Stop the affected scheduled tasks and confirm that their processes have exited before replacing files. Start LMS-Web first and check health, then start LMS-Nginx and the workers. Verify the affected workflow before resuming normal use.
4. If the application must stay offline, use the organization’s approved private records and communication channels to track urgent work. Record what was done and when, then reconcile it with the LMS after service returns. Before resuming notification workers after a database restore, reconcile queued messages and actions against events after the snapshot to avoid duplicate sends.

## If the database or LMS installation must be restored

1. Compare Get-FileHash output with the archive's .sha256 file and extract into a separate administrator-only directory. Keep the existing installation and database as rollback copies.
2. Run recovery\verify_recovered_app.py against the extracted directory with the compatible LMS Python environment. The drill uses the extracted database and disables outbound network calls.
3. If needed, recreate the Python environment using python-version.txt and python-packages.txt. Restore the required files to C:\LMS and review runtime paths, task identities, and service credentials before enabling the task definitions.
4. Choose the newest verified database snapshot compatible with the recovered code and media. When restoring SQLite, stop all LMS writers and move the existing database, WAL, and SHM files out together before placing the backup database. Verify the application and public endpoint before enabling workers.

The nightly database task runs at 02:15 server time. It publishes a backup only after SQLite passes an integrity check. The system ZIP is a point-in-time recovery copy for application failures and resides on the LMS server. Recovery from server or disk loss requires a copy on separate storage. External download hosts, public ingress services and Windows itself are outside this LMS archive.
