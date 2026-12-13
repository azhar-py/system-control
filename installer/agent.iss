; SystemControl Agent installer - installs silently to the user's profile and runs in the
; background at every login. No desktop icon: the agent is meant to be invisible after setup.
#define AppName "Agent"
; Old product name: kept as the AppId so existing installs are still recognised and updated.
#define AppIdent "SystemControl Agent"
#define AppVer GetEnv("SC_VERSION")
#define AppExe "agent.exe"

[Setup]
; AppId must never change: Windows uses it to recognise an existing install, so a newer setup
; becomes an update instead of a second copy. (Older versions used the default, which is AppName.)
AppId={#AppIdent}
AppName={#AppName}
AppVersion={#AppVer}
AppVerName={#AppName} {#AppVer}
AppPublisher=Acelizum Technologies
AppPublisherURL=http://acelizumtechnologies.com
AppSupportURL=http://acelizumtechnologies.com
AppUpdatesURL=http://acelizumtechnologies.com
AppCopyright=Copyright (C) Acelizum Technologies
VersionInfoVersion={#AppVer}
VersionInfoCompany=Acelizum Technologies
VersionInfoProductName={#AppName}
VersionInfoDescription={#AppName} Setup
DefaultDirName={localappdata}\Programs\Agent
UsePreviousAppDir=yes
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=Agent-Setup
Compression=lzma2
SolidCompression=yes
SetupIconFile=..\assets\agent.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible

[InstallDelete]
; Start-menu folder from versions that used the old name.
Type: filesandordirs; Name: "{autoprograms}\SystemControl Agent"

[Files]
Source: "..\dist\{#AppExe}"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
; Start-menu uninstall entry only. Deliberately NO desktop icon.
Name: "{autoprograms}\Agent\Uninstall Agent"; Filename: "{uninstallexe}"

[Run]
; Register background auto-start for this user, then launch it hidden right away.
Filename: "{app}\{#AppExe}"; Parameters: "--install-startup"; Flags: runhidden
Filename: "{app}\{#AppExe}"; Parameters: "--background"; Flags: nowait runhidden

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM {#AppExe}"; Flags: runhidden; RunOnceId: "StopAgent"
Filename: "{app}\{#AppExe}"; Parameters: "--remove-startup"; Flags: runhidden; RunOnceId: "RemoveStartup"

#include "common.iss"
