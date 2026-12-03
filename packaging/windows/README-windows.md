# CH341 PROGRAMMER no Windows 10/11 (x64)

Este documento descreve a arquitetura de empacotamento para Windows x64, como compilar os executáveis (`ch341prog-gui.exe` e `ch341prog.exe`) e o instalador, e **como configurar o driver USB (WinUSB)** para o programador CH341A funcionar no Windows.

---

## 1. Arquitetura do Bundle Windows

O empacotamento gera **um único diretório `onedir` compartilhado** (`dist/ch341prog/`) contendo tanto a interface gráfica GTK4 (`ch341prog-gui.exe`, sem console) quanto a linha de comando (`ch341prog.exe`, com console), compartilhando o mesmo runtime Python, DLLs GTK4, banco de chips e binários USB:

```text
dist/ch341prog/  (raiz do bundle == sys._MEIPASS)
├── ch341prog-gui.exe         [GUI GTK4 / PyGObject - windowed, sem console]
├── ch341prog.exe             [CLI - console, sem inicializar GTK/GI]
├── libusb-1.0.dll            [carregada via ctypes pelo ch341prog/usb.py]
├── flashrom.exe              [motor SPI NOR opcional, libusb estática]
├── ch341prog/
│   └── data/
│       ├── flashrom_spi.json [banco de chips SPI NOR]
│       └── neo_import.xml    [opcional: só com CH341PROG_INCLUDE_NEO=1, ver README]
├── gi_typelibs/              [Gtk-4.0, Gdk-4.0, Gsk-4.0, Graphene, Pango, ...]
├── lib/gdk-pixbuf-2.0/       [loaders gdk-pixbuf + loaders.cache (SVG/PNG)]
├── share/
│   ├── glib-2.0/schemas/     [gschemas.compiled]
│   └── icons/                [hicolor + Adwaita symbolic mínimo]
└── *.dll / *.pyd             [Python UCRT64 + GTK4/GLib/Cairo/Pango/HarfBuzz]

Fluxo em tempo de execução no Windows:

  ch341prog-gui.exe / ch341prog.exe
       │
       ├── Motor nativo (SPI / I2C / Microwire) ──► ctypes ──► libusb-1.0.dll ──┐
       │                                                                        ├──► Driver WinUSB ──► CH341A (1A86:5512)
       └── Motor flashrom (SPI NOR) ──────────────► subprocess ► flashrom.exe ──┘
```

### Por que não é possível fazer cross-compile a partir do Linux?

A compilação cruzada Linux -> Windows **não é suportada** para a GUI. O PyGObject e o GTK4 dependem de introspecção GObject (`GI` / `.typelib`), loaders `gdk-pixbuf`, schemas GLib, DLLs MinGW UCRT64 e do bootloader Windows do PyInstaller — tudo isso precisa ser analisado e coletado dentro de um Python nativo do Windows.

Por isso, os caminhos suportados são:
1. **Localmente no Windows** usando **MSYS2 (UCRT64)**;
2. **Automatizado na nuvem** via **GitHub Actions** (`windows-latest`); ou
3. **VM Windows local (VMware/VirtualBox)** via **SSH** (`tools/vm-build.sh`).

---

## 2. Pré-requisitos de binários vendorizados

Antes de compilar, garanta que os binários x64 abaixo existam em `packaging/windows/vendor/`:

- `packaging/windows/vendor/libusb-1.0.dll` (Windows x64, compilada com MinGW)
- `packaging/windows/vendor/flashrom.exe` (Windows x64, v1.8.0 com libusb estática)

---

## 3. Como compilar

### Opção A — Build local no Windows (MSYS2 UCRT64)

