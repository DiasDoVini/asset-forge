# Starts the Comfy Desktop ComfyUI in API mode (without opening the app), with the shared models.
# Usage: scripts\comfy-desktop.ps1 [-Port 8188] [extra ComfyUI args]
param([int]$Port = 8188, [Parameter(ValueFromRemainingArguments = $true)]$Rest)
$ErrorActionPreference = "Stop"
$install = "$env:LOCALAPPDATA\Comfy-Desktop\ComfyUI-Installs\ComfyUI"
$shared = "$env:APPDATA\Comfy Desktop\shared_model_paths.yaml"
if (-not (Test-Path "$install\standalone-env\python.exe")) { throw "Comfy Desktop not found in $install" }
Set-Location "$install\ComfyUI"
$ErrorActionPreference = "Continue"  # ComfyUI logs to stderr; in PS 5.1 that would become a fatal error
&"$install\standalone-env\python.exe" main.py --listen 127.0.0.1 --port $Port `
    --extra-model-paths-config $shared --disable-auto-launch @Rest
