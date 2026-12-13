; Shared [Code] for both installers: detects an existing install and turns the wizard into an
; "Update" (old version -> new version), and stops the running program so its .exe can be replaced.
; Needs AppName, AppIdent, AppVer and AppExe to be #defined by the including script.

[Code]
var
  PrevVersion: String;

function UninstallKey(): String;
begin
  Result := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#AppIdent}_is1';
end;

function GetPrevVersion(): String;
begin
  Result := '';
  if not RegQueryStringValue(HKCU, UninstallKey(), 'DisplayVersion', Result) then
    if not RegQueryStringValue(HKLM, UninstallKey(), 'DisplayVersion', Result) then
      Result := '';
end;

function IsUpdate(): Boolean;
begin
  Result := PrevVersion <> '';
end;

function InitializeSetup(): Boolean;
begin
  PrevVersion := GetPrevVersion();
  Result := True;
end;

procedure InitializeWizard();
begin
  if IsUpdate() then
    WizardForm.Caption := 'Update - {#AppName}';
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if not IsUpdate() then
    exit;
  if CurPageID = wpReady then
  begin
    if PrevVersion = '{#AppVer}' then
    begin
      WizardForm.PageNameLabel.Caption := 'Ready to reinstall';
      WizardForm.PageDescriptionLabel.Caption :=
        'Version {#AppVer} is already installed. Setup will reinstall it.';
      WizardForm.NextButton.Caption := 'Reinstall';
    end
    else
    begin
      WizardForm.PageNameLabel.Caption := 'Ready to update';
      WizardForm.PageDescriptionLabel.Caption :=
        'Version ' + PrevVersion + ' is installed. Setup will update it to version {#AppVer}.';
      WizardForm.NextButton.Caption := 'Update';
    end;
  end
  else if CurPageID = wpFinished then
    WizardForm.FinishedHeadingLabel.Caption := 'Update complete';
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  { The running program locks its .exe, so stop it before the files are replaced. }
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM {#AppExe}', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Sleep(500);
  Result := '';
end;
