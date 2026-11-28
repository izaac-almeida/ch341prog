# SPDX-License-Identifier: GPL-2.0-or-later
<#
.SYNOPSIS
    Teste de hardware não destrutivo (somente leitura) do ch341prog no Windows.

.DESCRIPTION
    Executa verificações em sequência usando um programador CH341A real
    (VID 1A86, PID 5512) com chip SPI NOR conectado, em sessão SSH sem elevação:
      1. usb-present : presença do dispositivo USB 1A86:5512
      2. driver      : verificação do driver WinUSB (vs CH341PAR/CH341WDM)
      3. detect      : detecção automática do chip SPI e extração do JEDEC ID
      4. read-twice  : duas leituras completas com comparação de tamanho e SHA256
      5. verify      : verificação do chip contra read1.bin
      6. flashrom    : leitura via --engine flashrom e comparação SHA256 com read1.bin

    Gera tabela colorida no console e grava o relatório completo em
    <Out>\hw-report.txt (UTF-8 sem BOM).
#>

[CmdletBinding()]
param(
    [string]$Bundle = $(
        if ($env:LOCALAPPDATA) {
            $padraoLocal = Join-Path $env:LOCALAPPDATA 'Programs\ch341prog'
            if (Test-Path -LiteralPath $padraoLocal) { $padraoLocal } else { 'C:\ch341prog-build\src\dist\ch341prog' }
        } else {
            'C:\ch341prog-build\src\dist\ch341prog'
        }
    ),
    [string]$Out = 'C:\ch341prog-build\hwtest',
    [switch]$SkipFlashrom
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

# Armazena resultados das etapas e saídas brutas dos comandos para o relatório final
$resultados = New-Object System.Collections.Generic.List[object]
$saidasBrutas = New-Object System.Collections.Generic.List[object]

function Add-StepResult {
    param(
        [string]$Etapa,
        [ValidateSet('PASS', 'FAIL', 'SKIP')]
        [string]$Resultado,
        [string]$Detalhe
    )
    $resultados.Add([pscustomobject]@{
        Etapa     = $Etapa
        Resultado = $Resultado
        Detalhe   = $Detalhe
    })
}

function Add-RawOutput {
    param(
        [string]$Etapa,
        [string]$Comando,
        [Nullable[int]]$ExitCode,
        [string[]]$Linhas
    )
    $saidasBrutas.Add([pscustomobject]@{
        Etapa    = $Etapa
        Comando  = $Comando
        ExitCode = $ExitCode
        Linhas   = if ($null -ne $Linhas) { $Linhas } else { @() }
    })
}

function Invoke-NativeCommand {
    <#
    .SYNOPSIS
        Executa um executável nativo com operador & e array de argumentos,
        capturando stdout+stderr como strings, código de saída e duração.
    #>
    param(
        [Parameter(Mandatory = $true)]
        [string]$ExePath,
        [string[]]$Arguments = @()
    )

    # Usa hashtable para mutação segura dentro do escopo de Measure-Command no PS 5.1
    $captura = @{
        Linhas   = @()
        ExitCode = -1
    }

    $eapAnterior = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $duracao = Measure-Command {
            $bruto = & $ExePath @Arguments 2>&1
            $captura.ExitCode = $LASTEXITCODE
            if ($null -ne $bruto) {
                $captura.Linhas = @($bruto | ForEach-Object {
                    if ($null -ne $_) { $_.ToString() } else { '' }
                })
            }
        }
    }
    finally {
        $ErrorActionPreference = $eapAnterior
    }

    return [pscustomobject]@{
        ExitCode = $captura.ExitCode
        Linhas   = $captura.Linhas
        Duracao  = $duracao
    }
}

function Format-CommandDisplay {
    param(
        [string]$ExePath,
        [string[]]$Arguments = @()
    )
    if ($Arguments.Count -eq 0) {
        return $ExePath
    }
    return ($ExePath + ' ' + ($Arguments -join ' '))
}

