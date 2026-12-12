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
; Both folders are asked on one custom page (see InitializeWizard).
DisableDirPage=yes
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

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"

[Dirs]
Name: "{code:GetDataDir}"; Flags: uninsneveruninstall

[InstallDelete]
; Old versions of the app are replaced as a whole. The data folder is never touched.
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
Type: files; Name: "{app}\data_dir.txt"

[Code]
const
  { Marks a folder as PlonkMe's data: only such a folder is ever offered for deletion. }
  DataMarker = '.plonkme-data';

var
  DirsPage: TInputDirWizardPage;
  UninstallDataDir: String;
  DeleteDataAfter: Boolean;
  ClueChoicePage: TInputOptionWizardPage;
  ClueFilePage: TInputFileWizardPage;
  ClueUrlPage: TInputQueryWizardPage;

function CleanDir(const Path: String): String;
begin
  Result := RemoveBackslashUnlessRoot(Trim(Path));
end;

function GetDataDir(Param: String): String;
begin
  Result := CleanDir(DirsPage.Values[1]);
end;

procedure InitializeWizard;
begin
  DirsPage := CreateInputDirPage(wpLicense,
    'Folders', 'Where should PlonkMe go?',
    'The app goes in the first folder. Your games, clues, maps and settings go in the second one.',
    True, 'PlonkMe');
  DirsPage.Add('App folder:');
  DirsPage.Add('Data folder:');
  DirsPage.Values[0] := WizardDirValue;
  DirsPage.Values[1] := GetPreviousData('DataDir', ExpandConstant('{localappdata}\PlonkMe'));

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

procedure RegisterPreviousData(PreviousDataKey: Integer);
begin
  SetPreviousData(PreviousDataKey, 'DataDir', GetDataDir(''));
end;

{ True when the folder does not exist, is empty, or already holds PlonkMe data. }
function UsableDataDir(const Dir: String): Boolean;
var
  Found: TFindRec;
begin
  Result := True;
  if FileExists(AddBackslash(Dir) + DataMarker) then
    Exit;
  if FindFirst(AddBackslash(Dir) + '*', Found) then
  try
    repeat
      if (Found.Name <> '.') and (Found.Name <> '..') then
        Result := False;
    until not Result or not FindNext(Found);
  finally
    FindClose(Found);
  end;
end;

function CheckDirs: Boolean;
var
  App, Data, A, D: String;
begin
  Result := False;
  App := CleanDir(DirsPage.Values[0]);
  Data := GetDataDir('');
  A := Lowercase(AddBackslash(App));
  D := Lowercase(AddBackslash(Data));
  if (ExtractFileDrive(App) = '') or (ExtractFileDrive(Data) = '') then
    MsgBox('Enter the full path of both folders.', mbError, MB_OK)
  else if (Pos(A, D) = 1) or (Pos(D, A) = 1) then
    MsgBox('The app and data folders must be separate: neither can be inside the other.', mbError, MB_OK)
  else if not UsableDataDir(Data) then
    MsgBox('Choose an empty data folder, or one that PlonkMe already uses.', mbError, MB_OK)
  else
  begin
    WizardForm.DirEdit.Text := App;
    Result := True;
  end;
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
  if CurPageID = DirsPage.ID then
    Result := CheckDirs
  else if CurPageID = ClueFilePage.ID then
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
  Log := GetDataDir('') + '\setup.log';
  Result := Exec(ExpandConstant('{cmd}'),
    '/C ""' + Exe + '" ' + Params + ' >> "' + Log + '" 2>&1"',
    ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0);
end;

procedure Fail(const What: String);
begin
  MsgBox(What + #13#10#13#10 + 'Details: ' + GetDataDir('') + '\setup.log' + #13#10 +
    'Check your internet connection and run PlonkMe-Setup.exe again.', mbCriticalError, MB_OK);
  Abort;
end;

{ Tell the app where its data is, and mark that folder as ours. }
procedure SaveDataDir;
var
  Lines: TArrayOfString;
begin
  SetArrayLength(Lines, 1);
  Lines[0] := GetDataDir('');
  if not (ForceDirectories(Lines[0]) and
    SaveStringToFile(AddBackslash(Lines[0]) + DataMarker, '', False) and
    SaveStringsToUTF8File(ExpandConstant('{app}\data_dir.txt'), Lines, False)) then
    Fail('Setting up the data folder failed.');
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
    SaveDataDir;
    if not RunLogged(ExpandConstant('{app}\tools\uv.exe'),
      'sync --no-install-project --python 3.12 --frozen',
      'Installing Python and its libraries (this takes a few minutes)...') then
      Fail('Installing the Python libraries failed.');
    if not RunLogged(Python, '-m src.setup_data maps', 'Downloading the map data...') then
      Fail('Downloading the map data failed.');
    if not RunLogged(Python, '-m src.setup_data clues "' + ChosenClueSource + '"',
      'Downloading and importing the clues (this takes a few minutes)...') then
      SuppressibleMsgBox('The clues could not be loaded. PlonkMe is installed without them.' + #13#10 +
        'Run this installer again, or use Import on the world map.' + #13#10 +
        'Details: ' + GetDataDir('') + '\setup.log', mbError, MB_OK, IDOK);
  finally
    WizardForm.ProgressGauge.Style := npbstNormal;
  end;
end;

function InitializeUninstall: Boolean;
var
  Lines: TArrayOfString;
  RemoveApp, RemoveData: Boolean;
begin
  Result := True;
  UninstallDataDir := '';
  DeleteDataAfter := False;
  if LoadStringsFromFile(ExpandConstant('{app}\data_dir.txt'), Lines) then
    if GetArrayLength(Lines) > 0 then
      UninstallDataDir := Trim(Lines[0]);

  { Two separate choices: the app, and the data (games, clues, maps and settings). }
  RemoveApp := SuppressibleMsgBox('Remove the PlonkMe app?' + #13#10 +
    'Choose No to keep it. You can still delete your data next.',
    mbConfirmation, MB_YESNO, IDYES) = IDYES;
  RemoveData := False;
  if (UninstallDataDir <> '') and FileExists(AddBackslash(UninstallDataDir) + DataMarker) then
    RemoveData := SuppressibleMsgBox('Also delete your data (games, clues, maps and settings)?' + #13#10 +
      'Choose No to keep it. It is in ' + UninstallDataDir + '.',
      mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES;

  if RemoveApp then
    DeleteDataAfter := RemoveData
  else
  begin
    { Keeping the app: the uninstaller stops here, after deleting the data if asked. }
    if RemoveData then
    begin
      DelTree(UninstallDataDir, True, True, True);
      SuppressibleMsgBox('Your data was deleted. The app is still installed.', mbInformation, MB_OK, IDOK);
    end;
    Result := False;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usPostUninstall) and DeleteDataAfter then
    if FileExists(AddBackslash(UninstallDataDir) + DataMarker) then
      DelTree(UninstallDataDir, True, True, True);
end;
