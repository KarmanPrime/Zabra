; Zabra per-user installer (plan Phase 3).
; Compiled by build-product.ps1 with ISCC /DMyAppVersion=<version>.
; No admin rights: installs to %LOCALAPPDATA%\Programs\Zabra.
; Autostart uses the app's own --install-autostart (Startup-folder shortcut),
; and uninstall only removes it when THIS installer created it (registry flag).

#define MyAppName "Zabra"
#ifndef MyAppVersion
  #define MyAppVersion "0.4.0"
#endif
#define MyAppPublisher "KarmanPrime"
#define MyAppURL "https://github.com/KarmanPrime/Zabra"
#define MyAppExeName "Zabra.exe"

[Setup]
MinVersion=10.0.17763
ArchitecturesAllowed=x64compatible
; AppId GUID intentionally unchanged so Zabra upgrades an existing
; MovieCanon install instead of installing side by side.
AppId={{216CE38F-8339-4BE9-BCCA-01DDF92670F6}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
DefaultDirName={localappdata}\Programs\Zabra
DefaultGroupName={#MyAppName}
PrivilegesRequired=lowest
OutputDir=..\dist_product
OutputBaseFilename=Zabra-Setup-{#MyAppVersion}
SetupIconFile=..\icon.ico
WizardSmallImageFile=..\assets\wizard-small-55.bmp,..\assets\wizard-small-110.bmp
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
LicenseFile=..\LICENSE
InfoBeforeFile=..\THIRD-PARTY-NOTICES.md
ArchitecturesInstallIn64BitMode=x64compatible
DisableProgramGroupPage=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional icons:"
Name: "autostart"; Description: "Start Zabra when I log on (per-user Startup shortcut, no admin)"; GroupDescription: "Startup:"

[Files]
Source: "..\dist_product\Zabra\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; Upgrade cleanup: remove former MovieCanon shortcuts and stale install files
; when Zabra is installed into the same directory. User config is preserved.
Type: files; Name: "{app}\MovieCanon.exe"
Type: files; Name: "{app}\_internal\backend\HandBrakeCLI.exe"
Type: files; Name: "{app}\backend\HandBrakeCLI.exe"
Type: files; Name: "{app}\HandBrakeCLI.exe"
Type: files; Name: "{app}\presets\moviecanon-standard.json"
Type: files; Name: "{group}\MovieCanon.lnk"
Type: files; Name: "{group}\Uninstall MovieCanon.lnk"
Type: files; Name: "{autodesktop}\MovieCanon.lnk"

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Zabra"; ValueType: string; ValueName: "AutostartInstalled"; ValueData: "1"; Tasks: autostart; Flags: uninsdeletevalue

[Run]
Filename: "{app}\{#MyAppExeName}"; Parameters: "--install-autostart"; Tasks: autostart; Flags: runhidden waituntilterminated
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Autostart: String;
  Res: Integer;
begin
  if CurUninstallStep = usUninstall then
  begin
    { Only remove autostart if this installer created it; never touch a }
    { dev/other Zabra's Startup shortcut. Runs before files are deleted. }
    if RegQueryStringValue(HKCU, 'Software\Zabra', 'AutostartInstalled', Autostart) and (Autostart = '1') then
      Exec(ExpandConstant('{app}\{#MyAppExeName}'), '--remove-autostart', '', SW_HIDE, ewWaitUntilTerminated, Res);
  end;
end;

[Messages]
WelcomeLabel2=This will install [name/ver] on your computer.%n%nZabra keeps your media safe: deletes go to the Recycle Bin only, ebook folders and unfinished downloads are never touched, and duplicates are never deleted.%n%nPlease close any running Zabra before continuing.
