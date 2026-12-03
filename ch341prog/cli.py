# SPDX-License-Identifier: GPL-2.0-or-later
"""CLI no estilo do flashrom para o CH341A (exemplos em epilog())."""
import argparse
import contextlib
import os
import signal
import sys
import time
import zlib

from . import APP_NAME, __version__
from .ch341 import CH341, CH341Error, I2C_SPEEDS, logic_5v_note
from .chipdb import KINDS, ChipDB
from .i18n import LANGUAGES, _, set_language
from .flashrom_backend import FlashromSpi
from .paths import IS_WINDOWS, is_root
from .memories import I2cEeprom, Microwire, SpiEeprom, SpiNor
from .usb import USBError

KIND_ALIASES = {"spi": "spi", "nor": "spi", "25": "spi",
                "spi_eeprom": "spi_eeprom", "eeprom25": "spi_eeprom", "25xxx": "spi_eeprom", "95": "spi_eeprom",
                "i2c": "i2c", "24": "i2c", "24cxx": "i2c",
                "mw": "mw", "microwire": "mw", "93": "mw", "93cxx": "mw"}


class Progress:
    def __init__(self, quiet=False):
        self.quiet = quiet or not sys.stderr.isatty()
        self.phase = None
        self.t0 = 0

    def __call__(self, phase, done, total):
        if self.quiet:
            return
        now = time.monotonic()
        if phase != self.phase:
            if self.phase is not None:
                sys.stderr.write("\n")
            self.phase, self.t0 = phase, now
        pct = 100 * done / total if total else 100
        rate = done / max(now - self.t0, 1e-3) / 1024
        bar = "#" * int(pct / 2.5)
        sys.stderr.write(f"\r{phase:<22} [{bar:<40}] {pct:5.1f}% {rate:7.1f} KiB/s")
        sys.stderr.flush()

    def end(self):
        if not self.quiet and self.phase is not None:
            sys.stderr.write("\n")
        self.phase = None


def build_parser():
    p = argparse.ArgumentParser(
        prog="ch341prog",
        description=APP_NAME + ": " + _("programador CH341A para Linux e Windows "
                                        "(SPI NOR, SPI EEPROM 25xxx, I2C 24Cxx, Microwire 93Cxx)"),
        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=epilog())
    op = p.add_mutually_exclusive_group()
    op.add_argument("-r", "--read", metavar=_("ARQ"), help=_("lê o chip para ARQ"))
    op.add_argument("-w", "--write", metavar=_("ARQ"), help=_("grava ARQ no chip (e verifica)"))
    op.add_argument("-v", "--verify", metavar=_("ARQ"), help=_("compara o chip com ARQ"))
    op.add_argument("-E", "--erase", action="store_true", help=_("apaga o chip"))
    op.add_argument("--blank", action="store_true", help=_("checa se está vazio (tudo 0xFF)"))
    op.add_argument("-L", "--list", action="store_true", help=_("lista chips suportados"))
    op.add_argument("--scan", action="store_true", help=_("varre o barramento I2C"))
    op.add_argument("--status", action="store_true", help=_("mostra os status registers (SPI NOR)"))
    p.add_argument("--engine", default="ch341prog", choices=["ch341prog", "flashrom"],
                   help=_("SPI NOR: motor próprio (padrão) ou o flashrom instalado"))
    p.add_argument("-t", "--type", default="spi", help=_("spi (padrão) | spi_eeprom | i2c | mw"))
    p.add_argument("-c", "--chip", help=_("nome do chip (obrigatório fora de SPI NOR)"))
    p.add_argument("-n", "--noverify", action="store_true", help=_("não verifica depois de gravar"))
    p.add_argument("--erase-first", action="store_true",
                   help=_("SPI NOR: apaga o chip inteiro antes de gravar (em vez de só os setores alterados)"))
    p.add_argument("--force", action="store_true", help=_("aceita arquivo de tamanho diferente (preenche com 0xFF/corta) e grava/apaga "
                           "mesmo com leituras instáveis na detecção"))
    p.add_argument("--speed", default="100k", choices=list(I2C_SPEEDS), help=_("clock I2C/stream (padrão 100k)"))
    p.add_argument("--addr", default="0x50", help=_("endereço I2C de 7 bits (padrão 0x50)"))
    p.add_argument("--mw-le", action="store_true", help=_("Microwire x16: salvar palavras little-endian"))
    p.add_argument("--neo-xml", help=_("Import.xml alternativo do NeoProgrammer"))
    p.add_argument("-q", "--quiet", action="store_true", help=_("sem barra de progresso"))
    p.add_argument("--lang", default="auto", choices=list(LANGUAGES),
                   help=_("idioma das mensagens: auto (do sistema), pt ou en"))
    p.add_argument("-V", "--version", action="version", version=f"{APP_NAME} (ch341prog) {__version__}")
    return p


