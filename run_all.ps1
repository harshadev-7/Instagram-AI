# Instagram AI - PowerShell Run Script
# This script provides easy access to the automated Instagram account management system

param(
    [switch]$DryRun,
    [switch]$All,
    [string]$Account,
    [int]$Interval = 3600,
    [switch]$Report,
    [switch]$Pause,
    [switch]$Resume,
    [string]$KillReason = ""
)

# Set working directory
Set-Location $PSScriptRoot

# Activate virtual environment if it exists
$venvPath = ".\.venv\Scripts\Activate.ps1"
if (Test-Path $venvPath) {
    . $venvPath
}

# Build command arguments
$cmdArgs = @()

if ($DryRun) { $cmdArgs += "--dry-run" }
if ($All) { $cmdArgs += "--all" }
if ($Account) { $cmdArgs += "--account"; $cmdArgs += $Account }
if ($Interval -ne 3600) { $cmdArgs += "--interval"; $cmdArgs += $Interval }
if ($Report) { $cmdArgs += "--report" }
if ($Pause) {
    Write-Host "Pausing automation..." -ForegroundColor Yellow
    python run_automation.py --stop
    exit 0
}
if ($Resume) {
    Write-Host "Resuming automation..." -ForegroundColor Green
    python run_automation.py --resume
    exit 0
}

# Handle kill switch
if ($KillReason) {
    Write-Host "Activating kill switch..." -ForegroundColor Red
    python run_automation.py --kill --kill-reason $KillReason
    exit 0
}

# Default: run all accounts
if (-not $cmdArgs) {
    $cmdArgs = @("--all", "--interval", "3600")
}

# Execute
python run_automation.py @cmdArgs