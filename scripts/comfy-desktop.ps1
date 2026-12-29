# Starts the Comfy Desktop ComfyUI in API mode (without opening the app), with the shared models.
# Usage: scripts\comfy-desktop.ps1 [-Port 8188] [extra ComfyUI args]
param([int]$Port = 8188, [Parameter(ValueFromRemainingArguments = $true)]$Rest)
$ErrorActionPreference = "Stop"
$install = "$env:LOCALAPPDATA\Comfy-Desktop\ComfyUI-Installs\ComfyUI"
$data = "$env:APPDATA\Comfy Desktop"
# Older Comfy Desktop versions write shared_model_paths.yaml; newer ones, one file per installation.
$paths = @("$data\shared_model_paths.yaml") + @(Get-ChildItem "$data\instance-model-paths\*.yaml" -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending | ForEach-Object { $_.FullName }) | Where-Object { Test-Path $_ } | Select-Object -First 1
$extra = @(); if ($paths) { $extra = @("--extra-model-paths-config", $paths) }
# Newer versions keep the packages (PyTorch...) in a virtual environment next to main.py.
$python = "$install\ComfyUI\.venv\Scripts\python.exe"
if (-not (Test-Path $python)) { $python = "$install\standalone-env\python.exe" }
if (-not (Test-Path $python)) { throw "Comfy Desktop not found in $install" }
Set-Location "$install\ComfyUI"
$ErrorActionPreference = "Continue"  # ComfyUI logs to stderr; in PS 5.1 that would become a fatal error
&$python main.py --listen 127.0.0.1 --port $Port `
    @extra --disable-auto-launch @Rest
