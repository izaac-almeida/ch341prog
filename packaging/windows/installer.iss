; SPDX-License-Identifier: GPL-2.0-or-later
; Script do Inno Setup 6 para o instalador Windows x64 do ch341prog.
;
; Compilação (a partir da raiz do projeto):
;   "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" packaging\windows\installer.iss
;
; Sobrescrever versão opcionalmente:
;   ISCC.exe /DAppVersion=0.2.0 packaging\windows\installer.iss

#ifndef AppVersion
  #define AppVersion "0.2.0"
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

[Tasks]
Name: "desktopicon"; Description: "Criar atalho na Área de Trabalho (GUI)"; GroupDescription: "Atalhos adicionais:"; Flags: unchecked
Name: "addtopath"; Description: "Adicionar pasta de instalação ao PATH (permite usar 'ch341prog' no terminal)"; GroupDescription: "Integração com o sistema:"

[Files]
Source: "{#DistDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppGuiExe}"; WorkingDir: "{app}"; Comment: "Programador CH341A (Interface Gráfica)"
Name: "{group}\Instalar driver USB (Zadig)"; Filename: "{app}\driver\zadig.exe"; WorkingDir: "{app}\driver"; Comment: "Instala o driver WinUSB no CH341A (USB ID 1A86:5512)"
Name: "{group}\Desinstalar {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppGuiExe}"; WorkingDir: "{app}"; Tasks: desktopicon; Comment: "Programador CH341A (Interface Gráfica)"

[Run]
Filename: "{app}\driver\zadig.exe"; WorkingDir: "{app}\driver"; Description: "Instalar o driver WinUSB do CH341A agora (abre o Zadig)"; Flags: postinstall shellexec nowait skipifsilent unchecked
Filename: "{app}\{#AppGuiExe}"; Description: "Abrir o ch341prog agora"; Flags: nowait postinstall skipifsilent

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
    'ATENÇÃO: Driver USB necessário para o CH341A no Windows' + #13#10 +
    '======================================================' + #13#10 + #13#10 +
    'Tanto o motor nativo (libusb-1.0) quanto o flashrom.exe exigem o driver ' +
    'WinUSB no dispositivo CH341A em modo programador (USB ID 1A86:5512).' + #13#10 + #13#10 +
    'O driver oficial CH341PAR da WCH (usado pelo NeoProgrammer / ASProgrammer) ' +
    'NÃO funciona com a libusb.' + #13#10 + #13#10 +
    'Como instalar o driver WinUSB com o Zadig:' + #13#10 +
    '  1. Conecte o CH341A com o jumper em modo programador (pinos 1-2).' + #13#10 +
    '  2. Abra o Zadig (já incluído): menu Iniciar -> ch341prog -> "Instalar driver USB (Zadig)",' + #13#10 +
    '     ou marque a opção na última tela deste instalador. Ele pede permissão de Administrador.' + #13#10 +
    '  3. A lista já mostra todos os dispositivos (Options -> List All Devices vem marcado).' + #13#10 +
    '  4. Selecione "USB-EPP/I2C... CH341A" (confira USB ID: 1A86 5512).' + #13#10 +
    '  5. Escolha o driver alvo "WinUSB" e clique em "Install Driver" / "Replace Driver".' + #13#10 + #13#10 +
    'Precisa voltar depois para o driver da WCH (NeoProgrammer)?' + #13#10 +
    '  Abra o Gerenciador de Dispositivos -> botão direito no CH341A -> ' +
    'Atualizar driver -> Procurar drivers no meu computador -> Permitir que eu ' +
    'escolha em uma lista de drivers disponíveis -> selecione o driver da WCH ' +
    '(ou reinstale o pacote CH341PAR.EXE).';

  DriverInfoPage := CreateOutputMsgMemoPage(
    wpInstalling,
    'Configuração do Driver USB (CH341A)',
    'Leia antes de conectar e usar o programador no Windows.',
    'O ch341prog foi instalado. Para detectar o CH341A no Windows, configure o driver WinUSB:',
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
