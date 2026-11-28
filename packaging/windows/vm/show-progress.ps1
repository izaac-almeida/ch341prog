#!/usr/bin/env pwsh
# SPDX-License-Identifier: GPL-2.0-or-later
# Painel ao vivo no terminal para acompanhar o build Windows (ch341prog) na VM.

param(
    [string]$Root = 'C:\ch341prog-build'
)

# Configura codificação UTF-8 e aparência inicial da janela (compatível com PowerShell 5.1 / conhost)
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}
try { [Console]::Title = 'ch341prog — build Windows' } catch {}
try { [Console]::CursorVisible = $false } catch {}

$logPath    = Join-Path $Root 'build.log'
$statusPath = Join-Path $Root 'status.txt'
$outDir     = Join-Path $Root 'out'

# Etapas esperadas em ordem, conforme emitidas por build-in-guest.ps1
$stageNames = @(
    'msys2-install',
    'msys2-update',
    'pacman-deps',
    'tests',
    'pyinstaller',
    'smoke',
    'zip',
    'installer',
    'output'
)

$spinnerChars = @('|', '/', '-', '\')
$maxLogBuffer = 200

# Estado do acompanhamento
$script:startTime    = Get-Date
$script:hasLogStart  = $false
$script:lastPos      = [long]0
$script:partialLine  = ''
$script:logLines     = New-Object 'System.Collections.Generic.List[string]'
$script:currentStage = $null
$script:skippedMap   = @{}
$script:failedStage  = $null
$script:tick         = 0

function Reset-BuildState {
    # Reinicia o estado quando um novo build começa (arquivo encolheu ou foi recriado)
    $script:startTime    = Get-Date
    $script:hasLogStart  = $false
    $script:lastPos      = [long]0
    $script:partialLine  = ''
    $script:logLines.Clear()
    $script:currentStage = $null
    $script:skippedMap   = @{}
    $script:failedStage  = $null
    try { Clear-Host } catch {}
}

function Clean-LogLine {
    param([string]$Line)
    if ($null -eq $Line) { return '' }

    # Remove CR final (típico de CRLF) antes de tratar barras de progresso com \r
    $clean = $Line.TrimEnd("`r")
    $lastCr = $clean.LastIndexOf("`r")
    if ($lastCr -ge 0) {
        $clean = $clean.Substring($lastCr + 1)
    }

    # Substitui tabulações por espaços e remove caracteres de controle restantes
    $clean = $clean.Replace("`t", '    ')
    $clean = [regex]::Replace($clean, '[\x00-\x1F\x7F]', '')
    return $clean
}

function Update-StateFromLine {
    param([string]$Line)
    if ([string]::IsNullOrWhiteSpace($Line)) { return }

    # Tenta capturar o horário de início do cabeçalho padrão do Start-Transcript (en-US / pt-BR)
    if (-not $script:hasLogStart -and $Line -match '(Start time|Hora de in[ií]cio):\s*(\d{14})') {
        try {
            $parsed = [datetime]::ParseExact($Matches[2], 'yyyyMMddHHmmss', $null)
            $script:startTime   = $parsed
            $script:hasLogStart = $true
        } catch {}
    }

    # Detecta entrada em uma etapa: "==> [etapa] ..."
    if ($Line -match '==>\s*\[([a-z0-9-]+)\]') {
        $stage = $Matches[1]
        if ($stageNames -contains $stage) {
            $script:currentStage = $stage
        }
    }

    # Detecta etapas puladas conforme mensagens de build-in-guest.ps1
    if ($Line -match 'pulando msys2-install') {
        $script:skippedMap['msys2-install'] = $true
    }
    if ($Line -match 'pulando msys2-update') {
        $script:skippedMap['msys2-update'] = $true
    }
    if ($Line -match '\[-SkipTests\]') {
        $script:skippedMap['tests'] = $true
    }
    if ($Line -match '\[-SkipInstaller\]') {
        $script:skippedMap['installer'] = $true
    }
}

function Read-LogIncremental {
    if (-not (Test-Path -LiteralPath $logPath)) {
        if ($script:lastPos -gt 0) {
            Reset-BuildState
        }
        return
    }

    $fs = $null
    $sr = $null
    try {
        # Abre com FileShare.ReadWrite para nunca bloquear o transcript em andamento
        $fs = New-Object System.IO.FileStream(
            $logPath,
            [System.IO.FileMode]::Open,
            [System.IO.FileAccess]::Read,
            [System.IO.FileShare]::ReadWrite
        )

        # Se o arquivo encolheu, trata como um novo build
        if ($fs.Length -lt $script:lastPos) {
            Reset-BuildState
        }

        if ($fs.Length -eq $script:lastPos) {
            return
        }

        $null = $fs.Seek($script:lastPos, [System.IO.SeekOrigin]::Begin)
        $sr = New-Object System.IO.StreamReader($fs, [System.Text.Encoding]::UTF8, $true, 4096, $true)
        $chunk = $sr.ReadToEnd()
        $script:lastPos = $fs.Position

        if ([string]::IsNullOrEmpty($chunk)) { return }

        $combined = $script:partialLine + $chunk
        $parts = $combined -split "`n"

        # A última parte fica pendente até receber o próximo "\n"
        for ($i = 0; $i -lt ($parts.Count - 1); $i++) {
            $cleaned = Clean-LogLine $parts[$i]
            Update-StateFromLine $cleaned
            if (-not [string]::IsNullOrWhiteSpace($cleaned)) {
                $script:logLines.Add($cleaned)
                while ($script:logLines.Count -gt $maxLogBuffer) {
                    $script:logLines.RemoveAt(0)
                }
            }
        }
        $script:partialLine = $parts[$parts.Count - 1]
    }
    finally {
        if ($null -ne $sr) { try { $sr.Dispose() } catch {} }
        if ($null -ne $fs) { try { $fs.Dispose() } catch {} }
    }
}

function Get-ConsoleDimensions {
    try {
        $size = $Host.UI.RawUI.WindowSize
        return @{
            Width  = [Math]::Max(40, [int]$size.Width)
            Height = [Math]::Max(20, [int]$size.Height)
        }
    } catch {
        return @{ Width = 80; Height = 25 }
    }
}

function Write-ClippedLine {
    param(
        [string]$Text,
        [int]$Width,
        [ConsoleColor]$Color = [ConsoleColor]::Gray,
        [switch]$NoNewline
    )
    $maxLen = [Math]::Max(1, $Width - 1)
    if ($null -eq $Text) { $Text = '' }
    if ($Text.Length -gt $maxLen) {
        $Text = $Text.Substring(0, $maxLen)
    }
    $padded = $Text.PadRight($maxLen)
    if ($NoNewline) {
        Write-Host -NoNewline -ForegroundColor $Color $padded
    } else {
        Write-Host -ForegroundColor $Color $padded
    }
}

function Write-StageRow {
    param(
        [string]$Icon,
        [ConsoleColor]$IconColor,
        [string]$Name,
        [ConsoleColor]$TextColor,
        [string]$Suffix,
        [int]$Width
    )
    $maxLen     = [Math]::Max(1, $Width - 1)
    # O console conta ✔/✘/↷ como 1 célula, mas o Windows Terminal desenha o glifo largo,
    # invadindo a célula seguinte: 2 espaços depois de qualquer ícone mantêm o texto alinhado
    # e ainda deixam folga visível.
    $prefix     = "  $Icon  "
    $prefixCols = $prefix.Length
    $body       = "$Name$Suffix"
    $total      = $prefixCols + $body.Length
    if ($total -gt $maxLen) {
        $avail = [Math]::Max(0, $maxLen - $prefixCols)
        $body  = $body.Substring(0, $avail)
    }
    $padLen = [Math]::Max(0, $maxLen - ($prefixCols + $body.Length))

    Write-Host -NoNewline -ForegroundColor $IconColor $prefix
    Write-Host -ForegroundColor $TextColor ($body + (' ' * $padLen))
}

function Render-Panel {
    param([string]$StatusText)

    $dims   = Get-ConsoleDimensions
    $width  = $dims.Width
    $height = $dims.Height
    $maxLen = $width - 1

    $isFinished = -not [string]::IsNullOrWhiteSpace($StatusText)
    $isOk       = $isFinished -and ($StatusText.Trim() -eq 'OK')
    $isFail     = $isFinished -and (-not $isOk)

    $failMsg = ''
    if ($isFail) {
        $trimmed = $StatusText.Trim()
        if ($trimmed -match '^FAIL:\s*([^:]+):\s*(.*)$') {
            $script:failedStage = $Matches[1].Trim()
            $failMsg = $Matches[2].Trim()
        } else {
            $failMsg = $trimmed
        }
    }

    try { [Console]::SetCursorPosition(0, 0) } catch {}
    $rowsUsed = 0

    # Cabeçalho: título, hora de início e tempo decorrido mm:ss
    $elapsed = (Get-Date) - $script:startTime
    if ($elapsed.TotalSeconds -lt 0) { $elapsed = [TimeSpan]::Zero }
    $mins = [int][Math]::Floor($elapsed.TotalMinutes)
    $secs = $elapsed.Seconds
    $elapsedStr = '{0:00}:{1:00}' -f $mins, $secs
    $startStr   = $script:startTime.ToString('HH:mm:ss')

    $headerColor = if ($isOk) { [ConsoleColor]::Green } elseif ($isFail) { [ConsoleColor]::Red } else { [ConsoleColor]::Cyan }
    $headerText  = "ch341prog · build Windows x64   |   Início: $startStr   |   Decorrido: $elapsedStr"
    Write-ClippedLine -Text $headerText -Width $width -Color $headerColor
    $rowsUsed++

    Write-ClippedLine -Text ('─' * [Math]::Min(78, $maxLen)) -Width $width -Color DarkGray
    $rowsUsed++

    # Índice da etapa atual para determinar concluídas vs pendentes
    $currentIdx = -1
    if ($null -ne $script:currentStage) {
        $currentIdx = [Array]::IndexOf($stageNames, $script:currentStage)
    }

    $completedCount = 0
    $spinChar = $spinnerChars[$script:tick % $spinnerChars.Count]

    for ($i = 0; $i -lt $stageNames.Count; $i++) {
        $name = $stageNames[$i]
        $isSkipped = $script:skippedMap.ContainsKey($name) -and $script:skippedMap[$name]

        if ($isOk) {
            if ($isSkipped) {
                Write-StageRow -Icon '↷' -IconColor DarkGray -Name $name -TextColor DarkGray -Suffix ' (pulada)' -Width $width
            } else {
                Write-StageRow -Icon '✔' -IconColor Green -Name $name -TextColor Green -Suffix '' -Width $width
            }
            $completedCount++
        }
        elseif ($isFail -and $script:failedStage -eq $name) {
            Write-StageRow -Icon '✘' -IconColor Red -Name $name -TextColor Red -Suffix ' (falhou)' -Width $width
        }
        elseif ($isSkipped) {
            Write-StageRow -Icon '↷' -IconColor DarkGray -Name $name -TextColor DarkGray -Suffix ' (pulada)' -Width $width
            if ($currentIdx -gt $i -or $isFail) {
                $completedCount++
            }
        }
        elseif ($currentIdx -ge 0 -and $i -lt $currentIdx) {
            Write-StageRow -Icon '✔' -IconColor Green -Name $name -TextColor Green -Suffix '' -Width $width
            $completedCount++
        }
        elseif ($currentIdx -eq $i -and (-not $isFinished)) {
            Write-StageRow -Icon $spinChar -IconColor Yellow -Name $name -TextColor Yellow -Suffix ' ...' -Width $width
        }
        else {
            $iconCol = if ($isOk) { [ConsoleColor]::Green } else { [ConsoleColor]::Gray }
            Write-StageRow -Icon '·' -IconColor DarkGray -Name $name -TextColor $iconCol -Suffix '' -Width $width
        }
        $rowsUsed++
    }

    # Barra de progresso das etapas
    $totalStages = $stageNames.Count
    $barWidth    = 18
    $filled      = [int][Math]::Round(($completedCount / [double]$totalStages) * $barWidth)
    $filled      = [Math]::Max(0, [Math]::Min($barWidth, $filled))
    $empty       = $barWidth - $filled
    $barStr      = ('[' + ([string][char]0x2588 * $filled) + ([string][char]0x2591 * $empty) + "] $completedCount/$totalStages")
    $barColor    = if ($isOk) { [ConsoleColor]::Green } elseif ($isFail) { [ConsoleColor]::Red } else { [ConsoleColor]::Cyan }

    Write-ClippedLine -Text "Progresso: $barStr" -Width $width -Color $barColor
    $rowsUsed++

    Write-ClippedLine -Text ('─' * [Math]::Min(78, $maxLen)) -Width $width -Color DarkGray
    $rowsUsed++

    # Área final (quando status.txt existe) ou últimas linhas do log
    if ($isOk) {
        Write-ClippedLine -Text '  ==============================' -Width $width -Color Green
        Write-ClippedLine -Text '           BUILD OK' -Width $width -Color Green
        Write-ClippedLine -Text '  ==============================' -Width $width -Color Green
        $rowsUsed += 3

        if (Test-Path -LiteralPath $outDir) {
            Write-ClippedLine -Text "Arquivos em ${outDir}:" -Width $width -Color Green
            $rowsUsed++
            $outFiles = @(Get-ChildItem -LiteralPath $outDir -File -ErrorAction SilentlyContinue | Sort-Object Name)
            if ($outFiles.Count -eq 0) {
                Write-ClippedLine -Text '  (nenhum arquivo encontrado)' -Width $width -Color DarkGray
                $rowsUsed++
            } else {
                foreach ($f in $outFiles) {
                    if ($rowsUsed -ge ($height - 2)) { break }
                    $mb = '{0:N2} MB' -f ($f.Length / 1MB)
                    Write-ClippedLine -Text ("  • {0} ({1})" -f $f.Name, $mb) -Width $width -Color Green
                    $rowsUsed++
                }
            }
        }
    }
    elseif ($isFail) {
        Write-ClippedLine -Text '  ==============================' -Width $width -Color Red
        Write-ClippedLine -Text "  ✘ BUILD FALHOU ($($script:failedStage))" -Width $width -Color Red
        Write-ClippedLine -Text '  ==============================' -Width $width -Color Red
        $rowsUsed += 3
        if (-not [string]::IsNullOrWhiteSpace($failMsg)) {
            Write-ClippedLine -Text "  Erro: $failMsg" -Width $width -Color Red
            $rowsUsed++
        }
    }

    # Exibe as últimas N linhas do log no espaço restante (mínimo 5 quando em andamento)
    $remainingRows = $height - 1 - $rowsUsed
    if (-not $isFinished) {
        $nLines = [Math]::Max(5, $remainingRows)
    } else {
        $nLines = [Math]::Max(0, $remainingRows)
    }

    if ($nLines -gt 0) {
        $displayLines = New-Object 'System.Collections.Generic.List[string]'
        foreach ($l in $script:logLines) { $displayLines.Add($l) }
        if (-not [string]::IsNullOrWhiteSpace($script:partialLine)) {
            $cleanedPartial = Clean-LogLine $script:partialLine
            if (-not [string]::IsNullOrWhiteSpace($cleanedPartial)) {
                $displayLines.Add($cleanedPartial)
            }
        }

        if ($displayLines.Count -eq 0) {
            if (-not (Test-Path -LiteralPath $logPath)) {
                Write-ClippedLine -Text "Aguardando criação de $logPath ..." -Width $width -Color DarkGray
                $rowsUsed++
            }
        } else {
            $takeCount = [Math]::Min($nLines, $displayLines.Count)
            $startIdx  = $displayLines.Count - $takeCount
            for ($j = $startIdx; $j -lt $displayLines.Count; $j++) {
                if ($rowsUsed -ge ($height - 1)) { break }
                $lineColor = if ($isOk) { [ConsoleColor]::Green } else { [ConsoleColor]::Gray }
                Write-ClippedLine -Text $displayLines[$j] -Width $width -Color $lineColor
                $rowsUsed++
            }
        }
    }

    # Preenche linhas restantes com espaços para limpar restos de quadros anteriores sem piscar
    while ($rowsUsed -lt ($height - 1)) {
        Write-ClippedLine -Text '' -Width $width -Color Gray
        $rowsUsed++
    }
    if ($rowsUsed -eq ($height - 1)) {
        Write-ClippedLine -Text '' -Width $width -Color Gray -NoNewline
    }
}

try {
    try { Clear-Host } catch {}

    while ($true) {
        $statusText = $null
        try {
            Read-LogIncremental

            if (Test-Path -LiteralPath $statusPath) {
                try {
                    $statusText = [System.IO.File]::ReadAllText($statusPath, [System.Text.Encoding]::UTF8)
                } catch {}
            }

            Render-Panel -StatusText $statusText
            $script:tick++
        } catch {
            # Mantém o painel ativo mesmo diante de erros transitórios de leitura/redimensionamento
        }

        if (-not [string]::IsNullOrWhiteSpace($statusText)) {
            break
        }

        Start-Sleep -Seconds 1
    }
}
finally {
    try { [Console]::CursorVisible = $true } catch {}
}

Write-Host ''
Write-Host -ForegroundColor Cyan 'Pressione qualquer tecla para fechar...'
try {
    $null = [Console]::ReadKey($true)
} catch {
    $null = Read-Host
}
