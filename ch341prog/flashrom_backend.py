# SPDX-License-Identifier: GPL-2.0-or-later
"""Motor flashrom: SPI NOR via o binário `flashrom -p ch341a_spi`.

Mesma interface das classes de memories.py, para a CLI e a GUI trocarem de
motor sem mudar nada. Usa o flashrom instalado (não precisa da libflashrom):
ganha o tratamento especial de chips do flashrom (SST AAI, SFDP, proteção por
faixa, unlock específico de cada fabricante...).

Enquanto este motor roda, o ch341prog NÃO abre o CH341A: o flashrom abre o
dispositivo sozinho.
"""
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .chipdb import Chip
from .paths import IS_WINDOWS, find_bundled
from .i18n import _
from .memories import Memory, MemoryError_, _noprog

PROGRESS_RE = re.compile(rb"\[(READ|WRITE|ERASE|VERIFY):\s*(\d+)%\]")
FOUND_RE = re.compile(r'Found (.+?) flash chip "(.+?)" \((\d+) kB, ([^)]+)\)')
MULTI_RE = re.compile(r"Multiple flash chip definitions match the detected chip\(s\): (.+)")
VERIFY_FAIL_RE = re.compile(r"FAILED at 0x([0-9a-fA-F]+)!")
def _phase(tag):
    """Nome da fase do progresso do flashrom, no idioma atual."""
    return {b"READ": _("lendo (flashrom)"), b"WRITE": _("gravando (flashrom)"),
            b"ERASE": _("apagando (flashrom)"), b"VERIFY": _("verificando (flashrom)")}[tag]


def flashrom_path():
    """flashrom empacotado (Windows) tem prioridade; senão o do PATH."""
    if IS_WINDOWS:
        bundled = find_bundled("flashrom.exe")
        if bundled:
            return str(bundled)
    return shutil.which("flashrom")


def available():
    return flashrom_path() is not None