function Get-ChipInfoFromOutput {
    <#
    .SYNOPSIS
        Extrai JEDEC ID (6 dígitos hex, ex. EF4018) e nome do chip da saída do detect.
    #>
    param([string[]]$Linhas)

    $jedec = $null
    $chipName = $null
    $texto = ($Linhas -join "`n")

    # Prioriza linha que mencione JEDEC ou ID explicitamente
    foreach ($linha in $Linhas) {
        if ($linha -match '(?i)(?:jedec|id)[^0-9a-f]*(?:0x)?([0-9a-f]{6})\b') {
            $jedec = $Matches[1].ToUpperInvariant()
            break
        }
    }
    if (-not $jedec -and $texto -match '\b(?:0x)?([0-9A-Fa-f]{6})\b') {
        $jedec = $Matches[1].ToUpperInvariant()
    }

    # Tenta extrair nome do chip (ex.: "Chip: W25Q128JV" ou padrão de modelo SPI NOR)
    foreach ($linha in $Linhas) {
        if ($linha -match '(?i)(?:chip|flash|device|model|detected)\s*[:=]\s*([^\s,;]+)') {
            $candidato = $Matches[1].Trim()
            if ($candidato -notmatch '^(?:0x)?[0-9A-Fa-f]{6}$') {
                $chipName = $candidato
                break
            }
        }
    }
    if (-not $chipName -and $texto -match '\b((?:W25|MX25|GD25|S25|AT25|SST25|EN25|N25Q|MT25|IS25|XM25|ZB25|FM25|BY25|P25)[A-Z0-9_-]{2,})\b') {
        $chipName = $Matches[1]
    }

    return [pscustomobject]@{
        JedecId  = $jedec
        ChipName = $chipName
    }
}

$cli = Join-Path $Bundle 'ch341prog.exe'
$pularRestante = $false

# ---------------------------------------------------------------------------
# Etapa 1: usb-present
# ---------------------------------------------------------------------------
Write-Host '==> [usb-present] Verificando presença do CH341A (VID_1A86&PID_5512)...'
$dispositivo = $null
try {
    $dispositivos = @(Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | Where-Object {
        $_.InstanceId -match 'VID_1A86&PID_5512'
    })
    if ($dispositivos.Count -gt 0) {
        $dispositivo = $dispositivos[0]
        $detalheUsb = "Encontrado: $($dispositivo.FriendlyName) [$($dispositivo.InstanceId)] (Status=$($dispositivo.Status))"
        Add-StepResult -Etapa 'usb-present' -Resultado 'PASS' -Detalhe $detalheUsb
        Write-Host "    PASS: $detalheUsb" -ForegroundColor Green
    } else {
        $dicaUsb = 'Dispositivo VID_1A86&PID_5512 ausente; conecte o CH341A e passe-o para a VM (VMware: VM > Removable Devices > QinHeng ... > Connect)'
        Add-StepResult -Etapa 'usb-present' -Resultado 'FAIL' -Detalhe $dicaUsb
        Write-Host "    FAIL: $dicaUsb" -ForegroundColor Red
        $pularRestante = $true
    }
}
catch {
    $erroUsb = "Falha ao consultar Get-PnpDevice: $($_.Exception.Message)"
    Add-StepResult -Etapa 'usb-present' -Resultado 'FAIL' -Detalhe $erroUsb
    Write-Host "    FAIL: $erroUsb" -ForegroundColor Red
    $pularRestante = $true
}

# ---------------------------------------------------------------------------
# Etapa 2: driver
# ---------------------------------------------------------------------------
if ($pularRestante) {
    Write-Host '==> [driver] Pulando (dispositivo USB ausente).'
    Add-StepResult -Etapa 'driver' -Resultado 'SKIP' -Detalhe 'Pulado porque usb-present falhou'
} else {
    Write-Host '==> [driver] Verificando serviço/driver associado ao dispositivo...'
    $servico = ''
    $provedor = ''
    $infPath = ''
    try {
        $propServico = Get-PnpDeviceProperty -InstanceId $dispositivo.InstanceId -KeyName 'DEVPKEY_Device_Service' -ErrorAction SilentlyContinue
        if ($null -ne $propServico -and $null -ne $propServico.Data) {
            $servico = $propServico.Data.ToString().Trim()
        }
        $propProvedor = Get-PnpDeviceProperty -InstanceId $dispositivo.InstanceId -KeyName 'DEVPKEY_Device_DriverProvider' -ErrorAction SilentlyContinue
        if ($null -ne $propProvedor -and $null -ne $propProvedor.Data) {
            $provedor = $propProvedor.Data.ToString().Trim()
        }
        $propInf = Get-PnpDeviceProperty -InstanceId $dispositivo.InstanceId -KeyName 'DEVPKEY_Device_DriverInfPath' -ErrorAction SilentlyContinue
        if ($null -ne $propInf -and $null -ne $propInf.Data) {
            $infPath = $propInf.Data.ToString().Trim()
        }
    }
    catch {
        # Mantém campos vazios se alguma propriedade não estiver disponível
    }

    $metaDriver = @()
    if ($provedor) { $metaDriver += "Provider=$provedor" }
    if ($infPath)  { $metaDriver += "INF=$infPath" }
    $sufixoMeta = if ($metaDriver.Count -gt 0) { ' (' + ($metaDriver -join ', ') + ')' } else { '' }

    if ($servico -ieq 'WinUSB') {
        $detalheDriver = "Serviço=WinUSB$sufixoMeta"
        Add-StepResult -Etapa 'driver' -Resultado 'PASS' -Detalhe $detalheDriver
        Write-Host "    PASS: $detalheDriver" -ForegroundColor Green
    } else {
        $servicoExibido = if ($servico) { $servico } else { '<vazio>' }
        $dicaZadig = "Serviço=$servicoExibido$sufixoMeta; instale WinUSB via Zadig (Options > List All Devices > USB-EPP/I2C... CH341A > WinUSB > Replace Driver)"
        Add-StepResult -Etapa 'driver' -Resultado 'FAIL' -Detalhe $dicaZadig
        Write-Host "    FAIL: $dicaZadig" -ForegroundColor Red
        $pularRestante = $true
    }
}

