; FieldGuardian Desktop (ONNX-Lite) Inno Setup 6 Installer Script
; Run after `powershell -ExecutionPolicy Bypass -File scripts\build_desktop_lite.ps1`

#define MyAppName "农田卫士 · 智慧植保桌面端"
#define MyAppVersion "4.0.0"
#define MyAppPublisher "FieldGuardian 404 Squad"
#define MyAppExeName "FieldGuardian.exe"

[Setup]
AppId={{8D6B4F3E-404A-4B9E-8F22-6D418C3A7E11}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\FieldGuardian
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
OutputDir=..\dist\installer
OutputBaseFilename=FieldGuardian-Desktop-Setup-{#MyAppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务:"

[Files]
Source: "..\dist\FieldGuardian\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Parameters: ""; WorkingDir: "{app}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon; WorkingDir: "{app}"

[Registry]
; Set user-writable local data directory (%LOCALAPPDATA%\FieldGuardian) to avoid Program Files permission errors
Root: HKCU; Subkey: "Environment"; ValueType: expandsz; ValueName: "FARMGUARD_DATA_DIR"; ValueData: "{localappdata}\FieldGuardian\data"; Flags: preservestringtype uninsdeletevalue

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "安装完成后立即启动 {#MyAppName}"; Flags: nowait postinstall skipifsilent
