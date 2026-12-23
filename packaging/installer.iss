; Inno Setup 6.3 or later. Run it through packaging/build.ps1, or:
;   ISCC /DAppVersion=0.1.0 /DSource=<built poe-coach folder> /DIcon=<poe-coach.ico> /O<out> installer.iss

#ifndef AppVersion
  #error Pass /DAppVersion=x.y.z
#endif
#ifndef Source
  #error Pass /DSource=<the built poe-coach folder>
#endif
#ifndef Icon
  #error Pass /DIcon=<poe-coach.ico from the build>
#endif

#define RunKey "Software\Microsoft\Windows\CurrentVersion\Run"

[Setup]
; Never change AppId: Windows finds the installed copy by it when updating.
AppId={{2456F8E0-5B07-4A4E-97DF-9AE8436540F4}
AppName=poe-coach
AppVersion={#AppVersion}
AppVerName=poe-coach {#AppVersion}
AppPublisher=poe-coach
AppPublisherURL=https://github.com/tayjl/poe-coach
AppSupportURL=https://github.com/tayjl/poe-coach
VersionInfoVersion={#AppVersion}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
DefaultDirName={localappdata}\Programs\poe-coach
DisableProgramGroupPage=yes
LicenseFile={#Source}\LICENSE.txt
SetupIconFile={#Icon}
UninstallDisplayIcon={app}\poe-coach.exe
UninstallDisplayName=poe-coach
OutputBaseFilename=poe-coach-{#AppVersion}-setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; Setup asks, then closes a running copy through Windows' Restart Manager. The app still closes
; normally; "force" is for the PoB worker and `poecoach mcp`, which have no window to ask.
CloseApplications=force
RestartApplications=no
; An update starts with both boxes unticked, so it never undoes what the player set in the app.
UsePreviousTasks=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
ConfirmUninstall=Remove %1 from this PC?%n%nYour characters, settings and the downloaded Path of Building engine stay in %%LOCALAPPDATA%%\poe-coach. Delete that folder yourself if you no longer want them.

[Tasks]
Name: "desktopicon"; Description: "Create a desktop icon"; Flags: unchecked
Name: "autostart"; Description: "Start with Windows (in the tray)"; Flags: unchecked

[InstallDelete]
; An update must not leave libraries of the old version beside the new ones.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#Source}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\poe-coach"; Filename: "{app}\poe-coach.exe"
Name: "{autodesktop}\poe-coach"; Filename: "{app}\poe-coach.exe"; Tasks: desktopicon

[Registry]
; The same value as platform/autostart.py writes.
Root: HKCU; Subkey: "{#RunKey}"; ValueType: string; ValueName: "poe-coach"; ValueData: """{app}\poe-coach.exe"" --tray"; Tasks: autostart

[Run]
Filename: "{app}\poe-coach.exe"; Description: "Start poe-coach"; Flags: nowait postinstall skipifsilent

[Code]
{ The app hides in the tray when its window is closed, so only taskkill ends it here. The database
  survives that. The worker and `poecoach mcp` run from poecoach.exe. }
procedure CloseRunningCopy;
var
  Code: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM poe-coach.exe /IM poecoach.exe', '',
    SW_HIDE, ewWaitUntilTerminated, Code);
  Sleep(500);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Command: String;
begin
  if CurUninstallStep = usUninstall then
  begin
    CloseRunningCopy;
    { Also when it was turned on in the app's Settings, but not another copy's value. }
    if RegQueryStringValue(HKCU, '{#RunKey}', 'poe-coach', Command) and
       (Pos(Lowercase(ExpandConstant('{app}\')), Lowercase(Command)) > 0) then
      RegDeleteValue(HKCU, '{#RunKey}', 'poe-coach');
  end;
end;
