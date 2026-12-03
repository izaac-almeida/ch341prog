# SPDX-License-Identifier: GPL-2.0-or-later
"""Protocolos de memória sobre o CH341A.

Cada classe expõe a mesma interface (usada pela CLI e pela GUI):
    size            tamanho em bytes
    detect()        -> str  descrição do que foi achado (ou exceção)
    read(progress)  -> bytes
    write(data, progress, erase_first=False)
    erase(progress)
    verify(data, progress) -> lista de offsets diferentes (vazia = ok)
    blank_check(progress)  -> True/False

progress(fase, feito, total) é chamado periodicamente.
"""
import time

from .ch341 import CH341Error
from .i18n import _


class MemoryError_(CH341Error):
    pass


def _noprog(*_):
    pass


def _diff(a, b, limit=16):
    out = []
    for i in range(min(len(a), len(b))):
        if a[i] != b[i]:
            out.append(i)
            if len(out) >= limit:
                break
    return out


class Memory:
    size = 0
    blank = 0xFF

    def verify(self, data, progress=_noprog):
        data = self._fit(data)
        got = self.read(lambda ph, d, t: progress(_("verificando"), d, t))
        return _diff(got, data)

    def blank_check(self, progress=_noprog):
        got = self.read(lambda ph, d, t: progress(_("verificando vazio"), d, t))
        return got.count(self.blank) == len(got)

    def _fit(self, data):
        data = bytes(data)
        if len(data) != self.size:
            raise MemoryError_(_("arquivo tem {n} bytes, o chip tem {size}").format(n=len(data), size=self.size))
        return data


