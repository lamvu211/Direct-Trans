; DirectTrans v3.1.4 — Per-User Inno Setup 6 Installer (Architecture A: kernel32.dll)
; Implements v3.0.0-app-install-spec.md and v3.0.0-update-contract.md

#ifndef AppVersion
  #define AppVersion "3.1.20"
#endif
#ifndef AppExe
  #define AppExe "..\dist\DirectTrans_v" + AppVersion + ".exe"
#endif
#ifndef LauncherExe
  #define LauncherExe "..\dist\dtlauncher_v" + AppVersion + ".exe"
#endif

[Setup]
AppId={{A9C5D7B2-6F4A-4B2E-9D1C-3E8F7A2B4C1D}
AppName=DirectTrans
AppVersion={#AppVersion}
AppVerName=DirectTrans v{#AppVersion}
AppPublisher=DirectTrans
DefaultDirName={localappdata}\Programs\DirectTrans
UsePreviousAppDir=yes
UsePreviousTasks=no
DefaultGroupName=DirectTrans
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
CloseApplications=yes
CloseApplicationsFilter=DirectTrans*.exe,dtlauncher*.exe
RestartApplications=no
UninstallDisplayIcon={app}\dtlauncher.exe
UninstallDisplayName=DirectTrans
OutputDir=..\dist
OutputBaseFilename=DirectTrans-Setup_v{#AppVersion}
SetupIconFile=..\src\assets\icon.ico
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes
AllowNoIcons=yes
ChangesEnvironment=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#AppExe}"; DestDir: "{tmp}\payload"; DestName: "DirectTrans.exe"; Flags: ignoreversion dontcopy
Source: "{#LauncherExe}"; DestDir: "{tmp}\payload"; DestName: "dtlauncher.exe"; Flags: ignoreversion dontcopy

[Icons]
Name: "{autoprograms}\DirectTrans\DirectTrans"; Filename: "{app}\dtlauncher.exe"; IconFilename: "{app}\dtlauncher.exe"
Name: "{autoprograms}\DirectTrans\Uninstall DirectTrans"; Filename: "{uninstallexe}"
Name: "{autodesktop}\DirectTrans"; Filename: "{app}\dtlauncher.exe"; IconFilename: "{app}\dtlauncher.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\dtlauncher.exe"; Description: "Launch DirectTrans"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\generations"
Type: files; Name: "{app}\current.json"
Type: files; Name: "{app}\current.json.new"
Type: files; Name: "{app}\dtlauncher.exe"
Type: files; Name: "{app}\dtlauncher.exe.new"
Type: dirifempty; Name: "{app}"

[Code]
const
  APP_VERSION_CONST = '{#AppVersion}';
  APP_PROTOCOL_CONST = 1;
  LAUNCHER_PROTOCOL_CONST = 1;
  CONFIG_SCHEMA_CONST = 1;
  MUTEX_A_NAME = 'Local\DirectTransApplyMutex';
  MUTEX_M_NAME = 'Local\DirectTransMutationMutex';
  APP_SINGLE_MUTEX_NAME = 'DirectTrans_SingleInstance_Mutex';
  RUN_REG_SUBKEY = 'Software\Microsoft\Windows\CurrentVersion\Run';
  RUN_REG_VALUE = 'DirectTrans';

  WAIT_OBJECT_0 = $00000000;
  WAIT_ABANDONED = $00000080;
  WAIT_TIMEOUT = $00000102;
  WAIT_FAILED = $FFFFFFFF;

  MOVEFILE_REPLACE_EXISTING = $00000001;
  MOVEFILE_WRITE_THROUGH = $00000008;

  SYNCHRONIZE_ACCESS = $00100000;
  PROCESS_QUERY_LIMITED_INFORMATION = $00001000;
  STILL_ACTIVE_CODE = 259;

type
  TFileTimeRec = record
    dwLowDateTime: LongWord;
    dwHighDateTime: LongWord;
  end;

function CreateMutexW(lpMutexAttributes: LongWord; bInitialOwner: LongBool; lpName: String): LongWord;
  external 'CreateMutexW@kernel32.dll stdcall';
function OpenMutexW(dwDesiredAccess: LongWord; bInheritHandle: LongBool; lpName: String): LongWord;
  external 'OpenMutexW@kernel32.dll stdcall';
function WaitForSingleObject(hHandle: LongWord; dwMilliseconds: LongWord): LongWord;
  external 'WaitForSingleObject@kernel32.dll stdcall';
function ReleaseMutex(hHandle: LongWord): LongBool;
  external 'ReleaseMutex@kernel32.dll stdcall';
function CloseHandle(hObject: LongWord): LongBool;
  external 'CloseHandle@kernel32.dll stdcall';
procedure WinSleep(dwMilliseconds: LongWord);
  external 'Sleep@kernel32.dll stdcall';
function MoveFileExW(lpExistingFileName, lpNewFileName: String; dwFlags: LongWord): LongBool;
  external 'MoveFileExW@kernel32.dll stdcall';
function GetCurrentProcessId(): LongWord;
  external 'GetCurrentProcessId@kernel32.dll stdcall';
function OpenProcess(dwDesiredAccess: LongWord; bInheritHandle: LongBool; dwProcessId: LongWord): LongWord;
  external 'OpenProcess@kernel32.dll stdcall';
function GetExitCodeProcess(hProcess: LongWord; var lpExitCode: LongWord): LongBool;
  external 'GetExitCodeProcess@kernel32.dll stdcall';
function GetProcessTimes(hProcess: LongWord; var lpCreationTime, lpExitTime, lpKernelTime, lpUserTime: TFileTimeRec): LongBool;
  external 'GetProcessTimes@kernel32.dll stdcall';
procedure WinExitProcess(uExitCode: LongWord);
  external 'ExitProcess@kernel32.dll stdcall';

var
  GLogLines: TArrayOfString;
  GLogFile: String;
  GDeleteUserData: Boolean;
  GUninstallDataCheckBox: TNewCheckBox;
  GUninstallForm: TSetupForm;

procedure LogLine(const S: String);
var
  N: Integer;
begin
  N := GetArrayLength(GLogLines);
  SetArrayLength(GLogLines, N + 1);
  GLogLines[N] := S;
  Log(S);
end;

procedure FlushInstallerLog();
begin
  if GLogFile <> '' then begin
    ForceDirectories(ExtractFileDir(GLogFile));
    SaveStringsToUTF8File(GLogFile, GLogLines, False);
  end;
end;

function GetParamVal(const Name, DefaultVal: String): String;
begin
  Result := ExpandConstant('{param:' + Name + '|' + DefaultVal + '}');
end;

function GetLocalDataDir(): String;
var
  EnvLocal: String;
begin
  EnvLocal := Trim(GetEnv('LOCALAPPDATA'));
  if EnvLocal <> '' then
    Result := AddBackslash(EnvLocal) + 'DirectTrans'
  else
    Result := ExpandConstant('{localappdata}\DirectTrans');
end;

function GetRoamingDataDir(): String;
var
  EnvRoaming: String;
begin
  EnvRoaming := Trim(GetEnv('APPDATA'));
  if EnvRoaming <> '' then
    Result := AddBackslash(EnvRoaming) + 'DirectTrans'
  else
    Result := ExpandConstant('{userappdata}\DirectTrans');
end;

function ReadTextFile(const Path: String; var Content: String): Boolean;
var
  AnsiContent: AnsiString;
begin
  Result := False;
  Content := '';
  if not FileExists(Path) then Exit;
  if LoadStringFromFile(Path, AnsiContent) then begin
    Content := String(AnsiContent);
    Result := True;
  end;
end;

function WriteTextAtomic(const TargetPath, Content: String): Boolean;
var
  TmpPath: String;
  AnsiContent: AnsiString;
  Err: LongWord;
begin
  Result := False;
  ForceDirectories(ExtractFileDir(TargetPath));
  TmpPath := TargetPath + '.new';
  AnsiContent := AnsiString(Content);
  if not SaveStringToFile(TmpPath, AnsiContent, False) then begin
    LogLine('WriteTextAtomic: SaveStringToFile failed for ' + TmpPath);
    Exit;
  end;
  if not MoveFileExW(TmpPath, TargetPath, MOVEFILE_REPLACE_EXISTING or MOVEFILE_WRITE_THROUGH) then begin
    Err := DLLGetLastError;
    LogLine(Format('WriteTextAtomic: MoveFileExW failed (%u) for %s', [Err, TargetPath]));
    DeleteFile(TmpPath);
    Exit;
  end;
  Result := True;
end;

function JsonEscape(const S: String): String;
begin
  Result := S;
  StringChangeEx(Result, '\', '\\', True);
  StringChangeEx(Result, '"', '\"', True);
end;

function IsBasicJsonObject(const Raw: String): Boolean;
var
  T: String;
begin
  T := Trim(Raw);
  Result := (Length(T) >= 2) and (T[1] = '{') and (T[Length(T)] = '}');
end;

function JsonGetRawValueTopLevel(const Json, Key: String; var Found, IsString: Boolean): String;
var
  I, Len, Depth, BraceStart: Integer;
  InStr, Escaped: Boolean;
  CurKey: String;
begin
  Found := False;
  IsString := False;
  Result := '';
  Len := Length(Json);
  Depth := 0;
  InStr := False;
  Escaped := False;
  I := 1;

  while I <= Len do begin
    if InStr then begin
      if Escaped then
        Escaped := False
      else if Json[I] = '\' then
        Escaped := True
      else if Json[I] = '"' then
        InStr := False;
      Inc(I);
      Continue;
    end;

    if Json[I] = '{' then begin
      Inc(Depth);
      Inc(I);
      Continue;
    end;
    if Json[I] = '}' then begin
      Dec(Depth);
      Inc(I);
      Continue;
    end;

    if (Depth = 1) and (Json[I] = '"') then begin
      Inc(I);
      CurKey := '';
      while I <= Len do begin
        if Json[I] = '"' then Break;
        if (Json[I] = '\') and (I < Len) then begin
          Inc(I);
          CurKey := CurKey + Json[I];
        end else
          CurKey := CurKey + Json[I];
        Inc(I);
      end;
      Inc(I);
      while (I <= Len) and ((Json[I] = ' ') or (Json[I] = #9) or (Json[I] = #13) or (Json[I] = #10)) do
        Inc(I);
      if (I <= Len) and (Json[I] = ':') then begin
        Inc(I);
        while (I <= Len) and ((Json[I] = ' ') or (Json[I] = #9) or (Json[I] = #13) or (Json[I] = #10)) do
          Inc(I);
        if CurKey = Key then begin
          if I > Len then Exit;
          if Json[I] = '"' then begin
            IsString := True;
            Inc(I);
            while I <= Len do begin
              if Json[I] = '"' then begin
                Found := True;
                Exit;
              end;
              if (Json[I] = '\') and (I < Len) then begin
                Inc(I);
                Result := Result + Json[I];
              end else
                Result := Result + Json[I];
              Inc(I);
            end;
            Exit;
          end else if Json[I] = '{' then begin
            BraceStart := I;
            Depth := 1;
            Inc(I);
            while (I <= Len) and (Depth > 0) do begin
              if InStr then begin
                if Escaped then Escaped := False
                else if Json[I] = '\' then Escaped := True
                else if Json[I] = '"' then InStr := False;
              end else begin
                if Json[I] = '"' then InStr := True
                else if Json[I] = '{' then Inc(Depth)
                else if Json[I] = '}' then Dec(Depth);
              end;
              Inc(I);
            end;
            Result := Copy(Json, BraceStart, I - BraceStart);
            Found := True;
            Exit;
          end else begin
            while I <= Len do begin
              if (Json[I] = ',') or (Json[I] = '}') or (Json[I] = ' ') or (Json[I] = #9) or (Json[I] = #13) or (Json[I] = #10) then
                Break;
              Result := Result + Json[I];
              Inc(I);
            end;
            if Result <> '' then Found := True;
            Exit;
          end;
        end;
      end;
      Continue;
    end;

    if Json[I] = '"' then
      InStr := True;
    Inc(I);
  end;
end;

function JsonGetStr(const Json, Key: String): String;
var
  Ok, IsStr: Boolean;
begin
  Result := JsonGetRawValueTopLevel(Json, Key, Ok, IsStr);
  if (not Ok) or (Result = 'null') then
    Result := '';
end;

function JsonGetIntDef(const Json, Key: String; DefVal: Integer): Integer;
var
  Ok, IsStr: Boolean;
  S: String;
begin
  S := JsonGetRawValueTopLevel(Json, Key, Ok, IsStr);
  if Ok and (not IsStr) then
    Result := StrToIntDef(S, DefVal)
  else
    Result := DefVal;
end;

function JsonGetBoolDef(const Json, Key: String; DefVal: Boolean): Boolean;
var
  Ok, IsStr: Boolean;
  S: String;
begin
  S := Lowercase(JsonGetRawValueTopLevel(Json, Key, Ok, IsStr));
  if Ok and (not IsStr) then begin
    if S = 'true' then Result := True
    else if S = 'false' then Result := False
    else Result := DefVal;
  end else
    Result := DefVal;
end;

function AcquireNamedMutex(const MutexName: String; TimeoutMs: LongWord; var hMutex: LongWord; var WaitResult, CreateErr: LongWord): Boolean;
begin
  Result := False;
  hMutex := CreateMutexW(0, False, MutexName);
  CreateErr := DLLGetLastError;
  if hMutex = 0 then begin
    WaitResult := WAIT_FAILED;
    Exit;
  end;
  WaitResult := WaitForSingleObject(hMutex, TimeoutMs);
  if (WaitResult = WAIT_OBJECT_0) or (WaitResult = WAIT_ABANDONED) then
    Result := True
  else begin
    CloseHandle(hMutex);
    hMutex := 0;
  end;
end;

procedure ReleaseAndCloseMutex(var hMutex: LongWord);
begin
  if hMutex <> 0 then begin
    ReleaseMutex(hMutex);
    CloseHandle(hMutex);
    hMutex := 0;
  end;
end;

function IsSingleInstanceMutexHeld(): Boolean;
var
  hM: LongWord;
begin
  hM := OpenMutexW(SYNCHRONIZE_ACCESS, False, APP_SINGLE_MUTEX_NAME);
  if hM <> 0 then begin
    CloseHandle(hM);
    Result := True;
  end else
    Result := False;
end;

function GetOwnProcessCreationTimeStr(var Pid: LongWord): String;
var
  hProc: LongWord;
  ct, et, kt, ut: TFileTimeRec;
begin
  Result := '0:0';
  Pid := GetCurrentProcessId();
  hProc := OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, Pid);
  if hProc <> 0 then begin
    if GetProcessTimes(hProc, ct, et, kt, ut) then
      Result := Format('%u:%u', [ct.dwHighDateTime, ct.dwLowDateTime]);
    CloseHandle(hProc);
  end;
end;

function FileTimeToUnixSeconds(const ft: TFileTimeRec): Extended;
var
  Hi, Lo, Ticks, Diff: Extended;
begin
  Hi := ft.dwHighDateTime;
  Lo := ft.dwLowDateTime;
  Ticks := (Hi * 4294967296.0) + Lo;
  Diff := Ticks - 116444736000000000.0;
  Result := Diff / 10000000.0;
end;

function VerifyCoordinatorAlive(const PidStr, StartStr: String): Boolean;
var
  Pid, hProc, ExitCode: LongWord;
  ct, et, kt, ut: TFileTimeRec;
  ActualHiLow, ExpStart: String;
  ActualUnix, ExpUnix: Extended;
begin
  Result := False;
  Pid := StrToIntDef(Trim(PidStr), 0);
  if Pid = 0 then Exit;

  hProc := OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, Pid);
  if hProc = 0 then Exit;

  if not GetExitCodeProcess(hProc, ExitCode) then begin
    CloseHandle(hProc);
    Exit;
  end;
  if ExitCode <> LongWord(STILL_ACTIVE_CODE) then begin
    CloseHandle(hProc);
    Exit;
  end;

  if not GetProcessTimes(hProc, ct, et, kt, ut) then begin
    CloseHandle(hProc);
    Exit;
  end;
  CloseHandle(hProc);

  ExpStart := Trim(StartStr);
  if ExpStart = '' then Exit;

  if Pos(':', ExpStart) > 0 then begin
    ActualHiLow := Format('%u:%u', [ct.dwHighDateTime, ct.dwLowDateTime]);
    Result := (ActualHiLow = ExpStart);
  end else begin
    try
      ActualUnix := FileTimeToUnixSeconds(ct);
      ExpUnix := StrToFloat(ExpStart);
      Result := Abs(ActualUnix - ExpUnix) <= 2.0;
    except
      Result := False;
    end;
  end;
end;

function MakeNonce8(): String;
var
  N: LongWord;
begin
  N := LongWord(Random($7FFFFFFF)) xor GetCurrentProcessId();
  Result := Lowercase(Format('%.8x', [N]));
end;

function UtcIsoPlaceholder(): String;
begin
  Result := GetDateTimeString('yyyy-mm-dd"T"hh:nn:ss"Z"', '-', ':');
end;

function WriteResultJson(const ResultPath, Nonce: String; Epoch: Integer; const TargetVer, Phase, ErrCode, Gen, BeforeApp, BeforeLauncher, AfterApp, AfterLauncher: String; CurrentWritten: Boolean; SelfPid: LongWord; const SelfStart: String): Boolean;
var
  Json, WrittenStr, AfterBlock: String;
begin
  if ResultPath = '' then begin
    Result := True;
    Exit;
  end;
  if CurrentWritten then WrittenStr := 'true' else WrittenStr := 'false';
  if (AfterApp <> '') or (AfterLauncher <> '') then
    AfterBlock := Format('{"app_sha256":"%s","launcher_sha256":"%s"}', [JsonEscape(AfterApp), JsonEscape(AfterLauncher)])
  else
    AfterBlock := 'null';

  Json := Format(
    '{"schema":1,"nonce":"%s","epoch":%d,"target_version":"%s","phase":"%s","installer":{"pid":%u,"start":"%s"},"before":{"app_sha256":"%s","launcher_sha256":"%s"},"after":%s,"generation":"%s","current_json_written":%s,"error":"%s","at":"%s"}', [
    JsonEscape(Nonce), Epoch, JsonEscape(TargetVer), JsonEscape(Phase),
    SelfPid, JsonEscape(SelfStart),
    JsonEscape(BeforeApp), JsonEscape(BeforeLauncher),
    AfterBlock, JsonEscape(Gen), WrittenStr, JsonEscape(ErrCode), JsonEscape(UtcIsoPlaceholder())
  ]);
  Result := WriteTextAtomic(ResultPath, Json);
end;

function IsGenerationHealthyConfirmed(const AppDir, DataDir, GenName, ExpectedAppSha: String): Boolean;
var
  GenDir, ManifestPath, ManifestJson, AppExe, LauncherExe: String;
  LaunchesDir, LaunchSubDir, HealthyPath, HealthyJson: String;
  FindRec: TFindRec;
  RealAppSha, RealLauncherSha: String;
begin
  Result := False;
  if (GenName = '') or (ExpectedAppSha = '') then Exit;

  GenDir := AppDir + '\generations\' + GenName;
  ManifestPath := GenDir + '\manifest.json';
  AppExe := GenDir + '\DirectTrans.exe';
  LauncherExe := GenDir + '\dtlauncher.exe';

  if (not ReadTextFile(ManifestPath, ManifestJson)) or (not IsBasicJsonObject(ManifestJson)) then Exit;
  if (not FileExists(AppExe)) or (not FileExists(LauncherExe)) then Exit;

  RealAppSha := Lowercase(GetSHA256OfFile(AppExe));
  RealLauncherSha := Lowercase(GetSHA256OfFile(LauncherExe));
  if (RealAppSha <> Lowercase(ExpectedAppSha)) or
     (RealAppSha <> Lowercase(JsonGetStr(ManifestJson, 'app_sha256'))) or
     (RealLauncherSha <> Lowercase(JsonGetStr(ManifestJson, 'launcher_sha256'))) then
    Exit;

  LaunchesDir := DataDir + '\updates\launches';
  if not DirExists(LaunchesDir) then Exit;

  if FindFirst(LaunchesDir + '\*', FindRec) then begin
    try
      repeat
        if ((FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0) and
           (FindRec.Name <> '.') and (FindRec.Name <> '..') then begin
          LaunchSubDir := LaunchesDir + '\' + FindRec.Name;
          HealthyPath := LaunchSubDir + '\healthy.json';
          if ReadTextFile(HealthyPath, HealthyJson) and IsBasicJsonObject(HealthyJson) then begin
            if (JsonGetStr(HealthyJson, 'generation') = GenName) and
               (Lowercase(JsonGetStr(HealthyJson, 'app_sha256')) = RealAppSha) then begin
              Result := True;
              Exit;
            end;
          end;
        end;
      until not FindNext(FindRec);
    finally
      FindClose(FindRec);
    end;
  end;
end;

function VerifyGenForRollback(const AppDir, GenName: String; var OutVer, OutAppSha, OutLauncherSha: String): Boolean;
var
  GenDir, ManifestPath, ManifestJson, AppExe, LauncherExe: String;
begin
  Result := False;
  if GenName = '' then Exit;
  GenDir := AppDir + '\generations\' + GenName;
  ManifestPath := GenDir + '\manifest.json';
  AppExe := GenDir + '\DirectTrans.exe';
  LauncherExe := GenDir + '\dtlauncher.exe';

  if (not ReadTextFile(ManifestPath, ManifestJson)) or (not IsBasicJsonObject(ManifestJson)) then Exit;
  if (not FileExists(AppExe)) or (not FileExists(LauncherExe)) then Exit;
  if (JsonGetIntDef(ManifestJson, 'app_protocol', -1) <> APP_PROTOCOL_CONST) or
     (JsonGetIntDef(ManifestJson, 'launcher_protocol', -1) <> LAUNCHER_PROTOCOL_CONST) or
     (JsonGetIntDef(ManifestJson, 'config_schema', -1) <> CONFIG_SCHEMA_CONST) then
    Exit;

  OutAppSha := Lowercase(GetSHA256OfFile(AppExe));
  OutLauncherSha := Lowercase(GetSHA256OfFile(LauncherExe));
  if (OutAppSha <> Lowercase(JsonGetStr(ManifestJson, 'app_sha256'))) or
     (OutLauncherSha <> Lowercase(JsonGetStr(ManifestJson, 'launcher_sha256'))) then
    Exit;

  OutVer := JsonGetStr(ManifestJson, 'version');
  Result := True;
end;

function RunManualRollback(): Boolean;
var
  AppDir, DataDir, CurrentPath, CurJson, PrevGen, PrevVer, PrevAppSha, PrevLauncherSha: String;
  RootLauncher, TmpLauncher, PrevLauncher, NewCurrent, ActivePath, ActiveJson: String;
  hA, hM, wA, wM, errA, errM: LongWord;
begin
  Result := False;
  AppDir := GetParamVal('DIR', ExpandConstant('{localappdata}\Programs\DirectTrans'));
  DataDir := GetLocalDataDir();
  CurrentPath := AppDir + '\current.json';
  RootLauncher := AppDir + '\dtlauncher.exe';

  if not AcquireNamedMutex(MUTEX_A_NAME, 5000, hA, wA, errA) then begin
    LogLine('rollback: failed acquire A');
    Exit;
  end;
  if not AcquireNamedMutex(MUTEX_M_NAME, 5000, hM, wM, errM) then begin
    ReleaseAndCloseMutex(hA);
    LogLine('rollback: failed acquire M');
    Exit;
  end;

  if (not ReadTextFile(CurrentPath, CurJson)) or (not IsBasicJsonObject(CurJson)) then begin
    ReleaseAndCloseMutex(hM);
    ReleaseAndCloseMutex(hA);
    LogLine('rollback: current.json missing or corrupt');
    Exit;
  end;

  PrevGen := JsonGetStr(CurJson, 'previous_generation');
  if not VerifyGenForRollback(AppDir, PrevGen, PrevVer, PrevAppSha, PrevLauncherSha) then begin
    ReleaseAndCloseMutex(hM);
    ReleaseAndCloseMutex(hA);
    LogLine('rollback: previous_generation missing or verification failed: ' + PrevGen);
    Exit;
  end;

  PrevLauncher := AppDir + '\generations\' + PrevGen + '\dtlauncher.exe';
  TmpLauncher := RootLauncher + '.new';
  if not CopyFile(PrevLauncher, TmpLauncher, False) then begin
    ReleaseAndCloseMutex(hM);
    ReleaseAndCloseMutex(hA);
    LogLine('rollback: FileCopy root launcher failed');
    Exit;
  end;
  if not MoveFileExW(TmpLauncher, RootLauncher, MOVEFILE_REPLACE_EXISTING or MOVEFILE_WRITE_THROUGH) then begin
    DeleteFile(TmpLauncher);
    ReleaseAndCloseMutex(hM);
    ReleaseAndCloseMutex(hA);
    LogLine('rollback: MoveFileExW root launcher failed');
    Exit;
  end;

  NewCurrent := Format(
    '{"schema":1,"generation":"%s","previous_generation":"","version":"%s","nonce":"manual_rollback","app_sha256":"%s","launcher_sha256":"%s","app_protocol":%d,"launcher_protocol":%d,"config_schema":%d,"installed_at":"%s"}', [
    JsonEscape(PrevGen), JsonEscape(PrevVer), PrevAppSha, PrevLauncherSha,
    APP_PROTOCOL_CONST, LAUNCHER_PROTOCOL_CONST, CONFIG_SCHEMA_CONST, JsonEscape(UtcIsoPlaceholder())
  ]);
  if not WriteTextAtomic(CurrentPath, NewCurrent) then begin
    ReleaseAndCloseMutex(hM);
    ReleaseAndCloseMutex(hA);
    LogLine('rollback: WriteTextAtomic current.json failed');
    Exit;
  end;

  ActivePath := DataDir + '\updates\active.json';
  if ReadTextFile(ActivePath, ActiveJson) and IsBasicJsonObject(ActiveJson) and (JsonGetStr(ActiveJson, 'status') = 'active') then begin
    WriteTextAtomic(ActivePath, Format(
      '{"schema":1,"epoch":%d,"nonce":"%s","target_version":"%s","status":"terminal","terminal":{"decision":"restored_previous","at":"%s"}}', [
      JsonGetIntDef(ActiveJson, 'epoch', 0), JsonEscape(JsonGetStr(ActiveJson, 'nonce')),
      JsonEscape(JsonGetStr(ActiveJson, 'target_version')), JsonEscape(UtcIsoPlaceholder())
    ]));
  end;

  ReleaseAndCloseMutex(hM);
  ReleaseAndCloseMutex(hA);
  LogLine('rollback: restored generation ' + PrevGen);
  Result := True;
end;

function ParseAutostartCommand(const RegValue: String; var ExePath, Remainder: String): Boolean;
var
  Val, UpperVal, Marker: String;
  EndQuote, MarkerPos, ExePos, SpacePos: Integer;
begin
  Result := False;
  ExePath := '';
  Remainder := '';
  Val := Trim(RegValue);
  if Val = '' then Exit;

  if Val[1] = '"' then begin
    EndQuote := Pos('"', Copy(Val, 2, Length(Val) - 1));
    if EndQuote = 0 then Exit;
    ExePath := Trim(Copy(Val, 2, EndQuote - 1));
    Remainder := Trim(Copy(Val, EndQuote + 2, Length(Val)));
    Result := (ExePath <> '');
    Exit;
  end;

  Marker := '--windows-autostart';
  UpperVal := Lowercase(Val);
  MarkerPos := Pos(Marker, UpperVal);
  if MarkerPos > 0 then begin
    ExePath := Trim(Copy(Val, 1, MarkerPos - 1));
    Remainder := Trim(Copy(Val, MarkerPos, Length(Val)));
    Result := (ExePath <> '');
    Exit;
  end;

  if (Length(UpperVal) >= 4) and (Copy(UpperVal, Length(UpperVal) - 3, 4) = '.exe') then begin
    ExePath := Val;
    Result := (ExePath <> '');
    Exit;
  end;

  ExePos := Pos('.exe ', UpperVal);
  if ExePos > 0 then begin
    ExePath := Trim(Copy(Val, 1, ExePos + 3));
    Remainder := Trim(Copy(Val, ExePos + 4, Length(Val)));
    Result := (ExePath <> '');
    Exit;
  end;

  SpacePos := Pos(' ', Val);
  if SpacePos > 0 then begin
    ExePath := Trim(Copy(Val, 1, SpacePos - 1));
    Remainder := Trim(Copy(Val, SpacePos + 1, Length(Val)));
  end else
    ExePath := Val;
  Result := (ExePath <> '');
end;

function IsDirectTransRunValueName(const Name: String): Boolean;
begin
  Result := (Pos('directtrans', Lowercase(Trim(Name))) = 1);
end;

function IsLegacyPortableDirectTransExe(const ExePath: String): Boolean;
var
  FileName: String;
  Ch: Char;
begin
  Result := False;
  FileName := Lowercase(ExtractFileName(Trim(ExePath)));
  if Length(FileName) < 18 then Exit;
  if Copy(FileName, 1, 13) <> 'directtrans_v' then Exit;
  if Copy(FileName, Length(FileName) - 3, 4) <> '.exe' then Exit;
  Ch := FileName[14];
  Result := (Ch >= '0') and (Ch <= '9');
end;

procedure CleanupLegacyAutostartEntries();
var
  ValueNames: TArrayOfString;
  I: Integer;
  ValName, RegVal, ParsedExe, Remainder: String;
begin
  if not RegGetValueNames(HKEY_CURRENT_USER, RUN_REG_SUBKEY, ValueNames) then
    Exit;
  for I := 0 to GetArrayLength(ValueNames) - 1 do begin
    ValName := ValueNames[I];
    if not IsDirectTransRunValueName(ValName) then
      Continue;
    if not RegQueryStringValue(HKEY_CURRENT_USER, RUN_REG_SUBKEY, ValName, RegVal) then
      Continue;
    if not ParseAutostartCommand(RegVal, ParsedExe, Remainder) then
      Continue;
    if IsLegacyPortableDirectTransExe(ParsedExe) then begin
      if RegDeleteValue(HKEY_CURRENT_USER, RUN_REG_SUBKEY, ValName) then
        LogLine('Removed legacy portable HKCU Run entry [' + ValName + '] -> ' + RegVal)
      else
        LogLine('Failed to remove legacy portable HKCU Run entry [' + ValName + ']');
    end;
  end;
end;

procedure CleanupLegacyShortcutsInDir(ShellObj: Variant; const DirPath: String);
var
  FindRec: TFindRec;
  ShortcutPath, TargetPath: String;
  ShortcutObj: Variant;
begin
  if (DirPath = '') or (not DirExists(DirPath)) then
    Exit;
  if FindFirst(AddBackslash(DirPath) + '*.lnk', FindRec) then begin
    try
      repeat
        if (FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) = 0 then begin
          ShortcutPath := AddBackslash(DirPath) + FindRec.Name;
          try
            ShortcutObj := ShellObj.CreateShortcut(ShortcutPath);
            TargetPath := ShortcutObj.TargetPath;
            TargetPath := Trim(TargetPath);
            if (TargetPath <> '') and IsLegacyPortableDirectTransExe(TargetPath) then begin
              if DeleteFile(ShortcutPath) then
                LogLine('Removed legacy portable shortcut: ' + ShortcutPath + ' -> ' + TargetPath)
              else
                LogLine('Failed to remove legacy portable shortcut: ' + ShortcutPath + ' -> ' + TargetPath);
            end;
          except
            LogLine('CleanupLegacyShortcutsInDir: failed to inspect shortcut ' + ShortcutPath);
          end;
        end;
      until not FindNext(FindRec);
    finally
      FindClose(FindRec);
    end;
  end;
end;

procedure CleanupLegacyPortableShortcuts();
var
  ShellObj: Variant;
  Dirs: TArrayOfString;
  I: Integer;
begin
  try
    ShellObj := CreateOleObject('WScript.Shell');
    SetArrayLength(Dirs, 4);
    Dirs[0] := ExpandConstant('{userdesktop}');
    Dirs[1] := ExpandConstant('{userprograms}');
    Dirs[2] := ExpandConstant('{userprograms}\DirectTrans');
    Dirs[3] := ExpandConstant('{userappdata}\Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar');
    for I := 0 to GetArrayLength(Dirs) - 1 do
      CleanupLegacyShortcutsInDir(ShellObj, Dirs[I]);
  except
    LogLine('CleanupLegacyPortableShortcuts: unexpected error (ignored)');
  end;
end;

procedure CloseLegacyPortableProcesses();
var
  TaskkillExe, Args: String;
  ExecCode, WaitMs: Integer;
  SelfPid: LongWord;
begin
  TaskkillExe := ExpandConstant('{sys}\taskkill.exe');
  if not FileExists(TaskkillExe) then begin
    LogLine('CloseLegacyPortableProcesses: taskkill.exe not found, skipping.');
    Exit;
  end;
  SelfPid := GetCurrentProcessId();
  Args := Format('/F /FI "IMAGENAME eq DirectTrans_v*" /FI "PID ne %u"', [SelfPid]);
  if Exec(TaskkillExe, Args, '', SW_HIDE, ewWaitUntilTerminated, ExecCode) then begin
    LogLine(Format('CloseLegacyPortableProcesses: taskkill exited with %d', [ExecCode]));
    WaitMs := 0;
    while IsSingleInstanceMutexHeld() and (WaitMs < 500) do begin
      WinSleep(50);
      WaitMs := WaitMs + 50;
    end;
  end else
    LogLine('CloseLegacyPortableProcesses: failed to invoke taskkill.exe (ignored)');
end;

function ShouldEnableAutostartFromConfig(const DataDir, RoamingDir: String): Boolean;
var
  CfgJson: String;
begin
  Result := False;
  if ReadTextFile(DataDir + '\config.json', CfgJson) and IsBasicJsonObject(CfgJson) then begin
    Result := JsonGetBoolDef(CfgJson, 'auto_start', False);
    Exit;
  end;
  if ReadTextFile(RoamingDir + '\config.json', CfgJson) and IsBasicJsonObject(CfgJson) then
    Result := JsonGetBoolDef(CfgJson, 'auto_start', False);
end;

function CheckIntentExpectedHashes(const IntentJson, ExpAppSha, ExpLauncherSha: String): Boolean;
var
  ExpObj, ActApp, ActLauncher: String;
begin
  Result := False;
  ExpObj := JsonGetStr(IntentJson, 'expected');
  if (ExpObj = '') or (not IsBasicJsonObject(ExpObj)) then Exit;
  ActApp := Lowercase(Trim(JsonGetStr(ExpObj, 'app')));
  ActLauncher := Lowercase(Trim(JsonGetStr(ExpObj, 'launcher')));
  Result := (ActApp <> '') and (ActLauncher <> '') and
            (ActApp = ExpAppSha) and (ActLauncher = ExpLauncherSha);
end;

function CheckIntentProtocols(const IntentJson: String; ExpAppProto, ExpLauncherProto, ExpCfgSchema: Integer): Boolean;
var
  ProtoObj: String;
  ActApp, ActLauncher, ActCfg: Integer;
begin
  ProtoObj := JsonGetStr(IntentJson, 'protocols');
  if (ProtoObj <> '') and IsBasicJsonObject(ProtoObj) then begin
    ActApp := JsonGetIntDef(ProtoObj, 'app', -1);
    ActLauncher := JsonGetIntDef(ProtoObj, 'launcher', -1);
    ActCfg := JsonGetIntDef(ProtoObj, 'config_schema', -1);
  end else begin
    ActApp := JsonGetIntDef(IntentJson, 'app_protocol', -1);
    ActLauncher := JsonGetIntDef(IntentJson, 'launcher_protocol', -1);
    ActCfg := JsonGetIntDef(IntentJson, 'config_schema', -1);
  end;
  Result := (ActApp = ExpAppProto) and (ActLauncher = ExpLauncherProto) and (ActCfg = ExpCfgSchema);
end;

procedure SupersedeOrphanAttemptsManual(const DataDir: String; SelfPid: LongWord; const SelfStart: String);
var
  AttemptsDir, AttemptSub, OutcomePath, IntentPath, IntentJson, OutcomeJson: String;
  FindRec: TFindRec;
  Epoch: Integer;
begin
  AttemptsDir := DataDir + '\updates\attempts';
  if not DirExists(AttemptsDir) then Exit;
  if FindFirst(AttemptsDir + '\*', FindRec) then begin
    try
      repeat
        if ((FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0) and
           (FindRec.Name <> '.') and (FindRec.Name <> '..') then begin
          AttemptSub := AttemptsDir + '\' + FindRec.Name;
          OutcomePath := AttemptSub + '\outcome.json';
          if not FileExists(OutcomePath) then begin
            Epoch := -1;
            IntentPath := AttemptSub + '\intent.json';
            if ReadTextFile(IntentPath, IntentJson) and IsBasicJsonObject(IntentJson) then
              Epoch := JsonGetIntDef(IntentJson, 'epoch', -1);
            OutcomeJson := Format(
              '{"schema":1,"nonce":"%s","epoch":%d,"decision":"superseded","reason":"manual_install","by":{"pid":%u,"start":"%s"},"at":"%s"}', [
              JsonEscape(FindRec.Name), Epoch, SelfPid, JsonEscape(SelfStart), JsonEscape(UtcIsoPlaceholder())
            ]);
            WriteTextAtomic(OutcomePath, OutcomeJson);
          end;
        end;
      until not FindNext(FindRec);
    finally
      FindClose(FindRec);
    end;
  end;
end;

function ExecuteInstallTransaction(var OutError: String): Boolean;
var
  SilentUpdate: Boolean;
  AppDir, DataDir, ActivePath, IntentPath, ResultPath, CurrentPath, RootLauncher, TmpLauncher: String;
  Nonce, CoordPid, CoordStart, TargetGen, ExpAppSha, ExpLauncherSha: String;
  ExpAppProtoStr, ExpLauncherProtoStr, ExpCfgSchemaStr, ResultSchemaStr: String;
  AttemptEpoch, ExpAppProto, ExpLauncherProto, ExpCfgSchema, RetryMs, ActiveEpoch: Integer;
  ActiveJson, IntentJson, OldCurJson, OldGen, OldPrev, OldAppSha, OldLauncherSha: String;
  TmpApp, TmpLauncherExtract, GenDir, GenApp, GenLauncher, GenManifest: String;
  NewAppSha, NewLauncherSha, ManifestJson, NewPrev, CurrentNewJson: String;
  hA, wA, errA, hM, wM, errM, moveErr, SelfPid: LongWord;
  SelfStart: String;
  ProtosOk: Boolean;
  Tries: Integer;
begin
  Result := False;
  OutError := 'Install transaction failed';
  hA := 0;
  hM := 0;

  SilentUpdate := (GetParamVal('SILENTUPDATE', '0') = '1');
  AppDir := ExpandConstant('{app}');
  DataDir := GetLocalDataDir();
  CurrentPath := AppDir + '\current.json';
  RootLauncher := AppDir + '\dtlauncher.exe';
  SelfStart := GetOwnProcessCreationTimeStr(SelfPid);

  OldGen := '';
  OldPrev := '';
  OldAppSha := '';
  OldLauncherSha := '';
  if ReadTextFile(CurrentPath, OldCurJson) and IsBasicJsonObject(OldCurJson) then begin
    OldGen := JsonGetStr(OldCurJson, 'generation');
    OldPrev := JsonGetStr(OldCurJson, 'previous_generation');
    OldAppSha := JsonGetStr(OldCurJson, 'app_sha256');
    OldLauncherSha := JsonGetStr(OldCurJson, 'launcher_sha256');
  end;

  Nonce := GetParamVal('ATTEMPTNONCE', '');
  AttemptEpoch := StrToIntDef(GetParamVal('ATTEMPTEPOCH', '-1'), -1);
  IntentPath := GetParamVal('INTENTPATH', '');
  ResultPath := GetParamVal('RESULTPATH', '');
  ResultSchemaStr := Trim(GetParamVal('RESULTSCHEMA', ''));
  ExpAppSha := Lowercase(Trim(GetParamVal('EXPECTEDEXESHA256', '')));
  ExpLauncherSha := Lowercase(Trim(GetParamVal('EXPECTEDLAUNCHERSHA256', '')));
  ExpAppProtoStr := Trim(GetParamVal('EXPECTEDAPPPROTOCOL', ''));
  ExpLauncherProtoStr := Trim(GetParamVal('EXPECTEDLAUNCHERPROTOCOL', ''));
  ExpCfgSchemaStr := Trim(GetParamVal('EXPECTEDCONFIGSCHEMA', ''));
  ExpAppProto := StrToIntDef(ExpAppProtoStr, -1);
  ExpLauncherProto := StrToIntDef(ExpLauncherProtoStr, -1);
  ExpCfgSchema := StrToIntDef(ExpCfgSchemaStr, -1);
  CoordPid := GetParamVal('COORDINATORPID', '');
  CoordStart := GetParamVal('COORDINATORSTART', '');

  if SilentUpdate then begin
    if (Nonce = '') or (AttemptEpoch < 0) or (IntentPath = '') or (ResultPath = '') or
       (ResultSchemaStr <> '1') or (ExpAppSha = '') or (ExpLauncherSha = '') or
       (ExpAppProto < 0) or (ExpLauncherProto < 0) or (ExpCfgSchema < 0) then begin
      OutError := 'Missing required silent update parameters.';
      WriteResultJson(ResultPath, Nonce, AttemptEpoch, APP_VERSION_CONST, 'aborted', 'invalid_args', '', OldAppSha, OldLauncherSha, '', '', False, SelfPid, SelfStart);
      Exit;
    end;
    if not VerifyCoordinatorAlive(CoordPid, CoordStart) then begin
      OutError := 'Update coordinator process is missing or mismatch.';
      WriteResultJson(ResultPath, Nonce, AttemptEpoch, APP_VERSION_CONST, 'aborted', 'coordinator_missing', '', OldAppSha, OldLauncherSha, '', '', False, SelfPid, SelfStart);
      Exit;
    end;
  end;

  // Lock order: manual install acquires A -> M and fences active authority; silent update acquires ONLY M (coordinator holds A).
  if not SilentUpdate then begin
    if not AcquireNamedMutex(MUTEX_A_NAME, 10000, hA, wA, errA) then begin
      OutError := Format('DirectTrans update or launch is in progress (ApplyMutex busy: wait=%u, err=%u).', [wA, errA]);
      Exit;
    end;
  end;

  if not AcquireNamedMutex(MUTEX_M_NAME, 10000, hM, wM, errM) then begin
    OutError := Format('Failed to acquire DirectTransMutationMutex (wait=%u, err=%u).', [wM, errM]);
    if SilentUpdate then
      WriteResultJson(ResultPath, Nonce, AttemptEpoch, APP_VERSION_CONST, 'aborted', 'mutex_busy', '', OldAppSha, OldLauncherSha, '', '', False, SelfPid, SelfStart);
    ReleaseAndCloseMutex(hA);
    Exit;
  end;

  ActivePath := DataDir + '\updates\active.json';
  if not SilentUpdate then begin
    if FileExists(ActivePath) then begin
      if (not ReadTextFile(ActivePath, ActiveJson)) or (not IsBasicJsonObject(ActiveJson)) or
         (JsonGetIntDef(ActiveJson, 'schema', -1) <> 1) or
         (JsonGetStr(ActiveJson, 'status') = 'active') then begin
        ActiveEpoch := 0;
        if IsBasicJsonObject(ActiveJson) then
          ActiveEpoch := JsonGetIntDef(ActiveJson, 'epoch', 0);
        if ActiveEpoch < 0 then ActiveEpoch := 0;
        SupersedeOrphanAttemptsManual(DataDir, SelfPid, SelfStart);
        WriteTextAtomic(ActivePath, Format(
          '{"schema":1,"epoch":%d,"nonce":"manual-%s","target_version":"","status":"superseded","updated_at":"%s","terminal":{"decision":"superseded","reason":"manual_install","at":"%s"}}', [
          ActiveEpoch, JsonEscape(MakeNonce8()), JsonEscape(UtcIsoPlaceholder()), JsonEscape(UtcIsoPlaceholder())
        ]));
      end;
    end;
  end;

  if SilentUpdate then begin
    if (not ReadTextFile(ActivePath, ActiveJson)) or (not IsBasicJsonObject(ActiveJson)) or
       (JsonGetIntDef(ActiveJson, 'schema', -1) <> 1) or
       (JsonGetStr(ActiveJson, 'status') = '') or
       (JsonGetIntDef(ActiveJson, 'epoch', -1) < 0) or
       (JsonGetStr(ActiveJson, 'nonce') = '') then begin
      OutError := 'active.json is missing or corrupt.';
      WriteResultJson(ResultPath, Nonce, AttemptEpoch, APP_VERSION_CONST, 'aborted', 'active_invalid', '', OldAppSha, OldLauncherSha, '', '', False, SelfPid, SelfStart);
      ReleaseAndCloseMutex(hM);
      ReleaseAndCloseMutex(hA);
      Exit;
    end;

    if (JsonGetStr(ActiveJson, 'status') <> 'active') or
       (JsonGetIntDef(ActiveJson, 'epoch', -1) <> AttemptEpoch) or
       (JsonGetStr(ActiveJson, 'nonce') <> Nonce) or
       ((JsonGetStr(ActiveJson, 'target_version') <> '') and (JsonGetStr(ActiveJson, 'target_version') <> APP_VERSION_CONST)) then begin
      OutError := 'Update attempt was superseded.';
      WriteResultJson(ResultPath, Nonce, AttemptEpoch, APP_VERSION_CONST, 'aborted', 'superseded', '', OldAppSha, OldLauncherSha, '', '', False, SelfPid, SelfStart);
      ReleaseAndCloseMutex(hM);
      ReleaseAndCloseMutex(hA);
      Exit;
    end;

    if (not ReadTextFile(IntentPath, IntentJson)) or (not IsBasicJsonObject(IntentJson)) or
       (JsonGetStr(IntentJson, 'nonce') <> Nonce) or
       (JsonGetIntDef(IntentJson, 'epoch', -1) <> AttemptEpoch) then begin
      OutError := 'intent.json mismatch or missing.';
      WriteResultJson(ResultPath, Nonce, AttemptEpoch, APP_VERSION_CONST, 'aborted', 'superseded', '', OldAppSha, OldLauncherSha, '', '', False, SelfPid, SelfStart);
      ReleaseAndCloseMutex(hM);
      ReleaseAndCloseMutex(hA);
      Exit;
    end;

    if not CheckIntentExpectedHashes(IntentJson, ExpAppSha, ExpLauncherSha) then begin
      OutError := 'intent.json expected hashes missing or mismatch.';
      WriteResultJson(ResultPath, Nonce, AttemptEpoch, APP_VERSION_CONST, 'aborted', 'hash_mismatch', '', OldAppSha, OldLauncherSha, '', '', False, SelfPid, SelfStart);
      ReleaseAndCloseMutex(hM);
      ReleaseAndCloseMutex(hA);
      Exit;
    end;

    ProtosOk := (ExpAppProto = APP_PROTOCOL_CONST) and (ExpLauncherProto = LAUNCHER_PROTOCOL_CONST) and
                (ExpCfgSchema = CONFIG_SCHEMA_CONST) and
                CheckIntentProtocols(IntentJson, ExpAppProto, ExpLauncherProto, ExpCfgSchema);
    if not ProtosOk then begin
      OutError := 'Protocol or config schema gate mismatch.';
      WriteResultJson(ResultPath, Nonce, AttemptEpoch, APP_VERSION_CONST, 'aborted', 'unsupported', '', OldAppSha, OldLauncherSha, '', '', False, SelfPid, SelfStart);
      ReleaseAndCloseMutex(hM);
      ReleaseAndCloseMutex(hA);
      Exit;
    end;
  end;

  // Extract payload binaries into {tmp}
  try
    ExtractTemporaryFile('DirectTrans.exe');
    ExtractTemporaryFile('dtlauncher.exe');
  except
    OutError := 'Failed to extract installer payload files.';
    if SilentUpdate then
      WriteResultJson(ResultPath, Nonce, AttemptEpoch, APP_VERSION_CONST, 'failed', 'generation_build_failed', '', OldAppSha, OldLauncherSha, '', '', False, SelfPid, SelfStart);
    ReleaseAndCloseMutex(hM);
    ReleaseAndCloseMutex(hA);
    Exit;
  end;

  TmpApp := ExpandConstant('{tmp}\DirectTrans.exe');
  TmpLauncherExtract := ExpandConstant('{tmp}\dtlauncher.exe');
  NewAppSha := Lowercase(GetSHA256OfFile(TmpApp));
  NewLauncherSha := Lowercase(GetSHA256OfFile(TmpLauncherExtract));

  if SilentUpdate then begin
    if NewAppSha <> ExpAppSha then begin
      OutError := 'App payload SHA256 mismatch.';
      WriteResultJson(ResultPath, Nonce, AttemptEpoch, APP_VERSION_CONST, 'failed', 'payload_hash_mismatch', '', OldAppSha, OldLauncherSha, '', '', False, SelfPid, SelfStart);
      ReleaseAndCloseMutex(hM);
      ReleaseAndCloseMutex(hA);
      Exit;
    end;
    if NewLauncherSha <> ExpLauncherSha then begin
      OutError := 'Launcher payload SHA256 mismatch.';
      WriteResultJson(ResultPath, Nonce, AttemptEpoch, APP_VERSION_CONST, 'failed', 'launcher_hash_mismatch', '', OldAppSha, OldLauncherSha, '', '', False, SelfPid, SelfStart);
      ReleaseAndCloseMutex(hM);
      ReleaseAndCloseMutex(hA);
      Exit;
    end;
  end;

  // In silent update mode, verify running DirectTrans instance has exited (60s spec timeout)
  if SilentUpdate then begin
    RetryMs := 0;
    while IsSingleInstanceMutexHeld() and (RetryMs < 60000) do begin
      WinSleep(250);
      RetryMs := RetryMs + 250;
    end;
    if IsSingleInstanceMutexHeld() then begin
      OutError := 'DirectTrans is still running. Please exit DirectTrans and retry.';
      WriteResultJson(ResultPath, Nonce, AttemptEpoch, APP_VERSION_CONST, 'failed', 'app_still_running', '', OldAppSha, OldLauncherSha, '', '', False, SelfPid, SelfStart);
      ReleaseAndCloseMutex(hM);
      ReleaseAndCloseMutex(hA);
      Exit;
    end;
  end;

  // Determine target generation name
  TargetGen := GetParamVal('TARGETGEN', '');
  if TargetGen = '' then begin
    Tries := 0;
    repeat
      TargetGen := APP_VERSION_CONST + '-' + MakeNonce8();
      Inc(Tries);
    until (not DirExists(AppDir + '\generations\' + TargetGen)) or (Tries > 10);
  end;
  if DirExists(AppDir + '\generations\' + TargetGen) then begin
    OutError := 'Target generation directory already exists (immutability violation).';
    if SilentUpdate then
      WriteResultJson(ResultPath, Nonce, AttemptEpoch, APP_VERSION_CONST, 'failed', 'generation_build_failed', TargetGen, OldAppSha, OldLauncherSha, '', '', False, SelfPid, SelfStart);
    ReleaseAndCloseMutex(hM);
    ReleaseAndCloseMutex(hA);
    Exit;
  end;

  // B4: Write result phase=started BEFORE first mutation
  if SilentUpdate then begin
    if not WriteResultJson(ResultPath, Nonce, AttemptEpoch, APP_VERSION_CONST, 'started', '', TargetGen, OldAppSha, OldLauncherSha, '', '', False, SelfPid, SelfStart) then begin
      OutError := 'Failed to write result.json started marker.';
      ReleaseAndCloseMutex(hM);
      ReleaseAndCloseMutex(hA);
      Exit;
    end;
  end;

  // Ensure app & local data dirs exist
  ForceDirectories(AppDir);
  ForceDirectories(DataDir);
  ForceDirectories(DataDir + '\logs');
  ForceDirectories(DataDir + '\updates');

  // B5: Build immutable generation directory
  GenDir := AppDir + '\generations\' + TargetGen;
  if not ForceDirectories(GenDir) then begin
    OutError := 'Failed to create generation directory.';
    if SilentUpdate then
      WriteResultJson(ResultPath, Nonce, AttemptEpoch, APP_VERSION_CONST, 'failed', 'generation_build_failed', TargetGen, OldAppSha, OldLauncherSha, '', '', False, SelfPid, SelfStart);
    ReleaseAndCloseMutex(hM);
    ReleaseAndCloseMutex(hA);
    Exit;
  end;

  GenApp := GenDir + '\DirectTrans.exe';
  GenLauncher := GenDir + '\dtlauncher.exe';
  GenManifest := GenDir + '\manifest.json';

  if (not CopyFile(TmpApp, GenApp, False)) or (not CopyFile(TmpLauncherExtract, GenLauncher, False)) then begin
    DelTree(GenDir, True, True, True);
    OutError := 'Failed to copy binaries into generation directory.';
    if SilentUpdate then
      WriteResultJson(ResultPath, Nonce, AttemptEpoch, APP_VERSION_CONST, 'failed', 'generation_build_failed', TargetGen, OldAppSha, OldLauncherSha, '', '', False, SelfPid, SelfStart);
    ReleaseAndCloseMutex(hM);
    ReleaseAndCloseMutex(hA);
    Exit;
  end;

  if (Lowercase(GetSHA256OfFile(GenApp)) <> NewAppSha) or (Lowercase(GetSHA256OfFile(GenLauncher)) <> NewLauncherSha) then begin
    DelTree(GenDir, True, True, True);
    OutError := 'Copied generation binary hash verification failed.';
    if SilentUpdate then
      WriteResultJson(ResultPath, Nonce, AttemptEpoch, APP_VERSION_CONST, 'failed', 'generation_build_failed', TargetGen, OldAppSha, OldLauncherSha, '', '', False, SelfPid, SelfStart);
    ReleaseAndCloseMutex(hM);
    ReleaseAndCloseMutex(hA);
    Exit;
  end;

  ManifestJson := Format(
    '{"schema":1,"generation":"%s","version":"%s","app_protocol":%d,"launcher_protocol":%d,"config_schema":%d,"app_sha256":"%s","launcher_sha256":"%s","created_at":"%s"}', [
    JsonEscape(TargetGen), JsonEscape(APP_VERSION_CONST), APP_PROTOCOL_CONST, LAUNCHER_PROTOCOL_CONST, CONFIG_SCHEMA_CONST,
    NewAppSha, NewLauncherSha, JsonEscape(UtcIsoPlaceholder())
  ]);
  if not WriteTextAtomic(GenManifest, ManifestJson) then begin
    DelTree(GenDir, True, True, True);
    OutError := 'Failed to write generation manifest.json.';
    if SilentUpdate then
      WriteResultJson(ResultPath, Nonce, AttemptEpoch, APP_VERSION_CONST, 'failed', 'generation_build_failed', TargetGen, OldAppSha, OldLauncherSha, '', '', False, SelfPid, SelfStart);
    ReleaseAndCloseMutex(hM);
    ReleaseAndCloseMutex(hA);
    Exit;
  end;

  // B6: Replace root dtlauncher.exe atomically via MoveFileExW
  TmpLauncher := RootLauncher + '.new';
  if not CopyFile(GenLauncher, TmpLauncher, False) then begin
    OutError := 'Failed to stage root dtlauncher.exe.new.';
    if SilentUpdate then
      WriteResultJson(ResultPath, Nonce, AttemptEpoch, APP_VERSION_CONST, 'failed', 'launcher_locked', TargetGen, OldAppSha, OldLauncherSha, '', '', False, SelfPid, SelfStart);
    ReleaseAndCloseMutex(hM);
    ReleaseAndCloseMutex(hA);
    Exit;
  end;
  if not MoveFileExW(TmpLauncher, RootLauncher, MOVEFILE_REPLACE_EXISTING or MOVEFILE_WRITE_THROUGH) then begin
    moveErr := DLLGetLastError;
    DeleteFile(TmpLauncher);
    OutError := Format('Root dtlauncher.exe is locked (Win32 error %u).', [moveErr]);
    if SilentUpdate then
      WriteResultJson(ResultPath, Nonce, AttemptEpoch, APP_VERSION_CONST, 'failed', 'launcher_locked', TargetGen, OldAppSha, OldLauncherSha, '', '', False, SelfPid, SelfStart);
    ReleaseAndCloseMutex(hM);
    ReleaseAndCloseMutex(hA);
    Exit;
  end;

  // B7: Determine previous_generation (promote only if current pair is healthy-confirmed) and commit current.json
  if IsGenerationHealthyConfirmed(AppDir, DataDir, OldGen, OldAppSha) then
    NewPrev := OldGen
  else
    NewPrev := OldPrev;

  if Nonce = '' then Nonce := 'install-' + MakeNonce8();
  CurrentNewJson := Format(
    '{"schema":1,"generation":"%s","previous_generation":"%s","version":"%s","nonce":"%s","app_sha256":"%s","launcher_sha256":"%s","app_protocol":%d,"launcher_protocol":%d,"config_schema":%d,"installed_at":"%s"}', [
    JsonEscape(TargetGen), JsonEscape(NewPrev), JsonEscape(APP_VERSION_CONST), JsonEscape(Nonce),
    NewAppSha, NewLauncherSha, APP_PROTOCOL_CONST, LAUNCHER_PROTOCOL_CONST, CONFIG_SCHEMA_CONST, JsonEscape(UtcIsoPlaceholder())
  ]);
  if not WriteTextAtomic(CurrentPath, CurrentNewJson) then begin
    OutError := 'Failed to commit current.json.';
    if SilentUpdate then
      WriteResultJson(ResultPath, Nonce, AttemptEpoch, APP_VERSION_CONST, 'failed', 'commit_failed', TargetGen, OldAppSha, OldLauncherSha, '', '', False, SelfPid, SelfStart);
    ReleaseAndCloseMutex(hM);
    ReleaseAndCloseMutex(hA);
    Exit;
  end;

  // B8: Write result phase=done
  if SilentUpdate then
    WriteResultJson(ResultPath, Nonce, AttemptEpoch, APP_VERSION_CONST, 'done', '', TargetGen, OldAppSha, OldLauncherSha, NewAppSha, NewLauncherSha, True, SelfPid, SelfStart);

  ReleaseAndCloseMutex(hM);
  ReleaseAndCloseMutex(hA);
  LogLine('Install transaction succeeded: generation=' + TargetGen + ' previous=' + NewPrev);
  Result := True;
end;

function InitializeSetup(): Boolean;
begin
  Result := True;
  GLogFile := GetParamVal('LOGFILE', '');
  if GetParamVal('ROLLBACK', '0') = '1' then begin
    if RunManualRollback() then begin
      FlushInstallerLog();
      WinExitProcess(0);
    end else begin
      FlushInstallerLog();
      Result := False;
    end;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ErrMsg: String;
begin
  Result := '';
  NeedsRestart := False;
  if GetParamVal('SILENTUPDATE', '0') <> '1' then
    CloseLegacyPortableProcesses();
  if not ExecuteInstallTransaction(ErrMsg) then
    Result := ErrMsg;
  FlushInstallerLog();
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  RootLauncher, DataDir, RoamingDir, RunCmd, RegVal, ParsedExe, Remainder, ExpectedLauncher: String;
  ExecCode: Integer;
begin
  if CurStep = ssPostInstall then begin
    RootLauncher := ExpandConstant('{app}\dtlauncher.exe');
    DataDir := GetLocalDataDir();
    RoamingDir := GetRoamingDataDir();

    // Run idempotent BE config migration hook via dtlauncher.exe --migrate-config
    if FileExists(RootLauncher) then begin
      if Exec(RootLauncher, '--migrate-config', ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, ExecCode) then
        LogLine(Format('config_migration_hook (--migrate-config) exited with %d', [ExecCode]))
      else
        LogLine('config_migration_hook (--migrate-config) failed to execute');
    end;

    // Always clean any DirectTrans* HKCU Run entries pointing to legacy DirectTrans_v*.exe
    CleanupLegacyAutostartEntries();

    // Clean legacy portable DirectTrans_v*.exe user shortcuts (skip during silent background updates)
    if GetParamVal('SILENTUPDATE', '0') <> '1' then
      CleanupLegacyPortableShortcuts();

    // Only set/update HKCU Run when preference auto_start is already true; otherwise remove stale entry pointing to {app}
    if ShouldEnableAutostartFromConfig(DataDir, RoamingDir) then begin
      RunCmd := '"' + RootLauncher + '" --windows-autostart';
      if RegWriteStringValue(HKEY_CURRENT_USER, RUN_REG_SUBKEY, RUN_REG_VALUE, RunCmd) then
        LogLine('Updated HKCU Run autostart -> ' + RunCmd)
      else
        LogLine('Failed to update HKCU Run autostart');
    end else begin
      ExpectedLauncher := Lowercase(ExpandFileName(RootLauncher));
      if RegQueryStringValue(HKEY_CURRENT_USER, RUN_REG_SUBKEY, RUN_REG_VALUE, RegVal) then begin
        if ParseAutostartCommand(RegVal, ParsedExe, Remainder) then begin
          if Lowercase(ExpandFileName(ParsedExe)) = ExpectedLauncher then begin
            if RegDeleteValue(HKEY_CURRENT_USER, RUN_REG_SUBKEY, RUN_REG_VALUE) then
              LogLine('Removed stale HKCU Run autostart -> ' + ExpectedLauncher)
            else
              LogLine('Failed to remove stale HKCU Run autostart');
          end;
        end;
      end;
    end;
    FlushInstallerLog();
  end;
end;

procedure CloseRunningAppForUninstall(const AppDir: String);
var
  PsExe, EscDir, Cmd, NormDir: String;
  ExecCode: Integer;
begin
  NormDir := AddBackslash(ExpandFileName(AppDir));
  EscDir := NormDir;
  StringChangeEx(EscDir, '''', '''''', True);
  PsExe := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
  if FileExists(PsExe) then begin
    Cmd := Format(
      '-NoProfile -NonInteractive -WindowStyle Hidden -Command "$p = ''%s''.ToLowerInvariant(); ' +
      '$procs = Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.ToLowerInvariant().StartsWith($p) -and ($_.Name -match ''^(DirectTrans|dtlauncher).*\.exe$'') }; ' +
      'foreach ($pr in $procs) { $gp = Get-Process -Id $pr.ProcessId -ErrorAction SilentlyContinue; if ($gp) { $null = $gp.CloseMainWindow(); } }; ' +
      'Start-Sleep -Milliseconds 800; ' +
      '$procs2 = Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.ToLowerInvariant().StartsWith($p) -and ($_.Name -match ''^(DirectTrans|dtlauncher).*\.exe$'') }; ' +
      'foreach ($pr in $procs2) { Stop-Process -Id $pr.ProcessId -Force -ErrorAction SilentlyContinue }"', [EscDir]);
    if Exec(PsExe, Cmd, '', SW_HIDE, ewWaitUntilTerminated, ExecCode) then
      LogLine(Format('Uninstall closed running processes under %s (exit=%d)', [NormDir, ExecCode]))
    else
      LogLine('Uninstall failed to invoke powershell process cleanup');
  end;
end;

function InitializeUninstall(): Boolean;
var
  OkBtn, CancelBtn: TNewButton;
  TitleLbl, DescLbl: TNewStaticText;
  IconImg: TBitmapImage;
  Divider: TBevel;
  PadX, PadY, IconSize, TextLeft, ContentWidth, BodyBottom: Integer;
  BtnW, BtnH, BtnGap, FooterPadY, FooterTop: Integer;
begin
  Result := True;
  GLogFile := GetParamVal('LOGFILE', '');
  GDeleteUserData := (GetParamVal('DELETEUSERDATA', '0') = '1');

  if (not GDeleteUserData) and (not UninstallSilent()) then begin
    PadX := ScaleX(20);
    PadY := ScaleY(18);
    IconSize := ScaleX(32);
    BtnH := ScaleY(28);
    BtnGap := ScaleX(8);
    FooterPadY := ScaleY(12);

    GUninstallForm := CreateCustomForm(100, 100, True, True);
    try
      GUninstallForm.Caption := 'Uninstall DirectTrans';
      GUninstallForm.BorderStyle := bsDialog;
      GUninstallForm.Position := poScreenCenter;
      GUninstallForm.ClientWidth := ScaleX(430);

      IconImg := TBitmapImage.Create(GUninstallForm);
      IconImg.Parent := GUninstallForm;
      IconImg.Left := PadX;
      IconImg.Top := PadY;
      IconImg.Width := IconSize;
      IconImg.Height := IconSize;
      InitializeBitmapImageFromStockIcon(IconImg, SIID_WARNING, clNone, []);

      TextLeft := PadX + IconSize + ScaleX(14);
      ContentWidth := GUninstallForm.ClientWidth - TextLeft - PadX;

      TitleLbl := TNewStaticText.Create(GUninstallForm);
      TitleLbl.Parent := GUninstallForm;
      TitleLbl.Left := TextLeft;
      TitleLbl.Top := PadY;
      TitleLbl.Width := ContentWidth;
      TitleLbl.AutoSize := True;
      TitleLbl.Font.Style := [fsBold];
      TitleLbl.Font.Size := GUninstallForm.Font.Size + 2;
      TitleLbl.Caption := 'Uninstall DirectTrans';

      DescLbl := TNewStaticText.Create(GUninstallForm);
      DescLbl.Parent := GUninstallForm;
      DescLbl.Left := TextLeft;
      DescLbl.Top := TitleLbl.Top + TitleLbl.Height + ScaleY(8);
      DescLbl.Width := ContentWidth;
      DescLbl.AutoSize := False;
      DescLbl.WordWrap := True;
      DescLbl.Caption := 'DirectTrans application files will be removed from this computer. Your settings, API keys, and logs are kept by default.';
      DescLbl.AdjustHeight();

      BodyBottom := DescLbl.Top + DescLbl.Height;
      if (IconImg.Top + IconImg.Height) > BodyBottom then
        BodyBottom := IconImg.Top + IconImg.Height;

      GUninstallDataCheckBox := TNewCheckBox.Create(GUninstallForm);
      GUninstallDataCheckBox.Parent := GUninstallForm;
      GUninstallDataCheckBox.Left := TextLeft;
      GUninstallDataCheckBox.Top := BodyBottom + ScaleY(14);
      GUninstallDataCheckBox.Width := ContentWidth;
      GUninstallDataCheckBox.Height := ScaleY(20);
      GUninstallDataCheckBox.Caption := 'Delete user data (config, API keys, logs, updates)';
      GUninstallDataCheckBox.Checked := False;

      Divider := TBevel.Create(GUninstallForm);
      Divider.Parent := GUninstallForm;
      Divider.Left := 0;
      Divider.Top := GUninstallDataCheckBox.Top + GUninstallDataCheckBox.Height + ScaleY(16);
      Divider.Width := GUninstallForm.ClientWidth;
      Divider.Height := ScaleY(2);
      Divider.Shape := bsTopLine;

      FooterTop := Divider.Top + Divider.Height + FooterPadY;

      BtnW := GUninstallForm.CalculateButtonWidth(['Continue', 'Cancel']);
      if BtnW < ScaleX(84) then
        BtnW := ScaleX(84);

      CancelBtn := TNewButton.Create(GUninstallForm);
      CancelBtn.Parent := GUninstallForm;
      CancelBtn.Width := BtnW;
      CancelBtn.Height := BtnH;
      CancelBtn.Left := GUninstallForm.ClientWidth - PadX - BtnW;
      CancelBtn.Top := FooterTop;
      CancelBtn.Caption := 'Cancel';
      CancelBtn.ModalResult := mrCancel;
      CancelBtn.Cancel := True;

      OkBtn := TNewButton.Create(GUninstallForm);
      OkBtn.Parent := GUninstallForm;
      OkBtn.Width := BtnW;
      OkBtn.Height := BtnH;
      OkBtn.Left := CancelBtn.Left - BtnGap - BtnW;
      OkBtn.Top := FooterTop;
      OkBtn.Caption := 'Continue';
      OkBtn.ModalResult := mrOk;
      OkBtn.Default := True;

      GUninstallForm.ClientHeight := FooterTop + BtnH + FooterPadY;
      GUninstallForm.ActiveControl := OkBtn;

      if GUninstallForm.ShowModal() = mrOk then
        GDeleteUserData := GUninstallDataCheckBox.Checked
      else
        Result := False;
    finally
      GUninstallForm.Free();
    end;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  RegVal, ParsedExe, Remainder, ExpectedLauncher, DataDir: String;
begin
  if CurUninstallStep = usUninstall then begin
    CloseRunningAppForUninstall(ExpandConstant('{app}'));
  end;
  if CurUninstallStep = usPostUninstall then begin
    ExpectedLauncher := Lowercase(ExpandFileName(ExpandConstant('{app}\dtlauncher.exe')));
    if RegQueryStringValue(HKEY_CURRENT_USER, RUN_REG_SUBKEY, RUN_REG_VALUE, RegVal) then begin
      if not ParseAutostartCommand(RegVal, ParsedExe, Remainder) then begin
        LogLine('Uninstall HKCU Run parse error (keeping entry): ' + RegVal);
      end else if Lowercase(ExpandFileName(ParsedExe)) = ExpectedLauncher then begin
        if RegDeleteValue(HKEY_CURRENT_USER, RUN_REG_SUBKEY, RUN_REG_VALUE) then
          LogLine('Uninstall removed HKCU Run entry for ' + ExpectedLauncher)
        else
          LogLine('Uninstall failed to delete HKCU Run entry');
      end else begin
        LogLine('Uninstall kept HKCU Run entry pointing to another path: ' + ParsedExe);
      end;
    end;

    if GDeleteUserData then begin
      DataDir := GetLocalDataDir();
      if DirExists(DataDir) then begin
        if DelTree(DataDir, True, True, True) then
          LogLine('Uninstall deleted user data directory: ' + DataDir)
        else
          LogLine('Uninstall failed to fully delete user data directory: ' + DataDir);
      end;
      DataDir := GetRoamingDataDir();
      if DirExists(DataDir) then begin
        if DelTree(DataDir, True, True, True) then
          LogLine('Uninstall deleted Roaming user data directory: ' + DataDir)
        else
          LogLine('Uninstall failed to fully delete Roaming user data directory: ' + DataDir);
      end;
    end else
      LogLine('Uninstall preserved user data directory: ' + GetLocalDataDir());

    FlushInstallerLog();
  end;
end;
