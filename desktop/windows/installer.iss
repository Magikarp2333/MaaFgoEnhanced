; The Inno bootstrap is shared. Only install payloads built for this OS.
#define AppExe "console\build\workshop-release\maafgo_enhanced.exe"

[Setup]
AppId=MaaFgoEnhanced.Console.{#Arch}
AppName=MaaFgo Enhanced
AppVersion={#Version}
VersionInfoVersion={#Version}.0
AppVerName=MaaFgo Enhanced {#Version} ({#Arch})
DefaultDirName={localappdata}\Programs\MaaFgoEnhanced
PrivilegesRequired=lowest
SetupMutex=MaaFgoEnhanced.Console.Setup
; The updater first extracts to an empty sibling. Do not redirect the live
; shortcuts or register that temporary copy as the installed application.
Uninstallable=not IsUpdateStage
CreateUninstallRegKey=not IsUpdateStage
CloseApplications=no
RestartApplications=no
DisableProgramGroupPage=yes
SetupIconFile=..\..\console\windows\runner\resources\app_icon.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
#if Arch == "arm64"
ArchitecturesAllowed=arm64
ArchitecturesInstallIn64BitMode=arm64
MinVersion=10.0.22000
#elif Arch == "x64"
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
MinVersion=10.0
#else
  #error Unsupported Windows architecture
#endif

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#SourceRoot}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\MaaFgo Enhanced"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Check: not IsUpdateStage
Name: "{userdesktop}\MaaFgo Enhanced"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Tasks: desktopicon; Check: not IsUpdateStage

[Run]
Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,MaaFgo Enhanced}"; Flags: postinstall nowait skipifsilent; Check: not IsUpdateStage

[Code]
function IsUpdateStage: Boolean;
begin
  Result := ExpandConstant('{param:MaaFgoStage|0}') = '1';
end;
