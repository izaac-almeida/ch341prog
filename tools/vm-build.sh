#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Gera a build Windows x64 numa VM Windows local, por SSH (OpenSSH Server do Windows).
#
# Uso: tools/vm-build.sh [-k CHAVE] [-o SAIDA] [-- ARGS_DO_PS1] USUARIO@HOST
#   -k CHAVE  chave SSH (padrão: ~/.ssh/ch341-vm)
#   -o SAIDA  pasta local para o ZIP/instalador (padrão: dist/windows-vm)
#   Depois de "--", os argumentos vão para build-in-guest.ps1 (ex.: -SkipInstaller).
#
# O shell padrão do sshd no Windows deve ser o PowerShell (DefaultShell).
# O que vai para a VM: os arquivos rastreados pelo git e os novos não ignorados
# (o mesmo conjunto que o CI veria), sem .git nem dist/ e build/.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KEY="${HOME}/.ssh/ch341-vm"
OUT="$ROOT/dist/windows-vm"
GUEST_ROOT='C:\ch341prog-build'

while getopts ':k:o:h' o; do
    case $o in
        k) KEY=$OPTARG ;;
        o) OUT=$OPTARG ;;
        h) sed -n '3,12p' "$0"; exit 0 ;;
        *) echo "opção inválida: -$OPTARG" >&2; exit 2 ;;
    esac
done
shift $((OPTIND - 1))
PS_ARGS=()
TARGET=""
while (($#)); do
    if [[ $1 == -- ]]; then shift; PS_ARGS=("$@"); break; fi
    TARGET=$1; shift
done
[[ -n $TARGET ]] || { echo "uso: $0 [-k CHAVE] [-o SAIDA] USUARIO@HOST [-- ARGS]" >&2; exit 2; }

SSH_OPTS=(-i "$KEY" -o BatchMode=yes -o ConnectTimeout=10
          -o StrictHostKeyChecking=accept-new -o ServerAliveInterval=30)
gssh() { ssh "${SSH_OPTS[@]}" "$TARGET" "$@"; }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

echo "==> Empacotando o código-fonte"
(cd "$ROOT" && git ls-files -co --exclude-standard -z \
    | grep -zv -e '^dist/' -e '^build/' \
    | tar --null -T - -czf "$TMP/src.tar.gz")
du -h "$TMP/src.tar.gz" | cut -f1

echo "==> Enviando para $TARGET:$GUEST_ROOT"
gssh "New-Item -ItemType Directory -Force -Path '$GUEST_ROOT' | Out-Null; if (Test-Path '$GUEST_ROOT\src') { Remove-Item -Recurse -Force '$GUEST_ROOT\src' }; New-Item -ItemType Directory -Path '$GUEST_ROOT\src' | Out-Null"
scp -q "${SSH_OPTS[@]}" "$TMP/src.tar.gz" "$TARGET:C:/ch341prog-build/src.tar.gz"
gssh "tar -xzf '$GUEST_ROOT\src.tar.gz' -C '$GUEST_ROOT\src'; Remove-Item '$GUEST_ROOT\src.tar.gz'"

# Apaga o status do build anterior antes de abrir o painel, senão ele lê o resultado velho e fecha.
# Test-Path antes: Remove-Item de arquivo ausente sai com código 1 no ssh e o set -e para tudo.
gssh "if (Test-Path '$GUEST_ROOT\status.txt') { Remove-Item '$GUEST_ROOT\status.txt' }"

# Painel de progresso na área de trabalho da VM (só se houver alguém logado no console).
# O SSH roda numa sessão sem tela: a janela é aberta por uma tarefa agendada interativa.
gssh "\$u = \$env:USERNAME; if ((query user 2>\$null) -match \"^\W?\$u\s+console\") { Copy-Item '$GUEST_ROOT\src\packaging\windows\vm\show-progress.ps1' '$GUEST_ROOT\show-progress.ps1' -Force; \$a = New-ScheduledTaskAction -Execute powershell.exe -Argument '-NoProfile -ExecutionPolicy Bypass -File $GUEST_ROOT\show-progress.ps1'; \$p = New-ScheduledTaskPrincipal -UserId \$u -LogonType Interactive; Register-ScheduledTask -TaskName ch341-progress -Action \$a -Principal \$p -Force | Out-Null; Stop-ScheduledTask ch341-progress; Start-ScheduledTask ch341-progress; 'painel aberto na VM' } else { 'ninguém logado no console da VM: sem painel' }" || true

echo "==> Rodando build-in-guest.ps1 na VM (a primeira vez instala o MSYS2: demora)"
rc=0
gssh "powershell -NoProfile -ExecutionPolicy Bypass -File '$GUEST_ROOT\src\packaging\windows\vm\build-in-guest.ps1' -Root '$GUEST_ROOT' ${PS_ARGS[*]:-}" || rc=$?

mkdir -p "$OUT"
scp -q "${SSH_OPTS[@]}" "$TARGET:C:/ch341prog-build/build.log" "$OUT/build.log" || true
status="$(gssh "Get-Content -Raw '$GUEST_ROOT\status.txt'" 2>/dev/null | tr -d '\r' || true)"
echo "==> Status: ${status:-<sem status.txt>} (saída $rc)"
[[ $status == OK ]] || exit 1

# scp com curinga não é confiável no OpenSSH do Windows: copia arquivo por arquivo.
while IFS= read -r f; do
    f=${f%$'\r'}
    [[ -n $f ]] && scp -q "${SSH_OPTS[@]}" "$TARGET:C:/ch341prog-build/out/$f" "$OUT/"
done < <(gssh "Get-ChildItem -File '$GUEST_ROOT\out' | ForEach-Object Name")
echo "==> Artefatos em $OUT:"
ls -lh "$OUT"
