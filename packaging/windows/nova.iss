; NOVA for Windows: installer configuration for Inno Setup 6 (https://jrsoftware.org).
; NOT BUILT OR TESTED. Check Inno Setup's licence terms before using it.
;
; On a Windows computer, from the NOVA folder:
;   iscc packaging\windows\nova.iss
; The user needs Python 3.9+ and Ollama. Data goes to %LOCALAPPDATA%\NOVA\data, apart from
; the program, and uninstalling leaves it there.

#define Version "0.27.0"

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
OutputBaseFilename=NOVA-{#Version}-windows-setup
Compression=lzma2

[Files]
Source: "..\..\nova\*"; DestDir: "{app}\nova"; Flags: recursesubdirs; Excludes: "__pycache__,*.pyc"
Source: "..\..\run.cmd"; DestDir: "{app}"
Source: "..\..\docs\INSTALL.md"; DestDir: "{app}"
Source: "..\..\docs\PLATFORMS.md"; DestDir: "{app}"

[Icons]
Name: "{group}\NOVA"; Filename: "{app}\run.cmd"; WorkingDir: "{app}"
Name: "{group}\Uninstall NOVA"; Filename: "{uninstallexe}"

[Run]
Filename: "{app}\run.cmd"; Description: "Start NOVA"; Flags: postinstall nowait skipifsilent