# Verifica existência do executável antes das etapas de acesso ao hardware
$cliDisponivel = $false
if (-not $pularRestante) {
    if (Test-Path -LiteralPath $cli) {
        $cliDisponivel = $true
    } else {
        Write-Host "    AVISO: Executável não encontrado em $cli" -ForegroundColor Red
    }
}

# ---------------------------------------------------------------------------
# Etapa 3: detect
# ---------------------------------------------------------------------------
if ($pularRestante) {
    Write-Host '==> [detect] Pulando (pré-requisito USB/driver não atendido).'
    Add-StepResult -Etapa 'detect' -Resultado 'SKIP' -Detalhe 'Pulado por falha em etapa anterior'
} elseif (-not $cliDisponivel) {
    Write-Host '==> [detect] ch341prog.exe não encontrado.'
    Add-StepResult -Etapa 'detect' -Resultado 'FAIL' -Detalhe "Executável não encontrado: $cli"
} else {
    Write-Host "==> [detect] Executando detecção de chip SPI ($cli)..."
    $resDetect = Invoke-NativeCommand -ExePath $cli -Arguments @()
    Add-RawOutput -Etapa 'detect' -Comando (Format-CommandDisplay -ExePath $cli) -ExitCode $resDetect.ExitCode -Linhas $resDetect.Linhas

    $chipInfo = Get-ChipInfoFromOutput -Linhas $resDetect.Linhas
    $partesInfo = @()
    if ($chipInfo.JedecId)  { $partesInfo += "JEDEC=$($chipInfo.JedecId)" }
    if ($chipInfo.ChipName) { $partesInfo += "Chip=$($chipInfo.ChipName)" }

    if ($resDetect.ExitCode -eq 0) {
        $detalheDetect = if ($partesInfo.Count -gt 0) {
            "exit=0; $($partesInfo -join ', ')"
        } else {
            'exit=0; chip detectado (JEDEC ID não identificado na saída)'
        }
        Add-StepResult -Etapa 'detect' -Resultado 'PASS' -Detalhe $detalheDetect
        Write-Host "    PASS: $detalheDetect" -ForegroundColor Green
    } else {
        $resumoErro = if ($resDetect.Linhas.Count -gt 0) { ($resDetect.Linhas -join ' | ') } else { 'sem saída' }
        $detalheDetect = "exit=$($resDetect.ExitCode); $resumoErro"
        Add-StepResult -Etapa 'detect' -Resultado 'FAIL' -Detalhe $detalheDetect
        Write-Host "    FAIL: $detalheDetect" -ForegroundColor Red
    }
}

# Garante pasta de saída para dumps e relatório
if (-not (Test-Path -LiteralPath $Out)) {
    New-Item -ItemType Directory -Path $Out -Force | Out-Null
}

$read1 = Join-Path $Out 'read1.bin'
$read2 = Join-Path $Out 'read2.bin'
$readFlashrom = Join-Path $Out 'read-flashrom.bin'
$hashRead1 = $null

