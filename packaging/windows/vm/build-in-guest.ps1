# SPDX-License-Identifier: GPL-2.0-or-later
# Script executado dentro da VM Windows 11 (via vmrun runProgramInGuest)
# para preparar o ambiente MSYS2 UCRT64, rodar testes, gerar o bundle
# PyInstaller (GUI GTK4 + CLI), empacotar o ZIP portátil e o instalador Inno Setup.

[CmdletBinding()]
param(
    [string]$Root = "C:\ch341prog-build",
    [string]$Msys2Root = "C:\msys64",
    [switch]$SkipInstaller,
    [switch]$SkipTests,
    # Versão 6.x do Inno Setup (o installer.iss e o CI usam a série 6)
    [string]$InnoVersion = "6.7.4"
)

$ErrorActionPreference = "Stop"
# A barra de progresso deixa o Invoke-WebRequest do PowerShell 5.1 muito lento.
$ProgressPreference = "SilentlyContinue"

# Garante que o diretório raiz e o diretório de saída existam antes do transcript
if (-not (Test-Path -LiteralPath $Root)) {
    New-Item -ItemType Directory -Path $Root -Force | Out-Null
}

$SrcDir = Join-Path $Root "src"
$OutDir = Join-Path $Root "out"
$LogPath = Join-Path $Root "build.log"
$StatusPath = Join-Path $Root "status.txt"

if (-not (Test-Path -LiteralPath $OutDir)) {
    New-Item -ItemType Directory -Path $OutDir -Force | Out-Null
}
# Limpa o status da execução anterior para o polling do host não ler um resultado velho
Remove-Item -LiteralPath (Join-Path $Root "status.txt") -Force -ErrorAction SilentlyContinue

function Write-StatusFile {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Message
    )
    # Grava em UTF-8 sem BOM para facilitar a leitura/polling pelo host Linux
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($StatusPath, $Message, $utf8NoBom)
}

function ConvertTo-Msys2Path {
    param(
        [Parameter(Mandatory = $true)]
        [string]$WindowsPath
    )
    $resolved = [System.IO.Path]::GetFullPath($WindowsPath)
    if ($resolved -match '^([A-Za-z]):\\(.*)$') {
        $drive = $matches[1].ToLowerInvariant()
        $rest = $matches[2] -replace '\\', '/'
        return "/$drive/$rest"
    }
    throw "Não foi possível converter o caminho para o formato POSIX do MSYS2: $WindowsPath"
}

function Invoke-Msys2 {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Command,
        [switch]$IgnoreExitCode,
        [switch]$NoChdir
    )

    $bashExe = Join-Path $Msys2Root "usr\bin\bash.exe"
    if (-not (Test-Path -LiteralPath $bashExe)) {
        throw "bash.exe do MSYS2 não encontrado em: $bashExe"
    }

    $fullCommand = $Command
    if (-not $NoChdir) {
        $posixSrc = ConvertTo-Msys2Path -WindowsPath $SrcDir
        $escapedPosixSrc = $posixSrc -replace "'", "'\''"
        $fullCommand = "cd '$escapedPosixSrc' && $Command"
    }
    # O gpg-agent que o pacman/pacman-key inicia herda a saída e prende a sessão (ex.: SSH):
    # encerra-o sempre, preservando o código de saída do comando.
    $fullCommand = "{ $fullCommand`n}; __rc=`$?; gpgconf --kill all >/dev/null 2>&1; exit `$__rc"

    $prevMsystem = $env:MSYSTEM
    $prevChere = $env:CHERE_INVOKING
    $prevPathType = $env:MSYS2_PATH_TYPE
    $prevEap = $ErrorActionPreference

    try {
        $env:MSYSTEM = "UCRT64"
        $env:CHERE_INVOKING = "1"
        $env:MSYS2_PATH_TYPE = "minimal"
        # Evita que saída em stderr de comandos nativos vire erro terminante no PS 5.1
        $ErrorActionPreference = "Continue"

        # Saída vai para o host (e o transcript), não para o pipeline: a função retorna só o código.
        # O PowerShell 5.1 remove aspas duplas internas ao passar argumentos a programas nativos:
        # o comando vai para um script temporário (LF, UTF-8 sem BOM) em vez de "bash -c".
        $cmdFile = Join-Path $Root "_msys2-cmd.sh"
        $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
        [System.IO.File]::WriteAllText($cmdFile, ($fullCommand -replace "`r`n", "`n") + "`n", $utf8NoBom)
        $posixCmdFile = ConvertTo-Msys2Path -WindowsPath $cmdFile
        & $bashExe -l $posixCmdFile 2>&1 | ForEach-Object { Write-Host $_ }
        $code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $prevEap
        $env:MSYSTEM = $prevMsystem
        $env:CHERE_INVOKING = $prevChere
        $env:MSYS2_PATH_TYPE = $prevPathType
    }

    if (-not $IgnoreExitCode -and $code -ne 0) {
        throw "Comando MSYS2 falhou com código de saída ${code}: $Command"
    }

    return $code
}

