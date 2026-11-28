# SPDX-License-Identifier: GPL-2.0-or-later
"""Ponto de entrada PyInstaller para a CLI do ch341prog no Windows."""
from __future__ import annotations

import os
import sys
from pathlib import Path


def _prepare_runtime() -> None:
    if getattr(sys, "frozen", False):
        # Garante que DLLs na raiz do executável (ex.: libusb-1.0.dll) e em
        # sys._MEIPASS sejam encontradas pelo ctypes.CDLL no Python 3.8+ Windows.
        add_dll_dir = getattr(os, "add_dll_directory", None)
        if add_dll_dir is not None:
            for candidate in (Path(sys.executable).resolve().parent, Path(getattr(sys, "_MEIPASS", ""))):
                if candidate and candidate.is_dir():
                    try:
                        add_dll_dir(str(candidate))
                    except OSError:
                        pass
    else:
        repo_root = Path(__file__).resolve().parents[2]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))

    # Evita UnicodeEncodeError em consoles Windows cp1252 ou pipes redirecionados.
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


_prepare_runtime()

from ch341prog.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