# ---------------------------------------------------------------------------
# Etapa 4: read-twice
# ---------------------------------------------------------------------------
if ($pularRestante) {
    Write-Host '==> [read-twice] Pulando (pré-requisito USB/driver não atendido).'
    Add-StepResult -Etapa 'read-twice' -Resultado 'SKIP' -Detalhe 'Pulado por falha em etapa anterior'
} elseif (-not $cliDisponivel) {
    Write-Host '==> [read-twice] ch341prog.exe não encontrado.'
    Add-StepResult -Etapa 'read-twice' -Resultado 'FAIL' -Detalhe "Executável não encontrado: $cli"
} else {
    Write-Host '==> [read-twice] Lendo chip duas vezes para comparar consistência...'
    $argsRead1 = @('-q', '-r', $read1)
    $argsRead2 = @('-q', '-r', $read2)

    $resR1 = Invoke-NativeCommand -ExePath $cli -Arguments $argsRead1
    Add-RawOutput -Etapa 'read-twice (1)' -Comando (Format-CommandDisplay -ExePath $cli -Arguments $argsRead1) -ExitCode $resR1.ExitCode -Linhas $resR1.Linhas

    $resR2 = Invoke-NativeCommand -ExePath $cli -Arguments $argsRead2
    Add-RawOutput -Etapa 'read-twice (2)' -Comando (Format-CommandDisplay -ExePath $cli -Arguments $argsRead2) -ExitCode $resR2.ExitCode -Linhas $resR2.Linhas

    $t1 = $resR1.Duracao.TotalSeconds
    $t2 = $resR2.Duracao.TotalSeconds

    if ($resR1.ExitCode -ne 0 -or $resR2.ExitCode -ne 0) {
        $detalheRead = "exit1=$($resR1.ExitCode) ($([math]::Round($t1, 2))s), exit2=$($resR2.ExitCode) ($([math]::Round($t2, 2))s)"
        Add-StepResult -Etapa 'read-twice' -Resultado 'FAIL' -Detalhe $detalheRead
        Write-Host "    FAIL: $detalheRead" -ForegroundColor Red
    } elseif (-not (Test-Path -LiteralPath $read1) -or -not (Test-Path -LiteralPath $read2)) {
        $detalheRead = 'Arquivo de leitura não foi criado em disco'
        Add-StepResult -Etapa 'read-twice' -Resultado 'FAIL' -Detalhe $detalheRead
        Write-Host "    FAIL: $detalheRead" -ForegroundColor Red
    } else {
        $tam1 = (Get-Item -LiteralPath $read1).Length
        $tam2 = (Get-Item -LiteralPath $read2).Length
        $hashRead1 = (Get-FileHash -LiteralPath $read1 -Algorithm SHA256).Hash
        $hashRead2 = (Get-FileHash -LiteralPath $read2 -Algorithm SHA256).Hash

        $kib = $tam1 / 1024.0
        $vel1 = if ($t1 -gt 0) { [math]::Round($kib / $t1, 2) } else { 0 }
        $vel2 = if ($t2 -gt 0) { [math]::Round($kib / $t2, 2) } else { 0 }
        $metricas = "tam=$tam1 B ($([math]::Round($kib, 1)) KiB), t1=$([math]::Round($t1, 2))s ($vel1 KiB/s), t2=$([math]::Round($t2, 2))s ($vel2 KiB/s), SHA256=$hashRead1"

        if ($tam1 -gt 0 -and $tam1 -eq $tam2 -and $hashRead1 -eq $hashRead2) {
            Add-StepResult -Etapa 'read-twice' -Resultado 'PASS' -Detalhe $metricas
            Write-Host "    PASS: $metricas" -ForegroundColor Green
        } else {
            $detalheRead = "Divergência: tam1=$tam1, tam2=$tam2, hash1=$hashRead1, hash2=$hashRead2 ($metricas)"
            Add-StepResult -Etapa 'read-twice' -Resultado 'FAIL' -Detalhe $detalheRead
            Write-Host "    FAIL: $detalheRead" -ForegroundColor Red
        }
    }
}

