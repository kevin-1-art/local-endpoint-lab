#define MyAppName "Endpoint Lab"
#define MyAppVersion "1.0.0"
#define MyAppExeName "EndpointLab.exe"

[Setup]
AppName={#MyAppName}
AppVersion={#MyAppVersion}
DefaultDirName={autopf}\EndpointLab
DefaultGroupName=Endpoint Lab
PrivilegesRequired=lowest
OutputDir=installer
OutputBaseFilename=EndpointLab-Setup
Compression=lzma
SolidCompression=yes
SetupIconFile=

[Files]
Source: "dist\EndpointLab.exe"; DestDir: "{app}"; DestName: "EndpointLab.exe"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Endpoint Lab"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{userdesktop}\Endpoint Lab"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
