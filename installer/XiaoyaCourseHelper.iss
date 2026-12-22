; Inno Setup 6 script for XiaoyaCourseHelper (Windows x64)
; Wraps PyInstaller --onedir output into a single standard Setup installer.
; Upgrades overwrite program files cleanly without touching %LOCALAPPDATA%\XiaoyaCourseHelper\data.

#ifndef MyAppVersion
  #define MyAppVersion "0.9.1"
#endif

#ifndef SourceDir
  #define SourceDir "..\dist\XiaoyaCourseHelper"
#endif

#ifndef OutputDir
  #define OutputDir "..\release"
#endif

#define MyAppName "XyaFlow 学习工作台"
#define MyAppExeName "XiaoyaCourseHelper.exe"

[Setup]
AppId={{8C7E2E2B-5F96-4F18-9F83-94D81F9D7A2E}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} v{#MyAppVersion}
AppPublisher=XyaFlow
DefaultDirName={localappdata}\Programs\XiaoyaCourseHelper
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename=XiaoyaCourseHelper-Setup-v{#MyAppVersion}
SetupIconFile=..\assets\app.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式（推荐）"; GroupDescription: "快捷方式："

[Files]
; Copy the entire PyInstaller onedir release while strictly excluding any accidental local data.
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "data\*,*.dpapi,*.lic,login.dat,deepseek.dat,private-key*"

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\assets\app.ico"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\assets\app.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "立即启动 {#MyAppName}"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurStepChanged(CurStep: TSetupStep);
begin
  // User data lives in %LOCALAPPDATA%\XiaoyaCourseHelper\data (separate from {app}),
  // so upgrading never overwrites authorization.lic, DPAPI credentials, or queues.
end;
