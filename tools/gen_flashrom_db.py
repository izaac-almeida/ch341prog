#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Gera ch341prog/data/flashrom_spi.json a partir do fonte do flashrom.

Uso: python3 tools/gen_flashrom_db.py ~/flashrom-build/flashrom

Extrai só os chips SPI NOR que o CH341A consegue identificar por JEDEC RDID
(PROBE_SPI_RDID / PROBE_SPI_RDID4): fabricante, nome, ID, tamanho, página,
tensão, opcodes de apagamento e suporte a endereço de 4 bytes.
"""
import json
import re
import sys
from pathlib import Path


def load_macros(header: Path) -> dict:
    macros = {}
    for m in re.finditer(r"^#define\s+(\w+)\s+([^\s/]+)", header.read_text(), re.M):
        macros[m.group(1)] = m.group(2)

    def resolve(v, depth=0):
        v = v.strip("()")
        if depth > 8:
            raise ValueError(v)
        if re.fullmatch(r"0x[0-9a-fA-F]+|\d+", v):
            return int(v, 0)
        if v in macros:
            return resolve(macros[v], depth + 1)
        raise ValueError(v)

    out = {}
    for k, v in macros.items():
        try:
            out[k] = resolve(v)
        except ValueError:
            pass
    return out


def split_entries(src: str):
    """Divide o array de flashchip em blocos de nível 1 ({ ... })."""
    depth = 0
    start = None
    for i, ch in enumerate(src):
        if ch == "{":
            depth += 1
            if depth == 1:  # cada arquivo flashchips/*.c é uma lista de { ... },
                start = i
        elif ch == "}":
            if depth == 1 and start is not None:
                yield src[start:i + 1]
                start = None
            depth -= 1


def cexpr(v):
    """Avalia expressões numéricas simples tipo '2 * 1024'."""
    if not re.fullmatch(r"[0-9xXa-fA-F\s*+()]+", v):
        raise ValueError(v)
    return int(eval(v, {"__builtins__": {}}))


def field(entry, name):
    m = re.search(r"\.%s\s*=\s*([^,\n]+)" % name, entry)
    return m.group(1).strip() if m else None


def main(root):
    root = Path(root).expanduser()
    macros = load_macros(root / "include" / "flashchips.h")
    chips = []
    for c in sorted((root / "flashchips").glob("*.c")):
        src = re.sub(r"/\*.*?\*/", "", c.read_text(), flags=re.S)
        src = re.sub(r"//[^\n]*", "", src)
        for e in split_entries(src):
            if "BUS_SPI" not in (field(e, "bustype") or ""):
                continue
            probe = field(e, "probe")
            if probe not in ("PROBE_SPI_RDID", "PROBE_SPI_RDID4"):
                continue
            try:
                mid = macros[field(e, "manufacture_id")]
                did = macros[field(e, "model_id")]
            except KeyError:
                continue
            name = field(e, "name").strip('"')
            vendor = field(e, "vendor").strip('"')
            size_kb = cexpr(field(e, "total_size"))
            page = field(e, "page_size")
            page = cexpr(page) if page and page[0].isdigit() else 256
            erasers = sorted(set(re.findall(r"SPI_BLOCK_ERASE_([0-9A-F]{2})", e)))
            volt = re.search(r"\.voltage\s*=\s*\{\s*(\d+)\s*,\s*(\d+)\s*\}", e)
            chips.append({
                "vendor": vendor,
                "name": name,
                "id": "%02X%04X" % (mid, did) if probe == "PROBE_SPI_RDID" else "%04X%04X" % (mid, did),
                "size": size_kb * 1024,
                "page": page,
                "vmin": int(volt.group(1)) if volt else 2700,
                "vmax": int(volt.group(2)) if volt else 3600,
                "erase": erasers,
                "4ba": "FEATURE_4BA" in e,
            })
    out = Path(__file__).resolve().parent.parent / "ch341prog" / "data" / "flashrom_spi.json"
    out.write_text(json.dumps(chips, indent=0, ensure_ascii=False))
    print(f"{len(chips)} chips -> {out}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("uso: gen_flashrom_db.py <fonte do flashrom>  (ex.: git clone https://github.com/flashrom/flashrom)")
    main(sys.argv[1])
