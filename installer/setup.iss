#ifndef AppVersion
  #define AppVersion "2.0.0"
#endif
#ifndef Payload
  #define Payload "..\payload"
#endif
#define Product "ЧатЛовец"
#define Key "ChatLovec"
[Setup]
AppId=44hemuz4.ChatLovec
AppName={#Product}
AppVersion={#AppVersion}
AppPublisher=4hemuz4
AppPublisherURL=https://github.com/44hemuz4/Chatlovec
AppSupportURL=https://github.com/44hemuz4/Chatlovec/issues
AppUpdatesURL=https://github.com/44hemuz4/Chatlovec/releases
DefaultDirName={localappdata}\Programs\ChatLovec-Go
DefaultGroupName={#Product}
DisableProgramGroupPage=yes
UsePreviousAppDir=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir=..\out
OutputBaseFilename=ChatLovec_v{#AppVersion}_Setup_x64
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ShowLanguageDialog=yes
LanguageDetectionMethod=none
CloseApplications=yes
RestartApplications=no
UninstallDisplayIcon={app}\ChatLovec-Go.exe
UninstallDisplayName={#Product}
SetupIconFile={#Payload}\assets\chatlovec.ico
[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
russian.DesktopIcon=Создать ярлык на рабочем столе
english.DesktopIcon=Create a desktop shortcut
russian.Launch=Запустить %1
english.Launch=Launch %1
russian.KeepData=При обновлении выберите папку предыдущей установки. Настройки, модели, историю и личные файлы установщик не удаляет.
english.KeepData=When upgrading, select your previous installation directory. Setup does not delete settings, models, history or personal files.
russian.VoteSetup=Скопировать адрес дока StreamVote в буфер обмена
english.VoteSetup=Copy the StreamVote dock URL to the clipboard
russian.VoteHelp=В OBS откройте Доки — Пользовательские доки браузера и вставьте URL. Добавьте overlay.html источником Браузер (локальный файл, 900×700).
english.VoteHelp=In OBS open Docks — Custom Browser Docks and paste the URL. Add overlay.html as a local Browser Source (900×700).

[Tasks]
Name: "desktopicon"; Description: "{cm:DesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#Payload}\ChatLovec-Go.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Payload}\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Payload}\assets\*"; DestDir: "{app}\assets"; Flags: onlyifdoesntexist uninsneveruninstall recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#Product}"; Filename: "{app}\ChatLovec-Go.exe"; WorkingDir: "{app}"; IconFilename: "{app}\ChatLovec-Go.exe"
Name: "{autodesktop}\{#Product}"; Filename: "{app}\ChatLovec-Go.exe"; WorkingDir: "{app}"; IconFilename: "{app}\ChatLovec-Go.exe"; Tasks: desktopicon
Name: "{group}\{cm:UninstallProgram,{#Product}}"; Filename: "{uninstallexe}"

[Run]
Filename: "{app}\ChatLovec-Go.exe"; Description: "{cm:Launch,{#Product}}"; WorkingDir: "{app}"; Flags: postinstall skipifsilent nowait