# ======================================================================
#  SPI NOR flash (25xx/W25Qxx/MX25Lxx/GD25Qxx...)
# ======================================================================
class SpiNor(Memory):
    READ, PP, WREN, WRDI, RDSR, RDSR2, WRSR = 0x03, 0x02, 0x06, 0x04, 0x05, 0x35, 0x01
    SE_4K, BE_32K, BE_64K, CE = 0x20, 0x52, 0xD8, 0xC7
    EN4B, EX4B, RDID, RSTEN, RST = 0xB7, 0xE9, 0x9F, 0x66, 0x99
    RDSFDP = 0x5A
    BAD_IDS = (b"\xff\xff\xff", b"\x00\x00\x00")

    READ_CHUNK = 16 * 1024

    def __init__(self, dev, chip=None, chipdb=None):
        self.dev = dev
        self.chip = chip
        self.db = chipdb
        self.size = chip.size if chip else 0
        self.page = (chip.page if chip else 256) or 256
        self.erasers = set(chip.extra.get("erase", [])) if chip else set()
        self._4b = False
        self.sfdp = None
        self.warnings = []
        self.unstable = False        # leituras repetidas diferiram na detecção
        self.allow_unstable = False  # CLI --force

    # ---------------------------------------------------- comandos
    def cmd(self, op, data=b"", rx=0):
        return self.dev.spi(bytes([op]) + bytes(data), rx)

    def jedec_id(self):
        return self.cmd(self.RDID, rx=3)

    def status(self):
        return self.cmd(self.RDSR, rx=1)[0]

    def wren(self):
        self.cmd(self.WREN)

    def wait_ready(self, timeout=10.0, poll=0.0):
        t0 = time.monotonic()
        while True:
            sr = self.status()
            if not sr & 1:
                return sr
            if time.monotonic() - t0 > timeout:
                raise MemoryError_(_("timeout esperando o chip (SR=0x{sr:02X})").format(sr=sr))
            if poll:
                time.sleep(poll)

    def _addr(self, a):
        if self._4b:
            return a.to_bytes(4, "big")
        return (a & 0xFFFFFF).to_bytes(3, "big")

    def _enter_4b(self):
        if self.size > 16 * 1024 * 1024 and not self._4b:
            self.wren()           # alguns chips (Micron) exigem WREN antes de B7
            self.cmd(self.EN4B)
            self._4b = True

    def _exit_4b(self):
        if self._4b:
            self.wren()
            self.cmd(self.EX4B)
            self._4b = False

    # ---------------------------------------------------- detecção
    ID_READS = 5        # leituras do JEDEC ID por detecção
    ID_MIN_VOTES = 3    # mínimo de leituras iguais para aceitar
    CONTACT_BYTES = 4096

    def read_sfdp(self, addr=0, n=8):
        """Lê a tabela SFDP (5A + endereço de 3 bytes + 1 byte dummy)."""
        return self.dev.spi(bytes([self.RDSFDP]) + addr.to_bytes(3, "big") + b"\x00", n)

    def _vote_id(self):
        reads = [self.jedec_id() for _ in range(self.ID_READS)]
        valid = [r for r in reads if r not in self.BAD_IDS]
        best = max(valid, key=valid.count) if valid else reads[-1]
        return best, valid.count(best), reads

    def detect(self):
        # Consenso entre várias leituras: mau contato ou nível lógico ruim já
        # devolveu um ID aleatório isolado (20C6BD em vez de EF4018).
        jid, votes, reads = self._vote_id()
        seen = ", ".join(r.hex().upper() for r in reads)
        if votes == 0:
            raise MemoryError_(_("nenhum chip SPI respondeu (ID {id}): confira o encaixe, "
                                 "a orientação do pino 1 e a tensão").format(id=jid.hex().upper()))
        if votes < self.ID_MIN_VOTES:
            raise MemoryError_(_("JEDEC ID instável ({seen}): mau contato no soquete/garra, "
                                 "fio solto ou nível lógico incompatível (CH341A em 5 V?)").format(seen=seen))
        warnings = []
        if votes < self.ID_READS:
            warnings.append(_("ID oscilou em {bad} de {total} leituras ({seen}): contato ruim?").format(
                bad=self.ID_READS - votes, total=self.ID_READS, seen=seen))
        hexid = jid.hex().upper()
        matches = self.db.by_id(hexid, "spi") if self.db else []
        if self.chip is None:
            if matches:
                self.chip = matches[0]
            else:
                # Fallback: 3º byte do JEDEC costuma ser log2(tamanho)
                if 0x10 <= jid[2] <= 0x22:
                    from .chipdb import Chip
                    self.chip = Chip(f"Desconhecido_{hexid}", "?", "spi", 1 << jid[2], 256, hexid,
                                     {"guess": True})
                else:
                    raise MemoryError_(_("ID {id} não está no banco e o tamanho não pôde ser deduzido; "
                                         "escolha o chip manualmente com -c").format(id=hexid))
            self.size = self.chip.size
            self.page = self.chip.page or 256
            self.erasers = set(self.chip.extra.get("erase", []))
        elif self.chip.id and self.chip.id.upper() != hexid:
            raise MemoryError_(_("chip selecionado {name} tem ID {expected}, mas o chip no soquete respondeu {got}").format(
                name=self.chip.name, expected=self.chip.id, got=hexid))
        sr = self.status()
        self.sfdp = self.read_sfdp(0, 4) == b"SFDP"
        txt = (f'{self.chip.vendor} "{self.chip.name}" ({self.size // 1024} KiB, SPI NOR) ID {hexid} '
               f'SR=0x{sr:02X} SFDP={_("sim") if self.sfdp else _("não")}')
        if self.chip.extra.get("guess"):
            txt += "  " + _("[tamanho deduzido do ID, chip fora do banco]")
            if not self.sfdp:
                warnings.append(_("chip fora do banco e sem assinatura SFDP: o ID pode ser falso"))
        warnings += self._contact_check()
        others = [c.name for c in matches[1:]]
        if others:
            txt += "\n  " + _("mesmo ID:") + " " + ", ".join(others[:8])
        self.warnings = warnings
        for w in warnings:
            txt += "\n  " + _("ATENÇÃO:") + " " + w
        return txt

    def _contact_check(self):
        """Lê o começo do chip duas vezes; leituras diferentes = contato/nível ruim."""
        n = min(self.CONTACT_BYTES, self.size)
        cmd = bytes([self.READ]) + (0).to_bytes(3, "big")   # 3 bytes: ainda fora do modo 4B
        a = self.dev.spi(cmd, n)
        b = self.dev.spi(cmd, n)
        self.unstable = a != b
        if not self.unstable:
            return []
        bad = sum(x != y for x, y in zip(a, b))
        return [_("duas leituras dos primeiros {n} bytes diferiram em {bad} bytes: "
                  "contato ou nível lógico instável, não confie em leitura/gravação").format(n=n, bad=bad)]

    def _need_chip(self):
        if not self.size:
            self.detect()

    def _need_stable(self):
        if self.unstable and not self.allow_unstable:
            raise MemoryError_(_("leituras instáveis na detecção: gravar/apagar bloqueado. Ajuste a "
                                 "garra/soquete e detecte de novo (na CLI, --force ignora)"))

    # ---------------------------------------------------- proteção
    def unprotect(self):
        """Limpa bits BP/SRP do status register, se estiverem setados."""
        sr = self.status()
        if sr & 0xFC:
            self.wren()
            self.cmd(self.WRSR, b"\x00")
            self.wait_ready(2)
            sr2 = self.status()
            if sr2 & 0x1C:
                raise MemoryError_(_("chip continua protegido (SR=0x{sr:02X}); "
                                     "pino WP# pode estar em 0 ou proteção OTP").format(sr=sr2))
            return sr
        return None

    # ---------------------------------------------------- leitura
    def read(self, progress=_noprog, start=0, length=None):
        self._need_chip()
        length = self.size - start if length is None else length
        out = bytearray()
        self._enter_4b()
        try:
            first = True
            while len(out) < length:
                n = min(self.READ_CHUNK, length - len(out))
                if first:
                    out += self.dev.spi(bytes([self.READ]) + self._addr(start), n, end=False)
                    first = False
                else:
                    out += self.dev.spi(b"", n, begin=False, end=False)
                progress(_("lendo"), len(out), length)
            self.dev.release()
        finally:
            self.dev.release()
            self._exit_4b()
        return bytes(out)

    # ---------------------------------------------------- apagar
    def erase(self, progress=_noprog):
        self._need_chip()
        self._need_stable()
        self.unprotect()
        progress(_("apagando chip"), 0, 1)
        self.wren()
        self.cmd(self.CE)
        # chip erase leva de segundos a minutos (W25Q128: ~40 s; 256 Mbit: ~2 min)
        self.wait_ready(timeout=600, poll=0.05)
        progress(_("apagando chip"), 1, 1)

    def erase_block(self, addr, size):
        op = {4096: self.SE_4K, 32768: self.BE_32K, 65536: self.BE_64K}[size]
        self.wren()
        self.cmd(op, self._addr(addr))
        self.wait_ready(timeout=5, poll=0.002 if size > 4096 else 0)

    def program(self, addr, data):
        """Grava dentro de uma página."""
        self.wren()
        self.cmd(self.PP, self._addr(addr) + bytes(data))
        self.wait_ready(timeout=1)

    # ---------------------------------------------------- gravação
    def write(self, data, progress=_noprog, erase_first=False, current=None):
        """Grava como o flashrom: só apaga/grava o que mudou.

        current: conteúdo atual (se já lido); senão é lido do chip.
        erase_first: apaga o chip inteiro antes (mais simples, mais lento em
        chips grandes com poucas mudanças).
        """
        self._need_chip()
        self._need_stable()
        data = self._fit(data)
        self.unprotect()
        if erase_first:
            self.erase(progress)
            current = b"\xff" * self.size
        elif current is None:
            current = self.read(lambda ph, d, t: progress(_("lendo conteúdo atual"), d, t))

        sector = 4096 if (not self.erasers or "20" in self.erasers) else 65536
        has_64k = not self.erasers or "D8" in self.erasers
        self._enter_4b()
        try:
            todo = [a for a in range(0, self.size, sector)
                    if current[a:a + sector] != data[a:a + sector]]
            total = len(todo) * sector
            done = 0
            i = 0
            while i < len(todo):
                a = todo[i]
                # bloco de 64K inteiro precisando de apagar -> usa D8 (bem mais rápido)
                if (has_64k and sector == 4096 and a % 65536 == 0
                        and all(a + k * 4096 in todo[i:i + 16] for k in range(16))
                        and self._needs_erase(current, data, a, 65536)):
                    blk = 65536
                else:
                    blk = sector
                old = current[a:a + blk]
                new = data[a:a + blk]
                if self._needs_erase(current, data, a, blk):
                    progress(_("apagando"), done, total)
                    self.erase_block(a, blk)
                    old = b"\xff" * blk
                for p in range(0, blk, self.page):
                    chunk = new[p:p + self.page]
                    if chunk != old[p:p + self.page] and chunk != b"\xff" * len(chunk):
                        self.program(a + p, chunk)
                    done += len(chunk)
                    if p % 4096 == 0:
                        progress(_("gravando"), done, total)
                i += blk // sector
            progress(_("gravando"), total, total)
        finally:
            self.dev.release()
            self._exit_4b()

    @staticmethod
    def _needs_erase(cur, new, a, n):
        c, d = cur[a:a + n], new[a:a + n]
        if c == d:
            return False
        # só dá para gravar 1 -> 0; se algum bit precisa ir de 0 -> 1 tem que apagar
        ci = int.from_bytes(c, "big")
        di = int.from_bytes(d, "big")
        return (ci & di) != di


