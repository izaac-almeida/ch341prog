# -*- mode: python ; coding: utf-8 -*-
# SPDX-License-Identifier: GPL-2.0-or-later
"""Spec PyInstaller (Windows x64 / MSYS2 UCRT64) para o ch341prog.

Gera dois executáveis num único diretório onedir compartilhado (dist/ch341prog/):
  - ch341prog-gui.exe : GUI GTK4 (windowed, sem janela de console)
  - ch341prog.exe     : CLI (console, sem inicializar GTK/GI)

Usa contents_directory="." no PyInstaller 6+ para que a raiz do bundle coincida
com o diretório dos executáveis (sys._MEIPASS == Path(sys.executable).parent),
mantendo libusb-1.0.dll e flashrom.exe diretamente na raiz de dist/ch341prog/.
"""
from __future__ import annotations

from pathlib import Path
import sys

import PyInstaller

SPEC_DIR = Path(SPECPATH).resolve()  # noqa: F821 (injetado pelo PyInstaller)
ROOT_DIR = SPEC_DIR.parent.parent
VENDOR_DIR = SPEC_DIR / "vendor"
APP_ICON = SPEC_DIR.parent / "icons" / "ch341prog.ico"
DATA_DIR = ROOT_DIR / "ch341prog" / "data"

# No Python do MSYS2 UCRT64, sys.prefix já é o caminho nativo Windows (ex.: C:\msys64\ucrt64).
MSYS_PREFIX = Path(sys.prefix)

# ---------------------------------------------------------------------------
# 1. Binários vendorizados (obrigatórios na raiz do bundle)
# ---------------------------------------------------------------------------
REQUIRED_VENDOR_BINARIES = (
    "libusb-1.0.dll",
    "flashrom.exe",
)
vendor_binaries: list[tuple[str, str]] = []
for filename in REQUIRED_VENDOR_BINARIES:
    src = VENDOR_DIR / filename
    if not src.is_file():
        raise FileNotFoundError(
            f"Binário obrigatório ausente: {src}. "
            "Coloque libusb-1.0.dll e flashrom.exe em packaging/windows/vendor/ antes do build."
        )
    vendor_binaries.append((str(src), "."))

# Zadig (instalador do driver WinUSB) vai para driver/ como dado, sem análise de
# dependências do PyInstaller: é um executável independente (x86, UPX, assinado).
DRIVER_FILES = ("zadig.exe", "zadig.ini", "COPYING.zadig-GPL-3.0")
driver_datas: list[tuple[str, str]] = []
for filename in DRIVER_FILES:
    src = VENDOR_DIR / filename
    if not src.is_file():
        raise FileNotFoundError(f"Arquivo do Zadig ausente: {src}")
    driver_datas.append((str(src), "driver"))

# ---------------------------------------------------------------------------
# 2. Dados do pacote ch341prog/data/*
# ---------------------------------------------------------------------------
REQUIRED_DATA_FILES = (
    "flashrom_spi.json",
    "ch341prog.png",  # ícone da janela GTK
    "en_core.json",   # tradução em inglês: CLI e núcleo
    "en_gui.json",    # tradução em inglês: interface gráfica
)
# neo_import.xml (banco do NeoProgrammer) não tem licença conhecida: fica fora do
# repositório e só entra no bundle de builds pessoais com CH341PROG_INCLUDE_NEO=1.
import os as _os
OPTIONAL_DATA_FILES = ("neo_import.xml",) if _os.environ.get("CH341PROG_INCLUDE_NEO") == "1" else ()
for filename in REQUIRED_DATA_FILES:
    src = DATA_DIR / filename
    if not src.is_file():
        raise FileNotFoundError(f"Arquivo de dados obrigatório ausente: {src}")

package_datas: list[tuple[str, str]] = [
    (str(DATA_DIR / name), "ch341prog/data")
    for name in REQUIRED_DATA_FILES + OPTIONAL_DATA_FILES
    if (DATA_DIR / name).is_file()
]

# ---------------------------------------------------------------------------
# 3. Recursos GTK4 / GI / GLib / Adwaita / hicolor (complemento defensivo ao hook GI)
# ---------------------------------------------------------------------------
REQUIRED_TYPELIBS = (
    "Gtk-4.0.typelib",
    "Gdk-4.0.typelib",
    "Gsk-4.0.typelib",
    "Graphene-1.0.typelib",
    "Pango-1.0.typelib",
    "PangoCairo-1.0.typelib",
    "HarfBuzz-0.0.typelib",
    "GdkPixbuf-2.0.typelib",
    "cairo-1.0.typelib",
    "Gio-2.0.typelib",
    "GLib-2.0.typelib",
    "GObject-2.0.typelib",
    "GModule-2.0.typelib",
)
OPTIONAL_TYPELIBS = (
    "GdkWin32-4.0.typelib",
    "GioWin32-2.0.typelib",
    "PangoWin32-1.0.typelib",
    "freetype2-2.0.typelib",
)

gui_extra_datas: list[tuple[str, str]] = []
gui_extra_binaries: list[tuple[str, str]] = []

typelib_dir = MSYS_PREFIX / "lib" / "girepository-1.0"
if typelib_dir.is_dir():
    for name in REQUIRED_TYPELIBS:
        tp = typelib_dir / name
        if not tp.is_file():
            raise FileNotFoundError(f"Typelib GI ausente em {typelib_dir}: {name}")
        gui_extra_datas.append((str(tp), "gi_typelibs"))
    for name in OPTIONAL_TYPELIBS:
        tp = typelib_dir / name
        if tp.is_file():
            gui_extra_datas.append((str(tp), "gi_typelibs"))

