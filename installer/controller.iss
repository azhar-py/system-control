; SystemControl Controller installer - installs to the user's profile and creates a
; desktop icon (and Start-menu entry). This is the app you open on your own PC.
#define AppVer GetEnv("SC_VERSION")

[Setup]
AppName=SystemControl Controller
AppVersion={#AppVer}
AppPublisher=azhar-py
DefaultDirName={localappdata}\Programs\SystemControl Controller
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=SystemControl-Controller-Setup
Compression=lzma2
SolidCompression=yes
SetupIconFile=..\assets\control.ico
UninstallDisplayIcon={app}\control.exe
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\control.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\SystemControl Controller"; Filename: "{app}\control.exe"
Name: "{autodesktop}\SystemControl Controller"; Filename: "{app}\control.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\control.exe"; Flags: nowait postinstall skipifsilent; Description: "Launch SystemControl Controller now"
