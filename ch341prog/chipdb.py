# SPDX-License-Identifier: GPL-2.0-or-later
"""Banco de chips: flashrom (SPI NOR) + NeoProgrammer Import.xml + genéricos embutidos."""
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from .i18n import _

DATA = Path(__file__).parent / "data"

KINDS = {
    "spi": "SPI NOR flash (25xx)",
    "spi_eeprom": "SPI EEPROM (25xxx/95xxx)",
    "i2c": "I2C EEPROM (24Cxx)",
    "mw": "Microwire EEPROM (93Cxx)",
}


@dataclass
class Chip:
    name: str
    vendor: str
    kind: str
    size: int
    page: int = 0
    id: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def vcc(self):
        v = self.extra.get("vcc")
        if v:
            return v
        vmax = self.extra.get("vmax")
        if vmax:
            return "1.8" if vmax < 2500 else ("5.0" if self.extra.get("vmin", 0) > 4000 else "3.3")
        return ""

    def vcc_text(self):
        """Tensão de alimentação esperada, p.ex. '3.3 V (2.7–3.6 V)'; '' se desconhecida."""
        v = self.vcc
        if not v:
            return ""
        s = f"{v} V"
        vmin, vmax = self.extra.get("vmin"), self.extra.get("vmax")
        if vmin and vmax:
            s += f" ({vmin / 1000:g}–{vmax / 1000:g} V)"
        return s

    def label(self):
        s = f"{self.vendor} {self.name}"
        sz = self.size
        s += f"  [{sz // 1024} KiB]" if sz >= 1024 else f"  [{sz} B]"
        if self.vcc == "1.8":
            s += "  1.8V!"
        return s


def _builtin():
    chips = []
    # I2C 24Cxx genéricos (mesma tabela do NeoProgrammer)
    for name, size, page, at in [
        ("24C00", 16, 1, 1), ("24C01", 128, 8, 1), ("24C02", 256, 8, 1), ("24C04", 512, 16, 2),
        ("24C08", 1024, 16, 3), ("24C16", 2048, 16, 4), ("24C32", 4096, 32, 5), ("24C64", 8192, 32, 5),
        ("24C128", 16384, 64, 5), ("24C256", 32768, 64, 5), ("24C512", 65536, 128, 5),
        ("24C1024", 131072, 256, 6), ("24C2048", 262144, 256, 7),
    ]:
        chips.append(Chip(name, "Genérico", "i2c", size, page, extra={"addrtype": at}))
    # Microwire 93Cxx
    for base, size, a8, a16 in [("93C06", 32, 6, 5), ("93C46", 128, 7, 6), ("93C56", 256, 9, 8),
                                ("93C57", 256, 8, 7), ("93C66", 512, 9, 8), ("93C76", 1024, 11, 10),
                                ("93C86", 2048, 11, 10)]:
        chips.append(Chip(f"{base} x8", "Genérico", "mw", size, 1, extra={"addrbits": a8, "org": 8}))
        chips.append(Chip(f"{base} x16", "Genérico", "mw", size, 2, extra={"addrbits": a16, "org": 16}))
    # SPI EEPROM 25xxx (página conservadora: menor entre fabricantes)
    for name, size, page in [("25010", 128, 16), ("25020", 256, 16), ("25040", 512, 16), ("25080", 1024, 16),
                             ("25160", 2048, 16), ("25320", 4096, 32), ("25640", 8192, 32),
                             ("25128", 16384, 64), ("25256", 32768, 64), ("25512", 65536, 128),
                             ("25M01", 131072, 256), ("25M02", 262144, 256)]:
        chips.append(Chip(name, "Genérico", "spi_eeprom", size, page))
    return chips


def _flashrom():
    p = DATA / "flashrom_spi.json"
    if not p.exists():
        return []
    out = []
    for c in json.loads(p.read_text()):
        out.append(Chip(c["name"], c["vendor"], "spi", c["size"], c["page"], c["id"],
                        {"erase": c["erase"], "4ba": c["4ba"], "vmin": c["vmin"], "vmax": c["vmax"],
                         "src": "flashrom"}))
    return out