# ======================================================================
#  SPI EEPROM (25010 ... 25M02, 95xxx, FRAM 25xx)
# ======================================================================
class SpiEeprom(Memory):
    def __init__(self, dev, chip):
        self.dev = dev
        self.chip = chip
        self.size = chip.size
        self.page = chip.page or 16
        if self.size <= 512:
            self.abytes = 1   # 25040: A8 vai no bit 3 do opcode
        elif self.size <= 65536:
            self.abytes = 2
        else:
            self.abytes = 3

    def _op(self, op, addr):
        if self.abytes == 1 and addr & 0x100:
            op |= 0x08
        return bytes([op]) + (addr & ((1 << (8 * self.abytes)) - 1)).to_bytes(self.abytes, "big")

    def status(self):
        return self.dev.spi(b"\x05", 1)[0]

    def detect(self):
        sr = self.status()
        probe = self.dev.spi(self._op(0x03, 0), 4)
        if sr == 0xFF and probe == b"\xff" * 4:
            raise MemoryError_(_("SPI EEPROM não respondeu (SR=0xFF); confira encaixe/orientação"))
        return f'{self.chip.vendor} "{self.chip.name}" ({self.size} bytes, SPI EEPROM) SR=0x{sr:02X}'

    def read(self, progress=_noprog):
        out = bytearray()
        if self.abytes == 1 and self.size > 256:
            # 25040: duas metades por causa do A8 no opcode
            for half in range(0, self.size, 256):
                out += self.dev.spi(self._op(0x03, half), min(256, self.size - half))
                progress(_("lendo"), len(out), self.size)
            return bytes(out)
        first = True
        while len(out) < self.size:
            n = min(4096, self.size - len(out))
            if first:
                out += self.dev.spi(self._op(0x03, 0), n, end=False)
                first = False
            else:
                out += self.dev.spi(b"", n, begin=False, end=False)
            progress(_("lendo"), len(out), self.size)
        self.dev.release()
        return bytes(out)

    def _wait(self, timeout=0.05, min_polls=20):
        # tempo E número mínimo de consultas: num host lento (VM, USB 3 com
        # latência alta) 50 ms podem ser só 1 ou 2 leituras do status
        t0 = time.monotonic()
        polls = 0
        while self.status() & 1:
            polls += 1
            if polls >= min_polls and time.monotonic() - t0 > timeout:
                raise MemoryError_(_("timeout no ciclo de gravação da EEPROM"))

    def write(self, data, progress=_noprog, erase_first=False, current=None):
        data = self._fit(data)
        if self.status() & 0x0C:          # BP1/BP0
            self.dev.spi(b"\x06")
            self.dev.spi(b"\x01\x00")
            self._wait()
        for a in range(0, self.size, self.page):
            chunk = data[a:a + self.page]
            if current is not None and current[a:a + self.page] == chunk:
                continue
            self.dev.spi(b"\x06")
            self.dev.spi(self._op(0x02, a) + chunk)
            self._wait()
            progress(_("gravando"), a + len(chunk), self.size)
        progress(_("gravando"), self.size, self.size)

    def erase(self, progress=_noprog):
        # EEPROM não tem comando de apagar: grava tudo com 0xFF
        self.write(b"\xff" * self.size, lambda ph, d, t: progress(_("apagando"), d, t))


