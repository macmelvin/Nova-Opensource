; NOVA for Windows: installer configuration for Inno Setup 6 (https://jrsoftware.org).
; NOT BUILT OR TESTED. Check Inno Setup's licence terms before using it.
;
; On a Windows computer, from the NOVA folder:
;   iscc packaging\windows\nova.iss                 the standard edition
;   iscc /DCustomer packaging\windows\nova.iss      the customer edition
; The user needs Python 3.9+ and Ollama. Data goes to %LOCALAPPDATA%\NOVA\data, apart from
; the program, and uninstalling leaves it there.

#define Version "0.31.0"

[Setup]
AppId={{7B1E0C52-4B7E-4F0B-9C0E-6E2B7D0A9A21}
AppName=NOVA
AppVersion={#Version}
DefaultDirName={localappdata}\Programs\NOVA
DefaultGroupName=NOVA
; Installs for this user only: no administrator rights.
PrivilegesRequired=lowest
MinVersion=10.0.19045
OutputDir=..\..\build
#ifdef Customer
OutputBaseFilename=NOVA-customer-{#Version}-windows-setup
#else
OutputBaseFilename=NOVA-{#Version}-windows-setup
#endif
Compression=lzma2

[Files]
Source: "..\..\nova\*"; DestDir: "{app}\nova"; Flags: recursesubdirs; Excludes: "__pycache__,*.pyc"
Source: "..\..\run.cmd"; DestDir: "{app}"
Source: "..\..\docs\INSTALL.md"; DestDir: "{app}"
Source: "..\..\docs\PRIVACY.md"; DestDir: "{app}"
Source: "..\..\docs\SUPPORT.md"; DestDir: "{app}"
Source: "..\..\docs\THIRD-PARTY-NOTICES.md"; DestDir: "{app}"
#ifdef Customer
Source: "customer"; DestDir: "{app}"
#else
Source: "..\..\docs\PLATFORMS.md"; DestDir: "{app}"

[InstallDelete]
Type: files; Name: "{app}\customer"
#endif

[Code]
// Say plainly what is missing, instead of failing silently at first start.
function InitializeSetup(): Boolean;
var
  Code: Integer;
begin
  Result := True;
  if not (Exec('cmd.exe', '/c where py || where python', '', SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0)) then
    MsgBox('NOVA needs Python 3.9 or newer, from python.org. Install it before starting NOVA.', mbInformation, MB_OK);
end;

[Icons]
Name: "{group}\NOVA"; Filename: "{app}\run.cmd"; WorkingDir: "{app}"
Name: "{group}\Uninstall NOVA"; Filename: "{uninstallexe}"

[Run]
Filename: "{app}\run.cmd"; Description: "Start NOVA"; Flags: postinstall nowait skipifsilent
