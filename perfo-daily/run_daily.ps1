# Codzienne przeliczenie listy (Harmonogram zadań Windows, np. 07:00).
# Rejestracja (PowerShell jako użytkownik, który ma repo):
#   $a = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$PWD\run_daily.ps1`""
#   $t = New-ScheduledTaskTrigger -Daily -At 07:00
#   Register-ScheduledTask -TaskName "PerfoDaily-run" -Action $a -Trigger $t
$ErrorActionPreference = "Stop"
$env:PYTHONUTF8 = "1"
Set-Location "$PSScriptRoot\backend"
& ".\.venv\Scripts\python.exe" -m app.cli sync 2>&1 | Tee-Object -FilePath "data\run_daily.log" -Append   # pomijane, gdy brak konfiguracji API
& ".\.venv\Scripts\python.exe" -m app.cli run 2>&1 | Tee-Object -FilePath "data\run_daily.log" -Append
