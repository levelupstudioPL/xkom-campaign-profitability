# Buduje kompletny instalator Windows: release\PerfoDaily-Setup-<wersja>.exe
# Wymagania na maszynie budującej: Python 3.11+, Node 20+, Inno Setup 6 (winget install JRSoftware.InnoSetup)
# Użycie:  .\build.ps1            (pełny build)
#          .\build.ps1 -SkipDesktop   (tylko serwer + instalator bez aplikacji Electron)
param([switch]$SkipDesktop, [string]$Version = "")
$ErrorActionPreference = "Stop"
$env:PYTHONUTF8 = "1"
Set-Location $PSScriptRoot

if (-not $Version) { $Version = (Get-Content desktop\package.json | ConvertFrom-Json).version }
Write-Host "== Perfo Daily $Version — build instalatora" -ForegroundColor Cyan

Write-Host "== 1/5 Ikony (logo: installer\branding\logo.png, jeśli jest)"
if (-not (Test-Path backend\.venv)) { python -m venv backend\.venv }
& backend\.venv\Scripts\pip.exe install -q -r backend\requirements.txt pyinstaller pillow
& backend\.venv\Scripts\python.exe installer\branding\make_icons.py

Write-Host "== 2/5 Frontend"
Push-Location frontend; npm ci; npm run build; Pop-Location

Write-Host "== 3/5 Serwer (PyInstaller)"
if (Test-Path dist) { Remove-Item dist -Recurse -Force }
& backend\.venv\Scripts\pyinstaller.exe installer\perfo-server.spec --noconfirm --distpath dist --workpath build\pyinstaller
if (-not (Test-Path "dist\PerfoDailyServer\PerfoDailyServer.exe")) { throw "PyInstaller nie wyprodukował exe" }

if (-not $SkipDesktop) {
  Write-Host "== 4/5 Aplikacja desktopowa (Electron, win-unpacked)"
  Push-Location desktop; npm ci; npx electron-builder --win; Pop-Location
  if (-not (Test-Path "desktop\release\PerfoDailyApp-$Version-win-x64.exe")) { throw "electron-builder nie wyprodukował instalatora NSIS" }
} else {
  New-Item -ItemType Directory -Force desktop\release\win-unpacked | Out-Null
}

Write-Host "== 5/5 Inno Setup"
$iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "${env:ProgramFiles}\Inno Setup 6\ISCC.exe", "${env:LOCALAPPDATA}\Programs\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Brak Inno Setup 6: winget install JRSoftware.InnoSetup" }
& $iscc "/DAppVersion=$Version" installer\PerfoDaily.iss
Write-Host "== Gotowe: release\PerfoDaily-Setup-$Version.exe" -ForegroundColor Green
