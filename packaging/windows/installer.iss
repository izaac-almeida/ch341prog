; SPDX-License-Identifier: GPL-2.0-or-later
; Script do Inno Setup 6 para o instalador Windows x64 do ch341prog.
;
; Compilação (a partir da raiz do projeto):
;   "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" packaging\windows\installer.iss
;
; Sobrescrever versão opcionalmente:
;   ISCC.exe /DAppVersion=0.2.0 packaging\windows\installer.iss

#ifndef AppVersion
  #define AppVersion "0.3.0"
#endif

#ifndef DistDir
  #define DistDir "..\..\dist\ch341prog"
#endif

#ifndef OutDir
  #define OutDir "..\..\dist"
#endif

#define AppName "CH341 PROGRAMMER"
#define AppGuiExe "ch341prog-gui.exe"
#define AppCliExe "ch341prog.exe"

[Setup]
AppId={{8F3D4B21-6C9E-4A72-9D1B-5E0A2C4F8310}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=CH341 PROGRAMMER
; pasta mantém o nome técnico: PATH, hw-test.ps1 e atualizações dependem dela
DefaultDirName={autopf}\ch341prog
DefaultGroupName={#AppName}
DisableProgramGroupPage=auto
OutputDir={#OutDir}
OutputBaseFilename=ch341prog-{#AppVersion}-setup-x64
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
#if VER >= 0x06030000
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
#else
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
#endif
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog
ChangesEnvironment=yes
SetupIconFile=..\icons\ch341prog.ico
UninstallDisplayIcon={app}\{#AppGuiExe}

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
brazilianportuguese.TaskDesktopIcon=Criar atalho na Área de Trabalho (GUI)
english.TaskDesktopIcon=Create a desktop shortcut (GUI)

brazilianportuguese.GroupAdditionalIcons=Atalhos adicionais:
english.GroupAdditionalIcons=Additional shortcuts:

brazilianportuguese.TaskAddToPath=Adicionar pasta de instalação ao PATH (permite usar 'ch341prog' no terminal)
english.TaskAddToPath=Add installation folder to PATH (allows running 'ch341prog' in the terminal)

brazilianportuguese.GroupSystemIntegration=Integração com o sistema:
english.GroupSystemIntegration=System integration:

brazilianportuguese.IconGuiComment=Programador CH341A (Interface Gráfica)
english.IconGuiComment=CH341A Programmer (Graphical Interface)

brazilianportuguese.IconZadigName=Instalar driver USB (Zadig)
english.IconZadigName=Install USB driver (Zadig)

brazilianportuguese.IconZadigComment=Instala o driver WinUSB no CH341A (USB ID 1A86:5512)
english.IconZadigComment=Installs the WinUSB driver on CH341A (USB ID 1A86:5512)

brazilianportuguese.IconUninstallName=Desinstalar {#AppName}
english.IconUninstallName=Uninstall {#AppName}

brazilianportuguese.RunInstallDriver=Instalar o driver WinUSB do CH341A agora (abre o Zadig)
english.RunInstallDriver=Install the CH341A WinUSB driver now (opens Zadig)

brazilianportuguese.RunLaunchApp=Abrir o {#AppName} agora
english.RunLaunchApp=Launch {#AppName} now

brazilianportuguese.DriverPageCaption=Configuração do Driver USB (CH341A)
english.DriverPageCaption=USB Driver Setup (CH341A)

brazilianportuguese.DriverPageDescription=Leia antes de conectar e usar o programador no Windows.
english.DriverPageDescription=Read before connecting and using the programmer on Windows.

brazilianportuguese.DriverPageSubCaption=O {#AppName} foi instalado. Para detectar o CH341A no Windows, configure o driver WinUSB:
english.DriverPageSubCaption={#AppName} has been installed. To detect the CH341A on Windows, configure the WinUSB driver:

brazilianportuguese.DriverMsgTitle=ATENÇÃO: Driver USB necessário para o CH341A no Windows
english.DriverMsgTitle=WARNING: USB driver required for CH341A on Windows

brazilianportuguese.DriverMsgIntro=Tanto o motor nativo (libusb-1.0) quanto o flashrom.exe exigem o driver WinUSB no dispositivo CH341A em modo programador (USB ID 1A86:5512).
english.DriverMsgIntro=Both the native engine (libusb-1.0) and flashrom.exe require the WinUSB driver on the CH341A device in programmer mode (USB ID 1A86:5512).

brazilianportuguese.DriverMsgWchNote=O driver oficial CH341PAR da WCH (usado pelo NeoProgrammer / ASProgrammer) NÃO funciona com a libusb.
english.DriverMsgWchNote=The official WCH CH341PAR driver (used by NeoProgrammer / ASProgrammer) does NOT work with libusb.

brazilianportuguese.DriverMsgStepsHeader=Como instalar o driver WinUSB com o Zadig:
english.DriverMsgStepsHeader=How to install the WinUSB driver with Zadig:

brazilianportuguese.DriverMsgStep1=1. Conecte o CH341A com o jumper em modo programador (pinos 1-2).
english.DriverMsgStep1=1. Connect the CH341A with the jumper in programmer mode (pins 1-2).

brazilianportuguese.DriverMsgStep2a=2. Abra o Zadig (já incluído): menu Iniciar -> {#AppName} -> "Instalar driver USB (Zadig)",
english.DriverMsgStep2a=2. Open Zadig (already included): Start Menu -> {#AppName} -> "Install USB driver (Zadig)",

brazilianportuguese.DriverMsgStep2b=ou marque a opção na última tela deste instalador. Ele pede permissão de Administrador.
english.DriverMsgStep2b=or check the option on the last screen of this installer. It asks for Administrator permission.

brazilianportuguese.DriverMsgStep3=3. A lista já mostra todos os dispositivos (Options -> List All Devices vem marcado).
english.DriverMsgStep3=3. The list already shows all devices (Options -> List All Devices is pre-selected).

brazilianportuguese.DriverMsgStep4=4. Selecione o dispositivo cujo USB ID é 1A86 5512.
english.DriverMsgStep4=4. Select the device whose USB ID is 1A86 5512.

brazilianportuguese.DriverMsgStep5=5. Escolha o driver alvo "WinUSB" e clique em "Install Driver" / "Replace Driver".
english.DriverMsgStep5=5. Choose the target driver "WinUSB" and click "Install Driver" / "Replace Driver".

brazilianportuguese.DriverMsgRevertHeader=Precisa voltar depois para o driver da WCH (NeoProgrammer)?
english.DriverMsgRevertHeader=Need to switch back to the WCH driver (NeoProgrammer) later?

brazilianportuguese.DriverMsgRevertBody=Abra o Gerenciador de Dispositivos -> botão direito no CH341A -> Atualizar driver -> Procurar drivers no meu computador -> Permitir que eu escolha em uma lista de drivers disponíveis -> selecione o driver da WCH (ou reinstale o pacote CH341PAR.EXE).
english.DriverMsgRevertBody=Open Device Manager -> right-click CH341A -> Update driver -> Browse my computer for drivers -> Let me pick from a list of available drivers on my computer -> select the WCH driver (or reinstall the CH341PAR.EXE package).

[Tasks]
Name: "desktopicon"; Description: "{cm:TaskDesktopIcon}"; GroupDescription: "{cm:GroupAdditionalIcons}"; Flags: unchecked
Name: "addtopath"; Description: "{cm:TaskAddToPath}"; GroupDescription: "{cm:GroupSystemIntegration}"

[Files]
Source: "{#DistDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppGuiExe}"; WorkingDir: "{app}"; Comment: "{cm:IconGuiComment}"
Name: "{group}\{cm:IconZadigName}"; Filename: "{app}\driver\zadig.exe"; WorkingDir: "{app}\driver"; Comment: "{cm:IconZadigComment}"
Name: "{group}\{cm:IconUninstallName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppGuiExe}"; WorkingDir: "{app}"; Tasks: desktopicon; Comment: "{cm:IconGuiComment}"

[Run]
Filename: "{app}\driver\zadig.exe"; WorkingDir: "{app}\driver"; Description: "{cm:RunInstallDriver}"; Flags: postinstall shellexec nowait skipifsilent unchecked
Filename: "{app}\{#AppGuiExe}"; Description: "{cm:RunLaunchApp}"; Flags: nowait postinstall skipifsilent

[Code]
var
  DriverInfoPage: TOutputMsgMemoWizardPage;

function GetEnvKeyAndRoot(var RootKey: Integer; var SubKey: String): Boolean;
begin
  if IsAdminInstallMode then
  begin
    RootKey := HKEY_LOCAL_MACHINE;
    SubKey := 'SYSTEM\CurrentControlSet\Control\Session Manager\Environment';
  end
  else
  begin
    RootKey := HKEY_CURRENT_USER;
    SubKey := 'Environment';
  end;
  Result := True;
end;

function PathContainsDir(const PathValue, Dir: String): Boolean;
var
  NormPath, NormDir: String;
begin
  NormPath := ';' + Lowercase(PathValue) + ';';
  NormDir := ';' + Lowercase(RemoveBackslashUnlessRoot(Dir)) + ';';
  Result := (Pos(NormDir, NormPath) > 0) or
            (Pos(';' + Lowercase(AddBackslash(Dir)) + ';', NormPath) > 0);
end;

procedure AddDirToPath(const Dir: String);
var
  RootKey: Integer;
  SubKey, CurrentPath, NewPath: String;
begin
  GetEnvKeyAndRoot(RootKey, SubKey);
  if not RegQueryStringValue(RootKey, SubKey, 'Path', CurrentPath) then
    CurrentPath := '';

  if PathContainsDir(CurrentPath, Dir) then
    Exit;

  if (CurrentPath <> '') and (CurrentPath[Length(CurrentPath)] <> ';') then
    NewPath := CurrentPath + ';' + Dir
  else
    NewPath := CurrentPath + Dir;

  RegWriteExpandStringValue(RootKey, SubKey, 'Path', NewPath);
end;

procedure RemoveDirFromPath(const Dir: String);
var
  RootKey, P: Integer;
  SubKey, CurrentPath, Entry, ResultPath, TargetNoSlash, TargetWithSlash: String;
begin
  GetEnvKeyAndRoot(RootKey, SubKey);
  if not RegQueryStringValue(RootKey, SubKey, 'Path', CurrentPath) then
    Exit;

  TargetNoSlash := Lowercase(RemoveBackslashUnlessRoot(Dir));
  TargetWithSlash := Lowercase(AddBackslash(Dir));
  ResultPath := '';

  while CurrentPath <> '' do
  begin
    P := Pos(';', CurrentPath);
    if P > 0 then
    begin
      Entry := Copy(CurrentPath, 1, P - 1);
      Delete(CurrentPath, 1, P);
    end
    else
    begin
      Entry := CurrentPath;
      CurrentPath := '';
    end;

    if (Lowercase(Entry) <> TargetNoSlash) and (Lowercase(Entry) <> TargetWithSlash) then
    begin
      if Entry <> '' then
      begin
        if ResultPath <> '' then
          ResultPath := ResultPath + ';' + Entry
        else
          ResultPath := Entry;
      end;
    end;
  end;

  RegWriteExpandStringValue(RootKey, SubKey, 'Path', ResultPath);
end;

procedure InitializeWizard;
var
  DriverMsg: String;
begin
  DriverMsg :=
    CustomMessage('DriverMsgTitle') + #13#10 +
    '======================================================' + #13#10 + #13#10 +
    CustomMessage('DriverMsgIntro') + #13#10 + #13#10 +
    CustomMessage('DriverMsgWchNote') + #13#10 + #13#10 +
    CustomMessage('DriverMsgStepsHeader') + #13#10 +
    '  ' + CustomMessage('DriverMsgStep1') + #13#10 +
    '  ' + CustomMessage('DriverMsgStep2a') + #13#10 +
    '     ' + CustomMessage('DriverMsgStep2b') + #13#10 +
    '  ' + CustomMessage('DriverMsgStep3') + #13#10 +
    '  ' + CustomMessage('DriverMsgStep4') + #13#10 +
    '  ' + CustomMessage('DriverMsgStep5') + #13#10 + #13#10 +
    CustomMessage('DriverMsgRevertHeader') + #13#10 +
    '  ' + CustomMessage('DriverMsgRevertBody');

  DriverInfoPage := CreateOutputMsgMemoPage(
    wpInstalling,
    CustomMessage('DriverPageCaption'),
    CustomMessage('DriverPageDescription'),
    CustomMessage('DriverPageSubCaption'),
    DriverMsg
  );
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and WizardIsTaskSelected('addtopath') then
    AddDirToPath(ExpandConstant('{app}'));
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    RemoveDirFromPath(ExpandConstant('{app}'));
end;
