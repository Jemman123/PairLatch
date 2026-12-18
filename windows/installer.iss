[Setup]
AppId={{CB42BC40-65EA-4BCB-8D17-8A065E2321A2}
AppName=PairLatch
AppVersion=1.0.0-rc.4
AppPublisher=Jemman123
AppPublisherURL=https://github.com/Jemman123/PairLatch
DefaultDirName={localappdata}\Programs\PairLatch
DefaultGroupName=PairLatch
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
AppMutex=Local\PairLatchInstalled
DisableProgramGroupPage=yes
WizardStyle=modern
SetupIconFile=PairLatch.ico
UninstallDisplayIcon={app}\PairLatch.exe
OutputDir=build
OutputBaseFilename=PairLatch-Windows-x64-Setup
Compression=lzma2
SolidCompression=yes

[Files]
Source: "{#PayloadDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\PairLatch"; Filename: "{app}\PairLatch.exe"

[Run]
Filename: "{app}\PairLatch.exe"; Description: "Open PairLatch"; Flags: nowait postinstall skipifsilent unchecked

[Code]
procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  Entry: String;
  RunKey: String;
begin
  if Step = usUninstall then begin
    RunKey := 'Software\Microsoft\Windows\CurrentVersion\Run';
    if RegQueryStringValue(HKCU, RunKey, 'PairLatch', Entry) and
       (CompareText(Entry, '"' + ExpandConstant('{app}\PairLatch.exe') + '" --background') = 0) then
      RegDeleteValue(HKCU, RunKey, 'PairLatch');
  end;
end;
