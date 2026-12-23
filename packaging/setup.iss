; Установщик Inno Setup. Номер сборки передаётся ключом /DBuild=N
#ifndef Build
  #define Build "0"
#endif

[Setup]
AppId={{6B0F6C57-3D0B-4E0B-9C55-0E7C0B7D51A4}
AppName=Реестр договоров
AppVersion=1.0.{#Build}
AppVerName=Реестр договоров, сборка {#Build}
AppPublisher=analise-dogovorov
VersionInfoVersion=1.0.{#Build}.0
DefaultDirName={autopf}\ReestrDogovorov
DefaultGroupName=Реестр договоров
DisableProgramGroupPage=yes
; Без прав администратора: ставится в профиль пользователя
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=setup
SetupIconFile=app.ico
UninstallDisplayIcon={app}\ReestrDogovorov.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"

[InstallDelete]
; Файлы прежней сборки не должны смешиваться с новой
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\ReestrDogovorov\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{group}\Реестр договоров"; Filename: "{app}\ReestrDogovorov.exe"
Name: "{autodesktop}\Реестр договоров"; Filename: "{app}\ReestrDogovorov.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\ReestrDogovorov.exe"; Description: "{cm:LaunchProgram,Реестр договоров}"; Flags: nowait postinstall skipifsilent
