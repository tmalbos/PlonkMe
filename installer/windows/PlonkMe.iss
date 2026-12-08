; Inno Setup script for the Windows installer. Built by .github/workflows/release.yml, which first puts
; the app files in .\stage, uv.exe and PlonkMe.exe next to this file, and passes /DAppVersion=x.y.z.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{EE3B86CB-AC19-4156-94E8-8E520BDFB66A}
AppName=PlonkMe
AppVersion={#AppVersion}
AppPublisher=tmalbos
AppPublisherURL=https://github.com/tmalbos/PlonkMe
DefaultDirName={autopf}\PlonkMe
DefaultGroupName=PlonkMe
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile=stage\LICENSE
OutputDir=Output
OutputBaseFilename=PlonkMe-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\PlonkMe.exe

[Messages]
FinishedLabel=PlonkMe has been installed.%n%nThe first start can take a few minutes while the clues are loaded.

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"

[Dirs]
Name: "{app}\data"

[InstallDelete]
; Old versions of the app are replaced as a whole. {app}\data is never touched.
Type: filesandordirs; Name: "{app}\src"
Type: filesandordirs; Name: "{app}\frontend"

[Files]
Source: "stage\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "uv.exe"; DestDir: "{app}\tools"; Flags: ignoreversion
Source: "PlonkMe.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\PlonkMe"; Filename: "{app}\PlonkMe.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\PlonkMe"; Filename: "{app}\PlonkMe.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\PlonkMe.exe"; Description: "Open PlonkMe now"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\src"
Type: filesandordirs; Name: "{app}\tools"

[Code]
var
  ClueChoicePage: TInputOptionWizardPage;
  ClueFilePage: TInputFileWizardPage;
  ClueUrlPage: TInputQueryWizardPage;

procedure InitializeWizard;
begin
  ClueChoicePage := CreateInputOptionPage(wpSelectTasks,
    'Clues', 'Which clues do you want to start with?',
    'You can add more clue packs later with the Import button on the world map.',
    True, False);
  ClueChoicePage.Add('The default clue pack (recommended)');
  ClueChoicePage.Add('A .cluepack file on my computer');
  ClueChoicePage.Add('A link to a .cluepack file (https://...)');
  ClueChoicePage.Add('No clues, start empty');
  ClueChoicePage.SelectedValueIndex := 0;

  ClueFilePage := CreateInputFilePage(ClueChoicePage.ID,
    'Clue pack file', 'Choose the .cluepack file.', 'Select the file, then click Next.');
  ClueFilePage.Add('Clue pack:', 'Clue packs (*.cluepack)|*.cluepack', '.cluepack');

  ClueUrlPage := CreateInputQueryPage(ClueFilePage.ID,
    'Clue pack link', 'Paste the link to the .cluepack file.', 'The link must start with https://');
  ClueUrlPage.Add('Link:', False);
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := False;
  if PageID = ClueFilePage.ID then
    Result := ClueChoicePage.SelectedValueIndex <> 1
  else if PageID = ClueUrlPage.ID then
    Result := ClueChoicePage.SelectedValueIndex <> 2;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = ClueFilePage.ID then
  begin
    if not FileExists(ClueFilePage.Values[0]) then
    begin
      MsgBox('Choose an existing .cluepack file.', mbError, MB_OK);
      Result := False;
    end;
  end
  else if CurPageID = ClueUrlPage.ID then
  begin
    if Pos('https://', Lowercase(Trim(ClueUrlPage.Values[0]))) <> 1 then
    begin
      MsgBox('The link must start with https://', mbError, MB_OK);
      Result := False;
    end;
  end;
end;

function ChosenClueSource: String;
begin
  case ClueChoicePage.SelectedValueIndex of
    0: Result := 'default';
    1: Result := ClueFilePage.Values[0];
    2: Result := Trim(ClueUrlPage.Values[0]);
  else
    Result := 'none';
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  { Close PlonkMe if it is running, so its files can be replaced. }
  Result := '';
  Exec('powershell.exe',
    '-NoProfile -Command "Get-Process python,pythonw -ErrorAction SilentlyContinue | Where-Object { $_.Path -like ''' +
    ExpandConstant('{app}') + '\*'' } | Stop-Process -Force"',
    '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

function RunLogged(const Exe, Params, Status: String): Boolean;
var
  Code: Integer;
  Log: String;
begin
  WizardForm.StatusLabel.Caption := Status;
  Log := ExpandConstant('{app}\data\setup.log');
  Result := Exec(ExpandConstant('{cmd}'),
    '/C ""' + Exe + '" ' + Params + ' >> "' + Log + '" 2>&1"',
    ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0);
end;

procedure Fail(const What: String);
begin
  MsgBox(What + #13#10#13#10 + 'Details: ' + ExpandConstant('{app}\data\setup.log') + #13#10 +
    'Check your internet connection and run PlonkMe-Setup.exe again.', mbCriticalError, MB_OK);
  Abort;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Python: String;
begin
  if CurStep <> ssPostInstall then
    Exit;
  Python := ExpandConstant('{app}\.venv\Scripts\python.exe');
  WizardForm.ProgressGauge.Style := npbstMarquee;
  try
    if not RunLogged(ExpandConstant('{app}\tools\uv.exe'),
      'sync --no-install-project --python 3.12 --frozen',
      'Installing Python and its libraries (this takes a few minutes)...') then
      Fail('Installing the Python libraries failed.');
    if not RunLogged(Python, '-m src.setup_data maps', 'Downloading the map data...') then
      Fail('Downloading the map data failed.');
    if not RunLogged(Python, '-m src.setup_data clues "' + ChosenClueSource + '"',
      'Preparing the clues...') then
      Fail('The clue source is not valid.');
  finally
    WizardForm.ProgressGauge.Style := npbstNormal;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    if MsgBox('Also delete your games, clues and settings?' + #13#10 +
      'Choose No to keep them (they stay in ' + ExpandConstant('{app}\data') + ').',
      mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      DelTree(ExpandConstant('{app}\data'), True, True, True);
end;
