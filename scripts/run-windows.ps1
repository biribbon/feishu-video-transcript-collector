$ErrorActionPreference = "Stop"
$RootDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Python = Join-Path $RootDir "collector\.venv\Scripts\python.exe"
Set-Location (Join-Path $RootDir "collector")
& $Python bot.py