# ======================================================================
#  I2C EEPROM 24Cxx
# ======================================================================
class I2cEeprom(Memory):
    """addrtype (mesmo do NeoProgrammer):
       1 = 1 byte de endereço           (24C00/01/02)
       2/3/4 = 1 byte + 1/2/3 bits de bloco no endereço do dispositivo (24C04/08/16)
       5 = 2 bytes                      (24C32 ... 24C512)
       6/7 = 2 bytes + 1/2 bits de bloco (24C1024 / 24C2048)
    """
    BLOCK_BITS = {1: 0, 2: 1, 3: 2, 4: 3, 5: 0, 6: 1, 7: 2}

    def __init__(self, dev, chip, addr=0x50, write_delay_ms=10):
        self.dev = dev
        self.chip = chip
        self.size = chip.size
        self.page = chip.page or 8
        self.at = int(chip.extra.get("addrtype", 1))
        self.abytes = 2 if self.at >= 5 else 1
        self.bbits = self.BLOCK_BITS[self.at]
        self.block = 256 if self.abytes == 1 else 65536
        self.block = min(self.block, self.size)
        self.base = addr
        self.write_delay = write_delay_ms / 1000

    def _dev(self, a):
        # bits de endereço acima do(s) byte(s) enviados vão nos bits baixos do
        # endereço de 7 bits (24C16: A10..A8; 24C1024: P0 = A16; 24M02: P1:P0)
        blk = (a >> (8 * self.abytes)) & ((1 << self.bbits) - 1)
        return (self.base & ~((1 << self.bbits) - 1)) | blk

    def _abytes(self, a):
        return (a & ((1 << (8 * self.abytes)) - 1)).to_bytes(self.abytes, "big")

    def detect(self):
        found = [a for a in range(0x50, 0x58) if self.dev.i2c_ack(a)]
        if not found:
            raise MemoryError_(_("nenhuma EEPROM I2C respondeu em 0x50..0x57; confira encaixe, "
                                 "pull-ups e se o chip está no lado I2C do soquete (24xx)"))
        if self.base not in found:
            raise MemoryError_(_("nada em 0x{addr:02X}; responderam: {found}").format(
                addr=self.base, found=", ".join(f"0x{a:02X}" for a in found)))
        return (f'{self.chip.vendor} "{self.chip.name}" ({self.size} bytes, I2C) '
                + _("responde em {addrs}").format(addrs=", ".join(f"0x{a:02X}" for a in found)))

    def read(self, progress=_noprog):
        out = bytearray()
        for b in range(0, self.size, self.block):
            n = min(self.block, self.size - b)
            d = self._dev(b)
            if not self.dev.i2c_ack(d):
                raise MemoryError_(_("EEPROM não respondeu em 0x{addr:02X}").format(addr=d))
            ops = [("start",), ("write", bytes([d << 1]) + self._abytes(b)),
                   ("start",), ("write", bytes([(d << 1) | 1]))]
            self.dev.i2c(ops)
            got = bytearray()
            while len(got) < n - 1:
                k = min(512, n - 1 - len(got))
                got += self.dev.i2c([("read", k)])
                progress(_("lendo"), len(out) + len(got), self.size)
            got += self.dev.i2c([("read_last",), ("stop",)])
            out += got
            progress(_("lendo"), len(out), self.size)
        return bytes(out)

    def _wait_ack(self, d):
        t0 = time.monotonic()
        while not self.dev.i2c_ack(d):
            if time.monotonic() - t0 > 0.05:
                raise MemoryError_(_("EEPROM não voltou após gravação (0x{addr:02X})").format(addr=d))

    def write(self, data, progress=_noprog, erase_first=False, current=None):
        data = self._fit(data)
        for a in range(0, self.size, self.page):
            chunk = data[a:a + self.page]
            if current is not None and current[a:a + self.page] == chunk:
                continue
            d = self._dev(a)
            self.dev.i2c([("start",), ("write", bytes([d << 1]) + self._abytes(a) + chunk), ("stop",)])
            self._wait_ack(d)
            progress(_("gravando"), a + len(chunk), self.size)
        progress(_("gravando"), self.size, self.size)

    def erase(self, progress=_noprog):
        self.write(b"\xff" * self.size, lambda ph, d, t: progress(_("apagando"), d, t))


