; SystemControl Controller installer - installs to the user's profile and creates a
; desktop icon (and Start-menu entry). This is the app you open on your own PC.
#define AppName "Control"
; Old product name: kept as the AppId so existing installs are still recognised and updated.
#define AppIdent "SystemControl Controller"
#define AppVer GetEnv("SC_VERSION")
#define AppExe "control.exe"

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
DefaultDirName={localappdata}\Programs\Control
UsePreviousAppDir=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=Controller-Setup
Compression=lzma2
SolidCompression=yes
SetupIconFile=..\assets\control.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[InstallDelete]
; Shortcuts from versions that used the old name.
Type: files; Name: "{autodesktop}\SystemControl Controller.lnk"
Type: files; Name: "{autoprograms}\SystemControl Controller.lnk"

[Files]
Source: "..\dist\{#AppExe}"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Flags: nowait postinstall skipifsilent; Description: "Launch {#AppName} now"

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM {#AppExe}"; Flags: runhidden; RunOnceId: "StopController"

#include "common.iss"
