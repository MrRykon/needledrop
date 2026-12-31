; Inno Setup 6 Installer Script for NeedleDrop (Windows x64)
; Bundles Python runtime, spotDL, yt-dlp, Mutagen, and FFmpeg — zero manual prerequisites.
; Includes version-aware in-place update detection and complete application uninstall cleanup.

#define MyAppName "NeedleDrop"
#define MyAppVersion "0.5.1"
#define MyAppPublisher "MrRykon"
#define MyAppURL "https://github.com/MrRykon/needledrop"
#define MyAppExeName "NeedleDrop.exe"
#define MyAppId "{{8D6B2A1E-5B9C-4E19-9F42-3C7E0B8E1A51}"
#define MyAppIdKey "{8D6B2A1E-5B9C-4E19-9F42-3C7E0B8E1A51}_is1"

[Setup]
AppId={#MyAppId}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}/issues
AppUpdatesURL={#MyAppURL}/releases
AppCopyright=MIT License - {#MyAppPublisher}
AppMutex=NeedleDropStudioAppMutex,Global\NeedleDropStudioAppMutex
VersionInfoVersion=0.5.1.0
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription={#MyAppName} Lossless Audio Studio Installer
VersionInfoProductName={#MyAppName}
VersionInfoProductVersion={#MyAppVersion}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
UsePreviousAppDir=yes
DisableDirPage=no
DirExistsWarning=no
DisableProgramGroupPage=yes
AllowNoIcons=yes
CloseApplications=yes
CloseApplicationsFilter=*.exe,*.dll,*.pyd
RestartApplications=no
UpdateUninstallLogAppName=yes
LicenseFile=..\..\LICENSE
OutputDir=..\..\dist\installer
OutputBaseFilename=NeedleDrop-Setup-Windows-x64
SetupIconFile=..\icons\needledrop.ico
WizardImageFile=wizard-sidebar.bmp
WizardSmallImageFile=wizard-small.bmp
WizardStyle=modern
Compression=lzma2
SolidCompression=no
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
UninstallDisplayName={#MyAppName} {#MyAppVersion}
UninstallDisplayIcon={app}\{#MyAppExeName}
PrivilegesRequired=lowest

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
ConfirmUninstall=Are you sure you want to completely remove %1 and all of its application files, settings, caches, and logs?%n%nYour downloaded music files will NOT be deleted.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\..\dist\NeedleDrop\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\icons\needledrop.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"; IconIndex: 0
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"; IconIndex: 0; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Software\{#MyAppPublisher}"; Flags: uninsdeletekeyifempty
Root: HKA; Subkey: "Software\{#MyAppPublisher}\{#MyAppName}"; ValueType: string; ValueName: "InstallPath"; ValueData: "{app}"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\{#MyAppPublisher}\{#MyAppName}"; ValueType: string; ValueName: "Version"; ValueData: "{#MyAppVersion}"; Flags: uninsdeletekey

[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\__pycache__"
Type: filesandordirs; Name: "{app}\EBWebView"
Type: filesandordirs; Name: "{app}\{#MyAppExeName}.WebView2"
Type: files; Name: "{app}\*.log"
Type: files; Name: "{app}\*.tmp"
Type: dirifempty; Name: "{app}"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName} Lossless Audio Studio"; Flags: nowait postinstall skipifsilent

[Code]
type
  TInstallMode = (imFresh, imUpgrade, imReinstall, imDowngrade);

var
  InstallMode: TInstallMode;
  DetectedOldVersion: String;
  DefaultWelcome1: String;
  DefaultWelcome2: String;
  UpdateNoticeLabel: TNewStaticText;
  OrigDirEditOnChange: TNotifyEvent;

function NormalizePath(const P: String): String;
begin
  Result := Trim(P);
  while (Length(Result) > 3) and (Copy(Result, Length(Result), 1) = '\') do
    Result := Copy(Result, 1, Length(Result) - 1);
end;

function FormatFriendlyVersion(const RawVer: String): String;
var
  PartsCount: Integer;
  I: Integer;
begin
  Result := Trim(RawVer);
  PartsCount := 0;
  for I := 1 to Length(Result) do
  begin
    if Copy(Result, I, 1) = '.' then
      PartsCount := PartsCount + 1;
  end;
  if (PartsCount = 3) and (Copy(Result, Length(Result) - 1, 2) = '.0') then
    Result := Copy(Result, 1, Length(Result) - 2);
end;

function CheckRegPairForDir(const RootKey: Integer; const SubKey, DirValName, VerValName, TargetDir: String; var VersionStr: String): Boolean;
var
  RegDir: String;
  RegVer: String;
begin
  Result := False;
  if RegQueryStringValue(RootKey, SubKey, DirValName, RegDir) then
  begin
    if CompareText(NormalizePath(RegDir), NormalizePath(TargetDir)) = 0 then
    begin
      if RegQueryStringValue(RootKey, SubKey, VerValName, RegVer) then
      begin
        VersionStr := Trim(RegVer);
        Result := VersionStr <> '';
      end;
    end;
  end;
end;

function TryReadRegistryVersionForDir(const TargetDir: String; var VersionStr: String): Boolean;
var
  AppSubKey: String;
  UninstSubKey: String;
begin
  AppSubKey := 'Software\{#MyAppPublisher}\{#MyAppName}';
  UninstSubKey := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#MyAppIdKey}';
  Result :=
    CheckRegPairForDir(HKEY_CURRENT_USER, AppSubKey, 'InstallPath', 'Version', TargetDir, VersionStr) or
    CheckRegPairForDir(HKEY_LOCAL_MACHINE, AppSubKey, 'InstallPath', 'Version', TargetDir, VersionStr) or
    CheckRegPairForDir(HKEY_CURRENT_USER, UninstSubKey, 'InstallLocation', 'DisplayVersion', TargetDir, VersionStr) or
    CheckRegPairForDir(HKEY_LOCAL_MACHINE, UninstSubKey, 'InstallLocation', 'DisplayVersion', TargetDir, VersionStr);
end;

procedure DetectExistingInstall(const TargetDir: String; var Mode: TInstallMode; var OldVer: String);
var
  DirNorm: String;
  ExePath: String;
  HasExistingApp: Boolean;
  OldPacked: Int64;
  NewPacked: Int64;
  HasPacked: Boolean;
  VerStr: String;
  Cmp: Integer;
begin
  Mode := imFresh;
  OldVer := '';
  DirNorm := NormalizePath(TargetDir);
  if DirNorm = '' then
    Exit;

  ExePath := AddBackslash(DirNorm) + '{#MyAppExeName}';
  HasExistingApp := FileExists(ExePath) or (DirExists(AddBackslash(DirNorm) + '_internal') and FileExists(AddBackslash(DirNorm) + 'unins000.exe'));
  if not HasExistingApp then
    Exit;

  HasPacked := False;
  OldPacked := 0;
  VerStr := '';

  if FileExists(ExePath) and GetPackedVersion(ExePath, OldPacked) and (OldPacked <> 0) then
  begin
    HasPacked := True;
    if GetVersionNumbersString(ExePath, VerStr) then
      OldVer := FormatFriendlyVersion(VerStr);
  end;

  if (not HasPacked) or (OldVer = '') then
  begin
    if TryReadRegistryVersionForDir(DirNorm, VerStr) then
    begin
      OldVer := FormatFriendlyVersion(VerStr);
      if (not HasPacked) and StrToVersion(VerStr, OldPacked) then
        HasPacked := True;
    end;
  end;

  if not HasPacked then
  begin
    Mode := imUpgrade;
    if OldVer = '' then
      OldVer := 'an older version';
    Exit;
  end;

  if not StrToVersion('{#MyAppVersion}', NewPacked) then
  begin
    Mode := imUpgrade;
    Exit;
  end;

  Cmp := ComparePackedVersion(OldPacked, NewPacked);
  if Cmp < 0 then
    Mode := imUpgrade
  else if Cmp = 0 then
    Mode := imReinstall
  else
    Mode := imDowngrade;
end;

procedure RefreshDirDetection;
var
  TargetDir: String;
begin
  TargetDir := WizardForm.DirEdit.Text;
  DetectExistingInstall(TargetDir, InstallMode, DetectedOldVersion);
  if not Assigned(UpdateNoticeLabel) then
    Exit;

  if InstallMode = imUpgrade then
  begin
    UpdateNoticeLabel.Caption := 'Existing installation detected (' + DetectedOldVersion + '). Setup will update it to {#MyAppVersion} and keep your settings, history, and music.';
    UpdateNoticeLabel.Visible := True;
  end
  else if InstallMode = imReinstall then
  begin
    UpdateNoticeLabel.Caption := 'NeedleDrop {#MyAppVersion} is already installed here. Setup will reinstall/repair it and keep your settings and music.';
    UpdateNoticeLabel.Visible := True;
  end
  else if InstallMode = imDowngrade then
  begin
    UpdateNoticeLabel.Caption := 'Warning: A newer version (' + DetectedOldVersion + ') is installed here. Continuing will replace it with {#MyAppVersion}.';
    UpdateNoticeLabel.Visible := True;
  end
  else
  begin
    UpdateNoticeLabel.Caption := '';
    UpdateNoticeLabel.Visible := False;
  end;
end;

procedure DirEditOnChange(Sender: TObject);
begin
  if Assigned(OrigDirEditOnChange) then
    OrigDirEditOnChange(Sender);
  RefreshDirDetection;
end;

procedure InitializeWizard;
begin
  DefaultWelcome1 := WizardForm.WelcomeLabel1.Caption;
  DefaultWelcome2 := WizardForm.WelcomeLabel2.Caption;

  UpdateNoticeLabel := TNewStaticText.Create(WizardForm.SelectDirPage);
  UpdateNoticeLabel.Parent := WizardForm.SelectDirPage;
  UpdateNoticeLabel.Left := WizardForm.DirEdit.Left;
  UpdateNoticeLabel.Top := WizardForm.DirEdit.Top + WizardForm.DirEdit.Height + (WizardForm.DirEdit.Height div 2);
  UpdateNoticeLabel.Width := WizardForm.SelectDirLabel.Width;
  UpdateNoticeLabel.WordWrap := True;
  UpdateNoticeLabel.AutoSize := True;
  UpdateNoticeLabel.Font.Style := [fsBold];
  UpdateNoticeLabel.Visible := False;

  OrigDirEditOnChange := WizardForm.DirEdit.OnChange;
  WizardForm.DirEdit.OnChange := @DirEditOnChange;

  RefreshDirDetection;

  if InstallMode = imUpgrade then
  begin
    WizardForm.WelcomeLabel1.Caption := 'Update {#MyAppName} to {#MyAppVersion}';
    WizardForm.WelcomeLabel2.Caption :=
      'Setup detected an existing installation of {#MyAppName} (' + DetectedOldVersion + ').' + #13#10 + #13#10 +
      'Continuing will update it in place to version {#MyAppVersion} while preserving your settings, folder rules, history, and downloaded music library.';
  end
  else if InstallMode = imReinstall then
  begin
    WizardForm.WelcomeLabel1.Caption := 'Reinstall / Repair {#MyAppName} {#MyAppVersion}';
    WizardForm.WelcomeLabel2.Caption :=
      'Setup detected that {#MyAppName} {#MyAppVersion} is already installed.' + #13#10 + #13#10 +
      'Continuing will refresh the application files while preserving your settings, history, and downloaded music library.';
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = wpSelectDir then
  begin
    RefreshDirDetection;
  end
  else if CurPageID = wpReady then
  begin
    RefreshDirDetection;
    if InstallMode = imUpgrade then
      WizardForm.NextButton.Caption := '&Update'
    else if InstallMode = imReinstall then
      WizardForm.NextButton.Caption := '&Reinstall'
    else
      WizardForm.NextButton.Caption := '&Install';
  end
  else if CurPageID = wpFinished then
  begin
    if InstallMode = imUpgrade then
    begin
      WizardForm.FinishedHeadingLabel.Caption := '{#MyAppName} Updated Successfully';
      WizardForm.FinishedLabel.Caption :=
        '{#MyAppName} has been updated to version {#MyAppVersion}. Your settings, folder rules, history, and downloaded music were preserved.';
    end;
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  PromptMsg: String;
begin
  Result := True;
  if CurPageID = wpSelectDir then
  begin
    RefreshDirDetection;
    if InstallMode = imUpgrade then
    begin
      PromptMsg :=
        'An older version of {#MyAppName} (' + DetectedOldVersion + ') was found in this folder.' + #13#10 + #13#10 +
        'Would you like to update it to version {#MyAppVersion}?' + #13#10 +
        '(Your settings, history, and downloaded music will be preserved.)';
      Result := SuppressibleMsgBox(PromptMsg, mbConfirmation, MB_YESNO, IDYES) = IDYES;
    end
    else if InstallMode = imReinstall then
    begin
      PromptMsg :=
        '{#MyAppName} {#MyAppVersion} is already installed in this folder.' + #13#10 + #13#10 +
        'Would you like to reinstall/repair it?' + #13#10 +
        '(Your settings, history, and downloaded music will be preserved.)';
      Result := SuppressibleMsgBox(PromptMsg, mbConfirmation, MB_YESNO, IDYES) = IDYES;
    end
    else if InstallMode = imDowngrade then
    begin
      PromptMsg :=
        'A newer version of {#MyAppName} (' + DetectedOldVersion + ') is already installed in this folder.' + #13#10 + #13#10 +
        'Are you sure you want to replace it with version {#MyAppVersion}?';
      Result := SuppressibleMsgBox(PromptMsg, mbConfirmation, MB_YESNO, IDNO) = IDYES;
    end;
  end;
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo, MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
var
  ActionText: String;
begin
  RefreshDirDetection;
  if InstallMode = imUpgrade then
    ActionText := 'Update existing {#MyAppName} (' + DetectedOldVersion + ' -> {#MyAppVersion}) — settings & music preserved'
  else if InstallMode = imReinstall then
    ActionText := 'Reinstall / repair {#MyAppName} {#MyAppVersion} — settings & music preserved'
  else if InstallMode = imDowngrade then
    ActionText := 'Replace {#MyAppName} ' + DetectedOldVersion + ' with {#MyAppVersion}'
  else
    ActionText := 'Fresh installation of {#MyAppName} {#MyAppVersion}';

  Result := 'Action:' + NewLine + Space + ActionText + NewLine + NewLine;
  if MemoDirInfo <> '' then
    Result := Result + MemoDirInfo + NewLine + NewLine;
  if MemoTasksInfo <> '' then
    Result := Result + MemoTasksInfo + NewLine + NewLine;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  AppDir: String;
begin
  if CurStep = ssInstall then
  begin
    AppDir := ExpandConstant('{app}');
    DetectExistingInstall(AppDir, InstallMode, DetectedOldVersion);
    if InstallMode <> imFresh then
    begin
      // Remove stale PyInstaller runtime artifacts before extracting the updated build.
      // Preserves unins000.*, user config in AppData, and downloaded music libraries.
      DelTree(AddBackslash(AppDir) + '_internal', True, True, True);
      DelTree(AddBackslash(AppDir) + '__pycache__', True, True, True);
      DelTree(AddBackslash(AppDir) + 'web', True, True, True);
      DelTree(AddBackslash(AppDir) + 'packaging', True, True, True);
      DeleteFile(AddBackslash(AppDir) + '{#MyAppExeName}');
    end;
  end;
end;

procedure CleanTempPrefix(const TempRoot, Prefix: String);
var
  FindRec: TFindRec;
  SearchRoot: String;
begin
  SearchRoot := NormalizePath(TempRoot);
  if (SearchRoot = '') or (not DirExists(SearchRoot)) then
    Exit;
  if FindFirst(AddBackslash(SearchRoot) + Prefix + '*', FindRec) then
  begin
    try
      repeat
        if (FindRec.Name <> '.') and (FindRec.Name <> '..') then
          DelTree(AddBackslash(SearchRoot) + FindRec.Name, True, True, True);
      until not FindNext(FindRec);
    finally
      FindClose(FindRec);
    end;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  UserProfileDir: String;
  LegacyDir: String;
  SpotdlDir: String;
  TempDir: String;
  AppDir: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    // Remove all managed NeedleDrop settings, credentials, rules, history, logs,
    // WebView cache, dedup DB, temporary bundles, and optional Demucs stems_venv.
    // Never touches user music libraries (e.g., %USERPROFILE%\Music\NeedleDrop).
    DelTree(ExpandConstant('{localappdata}\needledrop'), True, True, True);
    DelTree(ExpandConstant('{userappdata}\needledrop'), True, True, True);

    UserProfileDir := NormalizePath(GetEnv('USERPROFILE'));
    if UserProfileDir <> '' then
    begin
      LegacyDir := AddBackslash(UserProfileDir) + '.needledrop';
      if DirExists(LegacyDir) then
      begin
        DeleteFile(AddBackslash(LegacyDir) + 'settings.json');
        DeleteFile(AddBackslash(LegacyDir) + 'history.json');
        DeleteFile(AddBackslash(LegacyDir) + 'config.json');
        DeleteFile(AddBackslash(LegacyDir) + 'credentials.json');
        DeleteFile(AddBackslash(LegacyDir) + 'folder_rules.json');
        RemoveDir(LegacyDir);
      end;

      SpotdlDir := AddBackslash(UserProfileDir) + '.spotdl';
      if DirExists(SpotdlDir) then
      begin
        DelTree(AddBackslash(SpotdlDir) + 'temp', True, True, True);
        DelTree(AddBackslash(SpotdlDir) + 'errors', True, True, True);
        RemoveDir(SpotdlDir);
      end;
    end;

    TempDir := NormalizePath(GetEnv('TEMP'));
    if TempDir <> '' then
    begin
      CleanTempPrefix(TempDir, 'nd_stems_');
      CleanTempPrefix(TempDir, 'needledrop_');
    end;

    AppDir := ExpandConstant('{app}');
    DelTree(AddBackslash(AppDir) + '_internal', True, True, True);
    DelTree(AddBackslash(AppDir) + '__pycache__', True, True, True);
    DelTree(AddBackslash(AppDir) + 'EBWebView', True, True, True);
    DelTree(AddBackslash(AppDir) + '{#MyAppExeName}.WebView2', True, True, True);
    RemoveDir(AppDir);
  end;
end;
