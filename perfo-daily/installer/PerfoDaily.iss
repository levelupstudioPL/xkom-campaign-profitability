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
; electron-builder zapisuje InstallLocation pod HKCU\Software\<GUID z appId>; GUID wyliczany w CI
#ifndef AppGuidKey
  #define AppGuidKey "67c66fdd-e76a-52a5-a284-1db2307ac360"
#endif
#define AppInstaller "PerfoDailyApp-" + AppVersion + "-win-x64.exe"
#define ServerPort "8000"

[Setup]
AppId={{AC8E5689-4172-40B5-B2B0-9D1FB647A9A4}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\Perfo Daily
DefaultGroupName=Perfo Daily
UninstallDisplayIcon={app}\server\{#ServerExe}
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

[Files]
Source: "..\dist\PerfoDailyServer\*"; DestDir: "{app}\server"; Flags: ignoreversion recursesubdirs createallsubdirs; Components: server
; aplikacja desktopowa: instalator NSIS z electron-buildera (per użytkownik, %LOCALAPPDATA%\Programs\Perfo Daily) — tę samą
; lokalizację aktualizuje potem electron-updater
Source: "..\desktop\release\{#AppInstaller}"; DestDir: "{tmp}"; Flags: deleteafterinstall; Components: app

[Icons]
Name: "{group}\Perfo Daily (przeglądarka)"; Filename: "http://127.0.0.1:{#ServerPort}/"; Components: server
Name: "{group}\Serwer Perfo Daily — uruchom"; Filename: "{app}\server\{#ServerExe}"; Components: server
Name: "{group}\Serwer Perfo Daily — przelicz listę teraz"; Filename: "{app}\server\{#ServerExe}"; Parameters: "--run-daily"; Components: server
Name: "{group}\Resetuj hasło administratora Perfo Daily"; Filename: "{app}\server\{#ServerExe}"; Parameters: "--reset-admin"; Components: server
Name: "{group}\Dane i logi Perfo Daily"; Filename: "{localappdata}\PerfoDaily"; Components: server
; skróty aplikacji tworzy jej własny instalator (pulpit + menu Start)

[Run]
; instalacja aplikacji desktopowej (cicho) — przed zadaniami, żeby skróty były gotowe
Filename: "{tmp}\{#AppInstaller}"; Parameters: "/S"; Flags: waituntilterminated; StatusMsg: "Instalowanie aplikacji Perfo Daily…"; Components: app
; zadania w Harmonogramie (bez uprawnień admina — dla bieżącego użytkownika)
Filename: "schtasks.exe"; Parameters: "/Create /F /SC ONLOGON /TN ""PerfoDaily-Server"" /TR ""\""{app}\server\{#ServerExe}\"" --no-browser"""; Flags: runhidden; Tasks: autostart
Filename: "schtasks.exe"; Parameters: "/Create /F /SC DAILY /ST 07:00 /TN ""PerfoDaily-Daily"" /TR ""\""{app}\server\{#ServerExe}\"" --run-daily"""; Flags: runhidden; Tasks: daily
; nocna aktualizacja serwera — przed cyklem o 7:00, żeby lista liczyła się już na nowej wersji
Filename: "schtasks.exe"; Parameters: "/Create /F /SC DAILY /ST 06:30 /TN ""PerfoDaily-Update"" /TR ""\""{app}\server\{#ServerExe}\"" --self-update"""; Flags: runhidden; Components: server
; gdy rano komputer był wyłączony: sprawdzenie 5 min po zalogowaniu
Filename: "schtasks.exe"; Parameters: "/Create /F /SC ONLOGON /DELAY 0005:00 /TN ""PerfoDaily-UpdateLogon"" /TR ""\""{app}\server\{#ServerExe}\"" --self-update"""; Flags: runhidden; Components: server
; start serwera i otwarcie przeglądarki po instalacji (pierwsze uruchomienie = kreator konta admina)
Filename: "{app}\server\{#ServerExe}"; Flags: nowait postinstall skipifsilent; Description: "Uruchom serwer i otwórz Perfo Daily w przeglądarce"; Components: server
Filename: "{code:DesktopAppExe}"; Flags: nowait postinstall skipifsilent unchecked skipifdoesntexist; Description: "Uruchom aplikację Perfo Daily"; Components: app; Check: DesktopAppFound
; aktualizacja cicha (uruchomiona przez serwer z parametrem /UPDATE): serwer startuje ponownie bez przeglądarki
Filename: "{app}\server\{#ServerExe}"; Parameters: "--no-browser"; Flags: nowait; Components: server; Check: WizardSilent

[UninstallRun]
Filename: "schtasks.exe"; Parameters: "/Delete /F /TN ""PerfoDaily-Server"""; Flags: runhidden; RunOnceId: "delTaskServer"
Filename: "schtasks.exe"; Parameters: "/Delete /F /TN ""PerfoDaily-Daily"""; Flags: runhidden; RunOnceId: "delTaskDaily"
Filename: "schtasks.exe"; Parameters: "/Delete /F /TN ""PerfoDaily-Update"""; Flags: runhidden; RunOnceId: "delTaskUpdate"
Filename: "schtasks.exe"; Parameters: "/Delete /F /TN ""PerfoDaily-UpdateLogon"""; Flags: runhidden; RunOnceId: "delTaskUpdateLogon"
Filename: "taskkill.exe"; Parameters: "/F /IM {#ServerExe}"; Flags: runhidden; RunOnceId: "killServer"
Filename: "taskkill.exe"; Parameters: "/F /IM ""{#DesktopExe}"""; Flags: runhidden; RunOnceId: "killApp"
Filename: "{localappdata}\Programs\perfo-daily-desktop\Uninstall Perfo Daily.exe"; Parameters: "/S"; Flags: runhidden skipifdoesntexist; RunOnceId: "uninstApp"
Filename: "{localappdata}\Programs\Perfo Daily\Uninstall Perfo Daily.exe"; Parameters: "/S"; Flags: runhidden skipifdoesntexist; RunOnceId: "uninstAppOld"

[Code]
// Aplikacja desktopowa instaluje się instalatorem electron-builder (oneClick, per użytkownik) do
// %LOCALAPPDATA%\Programs\<nazwa pakietu> — czyli "perfo-daily-desktop", nie "Perfo Daily".
// Szukamy exe w znanych miejscach i w rejestrze (InstallLocation zapisywany przez electron-builder).
function FindDesktopAppExe(): String;
var
  Candidates: array of String;
  I: Integer;
  Loc: String;
begin
  Result := '';
  SetArrayLength(Candidates, 2);
  Candidates[0] := ExpandConstant('{localappdata}\Programs\perfo-daily-desktop\{#DesktopExe}');
  Candidates[1] := ExpandConstant('{localappdata}\Programs\Perfo Daily\{#DesktopExe}');
  for I := 0 to GetArrayLength(Candidates) - 1 do
    if FileExists(Candidates[I]) then begin Result := Candidates[I]; Exit; end;
  if RegQueryStringValue(HKCU, 'Software\{#AppGuidKey}', 'InstallLocation', Loc) then
    if FileExists(AddBackslash(Loc) + '{#DesktopExe}') then Result := AddBackslash(Loc) + '{#DesktopExe}';
end;

function DesktopAppExe(Param: String): String;
begin
  Result := FindDesktopAppExe();
end;

function DesktopAppFound(): Boolean;
begin
  Result := FindDesktopAppExe() <> '';
end;

// Gdy instalowany jest serwer + aplikacja na tym samym komputerze, aplikacja dostaje adres serwera
// (default-config.json obok exe) — użytkownik nie musi nic wpisywać.
procedure CurStepChanged(CurStep: TSetupStep);
var
  Cfg, Dir: String;
begin
  // konfiguracja aplikacji w jej katalogu danych (%APPDATA%\Perfo Daily) — tylko gdy jeszcze jej nie ma
  if (CurStep = ssPostInstall) and WizardIsComponentSelected('app') then
  begin
    Dir := ExpandConstant('{userappdata}\Perfo Daily');
    if not FileExists(Dir + '\config.json') then
    begin
      ForceDirectories(Dir);
      if WizardIsComponentSelected('server') then
        Cfg := '{"serverUrl": "http://127.0.0.1:{#ServerPort}", "minimizeToTray": true, "openAtLogin": true}'
      else
        Cfg := '{"serverUrl": "", "minimizeToTray": true, "openAtLogin": true}';
      SaveStringToFile(Dir + '\config.json', Cfg, False);
    end;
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
