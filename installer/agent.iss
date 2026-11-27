; SystemControl Agent installer - installs silently to the user's profile and runs in the
; background at every login. No desktop icon: the agent is meant to be invisible after setup.
#define AppVer GetEnv("SC_VERSION")

[Setup]
AppName=SystemControl Agent
AppVersion={#AppVer}
AppPublisher=azhar-py
DefaultDirName={localappdata}\Programs\SystemControl Agent
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=SystemControl-Agent-Setup
Compression=lzma2
SolidCompression=yes
SetupIconFile=..\assets\agent.ico
UninstallDisplayIcon={app}\agent.exe
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible

[Files]
Source: "..\dist\agent.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
; Start-menu uninstall entry only. Deliberately NO desktop icon.
Name: "{autoprograms}\SystemControl Agent\Uninstall SystemControl Agent"; Filename: "{uninstallexe}"

[Run]
; Register background auto-start for this user, then launch it hidden right away.
Filename: "{app}\agent.exe"; Parameters: "--install-startup"; Flags: runhidden
Filename: "{app}\agent.exe"; Parameters: "--background"; Flags: nowait runhidden

[UninstallRun]
Filename: "{app}\agent.exe"; Parameters: "--remove-startup"; Flags: runhidden; RunOnceId: "RemoveStartup"
