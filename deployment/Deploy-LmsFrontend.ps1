param(
    [Parameter(Mandatory)][string]$BuildDirectory,
    [Parameter(Mandatory)][string]$ExpectedLiveIndexHash,
    [string]$LmsRoot = 'C:\LMS'
)

$ErrorActionPreference = 'Stop'
$build = (Resolve-Path -LiteralPath $BuildDirectory).Path
$live = Join-Path $LmsRoot 'app\frontend\dist'
$active = Join-Path $LmsRoot 'frontend-live'
$liveIndex = Join-Path $active 'index.html'
$incomingIndex = Join-Path $build 'index.html'

function Assert-LiveIndex {
    if ((Get-FileHash -LiteralPath $liveIndex).Hash -ne $ExpectedLiveIndexHash) {
        throw 'The live frontend changed since review. Rebuild with the latest deployed changes.'
    }
}

Assert-LiveIndex
$html = [System.IO.File]::ReadAllText($incomingIndex)
$entry = [regex]::Match($html, '<script\b[^>]*\bsrc="/(assets/index-[\w-]+\.js)"')
if (-not $entry.Success) { throw 'Missing frontend JavaScript entry' }
$bundle = [System.IO.File]::ReadAllText((Join-Path $build $entry.Groups[1].Value))
$attendanceLabel = 'حضور و غیاب'
if (-not $bundle.Contains($attendanceLabel) -or -not $bundle.Contains('/api/admin/attendance/') -or -not $bundle.Contains('policy/')) {
    throw 'Attendance navigation or settings are missing. Build from the current workspace.'
}

foreach ($asset in Get-ChildItem -LiteralPath (Join-Path $build 'assets') -File) {
    $target = Join-Path $live ('assets\' + $asset.Name)
    if (Test-Path -LiteralPath $target) {
        if ((Get-FileHash -LiteralPath $asset.FullName).Hash -ne (Get-FileHash -LiteralPath $target).Hash) {
            throw "Frontend asset collision: $($asset.Name)"
        }
    } else {
        Copy-Item -LiteralPath $asset.FullName -Destination $target
    }
}

$backup = Join-Path $LmsRoot ('backups\frontend-' + [guid]::NewGuid())
New-Item -ItemType Directory -Path $backup | Out-Null
$next = Join-Path $active ('index-' + [guid]::NewGuid() + '.next')
Copy-Item -LiteralPath $incomingIndex -Destination $next
try {
    Assert-LiveIndex
    [System.IO.File]::Replace($next, $liveIndex, (Join-Path $backup 'index.html'))
} finally {
    if (Test-Path -LiteralPath $next) { Remove-Item -LiteralPath $next }
}
Write-Output "Frontend deployed. Previous index: $backup"
