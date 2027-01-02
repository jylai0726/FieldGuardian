; FieldGuardian Desktop (ONNX-Lite) Inno Setup 6 Installer Script
; Run after `powershell -ExecutionPolicy Bypass -File scripts\build_desktop_lite.ps1`

#define MyAppName "基于YOLO的农田卫士影像自动分析系统"
#ifndef MyAppVersion
  #define MyAppVersion "4.10.0"
#endif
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
SetupIconFile=..\build\fieldguardian.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
OutputDir=..\dist\installer
OutputBaseFilename=FieldGuardian-Desktop-Setup-{#MyAppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut (创建桌面快捷方式)"; GroupDescription: "Additional tasks:"

[Files]
Source: "..\dist\FieldGuardian\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon; WorkingDir: "{app}"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent
