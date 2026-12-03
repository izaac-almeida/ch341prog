#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Compila o bundle Windows x64 (GUI GTK4 + CLI) do ch341prog dentro do MSYS2 UCRT64.
#
# Uso (dentro do terminal "MSYS2 UCRT64"):
#   bash packaging/windows/build-msys2.sh
#
# Variáveis opcionais:
#   SKIP_PACMAN=1  Pula a instalação de pacotes via pacman (útil em rebuilds locais).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
VENDOR_DIR="$SCRIPT_DIR/vendor"
DIST_DIR="$ROOT_DIR/dist"
BUNDLE_DIR="$DIST_DIR/ch341prog"
WORK_DIR="$ROOT_DIR/build/pyinstaller"

# 1. Garante que estamos rodando no ambiente MSYS2 UCRT64 (x64)
if [[ "${MSYSTEM:-}" != "UCRT64" ]]; then
    echo "ERRO: execute este script dentro do terminal 'MSYS2 UCRT64' (MSYSTEM atual: '${MSYSTEM:-nenhum}')." >&2
    exit 1
fi

# 2. Verifica os binários vendorizados esperados antes de iniciar o build
for bin in libusb-1.0.dll flashrom.exe zadig.exe zadig.ini; do
    if [[ ! -f "$VENDOR_DIR/$bin" ]]; then
        echo "ERRO: arquivo obrigatório não encontrado: $VENDOR_DIR/$bin" >&2
        echo "Coloque libusb-1.0.dll (x64), flashrom.exe (x64) e zadig.exe em packaging/windows/vendor/." >&2
        exit 1
    fi
done

# 3. Instala toolchain Python + PyGObject + GTK4 + ícones/SVG no MSYS2 UCRT64
if [[ "${SKIP_PACMAN:-0}" != "1" ]]; then
    echo "==> Instalando dependências MSYS2 UCRT64 via pacman..."
    pacman -S --needed --noconfirm \
        mingw-w64-ucrt-x86_64-python \
        mingw-w64-ucrt-x86_64-python-gobject \
        mingw-w64-ucrt-x86_64-python-cairo \
        mingw-w64-ucrt-x86_64-gtk4 \
        mingw-w64-ucrt-x86_64-python-pip \
        mingw-w64-ucrt-x86_64-adwaita-icon-theme \
        mingw-w64-ucrt-x86_64-hicolor-icon-theme \
        mingw-w64-ucrt-x86_64-librsvg
fi

# 4. Garante que o PyInstaller esteja instalado (pacote MSYS2 se existir, senão pip)
if ! python -m PyInstaller --version >/dev/null 2>&1; then
    echo "==> Instalando PyInstaller..."
    if pacman -Si mingw-w64-ucrt-x86_64-pyinstaller >/dev/null 2>&1; then
        pacman -S --needed --noconfirm mingw-w64-ucrt-x86_64-pyinstaller
    elif pacman -Si mingw-w64-ucrt-x86_64-python-pyinstaller >/dev/null 2>&1; then
        pacman -S --needed --noconfirm mingw-w64-ucrt-x86_64-python-pyinstaller
    else
        # Python 3.12+ no MSYS2 usa PEP 668 (EXTERNALLY-MANAGED).
        python -m pip install --upgrade --break-system-packages pyinstaller
    fi
fi

# 5. Garante que os schemas GLib estejam compilados antes do empacotamento
SCHEMAS_DIR="${MINGW_PREFIX}/share/glib-2.0/schemas"
if [[ -d "$SCHEMAS_DIR" && ! -f "$SCHEMAS_DIR/gschemas.compiled" ]]; then
    echo "==> Compilando schemas GLib em $SCHEMAS_DIR..."
    glib-compile-schemas "$SCHEMAS_DIR"
fi

# 6. Executa o PyInstaller a partir da raiz do repositório
echo "==> Empacotando ch341prog (GUI + CLI) com PyInstaller..."
cd "$ROOT_DIR"
rm -rf "$BUNDLE_DIR" "$WORK_DIR"

python -m PyInstaller \
    --noconfirm \
    --clean \
    --distpath "$DIST_DIR" \
    --workpath "$WORK_DIR" \
    "$SCRIPT_DIR/ch341prog.spec"

# 7. Verificação básica dos artefatos gerados
echo "==> Verificando estrutura do bundle em $BUNDLE_DIR..."
REQUIRED_OUTPUTS=(
    "ch341prog.exe"
    "ch341prog-gui.exe"
    "libusb-1.0.dll"
    "flashrom.exe"
    "ch341prog/data/flashrom_spi.json"
    "gi_typelibs/Gtk-4.0.typelib"
    "share/glib-2.0/schemas/gschemas.compiled"
)

for rel in "${REQUIRED_OUTPUTS[@]}"; do
    if [[ ! -f "$BUNDLE_DIR/$rel" ]]; then
        echo "ERRO: arquivo esperado ausente no bundle: $BUNDLE_DIR/$rel" >&2
        exit 1
    fi
done

echo "==> Build concluído com sucesso!"
du -sh "$BUNDLE_DIR"
ls -lh "$BUNDLE_DIR/ch341prog.exe" "$BUNDLE_DIR/ch341prog-gui.exe" "$BUNDLE_DIR/libusb-1.0.dll" "$BUNDLE_DIR/flashrom.exe"