def epilog():
    return _("""Exemplos:
  ch341prog                         detecta chip SPI
  ch341prog -r dump.bin             lê (SPI, chip pelo JEDEC ID)
  ch341prog -w bios.bin             grava só o que mudou + verifica
  ch341prog -v bios.bin             verifica
  ch341prog -E                      apaga
  ch341prog -t i2c -c 24C02 -r eeprom.bin
  ch341prog -t mw -c "93C66 x16" -r x.bin
  ch341prog -L -t i2c               lista chips
  ch341prog --scan                  procura dispositivos I2C
  ch341prog --lang en               mensagens em inglês""")


def _lang_from_argv(argv):
    """Lê --lang antes do argparse: a própria ajuda (-h) já sai no idioma pedido."""
    for i, a in enumerate(argv):
        if a == "--lang" and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith("--lang="):
            return a.split("=", 1)[1]
    return "auto"


def make_memory(dev, kind, chip, db, args):
    if kind == "spi":
        return SpiNor(dev, chip, db)
    if kind == "spi_eeprom":
        return SpiEeprom(dev, chip)
    if kind == "i2c":
        return I2cEeprom(dev, chip, addr=int(args.addr, 0))
    return Microwire(dev, chip, little_endian=args.mw_le)


def load_file(path, size, force):
    with open(path, "rb") as f:
        data = f.read()
    if len(data) != size:
        if not force:
            raise SystemExit(_("erro: {path} tem {n} bytes e o chip {size}; use --force para ajustar").format(
                path=path, n=len(data), size=size))
        data = data[:size] + b"\xff" * max(0, size - len(data))
    return data


def list_chips(db, kind):
    for c in sorted(db.by_kind(kind), key=lambda c: (c.vendor.upper(), c.name)):
        size = f"{c.size // 1024} KiB" if c.size >= 1024 else f"{c.size} B"
        print(f"{c.vendor:<16} {c.name:<36} {size:>10}  {c.id or '-':<8} {c.vcc or '':>4}"
              f"  {c.extra.get('src') or _('genérico')}")


