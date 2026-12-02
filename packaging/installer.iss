; Установщик PO Translator (Inno Setup 6/7). Собирается из build.bat:
;   ISCC /DAppVersion=1.2.3 packaging\installer.iss
; Ставится в профиль пользователя — права администратора не нужны, поэтому
; автообновление проходит тихо, без окна UAC. Данные программы лежат отдельно
; (%LOCALAPPDATA%\PO Translator\data) и при обновлении/удалении не трогаются.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "PO Translator"
#define AppExe "PO Translator.exe"

[Setup]
AppId={{7C1E4B2A-5D3F-4A8E-9B61-2F0C8D4E7A13}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=MarlenGO
AppPublisherURL=https://github.com/MarlenGO/po-translator
AppUpdatesURL=https://github.com/MarlenGO/po-translator/releases
VersionInfoVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=PO-Translator-Setup-{#AppVersion}
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
RestartApplications=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Ярлык на рабочем столе"; GroupDescription: "Ярлыки:"

[Files]
; старые файлы программы удаляются перед копированием новых (данные лежат в другой папке)
Source: "..\dist\PO Translator\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\Удалить {#AppName}"; Filename: "{uninstallexe}"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
; и после обычной установки (галочка), и после тихого автообновления — запустить программу
Filename: "{app}\{#AppExe}"; Description: "Запустить {#AppName}"; Flags: nowait postinstall

[UninstallRun]
Filename: "{cmd}"; Parameters: "/C taskkill /F /IM ""{#AppExe}"""; Flags: runhidden; RunOnceId: "KillApp"
