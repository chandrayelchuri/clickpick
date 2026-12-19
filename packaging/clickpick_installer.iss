; Inno Setup script - builds ClickPick-Windows-Setup.exe from the PyInstaller folder dist\ClickPick
#define AppVersion GetEnv("CLICKPICK_VERSION")
[Setup]
AppId={{3B1E7D52-9A4C-4F1B-8D2E-6C7A1F0B9E44}
AppName=ClickPick
AppVersion={#AppVersion}
AppPublisher=ClickPick
DefaultDirName={autopf}\ClickPick
DefaultGroupName=ClickPick
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist
OutputBaseFilename=ClickPick-Windows-Setup
SetupIconFile=clickpick.ico
UninstallDisplayIcon={app}\ClickPick.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\ClickPick\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\ClickPick"; Filename: "{app}\ClickPick.exe"
Name: "{autodesktop}\ClickPick"; Filename: "{app}\ClickPick.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\ClickPick.exe"; Description: "Open ClickPick now"; Flags: nowait postinstall skipifsilent shellexec