function Find-IsccExecutable {
    $cmd = Get-Command "iscc" -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -and (Test-Path -LiteralPath $cmd.Source)) {
        return $cmd.Source
    }

    $programFilesX86 = ${env:ProgramFiles(x86)}
    if ($programFilesX86) {
        $innoDir = Join-Path $programFilesX86 "Inno Setup 6"
        $defaultPath = Join-Path $innoDir "ISCC.exe"
        if (Test-Path -LiteralPath $defaultPath) {
            return $defaultPath
        }
    }

    # Instalação por usuário (/CURRENTUSER), usada quando não há elevação
    $userPath = Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"
    if (Test-Path -LiteralPath $userPath) {
        return $userPath
    }

    return $null
}

$currentStep = "init"
$exitCode = 1

Start-Transcript -Path $LogPath -Force | Out-Null

try {
    Write-Host "==> Iniciando build do ch341prog na VM Windows"
    Write-Host "    Root      : $Root"
    Write-Host "    Msys2Root : $Msys2Root"
    Write-Host "    SrcDir    : $SrcDir"

    if (-not (Test-Path -LiteralPath $SrcDir)) {
        throw "Diretório de código-fonte não encontrado: $SrcDir"
    }

    $bashExe = Join-Path $Msys2Root "usr\bin\bash.exe"

    # Etapa 1 e 2: Instalação e atualização inicial do MSYS2 (idempotente)
    if (-not (Test-Path -LiteralPath $bashExe)) {
        $currentStep = "msys2-install"
        Write-Host "==> [$currentStep] MSYS2 não encontrado em $Msys2Root. Baixando instalador..."

        $sfxUrl = "https://github.com/msys2/msys2-installer/releases/download/nightly-x86_64/msys2-base-x86_64-latest.sfx.exe"
        $sfxPath = Join-Path $Root "msys2-base-x86_64-latest.sfx.exe"

        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -UseBasicParsing -Uri $sfxUrl -OutFile $sfxPath

        $msys2Parent = Split-Path -Parent $Msys2Root
        if (-not $msys2Parent) {
            $msys2Parent = "C:\"
        }

        Write-Host "==> [$currentStep] Extraindo MSYS2 para $msys2Parent..."
        $proc = Start-Process -FilePath $sfxPath -ArgumentList @("-y", "-o$msys2Parent") -Wait -PassThru -NoNewWindow
        if ($proc.ExitCode -ne 0) {
            throw "Extração do instalador MSYS2 falhou com código de saída $($proc.ExitCode)."
        }

        if (Test-Path -LiteralPath $sfxPath) {
            Remove-Item -LiteralPath $sfxPath -Force -ErrorAction SilentlyContinue
        }

        if (-not (Test-Path -LiteralPath $bashExe)) {
            throw "MSYS2 extraído, mas bash.exe não foi encontrado em $bashExe."
        }

        $currentStep = "msys2-update"
        Write-Host "==> [$currentStep] Inicializando ambiente MSYS2..."
        Invoke-Msys2 -Command "true" -NoChdir | Out-Null
    }
    else {
        Write-Host "==> MSYS2 já instalado em $Msys2Root; pulando msys2-install."
    }

    # O chaveiro do pacman pode não ter sido criado pelo pós-instalação (ex.: sessão SSH):
    # inicializa explicitamente quando falta, antes de qualquer pacman -Sy.
    $currentStep = "msys2-update"
    $pubring = Join-Path $Msys2Root "etc\pacman.d\gnupg\pubring.gpg"
    $updatedMarker = Join-Path $Msys2Root "etc\ch341prog-updated"
    if (-not (Test-Path -LiteralPath $pubring) -or (Get-Item -LiteralPath $pubring).Length -eq 0) {
        Write-Host "==> [$currentStep] Inicializando o chaveiro do pacman..."
        Invoke-Msys2 -Command "pacman-key --init && pacman-key --populate msys2" -NoChdir | Out-Null
    }

    if (-not (Test-Path -LiteralPath $updatedMarker)) {

        Write-Host "==> [$currentStep] Primeira rodada de atualização (pacman -Syuu)..."
        $firstUpdateCode = Invoke-Msys2 -Command "pacman -Syuu --noconfirm" -IgnoreExitCode -NoChdir
        if ($firstUpdateCode -ne 0) {
            Write-Host "    Primeira rodada retornou código $firstUpdateCode (esperado quando o runtime core é atualizado)."
        }

        Write-Host "==> [$currentStep] Segunda rodada de atualização (pacman -Syuu)..."
        Invoke-Msys2 -Command "pacman -Syuu --noconfirm" -NoChdir | Out-Null
        New-Item -ItemType File -Path $updatedMarker -Force | Out-Null
    }
    else {
        Write-Host "==> MSYS2 já atualizado; pulando msys2-update."
    }

    # Etapa 3: Dependências via pacman (idempotente com --needed)
    $currentStep = "pacman-deps"
    Write-Host "==> [$currentStep] Garantindo pacotes MSYS2 UCRT64 necessários..."
    $pacmanPackages = @(
        "mingw-w64-ucrt-x86_64-python",
        "mingw-w64-ucrt-x86_64-python-gobject",
        "mingw-w64-ucrt-x86_64-python-cairo",
        "mingw-w64-ucrt-x86_64-gtk4",
        "mingw-w64-ucrt-x86_64-python-pip",
        "mingw-w64-ucrt-x86_64-adwaita-icon-theme",
        "mingw-w64-ucrt-x86_64-hicolor-icon-theme",
        "mingw-w64-ucrt-x86_64-librsvg"
    ) -join " "
    Invoke-Msys2 -Command "pacman -S --needed --noconfirm $pacmanPackages" | Out-Null

    # Etapa 4: Testes unitários
    if (-not $SkipTests) {
        $currentStep = "tests"
        Write-Host "==> [$currentStep] Executando testes unitários..."
        Invoke-Msys2 -Command "python -m unittest discover -s tests -v" | Out-Null
    }
    else {
        Write-Host "==> [-SkipTests] Pulando etapa de testes unitários."
    }

    # Etapa 5: Build PyInstaller
    $currentStep = "pyinstaller"
    Write-Host "==> [$currentStep] Gerando bundle com PyInstaller..."
    Invoke-Msys2 -Command "SKIP_PACMAN=1 bash packaging/windows/build-msys2.sh" | Out-Null

    # Etapa 6: Teste de fumaça
    $currentStep = "smoke"
    Write-Host "==> [$currentStep] Executando teste de fumaça nos executáveis..."
    $smokeCmd = @'
set -euo pipefail
./dist/ch341prog/ch341prog.exe --version
chips="$(./dist/ch341prog/ch341prog.exe -L)"
test -n "$chips"
printf '%s\n' "$chips" | head -n 20
./dist/ch341prog/flashrom.exe --version
'@ -replace "`r`n", "`n"
    Invoke-Msys2 -Command $smokeCmd | Out-Null

    # Etapa 7: Empacotamento ZIP portátil
    $currentStep = "zip"
    Write-Host "==> [$currentStep] Empacotando ZIP portátil..."
    $distDir = Join-Path $SrcDir "dist"
    $bundleWildcard = Join-Path (Join-Path $distDir "ch341prog") "*"
    $zipPath = Join-Path $distDir "ch341prog-windows-x64.zip"
    if (Test-Path -LiteralPath $zipPath) {
        Remove-Item -LiteralPath $zipPath -Force
    }
    Compress-Archive -Path $bundleWildcard -DestinationPath $zipPath -Force

    # Etapa 8: Instalador Inno Setup 6 (opcional)
    if (-not $SkipInstaller) {
        $currentStep = "installer"
        Write-Host "==> [$currentStep] Verificando Inno Setup 6 (ISCC.exe)..."
        $isccExe = Find-IsccExecutable

        if (-not $isccExe) {
            $wingetCmd = Get-Command "winget" -ErrorAction SilentlyContinue
            if ($wingetCmd) {
                Write-Host "==> [$currentStep] Tentando instalar Inno Setup via winget..."
                $prevEap = $ErrorActionPreference
                try {
                    $ErrorActionPreference = "Continue"
                    & winget install --id JRSoftware.InnoSetup -e --silent --accept-package-agreements --accept-source-agreements
                    if ($LASTEXITCODE -ne 0) {
                        Write-Warning "winget falhou ao instalar JRSoftware.InnoSetup (código $LASTEXITCODE); pulando instalador."
                    }
                }
                catch {
                    Write-Warning "Falha ao executar winget: $($_.Exception.Message); pulando instalador."
                }
                finally {
                    $ErrorActionPreference = $prevEap
                }

                $isccExe = Find-IsccExecutable
            }
            else {
                Write-Warning "winget não encontrado."
            }

            # winget costuma falhar fora de uma sessão interativa (ex.: SSH): baixa o instalador oficial.
            if (-not $isccExe) {
                try {
                    Write-Host "==> [$currentStep] Baixando Inno Setup $InnoVersion do GitHub (jrsoftware/issrc)..."
                    $isPath = Join-Path $Root "innosetup.exe"
                    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
                    $innoTag = "is-" + ($InnoVersion -replace '\.', '_')
                    Invoke-WebRequest -UseBasicParsing -Uri "https://github.com/jrsoftware/issrc/releases/download/$innoTag/innosetup-$InnoVersion.exe" -OutFile $isPath
                    # Só executa o instalador baixado se a assinatura Authenticode for válida
                    $sig = Get-AuthenticodeSignature -FilePath $isPath
                    if ($sig.Status -ne "Valid") { throw "assinatura do instalador do Inno Setup inválida: $($sig.Status)" }
                    Write-Host "    Assinado por: $($sig.SignerCertificate.Subject)"
                    $p = Start-Process -FilePath $isPath -ArgumentList @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/CURRENTUSER") -Wait -PassThru
                    if ($p.ExitCode -ne 0) { Write-Warning "Instalador do Inno Setup saiu com código $($p.ExitCode)." }
                }
                catch {
                    Write-Warning "Falha ao baixar/instalar o Inno Setup: $($_.Exception.Message)"
                }
                $isccExe = Find-IsccExecutable
            }
        }

        if ($isccExe) {
            Write-Host "==> [$currentStep] Executando $isccExe..."
            $issPath = Join-Path $SrcDir "packaging\windows\installer.iss"
            $prevEap = $ErrorActionPreference
            try {
                $ErrorActionPreference = "Continue"
                & $isccExe $issPath
                $isccCode = $LASTEXITCODE
            }
            finally {
                $ErrorActionPreference = $prevEap
            }
            if ($isccCode -ne 0) {
                throw "ISCC.exe falhou com código de saída $isccCode."
            }
        }
        else {
            Write-Warning "ISCC.exe (Inno Setup 6) não disponível; pulando geração do instalador."
        }
    }
    else {
        Write-Host "==> [-SkipInstaller] Pulando geração do instalador."
    }

    # Etapa 9: Cópia dos artefatos finais para $Root\out\
    $currentStep = "output"
    Write-Host "==> [$currentStep] Copiando artefatos para $OutDir..."
    $zipSource = Join-Path (Join-Path $SrcDir "dist") "ch341prog-windows-x64.zip"
    if (-not (Test-Path -LiteralPath $zipSource)) {
        throw "Arquivo ZIP esperado não encontrado: $zipSource"
    }
    Copy-Item -LiteralPath $zipSource -Destination $OutDir -Force

    $installerPattern = Join-Path (Join-Path $SrcDir "dist") "ch341prog-*-setup-x64.exe"
    $installers = Get-ChildItem -Path $installerPattern -File -ErrorAction SilentlyContinue
    foreach ($installerFile in $installers) {
        Copy-Item -LiteralPath $installerFile.FullName -Destination $OutDir -Force
    }

    Write-StatusFile -Message "OK"
    Write-Host "==> Build finalizado com sucesso! Status: OK"
    $exitCode = 0
}
catch {
    $errMsg = ($_.Exception.Message -replace "[\r\n]+", " ").Trim()
    $failStatus = "FAIL: ${currentStep}: ${errMsg}"
    Write-Host "==> ERRO: $failStatus"
    try {
        Write-StatusFile -Message $failStatus
    }
    catch {
        Write-Host "==> Falha adicional ao gravar status.txt: $($_.Exception.Message)"
    }
    $exitCode = 1
}
finally {
    try {
        Stop-Transcript | Out-Null
    }
    catch {
        # Ignora caso o transcript não tenha sido iniciado
    }
}

exit $exitCode
