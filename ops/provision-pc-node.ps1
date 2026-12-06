<#
.SYNOPSIS
  One-Command Windows 10/11 PC Node Provisioner for Station Node Control (All 12 Blocks).
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\ops\provision-pc-node.ps1 -PageKey carlos -PageName "Carlos Rutina Real" -AssetId 1503088536215663 -BioLink "https://linktwin.co/slgfhg"
#>
param(
  [string]$PageKey = "sofia",
  [string]$PageName = "Sofía Bienestar",
  [string]$AssetId = "",
  [string]$BioLink = "https://linktw.in/lpsneg",
  [string]$NodeName = "",
  [switch]$InstallStartupTask,
  [switch]$NoLaunch
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$AppDir = Join-Path $RepoRoot "apps\node-control"
$DataDir = Join-Path $AppDir "data"
$RootationDir = Join-Path $HOME "rootation"
$RefDir = Join-Path $RootationDir "assets\RootationRef"

Write-Host "=== Station Node Control — Windows PC Provisioner (All 12 Blocks) ===" -ForegroundColor Cyan

# 1. Verify Python 3
$PyCmd = $null
if (Get-Command py -ErrorAction SilentlyContinue) { $PyCmd = "py -3" }
elseif (Get-Command python -ErrorAction SilentlyContinue) { $PyCmd = "python" }
else {
  Write-Host "[!] Python 3 not found. Installing via winget..." -ForegroundColor Yellow
  winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
  $PyCmd = "py -3"
}

# 2. Verify FFmpeg & Pillow (required for Block 6 9:16 Video Factory)
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
  Write-Host "[1/4] Installing FFmpeg via winget (for Block 6 fast 9:16 Video Factory)..." -ForegroundColor Yellow
  try {
    winget install -e --id Gyan.FFmpeg --accept-source-agreements --accept-package-agreements
  } catch {
    Write-Host "[warn] Could not auto-install FFmpeg via winget — install manually from https://ffmpeg.org" -ForegroundColor DarkYellow
  }
}

Write-Host "[2/4] Ensuring Pillow (caption renderer) is installed..." -ForegroundColor Green
Invoke-Expression "$PyCmd -m pip install --quiet --upgrade pillow"

# 3. Create directories & write node.env
New-Item -ItemType Directory -Force -Path $DataDir, $RefDir, (Join-Path $RootationDir "ready_to_post"), (Join-Path $RootationDir "assets\masters") | Out-Null
$CleanNodeName = if ($NodeName) { $NodeName } else { "$env:COMPUTERNAME (Windows PC)" }

@"
NODE_CONTROL_PLATFORM=pc_windows
NODE_CONTROL_NODE_ID=pc-$PageKey-$($env:COMPUTERNAME.ToLower())
NODE_CONTROL_NODE_NAME=$CleanNodeName
ROOTATION_PAGE_KEY=$PageKey
ROOTATION_PAGE_NAME=$PageName
ROOTATION_ASSET_ID=$AssetId
ROOTATION_BIO_LINK=$BioLink
ROOTATION_DIR=$RootationDir
ROOTATION_FLOW_REF_DIR=$RefDir
"@ | Set-Content -Encoding UTF8 (Join-Path $DataDir "node.env")

# Sync locked Rootation reference assets if present alongside repo
$LocalAssets = Join-Path $HOME "Projects\Rootation\assets"
if (Test-Path $LocalAssets) {
  Write-Host "  -> Copying locked Rootation Jar + Persona sheets + 4K B-roll..." -ForegroundColor Green
  if (Test-Path "$LocalAssets\AMZ_MAIN_upload.jpg") { Copy-Item "$LocalAssets\AMZ_MAIN_upload.jpg" "$RefDir\01_Rootation_Jar_Official.jpg" -Force }
  if (Test-Path "$LocalAssets\Persona_Sofia_ES.jpg") { Copy-Item "$LocalAssets\Persona_Sofia_ES.jpg" "$RefDir\02_Persona_Sofia_ES.jpg" -Force }
  if (Test-Path "$LocalAssets\Persona_Carlos_ES.jpg") { Copy-Item "$LocalAssets\Persona_Carlos_ES.jpg" "$RefDir\03_Persona_Carlos_ES.jpg" -Force }
  if (Test-Path "$LocalAssets\persona_maya_en.jpg") { Copy-Item "$LocalAssets\persona_maya_en.jpg" "$RefDir\04_Persona_Maya_EN.jpg" -Force }
  if (Test-Path "$LocalAssets\Persona_Lupita_ES.jpg") { Copy-Item "$LocalAssets\Persona_Lupita_ES.jpg" "$RefDir\05_Persona_Lupita_ES.jpg" -Force }
  Get-ChildItem "$LocalAssets\IMG_*.MOV" -ErrorAction SilentlyContinue | Copy-Item -Destination (Join-Path $RootationDir "assets") -Force
}

# 4. Optional Windows Auto-Start Scheduled Task on User Logon
if ($InstallStartupTask) {
  Write-Host "[3/4] Registering Windows Logon auto-start task 'StationNodeControl'..." -ForegroundColor Green
  $BatPath = Join-Path $AppDir "Start-Station-PC.bat"
  schtasks /Create /F /SC ONLOGON /TN "StationNodeControl" /TR "`"$BatPath`"" | Out-Null
}

Write-Host "[4/4] Windows PC Node provisioned cleanly!" -ForegroundColor Cyan
Write-Host "  -> Double-click anytime : $AppDir\Start-Station-PC.bat"
Write-Host "  -> First-time 1-minute onboarding:"
Write-Host "     1. Sign into Facebook Business Suite ($PageName) in the launched Brave window."
Write-Host "     2. Sign into Google Flow (flow.google.com) in the launched Chrome window."
Write-Host "     3. Register this PC's Tailscale IP in Block 11 Hybrid Fleet!"

if (-not $NoLaunch) {
  Invoke-Expression "$PyCmd `"$AppDir\start_pc.py`""
}
