; Inno Setup script for the QoreBit installer. CI runs: ISCC packaging\QoreBit.iss
; Installs for the current user only (no admin prompt) into %LOCALAPPDATA%\Programs\QoreBit.
; QoreBit was called MixTeam before: it keeps the same AppId, so installing QoreBit replaces
; MixTeam (its program folder and shortcuts are removed; settings move over on first start).

#define AppVersion GetEnv("QOREBIT_VERSION")
#if AppVersion == ""
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{8F1B6C2E-4C1D-4E7A-9B1E-6C2D9A7E5F31}
AppName=QoreBit
AppVersion={#AppVersion}
AppVerName=QoreBit {#AppVersion}
AppPublisher=Noctera
DefaultDirName={localappdata}\Programs\QoreBit
UsePreviousAppDir=no
DisableDirPage=auto
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=QoreBit-Setup-{#AppVersion}
SetupIconFile=qorebit.ico
UninstallDisplayIcon={app}\qorebit.ico
UninstallDisplayName=QoreBit
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=force
SetupLogging=yes
CloseApplicationsFilter=*.exe,*.dll,*.pyd
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[InstallDelete]
; An update replaces the program files. Your settings and team live in %APPDATA%\QoreBit and stay.
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\python"
; The old MixTeam program and its shortcuts.
Type: filesandordirs; Name: "{localappdata}\Programs\MixTeam"
Type: files; Name: "{autoprograms}\MixTeam.lnk"
Type: files; Name: "{autodesktop}\MixTeam.lnk"

[Registry]
; QoreBit adds itself to "open when I sign in" (a setting in the app). Uninstalling removes it.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "QoreBit"; Flags: uninsdeletevalue

[Files]
Source: "..\build\QoreBit\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\QoreBit"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\QoreBit.pyw"""; WorkingDir: "{app}\app"; IconFilename: "{app}\qorebit.ico"; Comment: "QoreBit by Noctera: your AI team, on your own plans"
Name: "{autodesktop}\QoreBit"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\QoreBit.pyw"""; WorkingDir: "{app}\app"; IconFilename: "{app}\qorebit.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\QoreBit.pyw"""; WorkingDir: "{app}\app"; Description: "Open QoreBit now"; Flags: nowait postinstall skipifsilent
; In-app updates install silently: reopen QoreBit afterwards.
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\QoreBit.pyw"""; WorkingDir: "{app}\app"; Flags: nowait skipifnotsilent

[Code]
// In-app updates start this installer while QoreBit is still closing. Give it a moment, then
// close anything still running from QoreBit's folder (a helper the app started, say), so no
// file is in use and the update can't fail halfway.
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
  Dir: String;
begin
  Result := '';
  Dir := ExpandConstant('{app}');
  StringChangeEx(Dir, '''', '''''', True);
  if WizardSilent then
    Sleep(3000);
  Exec('powershell.exe',
    '-NoProfile -NonInteractive -WindowStyle Hidden -Command "Get-CimInstance Win32_Process | ' +
    'Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith(''' + Dir + '\'', ' +
    '[System.StringComparison]::OrdinalIgnoreCase) } | ' +
    'ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"',
    '', SW_HIDE, ewWaitUntilTerminated, Code);
  Sleep(1000);
end;
