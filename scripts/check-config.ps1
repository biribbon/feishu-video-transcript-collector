$ErrorActionPreference = "Stop"
$RootDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Python = Join-Path $RootDir "collector\.venv\Scripts\python.exe"
& $Python (Join-Path $RootDir "scripts\check_config.py")
exit $LASTEXITCODE