class FlashromSpi(Memory):
    def __init__(self, chip=None, chipdb=None, programmer="ch341a_spi", binary=None):
        self.binary = binary or flashrom_path()
        if not self.binary:
            raise MemoryError_(_("flashrom não está instalado (pacote 'flashrom')"))
        if chip is not None and chip.extra.get("src") != "flashrom":
            raise MemoryError_(_("{name} vem do banco do NeoProgrammer e o flashrom não o conhece; "
                                 "use o motor ch341prog ou deixe em Auto").format(name=chip.name))
        self.chip = chip
        self.db = chipdb
        self.programmer = programmer
        self.size = chip.size if chip else 0
        self._chipname = chip.name if chip else None

    # ------------------------------------------------------------ execução
    def _argv(self):
        """binary pode ser um caminho ou uma lista (ex.: [python, script] nos testes)."""
        return list(self.binary) if isinstance(self.binary, (list, tuple)) else [self.binary]

    def _run(self, args, progress=_noprog, check=True):
        cmd = self._argv() + ["-p", self.programmer]
        if self._chipname:
            cmd += ["-c", self._chipname]
        cmd += args
        env = dict(os.environ, LC_ALL="C")  # mensagens em inglês para o parser
        # no Windows, sem isto a GUI (sem console) abre uma janela preta por chamada
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if IS_WINDOWS else 0
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env,
                                creationflags=flags)
        out = bytearray()
        last = None
        carry = b""  # fim do bloco anterior: uma marcação pode vir cortada entre dois read1
        with proc.stdout:
            while True:
                chunk = proc.stdout.read1(4096)
                if not chunk:
                    break
                out += chunk
                window = carry + chunk
                for m in PROGRESS_RE.finditer(window):
                    cur = (m.group(1), int(m.group(2)))
                    if cur != last:
                        last = cur
                        total = self.size or 100
                        progress(_phase(cur[0]), total * cur[1] // 100, total)
                carry = window[-24:]
        rc = proc.wait()
        text = out.replace(b"\b", b"").decode("utf-8", "replace")
        if check and rc != 0:
            raise MemoryError_(_("flashrom falhou:") + " " + self._tail(text))
        return rc, text

    @staticmethod
    def _tail(text, n=4):
        lines = [l.strip() for l in text.splitlines()
                 if l.strip() and not l.startswith(("flashrom v", "flashrom is free"))
                 and "[READ:" not in l and "[WRITE:" not in l and "[ERASE:" not in l]
        return " | ".join(lines[-n:]) or "sem mensagem"

    # ------------------------------------------------------------ detecção
    def detect(self):
        rc, text = self._run(["--flash-size"], check=False)
        multi = MULTI_RE.search(text)
        if rc != 0 and multi and not self._chipname:
            # vários chips do flashrom com o mesmo ID: usa o primeiro, como faria quem escolhe -c
            names = re.findall(r'"([^"]+)"', multi.group(1))
            self._chipname = names[0]
            rc, text = self._run(["--flash-size"], check=False)
            extra = "\n  " + _("mesmo ID no flashrom: {others} (usando {used}; escolha outro na lista se precisar)").format(
                others=", ".join(names[1:]), used=names[0])
        else:
            extra = ""
        if rc != 0:
            raise MemoryError_(_("flashrom não identificou o chip:") + " " + self._tail(text))
        m = FOUND_RE.search(text)
        if not m:
            raise MemoryError_(_("saída inesperada do flashrom:") + " " + self._tail(text))
        vendor, name, kb, bus = m.group(1), m.group(2), int(m.group(3)), m.group(4)
        sizes = [int(l) for l in text.splitlines() if l.strip().isdigit()]
        self.size = sizes[-1] if sizes else kb * 1024
        self._chipname = name
        if self.chip is None or self.chip.name != name:
            found = [c for c in (self.db.by_kind("spi") if self.db else []) if c.name == name
                     and c.extra.get("src") == "flashrom"]
            self.chip = found[0] if found else Chip(name, vendor, "spi", self.size, 256, "", {"src": "flashrom"})
        return f'{vendor} "{name}" ({self.size // 1024} KiB, {bus}) via flashrom {self._version()}{extra}'

    def _version(self):
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if IS_WINDOWS else 0
            r = subprocess.run(self._argv() + ["-R"], capture_output=True, text=True, timeout=10,
                               creationflags=flags)
            m = re.search(r"flashrom (v[\w.\-]+)", r.stdout)
            return m.group(1) if m else ""
        except (OSError, subprocess.SubprocessError):
            return ""

    def _need_chip(self):
        if not self.size:
            self.detect()

    # ------------------------------------------------------------ operações
    def read(self, progress=_noprog):
        self._need_chip()
        with tempfile.TemporaryDirectory(prefix="ch341prog-") as d:
            f = Path(d) / "read.bin"
            self._run(["-r", str(f), "--progress"], progress)
            data = f.read_bytes()
        if len(data) != self.size:
            raise MemoryError_(_("flashrom leu {n} bytes, esperado {size}").format(n=len(data), size=self.size))
        return data

    def write(self, data, progress=_noprog, erase_first=False, current=None):
        """Grava sem a verificação interna (-n): quem chama verifica depois,
        igual ao motor ch341prog (evita ler o chip duas vezes)."""
        self._need_chip()
        data = self._fit(data)
        if erase_first:
            self.erase(progress)
        with tempfile.TemporaryDirectory(prefix="ch341prog-") as d:
            f = Path(d) / "write.bin"
            f.write_bytes(data)
            self._run(["-w", str(f), "-n", "--progress"], progress)

    def erase(self, progress=_noprog):
        self._need_chip()
        self._run(["-E", "--progress"], progress)

    def verify(self, data, progress=_noprog):
        self._need_chip()
        data = self._fit(data)
        with tempfile.TemporaryDirectory(prefix="ch341prog-") as d:
            f = Path(d) / "verify.bin"
            f.write_bytes(data)
            rc, text = self._run(["-v", str(f), "--progress"], progress, check=False)
        if rc == 0:
            return []
        m = VERIFY_FAIL_RE.search(text)
        if m:
            return [int(m.group(1), 16)]
        raise MemoryError_(_("flashrom falhou ao verificar:") + " " + self._tail(text))
