; Inno Setup script for the MixTeam installer. CI runs: ISCC packaging\MixTeam.iss
; Installs for the current user only (no admin prompt) into %LOCALAPPDATA%\Programs\MixTeam.

#define AppVersion GetEnv("MIXTEAM_VERSION")
#if AppVersion == ""
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{8F1B6C2E-4C1D-4E7A-9B1E-6C2D9A7E5F31}
AppName=MixTeam
AppVersion={#AppVersion}
AppVerName=MixTeam {#AppVersion}
AppPublisher=MixTeam
DefaultDirName={localappdata}\Programs\MixTeam
DisableDirPage=auto
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=MixTeam-Setup-{#AppVersion}
SetupIconFile=mixteam.ico
UninstallDisplayIcon={app}\mixteam.ico
UninstallDisplayName=MixTeam
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
CloseApplicationsFilter=*.exe,*.dll,*.pyd
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[InstallDelete]
; An update replaces the program files. Your settings and team.toml live in %APPDATA%\MixTeam and stay.
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\python"

[Files]
Source: "..\build\MixTeam\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\MixTeam"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\MixTeam.pyw"""; WorkingDir: "{app}\app"; IconFilename: "{app}\mixteam.ico"; Comment: "Your AI team: a Claude manager and employees on your own plans"
Name: "{autodesktop}\MixTeam"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\MixTeam.pyw"""; WorkingDir: "{app}\app"; IconFilename: "{app}\mixteam.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\MixTeam.pyw"""; WorkingDir: "{app}\app"; Description: "Open MixTeam now"; Flags: nowait postinstall skipifsilent
; In-app updates install silently: reopen MixTeam afterwards.
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\MixTeam.pyw"""; WorkingDir: "{app}\app"; Flags: nowait skipifnotsilent
