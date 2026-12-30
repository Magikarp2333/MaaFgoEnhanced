; The Inno bootstrap is shared. Only install payloads built for this OS.
#define AppExe "console\build\workshop-release\maafgo_enhanced.exe"

[Setup]
AppId=MaaFgoEnhanced.Console.{#Arch}
AppName=MaaFgo Enhanced
AppVersion={#Version}
AppVerName=MaaFgo Enhanced {#Version} ({#Arch})
DefaultDirName={localappdata}\Programs\MaaFgoEnhanced
PrivilegesRequired=lowest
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
Name: "{userprograms}\MaaFgo Enhanced"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"
Name: "{userdesktop}\MaaFgo Enhanced"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,MaaFgo Enhanced}"; Flags: postinstall nowait skipifsilent