# Schemas GLib compilados (necessários para GtkFileDialog, GtkSettings etc.)
gschemas_compiled = MSYS_PREFIX / "share" / "glib-2.0" / "schemas" / "gschemas.compiled"
if gschemas_compiled.is_file():
    gui_extra_datas.append((str(gschemas_compiled), "share/glib-2.0/schemas"))

# Ícones mínimos: tema fallback hicolor + Adwaita symbolic
icons_root = MSYS_PREFIX / "share" / "icons"


def _add_icon_tree(theme_name: str, subdirs: tuple[str, ...]) -> None:
    theme_dir = icons_root / theme_name
    if not theme_dir.is_dir():
        return
    for meta in ("index.theme", "icon-theme.cache"):
        meta_path = theme_dir / meta
        if meta_path.is_file():
            gui_extra_datas.append((str(meta_path), f"share/icons/{theme_name}"))
    for sub in subdirs:
        sub_dir = theme_dir / sub
        if not sub_dir.is_dir():
            continue
        for file_path in sub_dir.rglob("*"):
            if file_path.is_file():
                rel_parent = file_path.parent.relative_to(icons_root).as_posix()
                gui_extra_datas.append((str(file_path), f"share/icons/{rel_parent}"))


_add_icon_tree("hicolor", ("symbolic", "scalable"))
_add_icon_tree("Adwaita", ("symbolic",))

# Auxiliares Windows do GLib (usados por Gio/GLib para spawn de processos)
for helper_exe in ("gspawn-win64-helper.exe", "gspawn-win64-helper-console.exe"):
    helper_path = MSYS_PREFIX / "bin" / helper_exe
    if helper_path.is_file():
        gui_extra_binaries.append((str(helper_path), "."))

# ---------------------------------------------------------------------------
# 4. Configuração dos hooks GI e imports ocultos da GUI
# ---------------------------------------------------------------------------
GI_HOOKS_CONFIG = {
    "gi": {
        "module-versions": {
            "Gtk": "4.0",
            "Gdk": "4.0",
        },
        "icons": ["Adwaita"],
        "themes": ["Adwaita"],
    },
}

GUI_HIDDEN_IMPORTS = [
    "gi",
    "gi.repository.Gtk",
    "gi.repository.Gdk",
    "gi.repository.Gsk",
    "gi.repository.Graphene",
    "gi.repository.Pango",
    "gi.repository.PangoCairo",
    "gi.repository.HarfBuzz",
    "gi.repository.GdkPixbuf",
    "gi.repository.cairo",
    "gi.repository.Gio",
    "gi.repository.GLib",
    "gi.repository.GObject",
    "gi.repository.GModule",
]

# ---------------------------------------------------------------------------
# 5. Análises separadas (GUI e CLI) para um único COLLECT compartilhado
# ---------------------------------------------------------------------------
a_gui = Analysis(  # noqa: F821
    [str(SPEC_DIR / "entry_gui.py")],
    pathex=[str(ROOT_DIR)],
    binaries=vendor_binaries + gui_extra_binaries,
    datas=package_datas + gui_extra_datas + driver_datas,
    hiddenimports=GUI_HIDDEN_IMPORTS,
    hookspath=[],
    hooksconfig=GI_HOOKS_CONFIG,
    runtime_hooks=[],
    excludes=["tkinter", "unittest", "pydoc", "doctest"],
    noarchive=False,
    optimize=0,
)


def _keep_minimal_icons(entry: tuple[str, str, str]) -> bool:
    """Remove ícones raster legados do Adwaita coletados pelo hook, mantendo symbolic."""
    dest = entry[0].replace("\\", "/")
    prefix = "share/icons/Adwaita/"
    if not dest.startswith(prefix):
        return True
    rel = dest[len(prefix):]
    return (
        rel in ("index.theme", "icon-theme.cache")
        or rel.startswith("symbolic/")
    )


a_gui.datas = [entry for entry in a_gui.datas if _keep_minimal_icons(entry)]

a_cli = Analysis(  # noqa: F821
    [str(SPEC_DIR / "entry_cli.py")],
    pathex=[str(ROOT_DIR)],
    binaries=vendor_binaries,
    datas=package_datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["gi", "cairo", "tkinter", "unittest", "pydoc", "doctest"],
    noarchive=False,
    optimize=0,
)

pyz_gui = PYZ(a_gui.pure)  # noqa: F821
pyz_cli = PYZ(a_cli.pure)  # noqa: F821

# PyInstaller 6+ suporta contents_directory="." para manter libusb-1.0.dll,
# flashrom.exe e os executáveis na raiz de dist/ch341prog/ (sys._MEIPASS == raiz).
_PYI_MAJOR = int(PyInstaller.__version__.split(".", 1)[0])
_EXE_EXTRA = {"contents_directory": "."} if _PYI_MAJOR >= 6 else {}

exe_gui = EXE(  # noqa: F821
    pyz_gui,
    a_gui.scripts,
    [],
    exclude_binaries=True,
    name="ch341prog-gui",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(APP_ICON),
    **_EXE_EXTRA,
)

exe_cli = EXE(  # noqa: F821
    pyz_cli,
    a_cli.scripts,
    [],
    exclude_binaries=True,
    name="ch341prog",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(APP_ICON),
    **_EXE_EXTRA,
)

# Um único COLLECT deduplica automaticamente binários/dados compartilhados entre
# ch341prog-gui.exe e ch341prog.exe sem precisar de diretórios separados via MERGE.
coll = COLLECT(  # noqa: F821
    exe_gui,
    a_gui.binaries,
    a_gui.datas,
    exe_cli,
    a_cli.binaries,
    a_cli.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="ch341prog",
)