1. Instale o [MSYS2](https://www.msys2.org/) no Windows 10/11 x64.
2. Abra o terminal **MSYS2 UCRT64** (não use o terminal MSYS nem MINGW64).
3. Atualize o MSYS2 (na primeira vez, feche e reabra o terminal se o `pacman` pedir):
   ```bash
   pacman -Syu --noconfirm
   ```
4. Navegue até o diretório do repositório e rode o script de build:
   ```bash
   cd /c/caminho/para/ch341prog
   bash packaging/windows/build-msys2.sh
   ```
   O script instala automaticamente via `pacman` o Python, PyGObject, GTK4, `librsvg`, ícones `Adwaita`/`hicolor` e o PyInstaller, e gera o bundle em `dist/ch341prog/`.
   > Dica: em rebuilds subsequentes, você pode pular a checagem do `pacman` com `SKIP_PACMAN=1 bash packaging/windows/build-msys2.sh`.

5. Teste rapidamente (não precisa de hardware conectado):
   ```bash
   python -m unittest discover -s tests -v
   ./dist/ch341prog/ch341prog.exe -L | head -n 20
   ./dist/ch341prog/ch341prog-gui.exe
   ```

6. **(Opcional) Gerar o instalador `.exe` com Inno Setup 6:**
   - Instale o [Inno Setup 6](https://jrsoftware.org/isinfo.php).
   - No PowerShell ou Prompt de Comando, a partir da raiz do projeto:
     ```powershell
     "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" packaging\windows\installer.iss
     ```
   - O instalador será gerado em `dist\ch341prog-0.3.0-setup-x64.exe` (você pode sobrescrever a versão com `/DAppVersion=X.Y.Z`).

### Opção B — Build automático no GitHub Actions

O workflow já está ativo em `.github/workflows/windows.yml`.

1. Crie o repositório no GitHub e faça push do branch `main`.
2. Cada push/PR dispara o build (ou dispare manualmente na aba **Actions > Build Windows x64 > Run workflow**).
3. O runner `windows-latest` configura o MSYS2 UCRT64, executa os testes unitários, compila o bundle com `build-msys2.sh`, testa `ch341prog.exe -L`, gera o instalador Inno Setup e publica como artifacts:
   - `ch341prog-windows-x64-zip` (`ch341prog-windows-x64.zip`, versão portátil)
   - `ch341prog-windows-x64-installer` (`ch341prog-*-setup-x64.exe`, instalador)

### Opção C — VM Windows local (VMware/VirtualBox) via SSH

Para compilar localmente a partir do Linux usando uma VM Windows 10/11 (VMware/VirtualBox) com rede acessível via SSH:

1. **Pré-requisito na VM (PowerShell como Administrador, uma única vez):**
   - Instale o OpenSSH Server. Em builds Insider, o `Add-WindowsCapability` para `OpenSSH.Server` pode falhar; nesse caso, use `winget install --id Microsoft.OpenSSH.Preview -e`.
   - Autorize a chave pública em `C:\ProgramData\ssh\administrators_authorized_keys` (com `icacls /inheritance:r` concedendo `Administrators:F` e `SYSTEM:F`).
   - Defina o `DefaultShell` do `sshd` como `powershell.exe` em `HKLM:\SOFTWARE\OpenSSH`.
   - Crie a regra de firewall para TCP 22 com `-Profile Any`.

   Exemplo completo no PowerShell (como Administrador):
   ```powershell
   # 1) Instalar OpenSSH Server (em builds Insider, prefira winget se Add-WindowsCapability falhar)
   # Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0
   winget install --id Microsoft.OpenSSH.Preview -e

   Start-Service sshd
   Set-Service -Name sshd -StartupType Automatic

   # 2) Autorizar chave pública para administradores
   "<SUA_CHAVE_PUBLICA>" | Set-Content -Encoding ascii C:\ProgramData\ssh\administrators_authorized_keys
   icacls C:\ProgramData\ssh\administrators_authorized_keys /inheritance:r /grant "Administrators:F" /grant "SYSTEM:F"

   # 3) Definir PowerShell como shell padrão do sshd
   New-Item -Path HKLM:\SOFTWARE\OpenSSH -Force | Out-Null
   New-ItemProperty -Path HKLM:\SOFTWARE\OpenSSH -Name DefaultShell -Value "C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe" -PropertyType String -Force | Out-Null

   # 4) Liberar porta 22 no firewall em qualquer perfil de rede
   New-NetFirewallRule -Name "OpenSSH-Server-In-TCP" -DisplayName "OpenSSH Server (sshd)" -Enabled True -Direction Inbound -Protocol TCP -Action Allow -LocalPort 22 -Profile Any
   ```

2. **No Linux:**
   - Gere um par de chaves SSH (se ainda não tiver):
     ```bash
     ssh-keygen -t ed25519 -f ~/.ssh/ch341-vm
     ```
     Copie o conteúdo de `~/.ssh/ch341-vm.pub` para `<SUA_CHAVE_PUBLICA>` na etapa anterior.
   - Dispare o build remoto:
     ```bash
     tools/vm-build.sh -k ~/.ssh/ch341-vm USUARIO@IP_DA_VM
     ```
   - Argumentos extras para o script PowerShell podem ser passados depois de `--` (ex.: `tools/vm-build.sh -k ~/.ssh/ch341-vm USUARIO@IP_DA_VM -- -SkipInstaller`).
   - Os artefatos coletados ficam em `dist/windows-vm/` (ZIP portátil, instalador `.exe` se gerado e `build.log`).

3. **O que roda na VM:**
   - O script `packaging/windows/vm/build-in-guest.ps1` executa de forma **idempotente** as etapas: `msys2-install`, `msys2-update`, `pacman-deps`, `tests`, `pyinstaller`, `smoke`, `zip`, `installer` e `output`.
   - O log completo é gravado em `C:\ch341prog-build\build.log`.
   - O resultado final é registrado em `status.txt` (`C:\ch341prog-build\status.txt`) com `OK` ou `FAIL: etapa: mensagem`.

4. **Armadilhas conhecidas:**
   - **Token sem elevação no SSH:** sessões SSH de contas locais recebem token sem elevação devido ao filtro de UAC remoto; por isso, o Inno Setup é instalado por usuário (`/CURRENTUSER`) e o MSYS2 em `C:\msys64` não precisa de privilégios de administrador.
   - **`gpg-agent` travando a sessão SSH:** o `gpg-agent` iniciado pelo `pacman-key`/`pacman` permanece preso aos descritores da sessão SSH e impede o término do comando; o script executa `gpgconf --kill all` após cada chamada ao `bash`.
   - **`Invoke-WebRequest` lento no PowerShell 5.1:** a barra de progresso degrada fortemente o download; o script define `$ProgressPreference = 'SilentlyContinue'`.

---

## 4. CRÍTICO — Driver USB do CH341A no Windows (WinUSB / Zadig)

No Windows, o CH341A só é acessível pela `libusb-1.0.dll` — e **o `flashrom.exe` também depende da `libusb`** — quando o dispositivo está associado ao driver **WinUSB**.

- **ID USB esperado:** `1A86:5512` (modo programador EPP/MEM/I2C/SPI).
  - *Atenção:* se aparecer `1A86:7523`, o jumper da placa está em modo **Serial/UART** (pinos 2-3). Coloque o jumper nos **pinos 1-2** (modo programador) e reconecte o CH341A.
- **Driver oficial da WCH (`CH341PAR`):** usado por programas como NeoProgrammer e ASProgrammer. **NÃO funciona com `libusb` nem com `flashrom.exe`**. Se o driver `CH341PAR` estiver ativo, o `ch341prog` e o `flashrom` não conseguirão abrir o dispositivo (erro *dispositivo não encontrado* ou *não suportado*).

### Passo a passo: instalar o driver WinUSB com o Zadig

1. Conecte o CH341A na porta USB (jumper em modo programador, pinos 1-2).
2. Abra o [Zadig](https://zadig.akeo.ie/) **que já vem no pacote**, em `driver\zadig.exe`. No instalador, use o atalho do menu Iniciar **CH341 PROGRAMMER → Instalar driver USB (Zadig)** ou marque a opção na última tela. Ele pede elevação (UAC) sozinho.
3. O `driver\zadig.ini` já deixa **Options → List All Devices** marcado e o WinUSB pré-selecionado. Se você abrir outro Zadig, marque essa opção à mão.
4. Na lista suspensa, selecione **`USB-EPP/I2C... CH341A`** (ou dispositivo correspondente com **USB ID `1A86` `5512`**).
   - **Confira sempre o USB ID (`1A86` / `5512`)** antes de clicar, para não substituir o driver de outro periférico USB!
5. À direita da seta verde (campo *Driver*), selecione **`WinUSB`**.
6. Clique em **Install Driver** (ou **Replace Driver**, se o `CH341PAR` já estiver instalado) e aguarde concluir.
7. Pronto: desconecte e reconecte o CH341A se necessário, e teste com:
   ```powershell
   ch341prog.exe -i
   ```

### Como voltar para o driver oficial da WCH (para usar NeoProgrammer / ASProgrammer)

Você pode alternar entre **WinUSB** (ch341prog / flashrom) e **CH341PAR** (NeoProgrammer / ASProgrammer) sem precisar formatar nada:

#### Método 1 — Troca rápida pelo Gerenciador de Dispositivos (se o driver WCH já foi instalado antes)
1. Abra o **Gerenciador de Dispositivos** (`Win + X` → *Gerenciador de Dispositivos*).
2. Localize o CH341A em **Dispositivos do Barramento Serial Universal** (*Universal Serial Bus devices*).
3. Clique com o botão direito → **Atualizar driver**.
4. Escolha **Procurar drivers no meu computador** → **Permitir que eu escolha em uma lista de drivers disponíveis em meu computador**.
5. Selecione o driver da **WCH** (`USB-EPP/I2C... CH341A`) e clique em **Avançar**.
   - Para voltar ao `ch341prog`, repita o mesmo caminho escolhendo **Dispositivo WinUSB** (ou use o Zadig novamente).

#### Método 2 — Reinstalando o driver oficial da WCH do zero
1. No **Gerenciador de Dispositivos**, clique com o botão direito no CH341A → **Desinstalar dispositivo**.
2. Marque a caixa **Tentar remover o driver deste dispositivo** (ou *Excluir o software de driver deste dispositivo*) e confirme.
3. Desconecte o CH341A, execute o instalador oficial **`CH341PAR.EXE`** da WCH e reconecte o programador.

---

## 5. Solução de problemas no Windows

- **Janela da GUI abre preta, trava ou fecha imediatamente (GPU antiga / VM sem OpenGL 3.3):**
  O `ch341prog` usa `GSK_RENDERER=gl` por padrão. Em máquinas virtuais ou placas muito antigas, force o renderizador por software antes de abrir a GUI:
  ```powershell
  $env:GSK_RENDERER = "cairo"
  .\ch341prog-gui.exe
  ```
- **Antivírus / Windows Defender bloqueando o `.exe`:**
  Executáveis gerados com PyInstaller sem assinatura digital podem gerar falso positivo no SmartScreen/Defender. Verifique o hash do artifact gerado pelo seu próprio workflow ou adicione exceção à pasta de instalação.
- **Onde ficam salvas as preferências da GUI?**
  Em `%APPDATA%\ch341prog\gui.json`.
