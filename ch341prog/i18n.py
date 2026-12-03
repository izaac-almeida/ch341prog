# SPDX-License-Identifier: GPL-2.0-or-later
"""Tradução da interface (português ↔ inglês).

O texto-fonte fica em português no código, marcado com _("..."):

    from .i18n import _
    print(_("Chip vazio."))
    raise X(_("timeout esperando o chip (SR=0x{sr:02X})").format(sr=sr))

A chave é a frase em português EXATAMENTE como no código (com os
{campos} do .format). Os catálogos em inglês ficam em data/en_*.json
({"frase pt": "english phrase"}); frase sem tradução sai em português.
Nunca use f-string dentro de _(): o texto já formatado não acha a chave.

Idioma: set_language("auto" | "pt" | "en"). "auto" usa CH341PROG_LANG,
depois o locale do sistema (pt* → português, qualquer outro → inglês).
"""
import json
import locale
import os
import sys
from pathlib import Path

LANGUAGES = {"auto": "Sistema / System", "pt": "Português", "en": "English"}

_DATA = Path(__file__).resolve().parent / "data"
_CATALOG_FILES = ("en_core.json", "en_gui.json")
_lang = None          # "pt" ou "en", resolvido
_catalog = {}


def _load_en():
    cat = {}
    for name in _CATALOG_FILES:
        p = _DATA / name
        if p.is_file():
            with open(p, encoding="utf-8") as f:
                cat.update(json.load(f))
    return cat


def system_language():
    """'pt' ou 'en' conforme o sistema (variáveis de ambiente, depois o locale)."""
    env = os.environ.get("CH341PROG_LANG", "").strip().lower()
    if env in ("pt", "en"):
        return env
    for var in ("LC_ALL", "LC_MESSAGES", "LANG", "LANGUAGE"):
        v = os.environ.get(var, "")
        if v and v not in ("C", "POSIX", "C.UTF-8"):
            return "pt" if v.lower().startswith("pt") else "en"
    if sys.platform == "win32":
        try:
            import ctypes
            lid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            return "pt" if (lid & 0x3FF) == 0x16 else "en"   # 0x16 = LANG_PORTUGUESE
        except Exception:  # noqa: BLE001
            pass
    try:
        loc = locale.getlocale()[0] or ""
    except ValueError:
        loc = ""
    return "pt" if loc.lower().startswith("pt") else "en"


def set_language(lang="auto"):
    """Define o idioma ('auto', 'pt' ou 'en') e devolve o idioma efetivo."""
    global _lang, _catalog
    lang = (lang or "auto").lower()
    if lang not in ("pt", "en"):
        lang = system_language()
    _lang = lang
    _catalog = _load_en() if lang == "en" else {}
    return _lang


def get_language():
    if _lang is None:
        set_language("auto")
    return _lang


def _(text):
    if _lang is None:
        set_language("auto")
    return _catalog.get(text, text)
