# Run in an elevated PowerShell on the LMS Windows server.
# Reuses the installed application, configuration and scheduled task.
$ErrorActionPreference = 'Stop'
$domain = 'l.mrmahmudi.ir'
$headers = @{Host=$domain; 'X-Forwarded-Proto'='https'}
function Test-LmsEndpoint([string]$url) {
    try {
        $r=Invoke-WebRequest $url -Headers $headers -UseBasicParsing -TimeoutSec 8
        [pscustomobject]@{Url=$url;Status=[int]$r.StatusCode;CsrfCookie=($r.Headers['Set-Cookie'] -match 'csrftoken=')}
    } catch {
        [pscustomobject]@{Url=$url;Status=if($_.Exception.Response){[int]$_.Exception.Response.StatusCode}else{'unreachable'};CsrfCookie=$false}
    }
}
Write-Output 'Before recovery:'
Get-ScheduledTask -TaskName LMS-Web | Select-Object TaskName,State
Test-LmsEndpoint 'http://127.0.0.1:8085/api/health/'
$task=Get-ScheduledTask -TaskName LMS-Web
if($task.State -eq 'Disabled'){Enable-ScheduledTask -TaskName LMS-Web | Out-Null}
Stop-ScheduledTask -TaskName LMS-Web
Get-CimInstance Win32_Process | Where-Object {
    $_.Name -eq 'python.exe' -and $_.CommandLine -like '*C:\LMS\serve_lms.py*'
} | ForEach-Object {Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue}
Start-ScheduledTask -TaskName LMS-Web
for($i=0;$i -lt 10;$i++) {
    Start-Sleep -Seconds 2
    $health=Test-LmsEndpoint 'http://127.0.0.1:8085/api/health/'
    if($health.Status -eq 200){break}
}
Write-Output 'After recovery:'
$health
Test-LmsEndpoint 'http://127.0.0.1:8085/api/auth/csrf/'
Test-LmsEndpoint "https://$domain/api/auth/csrf/"
Get-ScheduledTask -TaskName LMS-Web | Select-Object TaskName,State
Get-ScheduledTaskInfo -TaskName LMS-Web | Select-Object LastRunTime,LastTaskResult
if($health.Status -ne 200) {
    Write-Output 'Application startup still fails. Recent log filenames (contents omitted):'
    Get-ChildItem C:\LMS\logs -File | Sort-Object LastWriteTime -Descending | Select-Object -First 6 Name,Length,LastWriteTime
    throw 'Recovery is not verified. Inspect the LMS-Web startup error in the listed logs.'
}