# ---------------------------------------------------------------------------
# Etapa 5: verify
# ---------------------------------------------------------------------------
if ($pularRestante) {
    Write-Host '==> [verify] Pulando (pré-requisito USB/driver não atendido).'
    Add-StepResult -Etapa 'verify' -Resultado 'SKIP' -Detalhe 'Pulado por falha em etapa anterior'
} elseif (-not $cliDisponivel) {
    Write-Host '==> [verify] ch341prog.exe não encontrado.'
    Add-StepResult -Etapa 'verify' -Resultado 'FAIL' -Detalhe "Executável não encontrado: $cli"
} elseif (-not (Test-Path -LiteralPath $read1)) {
    Write-Host '==> [verify] Pulando (read1.bin ausente).'
    Add-StepResult -Etapa 'verify' -Resultado 'SKIP' -Detalhe 'read1.bin ausente porque read-twice falhou'
} else {
    Write-Host '==> [verify] Verificando conteúdo do chip contra read1.bin...'
    $argsVerify = @('-q', '-v', $read1)
    $resVerify = Invoke-NativeCommand -ExePath $cli -Arguments $argsVerify
    Add-RawOutput -Etapa 'verify' -Comando (Format-CommandDisplay -ExePath $cli -Arguments $argsVerify) -ExitCode $resVerify.ExitCode -Linhas $resVerify.Linhas

    if ($resVerify.ExitCode -eq 0) {
        $detalheVerify = "exit=0; $([math]::Round($resVerify.Duracao.TotalSeconds, 2))s"
        Add-StepResult -Etapa 'verify' -Resultado 'PASS' -Detalhe $detalheVerify
        Write-Host "    PASS: $detalheVerify" -ForegroundColor Green
    } else {
        $resumoErro = if ($resVerify.Linhas.Count -gt 0) { ($resVerify.Linhas -join ' | ') } else { 'sem saída' }
        $detalheVerify = "exit=$($resVerify.ExitCode); $resumoErro"
        Add-StepResult -Etapa 'verify' -Resultado 'FAIL' -Detalhe $detalheVerify
        Write-Host "    FAIL: $detalheVerify" -ForegroundColor Red
    }
}

# ---------------------------------------------------------------------------
# Etapa 6: flashrom
# ---------------------------------------------------------------------------
if ($SkipFlashrom) {
    Write-Host '==> [flashrom] Pulando (-SkipFlashrom informado).'
    Add-StepResult -Etapa 'flashrom' -Resultado 'SKIP' -Detalhe 'Ignorado via -SkipFlashrom'
} elseif ($pularRestante) {
    Write-Host '==> [flashrom] Pulando (pré-requisito USB/driver não atendido).'
    Add-StepResult -Etapa 'flashrom' -Resultado 'SKIP' -Detalhe 'Pulado por falha em etapa anterior'
} elseif (-not $cliDisponivel) {
    Write-Host '==> [flashrom] ch341prog.exe não encontrado.'
    Add-StepResult -Etapa 'flashrom' -Resultado 'FAIL' -Detalhe "Executável não encontrado: $cli"
} else {
    Write-Host '==> [flashrom] Lendo chip com --engine flashrom e comparando SHA256...'
    $argsFlashrom = @('--engine', 'flashrom', '-q', '-r', $readFlashrom)
    $resFlashrom = Invoke-NativeCommand -ExePath $cli -Arguments $argsFlashrom
    Add-RawOutput -Etapa 'flashrom' -Comando (Format-CommandDisplay -ExePath $cli -Arguments $argsFlashrom) -ExitCode $resFlashrom.ExitCode -Linhas $resFlashrom.Linhas

    if ($resFlashrom.ExitCode -ne 0) {
        $resumoErro = if ($resFlashrom.Linhas.Count -gt 0) { ($resFlashrom.Linhas -join ' | ') } else { 'sem saída' }
        $detalheFlash = "exit=$($resFlashrom.ExitCode); $resumoErro"
        Add-StepResult -Etapa 'flashrom' -Resultado 'FAIL' -Detalhe $detalheFlash
        Write-Host "    FAIL: $detalheFlash" -ForegroundColor Red
    } elseif (-not (Test-Path -LiteralPath $readFlashrom)) {
        $detalheFlash = 'read-flashrom.bin não foi criado em disco'
        Add-StepResult -Etapa 'flashrom' -Resultado 'FAIL' -Detalhe $detalheFlash
        Write-Host "    FAIL: $detalheFlash" -ForegroundColor Red
    } elseif (-not $hashRead1) {
        $detalheFlash = "exit=0 ($([math]::Round($resFlashrom.Duracao.TotalSeconds, 2))s), mas read1.bin indisponível para comparar SHA256"
        Add-StepResult -Etapa 'flashrom' -Resultado 'FAIL' -Detalhe $detalheFlash
        Write-Host "    FAIL: $detalheFlash" -ForegroundColor Red
    } else {
        $hashFlash = (Get-FileHash -LiteralPath $readFlashrom -Algorithm SHA256).Hash
        $tFlash = [math]::Round($resFlashrom.Duracao.TotalSeconds, 2)
        if ($hashFlash -eq $hashRead1) {
            $detalheFlash = "exit=0; ${tFlash}s; SHA256 igual a read1.bin ($hashFlash)"
            Add-StepResult -Etapa 'flashrom' -Resultado 'PASS' -Detalhe $detalheFlash
            Write-Host "    PASS: $detalheFlash" -ForegroundColor Green
        } else {
            $detalheFlash = "SHA256 diferente de read1.bin (flashrom=$hashFlash, read1=$hashRead1)"
            Add-StepResult -Etapa 'flashrom' -Resultado 'FAIL' -Detalhe $detalheFlash
            Write-Host "    FAIL: $detalheFlash" -ForegroundColor Red
        }
    }
}

