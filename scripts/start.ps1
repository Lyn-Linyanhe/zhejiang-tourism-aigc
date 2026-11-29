$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $projectRoot
$env:PYTHONPATH = Join-Path $projectRoot "backend"
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
  throw "FFmpeg was not found. Install FFmpeg and add it to PATH."
}
Write-Host "Starting the service. Open the listening URL printed below." -ForegroundColor Green
python .\backend\main.py
