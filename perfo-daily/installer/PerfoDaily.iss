; Inno Setup 6 — jeden instalator Perfo Daily: serwer (PyInstaller) + aplikacja desktopowa (Electron).
; Budowanie: build.ps1 (lokalnie) albo .github/workflows/release.yml (GitHub Actions, windows-latest).
; Wymagane przed kompilacją:
;   dist\PerfoDailyServer\            (pyinstaller installer\perfo-server.spec)
;   desktop\release\win-unpacked\     (cd desktop && npx electron-builder --win --dir)
;   installer\branding\out\           (python installer\branding\make_icons.py)

#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif
#define AppName "Perfo Daily"
#define AppPublisher "Level Up Michał Dziwniel"
#define ServerExe "PerfoDailyServer.exe"
#define DesktopExe "Perfo Daily.exe"
#define ServerPort "8000"

[Setup]
AppId={{AC8E5689-4172-40B5-B2B0-9D1FB647A9A4}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\Perfo Daily
DefaultGroupName=Perfo Daily
UninstallDisplayIcon={app}\app\{#DesktopExe}
OutputDir=..\release
OutputBaseFilename=PerfoDaily-Setup-{#AppVersion}
SetupIconFile=branding\out\icon.ico
WizardImageFile=branding\out\wizard.bmp
WizardSmallImageFile=branding\out\wizard-small.bmp
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesInstallIn64BitMode=x64compatible
DisableProgramGroupPage=yes
ShowLanguageDialog=no
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "polish"; MessagesFile: "compiler:Languages\Polish.isl"

[Types]
Name: "full"; Description: "Serwer + aplikacja (jeden komputer — lead / osoba prowadząca)"
Name: "client"; Description: "Tylko aplikacja (łączy się z serwerem w firmie)"
Name: "custom"; Description: "Wybór własny"; Flags: iscustom

[Components]
Name: "server"; Description: "Serwer Perfo Daily (dane, reguły, lista dnia) — uruchamia się przy logowaniu, działa pod http://127.0.0.1:{#ServerPort}"; Types: full custom
Name: "app"; Description: "Aplikacja Perfo Daily (ikona w zasobniku, powiadomienia, odznaczanie kart)"; Types: full client custom

[Tasks]
Name: "autostart"; Description: "Uruchamiaj serwer przy logowaniu do Windows"; Components: server
Name: "daily"; Description: "Codziennie o 07:00 pobieraj dane i przeliczaj listę (Harmonogram zadań)"; Components: server
Name: "desktopicon"; Description: "Skrót na pulpicie"; Components: app

[Files]
Source: "..\dist\PerfoDailyServer\*"; DestDir: "{app}\server"; Flags: ignoreversion recursesubdirs createallsubdirs; Components: server
Source: "..\desktop\release\win-unpacked\*"; DestDir: "{app}\app"; Flags: ignoreversion recursesubdirs createallsubdirs; Components: app

[Icons]
Name: "{group}\Perfo Daily"; Filename: "{app}\app\{#DesktopExe}"; Components: app
Name: "{group}\Perfo Daily (przeglądarka)"; Filename: "http://127.0.0.1:{#ServerPort}/"; Components: server
Name: "{group}\Serwer Perfo Daily — uruchom"; Filename: "{app}\server\{#ServerExe}"; Components: server
Name: "{group}\Serwer Perfo Daily — przelicz listę teraz"; Filename: "{app}\server\{#ServerExe}"; Parameters: "--run-daily"; Components: server
Name: "{group}\Resetuj hasło administratora Perfo Daily"; Filename: "{app}\server\{#ServerExe}"; Parameters: "--reset-admin"; Components: server
Name: "{group}\Dane i logi Perfo Daily"; Filename: "{localappdata}\PerfoDaily"; Components: server
Name: "{autodesktop}\Perfo Daily"; Filename: "{app}\app\{#DesktopExe}"; Tasks: desktopicon

[Run]
; zadania w Harmonogramie (bez uprawnień admina — dla bieżącego użytkownika)
Filename: "schtasks.exe"; Parameters: "/Create /F /SC ONLOGON /TN ""PerfoDaily-Server"" /TR ""\""{app}\server\{#ServerExe}\"" --no-browser"""; Flags: runhidden; Tasks: autostart
Filename: "schtasks.exe"; Parameters: "/Create /F /SC DAILY /ST 07:00 /TN ""PerfoDaily-Daily"" /TR ""\""{app}\server\{#ServerExe}\"" --run-daily"""; Flags: runhidden; Tasks: daily
; start serwera i otwarcie przeglądarki po instalacji (pierwsze uruchomienie = kreator konta admina)
Filename: "{app}\server\{#ServerExe}"; Flags: nowait postinstall skipifsilent; Description: "Uruchom serwer i otwórz Perfo Daily w przeglądarce"; Components: server
Filename: "{app}\app\{#DesktopExe}"; Flags: nowait postinstall skipifsilent unchecked; Description: "Uruchom aplikację Perfo Daily"; Components: app

[UninstallRun]
Filename: "schtasks.exe"; Parameters: "/Delete /F /TN ""PerfoDaily-Server"""; Flags: runhidden; RunOnceId: "delTaskServer"
Filename: "schtasks.exe"; Parameters: "/Delete /F /TN ""PerfoDaily-Daily"""; Flags: runhidden; RunOnceId: "delTaskDaily"
Filename: "taskkill.exe"; Parameters: "/F /IM {#ServerExe}"; Flags: runhidden; RunOnceId: "killServer"
Filename: "taskkill.exe"; Parameters: "/F /IM ""{#DesktopExe}"""; Flags: runhidden; RunOnceId: "killApp"

[Code]
// Gdy instalowany jest serwer + aplikacja na tym samym komputerze, aplikacja dostaje adres serwera
// (default-config.json obok exe) — użytkownik nie musi nic wpisywać.
procedure CurStepChanged(CurStep: TSetupStep);
var
  Cfg: String;
begin
  if (CurStep = ssPostInstall) and WizardIsComponentSelected('app') then
  begin
    if WizardIsComponentSelected('server') then
      Cfg := '{"serverUrl": "http://127.0.0.1:{#ServerPort}", "minimizeToTray": true, "openAtLogin": true}'
    else
      Cfg := '{"serverUrl": "", "minimizeToTray": true, "openAtLogin": true}';
    SaveStringToFile(ExpandConstant('{app}\app\default-config.json'), Cfg, False);
  end;
end;

function InitializeSetup(): Boolean;
var
  Code: Integer;
begin
  // zatrzymaj działający serwer przed nadpisaniem plików (aktualizacja)
  Exec('taskkill.exe', '/F /IM {#ServerExe}', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Result := True;
end;