# ======================================================================
#  Microwire 93Cxx (via adaptador: CS->CS0, SK->SCK, DI->MOSI, DO->MISO)
# ======================================================================
class Microwire(Memory):
    def __init__(self, dev, chip, little_endian=False):
        self.dev = dev
        self.chip = chip
        self.size = chip.size
        self.abits = int(chip.extra["addrbits"])
        self.org = int(chip.extra.get("org", 8))
        self.wbytes = self.org // 8
        self.le = little_endian and self.org == 16
        self.page = self.wbytes

    # bits MSB-first -> bytes, com zeros à esquerda (o chip ignora DI=0 antes do start bit)
    @staticmethod
    def _pack(bits):
        pad = (-len(bits)) % 8
        bits = [0] * pad + bits
        return pad, bytes(int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8))

    def _bits(self, v, n):
        return [(v >> (n - 1 - i)) & 1 for i in range(n)]

    def _cmd(self, op, addr, extra_bits=()):
        bits = [1] + self._bits(op, 2) + self._bits(addr, self.abits) + list(extra_bits)
        _, tx = self._pack(bits)
        self.dev.spi(tx, 0)

    def _special(self, code2):
        # EWEN=11, ERAL=10, WRAL=01, EWDS=00 nos 2 bits mais altos do endereço
        self._cmd(0b00, code2 << (self.abits - 2))

    def _wait_ready(self, timeout=0.05):
        t0 = time.monotonic()
        while True:
            # CS volta a 0 e depois 1 (pluck); DO = 1 quando pronto
            r = self.dev.spi(b"", 1, fill=0x00)
            if r[0] & 1:
                return
            if time.monotonic() - t0 > timeout:
                raise MemoryError_(_("93Cxx não ficou pronto (DO travado em 0): confira o adaptador"))

    def _begin(self):
        self.dev.cs_mode(active_high=True)

    def _end(self):
        self.dev.cs_mode(active_high=False)

    def detect(self):
        self._begin()
        try:
            d = self._read_raw(0, 4)
        finally:
            self._end()
        return (f'{self.chip.vendor} "{self.chip.name}" ({self.size} bytes, Microwire x{self.org}) '
                + _("primeiros bytes: {data}  (Microwire não tem ID; confira se não veio tudo FF/00)").format(
                    data=d.hex(" ")))

    def _read_raw(self, word_addr, nbytes):
        cmd = [1, 1, 0] + self._bits(word_addr, self.abits)
        nbits = len(cmd) + 1 + nbytes * 8           # +1 = bit "dummy" 0
        pad = (-nbits) % 8
        bits = [0] * pad + cmd + [0] * (nbits - len(cmd))
        tx = bytes(int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8))
        rx = self.dev.spi_raw(tx)
        self.dev.release()
        rbits = "".join(f"{b:08b}" for b in rx)
        dummy = pad + len(cmd)
        if rbits[dummy] != "0":
            raise MemoryError_(_("bit dummy não veio em 0: chip ausente ou adaptador errado"))
        data = rbits[dummy + 1: dummy + 1 + nbytes * 8]
        out = bytes(int(data[i:i + 8], 2) for i in range(0, len(data), 8))
        return self._swap(out)

    def _swap(self, b):
        if not self.le:
            return b
        return b"".join(b[i:i + 2][::-1] for i in range(0, len(b), 2))

    def read(self, progress=_noprog):
        self._begin()
        try:
            # leitura sequencial: um comando READ e o chip vai incrementando o endereço
            out = self._read_raw(0, self.size)
        finally:
            self._end()
        progress(_("lendo"), self.size, self.size)
        return out

    def write(self, data, progress=_noprog, erase_first=False, current=None):
        data = self._swap(self._fit(data))
        self._begin()
        try:
            self._special(0b11)  # EWEN
            for i in range(0, self.size, self.wbytes):
                w = data[i:i + self.wbytes]
                if current is not None and self._swap(current)[i:i + self.wbytes] == w:
                    continue
                self._cmd(0b01, i // self.wbytes, self._bits(int.from_bytes(w, "big"), self.org))
                self._wait_ready()
                if i % 64 == 0:
                    progress(_("gravando"), i, self.size)
            self._special(0b00)  # EWDS
        finally:
            self._end()
        progress(_("gravando"), self.size, self.size)

    def erase(self, progress=_noprog):
        self._begin()
        try:
            self._special(0b11)  # EWEN
            self._special(0b10)  # ERAL
            self._wait_ready(0.2)
            self._special(0b00)  # EWDS
        finally:
            self._end()
        progress(_("apagando"), 1, 1)