def _neo(path):
    if not path.exists():
        return []
    s = path.read_text(encoding="utf-8", errors="replace")
    s = s[s.index("<chiplist>"):]
    root = ET.fromstring(s)
    out = []
    cat_kind = {"SPI_NOR": "spi", "SPI_EEPROM": "spi_eeprom", "SPI_F-RAM": "spi_eeprom",
                "I2C": "i2c", "I2C_F-RAM": "i2c", "I2C_SPD": "i2c", "Microwire": "mw"}
    for cat in root:
        kind = cat_kind.get(cat.tag)
        if not kind:
            continue
        for vend in cat:
            for c in vend:
                a = c.attrib
                if a.get("adapt") not in (None, "adapI2C", "adap93C"):
                    continue  # precisa de adaptador especial (SPI45, KB90, M35080...)
                if a.get("spicmd") or a.get("script") or a.get("dies"):
                    continue  # comandos proprietários / scripts do Neo
                name = c.tag.lstrip("_")
                extra = {"src": "neo"}
                if a.get("vcc"):
                    extra["vcc"] = a["vcc"]
                elif "1.8V" in name.upper() or "[1.8V]" in name.upper():
                    extra["vcc"] = "1.8"
                size = int(a["size"])
                pg = a.get("page", "0")
                if not pg.isdigit():
                    continue  # modos de gravação especiais (SSTW, AAI...)
                page = int(pg)
                if kind == "i2c":
                    extra["addrtype"] = int(a.get("addrtype", 1))
                    page = page or 256  # FRAM: sem página
                if kind == "spi_eeprom" and not page:
                    page = 256
                if kind == "mw":
                    m = re.search(r"_(8|16)bits$", name)
                    bits = int(a["addrbitlen"])
                    org = int(m.group(1)) if m else (16 if size > (1 << bits) else 8)
                    name = re.sub(r"_(8|16)bits$", f" x{org}", name)
                    extra.update(addrbits=bits, org=org)
                    page = org // 8
                out.append(Chip(name, vend.tag.replace("_", " "), kind, size, page,
                                a.get("id", "") if kind == "spi" else "", extra))
    return out


def _matches(chip, query):
    """Compara nome pedido com o do chip, aceitando aliases 'A/B' e o curinga
    '.' do flashrom (W25Q128.V casa W25Q128FV, W25Q128JV...)."""
    q = query.upper().replace(" ", "")
    for alias in chip.name.upper().replace(" ", "").split("/"):
        if alias == q:
            return True
        if "." in alias and re.fullmatch(re.escape(alias).replace(r"\.", "."), q):
            return True
    return False


class ChipDB:
    def __init__(self, neo_xml=None):
        chips = _flashrom()
        by_id = {}
        for c in chips:
            by_id.setdefault(c.id, []).append(c)
        builtin = _builtin()
        known = {(c.kind, c.name.upper()) for c in builtin}
        seen = set()
        for c in _neo(Path(neo_xml) if neo_xml else DATA / "neo_import.xml"):
            key = (c.kind, c.id, c.name.upper())
            if key in seen:
                continue
            seen.add(key)
            if c.kind == "spi":
                if c.id and not any(_matches(f, c.name) for f in by_id.get(c.id, [])):
                    chips.append(c)  # nome/ID que o flashrom não cobre
            elif (c.kind, c.name.upper()) not in known and c.vendor != "Generic":
                chips.append(c)
        self.chips = builtin + chips

    def by_kind(self, kind):
        return [c for c in self.chips if c.kind == kind]

    def by_id(self, hexid, kind="spi"):
        hexid = hexid.upper()
        res = [c for c in self.chips if c.kind == kind and c.id and c.id.upper() == hexid]
        # flashrom primeiro (dados mais confiáveis), depois Neo
        return sorted(res, key=lambda c: c.extra.get("src") != "flashrom")

    def find(self, name, kind=None):
        n = name.upper().replace(" ", "")
        cands = [c for c in self.chips if kind in (None, c.kind)]
        exact = [c for c in cands if _matches(c, name)]
        if exact:
            return exact[0]
        hits = [c for c in cands if n in c.name.upper().replace(" ", "")]
        if len(hits) == 1:
            return hits[0]
        if not hits:
            raise KeyError(_("chip '{name}' não encontrado (use -L para listar)").format(name=name))
        raise KeyError(_("'{name}' é ambíguo:").format(name=name) + " " + ", ".join(c.name for c in hits[:12]))

    def search(self, text, kind=None):
        t = text.upper()
        return [c for c in self.chips if kind in (None, c.kind)
                and (t in c.name.upper() or t in c.vendor.upper() or t == c.id.upper())]
