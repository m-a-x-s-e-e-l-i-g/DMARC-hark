param(
    [switch]$BackendOnly,
    [switch]$FrontendOnly,
    [switch]$ValidateOnly
)

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$backendPath = Join-Path $root 'backend'
$frontendPath = Join-Path $root 'frontend'

if (-not (Test-Path $backendPath)) {
    throw "Backend folder not found: $backendPath"
}

if (-not (Test-Path $frontendPath)) {
    throw "Frontend folder not found: $frontendPath"
}

if ($BackendOnly -and $FrontendOnly) {
    throw 'Use only one of -BackendOnly or -FrontendOnly.'
}

if ($ValidateOnly) {
    Write-Host 'start.ps1 validation OK.'
    Write-Host "Backend folder:  $backendPath"
    Write-Host "Frontend folder: $frontendPath"
    exit 0
}

function Start-RepoProcess {
    param(
        [Parameter(Mandatory = $true)]
        [string]$WorkingDirectory,
        [Parameter(Mandatory = $true)]
        [string]$Command
    )

    Start-Process -FilePath 'pwsh' -WorkingDirectory $WorkingDirectory -ArgumentList @(
        '-NoExit',
        '-Command',
        $Command
    ) | Out-Null
}

if (-not $FrontendOnly) {
    Start-RepoProcess -WorkingDirectory $backendPath -Command 'python .\main.py'
}

if (-not $BackendOnly) {
    Start-RepoProcess -WorkingDirectory $frontendPath -Command 'npm.cmd run dev -- --host'
}

Write-Host 'Started DMARC-hark services.'
if (-not $FrontendOnly) {
    Write-Host 'Backend:  http://localhost:5000'
}
if (-not $BackendOnly) {
    Write-Host 'Frontend: http://localhost:5173'
}