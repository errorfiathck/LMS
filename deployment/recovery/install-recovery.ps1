$ErrorActionPreference = 'Stop'
$root = 'C:\LMS'
$recovery = Join-Path $root 'recovery'
$incoming = Join-Path $root 'recovery-incoming'
$python = Join-Path $root '.venv\Scripts\python.exe'

New-Item -Path $recovery -ItemType Directory -Force | Out-Null
& icacls.exe $recovery /inheritance:r /grant:r '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-18:(OI)(CI)F'
if ($LASTEXITCODE -ne 0) { throw 'Could not restrict access to recovery files' }
Copy-Item "$incoming\*" $recovery -Force

$taskDirectory = Join-Path $recovery 'tasks'
New-Item -Path $taskDirectory -ItemType Directory -Force | Out-Null
foreach ($task in Get-ScheduledTask -TaskName 'LMS*') {
    Export-ScheduledTask -TaskName $task.TaskName -TaskPath $task.TaskPath |
        Set-Content (Join-Path $taskDirectory ($task.TaskName + '.xml')) -Encoding Unicode
}
& $python "$recovery\create_recovery_point.py"
if ($LASTEXITCODE -ne 0) { throw 'System backup or restore verification failed' }

$backupJob = Join-Path $root 'backup-lms.ps1'
if ((Get-ScheduledTask -TaskName 'LMS-Database-Backup').State -eq 'Running') {
    throw 'Nightly backup currently running. Retry the job update after it finishes.'
}
Copy-Item $backupJob "$recovery\previous-backup-lms.ps1" -Force
Copy-Item "$recovery\backup-lms.ps1" "$backupJob.next" -Force
& $python -c "import os; os.replace(r'$backupJob.next', r'$backupJob')"
if ($LASTEXITCODE -ne 0) { throw 'Could not install verified database backup job' }
try {
    & powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $backupJob
    if ($LASTEXITCODE -ne 0) { throw 'Updated nightly backup command failed' }
} catch {
    Copy-Item "$recovery\previous-backup-lms.ps1" $backupJob -Force
    throw
}
Get-ScheduledTask -TaskName 'LMS*' | Format-Table TaskName,State