def run(args, transport=None):
    kind = KIND_ALIASES.get(args.type.lower())
    if not kind:
        raise SystemExit(_("erro: tipo '{type}' desconhecido; use: {kinds}").format(type=args.type, kinds=", ".join(KINDS)))
    db = ChipDB(args.neo_xml)

    if args.list:
        list_chips(db, kind)
        return 0

    chip = None
    if args.chip:
        try:
            chip = db.find(args.chip, kind)
        except KeyError as e:
            raise SystemExit(_("erro:") + " " + str(e.args[0]))

    if chip is None and kind != "spi" and not args.scan:
        raise SystemExit(_("erro: o tipo '{kind}' não tem ID; escolha o chip com -c (veja -L -t {kind})").format(kind=kind))

    use_flashrom = args.engine == "flashrom"
    if use_flashrom:
        if kind != "spi":
            raise SystemExit(_("erro: o motor flashrom só faz SPI NOR; use --engine ch341prog para este tipo"))
        if args.scan or args.status:
            raise SystemExit(_("erro: --scan/--status só no motor ch341prog"))

    prog = Progress(args.quiet)
    # com o flashrom o dispositivo é aberto por ele; o ch341prog não pode segurar o USB
    ctx = contextlib.nullcontext(None) if use_flashrom else CH341(transport, i2c_speed=args.speed)
    with ctx as dev:
        if use_flashrom:
            print(_("Motor flashrom ({kind})").format(kind=KINDS[kind]))
        else:
            print(_("CH341A aberto ({kind}, clock {speed})").format(kind=KINDS[kind], speed=args.speed))
            print(logic_5v_note(), file=sys.stderr)
        if args.scan:
            found = dev.i2c_scan()
            print(_("dispositivos I2C:"), ", ".join(f"0x{a:02X}" for a in found) or _("nenhum"))
            return 0 if found else 1

        mem = FlashromSpi(chip, db) if use_flashrom else make_memory(dev, kind, chip, db, args)
        if isinstance(mem, SpiNor):
            mem.allow_unstable = args.force
        print(_("Encontrado:"), mem.detect())
        if mem.chip is not None:
            print(_("Tensão do chip:"), mem.chip.vcc_text() or _("não informada"))
        if kind == "spi" and mem.chip.vcc == "1.8":
            print(_("ATENÇÃO: chip de 1.8 V; use adaptador de 1.8 V (o CH341A padrão fornece 3.3 V)"))

        if args.status:
            if kind != "spi":
                raise SystemExit(_("erro: --status só para SPI NOR"))
            sr1 = mem.status()
            sr2 = mem.cmd(mem.RDSR2, rx=1)[0]
            sr3 = mem.cmd(0x15, rx=1)[0]
            print(f"SR1=0x{sr1:02X}  SR2=0x{sr2:02X}  SR3=0x{sr3:02X}  "
                  f"BP={(sr1 >> 2) & 7} TB={(sr1 >> 5) & 1} SRP={(sr1 >> 7) & 1} QE={(sr2 >> 1) & 1}")
            return 0

        if args.read:
            t0 = time.monotonic()
            data = mem.read(prog)
            prog.end()
            with open(args.read, "wb") as f:
                f.write(data)
            print(_("Lido {n} bytes em {t:.1f} s -> {path} (CRC32 {crc:08X})").format(
                n=len(data), t=time.monotonic() - t0, path=args.read, crc=zlib.crc32(data)))
            return 0

        if args.erase:
            mem.erase(prog)
            prog.end()
            print(_("Apagado. Verificando..."))
            ok = mem.blank_check(prog)
            prog.end()
            print(_("Chip vazio.") if ok else _("FALHA: ainda há bytes diferentes de 0xFF"))
            return 0 if ok else 3

        if args.blank:
            ok = mem.blank_check(prog)
            prog.end()
            print(_("Chip vazio.") if ok else _("Chip NÃO está vazio."))
            return 0 if ok else 3

        if args.write or args.verify:
            path = args.write or args.verify
            data = load_file(path, mem.size, args.force)
            if args.write:
                t0 = time.monotonic()
                if kind == "spi":
                    mem.write(data, prog, erase_first=args.erase_first)
                else:
                    current = mem.read(lambda ph, d, t: prog(_("lendo conteúdo atual"), d, t))
                    mem.write(data, prog, current=current)
                prog.end()
                print(_("Gravado em {t:.1f} s.").format(t=time.monotonic() - t0))
                if args.noverify:
                    return 0
            diffs = mem.verify(data, prog)
            prog.end()
            if diffs:
                print(_("VERIFICAÇÃO FALHOU, primeiros offsets diferentes:") + " "
                      + ", ".join(f"0x{o:X}" for o in diffs))
                return 3
            print(_("Verificado OK (CRC32 {crc:08X}).").format(crc=zlib.crc32(data)))
            return 0
    return 0


def _signals_to_interrupt():
    """SIGTERM/SIGHUP viram KeyboardInterrupt: o `with CH341()` fecha e solta os pinos."""
    def handler(signum, _frame):
        raise KeyboardInterrupt(signum)
    for name in ("SIGTERM", "SIGHUP", "SIGBREAK"):
        sig = getattr(signal, name, None)
        if sig is not None:
            try:
                signal.signal(sig, handler)
            except (ValueError, OSError):  # fora da thread principal
                pass


def main(argv=None, transport=None):
    # console do Windows (cp1252/cp850) não pode derrubar a CLI por causa de um caractere
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    set_language(_lang_from_argv(sys.argv[1:] if argv is None else argv))
    args = build_parser().parse_args(argv)
    _signals_to_interrupt()
    try:
        return run(args, transport)
    except KeyboardInterrupt:
        print("\n" + _("interrompido"), file=sys.stderr)
        return 130
    except (CH341Error, USBError, OSError) as e:  # MemoryError_ do flashrom herda CH341Error
        print("\n" + _("erro:") + f" {e}", file=sys.stderr)
        if isinstance(e, USBError) and e.code == -3 and not IS_WINDOWS and not is_root():
            print(_("dica:") + " sudo cp 99-ch341a.rules /etc/udev/rules.d/ && sudo udevadm control --reload",
                  file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
