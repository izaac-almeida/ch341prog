# SPDX-License-Identifier: GPL-2.0-or-later
"""Onde procurar binários empacotados e configuração, em Linux e Windows."""
import os
import sys
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"
PKG_DIR = Path(__file__).resolve().parent


def bundle_dirs():
    """Pastas onde podem estar libusb-1.0.dll / flashrom.exe empacotados.

    - executável do PyInstaller: sys._MEIPASS e a pasta do .exe
    - rodando do fonte: packaging/windows/vendor (só faz sentido no Windows)
    """
    dirs = []
    if getattr(sys, "frozen", False):
        if hasattr(sys, "_MEIPASS"):
            dirs.append(Path(sys._MEIPASS))
        dirs.append(Path(sys.executable).resolve().parent)
    dirs.append(PKG_DIR.parent / "packaging" / "windows" / "vendor")
    return [d for d in dirs if d.is_dir()]


def find_bundled(name):
    for d in bundle_dirs():
        p = d / name
        if p.is_file():
            return p
    return None


def config_dir():
    if IS_WINDOWS:
        base = os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming"
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "ch341prog"


def is_root():
    return hasattr(os, "geteuid") and os.geteuid() == 0