# ---------------------------------------------------------------------------
# Tabela final no console e geração do relatório hw-report.txt (UTF-8 sem BOM)
# ---------------------------------------------------------------------------
Write-Host ''
Write-Host '================ RESUMO DO TESTE DE HARDWARE ================' -ForegroundColor Cyan
Write-Host ('{0,-12} {1,-6} {2}' -f 'Etapa', 'Status', 'Detalhe') -ForegroundColor Cyan
Write-Host ('{0,-12} {1,-6} {2}' -f '-----', '------', '-------') -ForegroundColor Cyan

foreach ($item in $resultados) {
    $cor = switch ($item.Resultado) {
        'PASS' { 'Green' }
        'FAIL' { 'Red' }
        'SKIP' { 'Yellow' }
        default { 'White' }
    }
    Write-Host ('{0,-12} ' -f $item.Etapa) -NoNewline
    Write-Host ('{0,-6} ' -f $item.Resultado) -ForegroundColor $cor -NoNewline
    Write-Host $item.Detalhe
}
Write-Host '=============================================================' -ForegroundColor Cyan

# Coleta versão do ch341prog para cabeçalho do relatório
$versaoCli = 'indisponível'
if (Test-Path -LiteralPath $cli) {
    $resVer = Invoke-NativeCommand -ExePath $cli -Arguments @('--version')
    if ($resVer.Linhas.Count -gt 0) {
        $versaoCli = ($resVer.Linhas -join ' ').Trim()
    }
}

$dataExecucao = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss zzz')
$sb = New-Object System.Text.StringBuilder
[void]$sb.AppendLine('Relatório de Teste de Hardware - ch341prog (Windows)')
[void]$sb.AppendLine("Data       : $dataExecucao")
[void]$sb.AppendLine("Bundle     : $Bundle")
[void]$sb.AppendLine("ch341prog  : $versaoCli")
[void]$sb.AppendLine("Saída      : $Out")
[void]$sb.AppendLine('')
[void]$sb.AppendLine(('{0,-12} {1,-6} {2}' -f 'Etapa', 'Status', 'Detalhe'))
[void]$sb.AppendLine(('{0,-12} {1,-6} {2}' -f '-----', '------', '-------'))
foreach ($item in $resultados) {
    [void]$sb.AppendLine(('{0,-12} {1,-6} {2}' -f $item.Etapa, $item.Resultado, $item.Detalhe))
}
[void]$sb.AppendLine('')
[void]$sb.AppendLine('================ SAÍDA BRUTA DOS COMANDOS ================')
if ($saidasBrutas.Count -eq 0) {
    [void]$sb.AppendLine('(nenhum comando nativo foi executado)')
} else {
    foreach ($cmd in $saidasBrutas) {
        [void]$sb.AppendLine('')
        [void]$sb.AppendLine("--- [$($cmd.Etapa)] ---")
        [void]$sb.AppendLine("Comando  : $($cmd.Comando)")
        [void]$sb.AppendLine("ExitCode : $($cmd.ExitCode)")
        if ($cmd.Linhas.Count -eq 0) {
            [void]$sb.AppendLine('(sem saída)')
        } else {
            foreach ($l in $cmd.Linhas) {
                [void]$sb.AppendLine($l)
            }
        }
    }
}

$reportPath = Join-Path $Out 'hw-report.txt'
$utf8SemBom = New-Object System.Text.UTF8Encoding $false
[System.IO.File]::WriteAllText($reportPath, $sb.ToString(), $utf8SemBom)
Write-Host "Relatório gravado em: $reportPath"

$houveFalha = @($resultados | Where-Object { $_.Resultado -eq 'FAIL' }).Count -gt 0
if ($houveFalha) {
    exit 1
}
exit 0
