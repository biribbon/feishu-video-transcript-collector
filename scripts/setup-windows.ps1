$ErrorActionPreference = "Stop"
$RootDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
py -3.12 -m venv (Join-Path $RootDir "collector\.venv")
$Python = Join-Path $RootDir "collector\.venv\Scripts\python.exe"
& $Python -m pip install -q --disable-pip-version-check --upgrade pip
& $Python -m pip install -q --disable-pip-version-check (Join-Path $RootDir "collector")
New-Item -ItemType Directory -Force -Path (Join-Path $RootDir "logs") | Out-Null
Write-Host "安装完成。运行 scripts\configure-windows.ps1，再运行 scripts\check-config.ps1"
