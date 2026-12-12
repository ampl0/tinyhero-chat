# TinyHero — one-click start (PowerShell). Usage: .\run.ps1 [--port 9000]
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$py = $null
if (Get-Command py -ErrorAction SilentlyContinue) { $py = { py -3 @args } }
elseif (Get-Command python -ErrorAction SilentlyContinue) { $py = { python @args } }
elseif (Get-Command python3 -ErrorAction SilentlyContinue) { $py = { python3 @args } }
if (-not $py) {
  Write-Host "TinyHero needs Python 3: https://www.python.org/downloads/"
  exit 1
}
& $py server.py @args
