# SPDX-License-Identifier: GPL-2.0-or-later
"""Confere que todo texto marcado com _("...") tem tradução em inglês.

Varre o código com o ast: cada _(literal) precisa estar em data/en_core.json
ou data/en_gui.json, com os mesmos {campos} de formatação.
"""
import ast
import json
import os
import re
import string
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ch341prog import i18n  # noqa: E402

PKG = ROOT / "ch341prog"


def marked_strings():
    """{texto: [arquivo:linha, ...]} de todas as chamadas _("literal")."""
    found = {}
    for py in sorted(PKG.glob("*.py")):
        tree = ast.parse(py.read_text(encoding="utf-8"), str(py))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_"
                    and node.args):
                arg = node.args[0]
                where = f"{py.name}:{node.lineno}"
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    found.setdefault(arg.value, []).append(where)
                else:
                    found.setdefault(f"<não literal em {where}>", []).append(where)
    return found


def fields(s):
    return sorted(f for _, f, _, _ in string.Formatter().parse(s) if f is not None)


def catalog():
    cat = {}
    for name in ("en_core.json", "en_gui.json"):
        p = PKG / "data" / name
        if p.is_file():
            data = json.loads(p.read_text(encoding="utf-8"))
            dup = set(cat) & set(data)
            assert not dup, f"chaves repetidas nos catálogos: {sorted(dup)[:5]}"
            cat.update(data)
    return cat


class TestI18n(unittest.TestCase):
    def test_only_literals(self):
        bad = [k for k in marked_strings() if k.startswith("<não literal")]
        self.assertEqual(bad, [], "use _(\"literal\").format(...), nunca _(f\"...\") ou _(variável)")

    def test_all_translated(self):
        cat = catalog()
        missing = {k: v for k, v in marked_strings().items() if k not in cat and not k.startswith("<")}
        self.assertEqual(missing, {}, f"{len(missing)} textos sem tradução em inglês")

    def test_same_fields(self):
        bad = [k for k, v in catalog().items() if fields(k) != fields(v)]
        self.assertEqual(bad, [], "a tradução precisa ter os mesmos {campos} do original")

    def test_no_portuguese_left(self):
        # tradução idêntica ao original ou com acentos típicos = provavelmente esquecida
        pt = re.compile(r"[ãõçáéíóúâêô]", re.I)
        bad = [k for k, v in catalog().items() if pt.search(v)]
        self.assertEqual(bad, [], "tradução ainda com texto em português")

    def test_switch(self):
        try:
            self.assertEqual(i18n.set_language("pt"), "pt")
            self.assertEqual(i18n._("Chip vazio."), "Chip vazio.")
            self.assertEqual(i18n.set_language("en"), "en")
            if "Chip vazio." in catalog():
                self.assertEqual(i18n._("Chip vazio."), catalog()["Chip vazio."])
            self.assertEqual(i18n._("frase que não existe"), "frase que não existe")
        finally:
            i18n.set_language("pt")

    def test_env_override(self):
        old = os.environ.get("CH341PROG_LANG")
        try:
            os.environ["CH341PROG_LANG"] = "en"
            self.assertEqual(i18n.system_language(), "en")
            os.environ["CH341PROG_LANG"] = "pt"
            self.assertEqual(i18n.system_language(), "pt")
        finally:
            if old is None:
                os.environ.pop("CH341PROG_LANG", None)
            else:
                os.environ["CH341PROG_LANG"] = old


if __name__ == "__main__":
    unittest.main()
