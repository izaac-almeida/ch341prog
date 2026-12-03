# SPDX-License-Identifier: GPL-2.0-or-later
"""Emulador do CH341A no nível de pacotes USB, com memórias simuladas.

Serve para testar o driver sem hardware. Interpreta os mesmos pacotes que o
chip real (UIO / SPI stream / I2C stream) e liga neles um escravo SPI, I2C ou
Microwire.
"""
import queue
import threading
from collections import deque

REV = bytes(int(f"{i:08b}"[::-1], 2) for i in range(256))


class FakeCH341:
    def __init__(self, spi=None, i2c=None):
        self.spi = spi          # objeto com cs(active: bool, level: int) e xfer(byte)->byte
        self.i2c = i2c          # objeto com start(), stop(), write(b)->ack, read(ack)->b
        self.resp = queue.Queue()
        self.lock = threading.Lock()
        self.pins = 0x37
        self.dir = 0
        self.stats = {"writes": 0, "reads": 0, "packets": 0}

    # ---- transporte
    def write(self, data, timeout=0):
        self.stats["writes"] += 1
        data = bytes(data)
        with self.lock:
            for i in range(0, len(data), 32):
                self._packet(data[i:i + 32])

    def read(self, n, timeout=0):
        self.stats["reads"] += 1
        try:
            return self.resp.get(timeout=2)
        except queue.Empty:
            raise TimeoutError("emulador: nenhuma resposta pendente") from None

    def close(self):
        pass

    # ---- interpretação
    def _set_pins(self, v):
        old = self.pins
        self.pins = v
        if self.spi and (old ^ v) & 1:
            self.spi.cs(level=v & 1)

    def _packet(self, p):
        self.stats["packets"] += 1
        cmd = p[0]
        if cmd == 0xAB:  # UIO
            for b in p[1:]:
                if b == 0x20:
                    break
                if b & 0xC0 == 0x80:
                    self._set_pins(b & 0x3F)
                elif b & 0xC0 == 0x40:
                    self.dir = b & 0x3F
        elif cmd == 0xA8:  # SPI stream (LSB-first no fio)
            out = bytearray()
            for b in p[1:]:
                mosi = REV[b]
                miso = self.spi.xfer(mosi) if self.spi else 0xFF
                out.append(REV[miso])
            self.resp.put(bytes(out))
        elif cmd == 0xAA:  # I2C stream
            out = bytearray()
            i = 1
            while i < len(p):
                b = p[i]
                i += 1
                if b == 0x00:
                    break
                if b == 0x74:
                    self.i2c and self.i2c.start()
                elif b == 0x75:
                    self.i2c and self.i2c.stop()
                elif b & 0xF0 == 0x60 or b & 0xF0 in (0x40, 0x50):
                    pass  # SET / delay
                elif b & 0xC0 == 0x80:
                    n = b & 0x3F
                    if n == 0:
                        ack = self.i2c.write(p[i]) if self.i2c else False
                        i += 1
                        out.append(0x00 if ack else 0x80)
                    else:
                        for k in range(n):
                            self.i2c and self.i2c.write(p[i + k])
                        i += n
                elif b & 0xC0 == 0xC0:
                    n = b & 0x3F
                    if n == 0:
                        out.append(self.i2c.read(False) if self.i2c else 0xFF)
                    else:
                        for _ in range(n):
                            out.append(self.i2c.read(True) if self.i2c else 0xFF)
            if out:
                self.resp.put(bytes(out))


# ======================================================================
class SpiNorSim:
    def __init__(self, jedec=b"\xEF\x40\x17", size=8 << 20, page=256, init=None):
        self.jedec = jedec
        self.size = size
        self.page = page
        self.mem = bytearray(init if init is not None else b"\xff" * size)
        self.sr = 0
        self.wel = False
        self.busy = 0
        self.four = False
        self.buf = None
        self.pending = None
        self.counts = {"erase4k": 0, "erase64k": 0, "ce": 0, "pp": 0}
        self.sfdp = b"SFDP\x06\x01\x01\xff"
        self.id_glitches = []   # IDs falsos devolvidos nas próximas leituras do 9F
        self.cur_id = jedec
        self.read_noise = 0     # próximos N bytes de READ saem 0x00 (mau contato)

    def cs(self, level):
        if level == 1:  # CS desativado: executa comando pendente
            if self.pending:
                self.pending()
                self.pending = None
            self.buf = None
        else:
            self.buf = bytearray()
            self.out = deque()

    def _addr(self, b):
        n = 4 if self.four else 3
        if len(b) < 1 + n:
            return None
        return int.from_bytes(b[1:1 + n], "big") % self.size, n

    def xfer(self, mosi):
        if self.buf is None:
            return 0xFF
        self.buf.append(mosi)
        b = self.buf
        op = b[0]
        idx = len(b) - 1
        if op == 0x9F:
            if self.id_glitches and idx == 1:
                self.cur_id = self.id_glitches.pop(0)
            elif idx == 1:
                self.cur_id = self.jedec
            return self.cur_id[idx - 1] if 1 <= idx <= len(self.cur_id) else 0xFF
        if op == 0x5A:   # SFDP: 3 bytes de endereço + 1 dummy
            k = idx - 5
            return self.sfdp[k] if self.sfdp and 0 <= k < len(self.sfdp) else 0xFF
        if op == 0x03 and self.read_noise and idx >= 4:
            self.read_noise -= 1
            return 0x00
        if op == 0x05:
            if idx >= 1:
                v = self.sr | (1 if self.busy else 0) | (2 if self.wel else 0)
                if self.busy:
                    self.busy -= 1
                return v
            return 0xFF
        if self.busy and op not in (0x05,):
            return 0xFF  # ignora tudo enquanto ocupado
        if op == 0x06 and idx == 0:
            self.pending = lambda: setattr(self, "wel", True)
        elif op == 0x04 and idx == 0:
            self.pending = lambda: setattr(self, "wel", False)
        elif op == 0xB7 and idx == 0:
            self.pending = lambda: setattr(self, "four", True)
        elif op == 0xE9 and idx == 0:
            self.pending = lambda: setattr(self, "four", False)
        elif op == 0x01 and idx == 1 and self.wel:
            v = mosi

            def wrsr():
                self.sr = v & 0xFC
                self.wel = False
            self.pending = wrsr
        elif op == 0x03:
            a = self._addr(b)
            if a and idx > a[1]:
                return self.mem[(a[0] + idx - 1 - a[1]) % self.size]
        elif op in (0x20, 0xD8, 0x52):
            a = self._addr(b)
            if a and idx == a[1] and self.wel:
                sz = {0x20: 4096, 0x52: 32768, 0xD8: 65536}[op]
                addr = a[0] - a[0] % sz

                def erase():
                    if self.sr & 0x1C:
                        return
                    self.mem[addr:addr + sz] = b"\xff" * sz
                    self.counts["erase4k" if sz == 4096 else "erase64k"] += 1
                    self.wel = False
                    self.busy = 3
                self.pending = erase
        elif op in (0xC7, 0x60) and idx == 0 and self.wel:
            def ce():
                if self.sr & 0x1C:
                    return
                self.mem[:] = b"\xff" * self.size
                self.counts["ce"] += 1
                self.wel = False
                self.busy = 5
            self.pending = ce
        elif op == 0x02 and self.wel:
            a = self._addr(b)
            if a and idx == a[1] + 1:
                start = a[0]
                hdr = 1 + a[1]

                def pp():
                    if self.sr & 0x1C:
                        return
                    data = self.buf_snapshot[hdr:]
                    base = start - start % self.page
                    for k, d in enumerate(data):
                        off = base + (start - base + k) % self.page
                        self.mem[off] &= d   # só 1 -> 0, como flash real
                    self.counts["pp"] += 1
                    self.wel = False
                    self.busy = 2
                self.pending = pp
            self.buf_snapshot = bytes(b)
        return 0xFF


class SpiEepromSim:
    def __init__(self, size=8192, page=32):
        self.size, self.page = size, page
        self.abytes = 1 if size <= 512 else (2 if size <= 65536 else 3)
        self.mem = bytearray(b"\xff" * size)
        self.wel = False
        self.busy = 0
        self.buf = None
        self.pending = None

    def cs(self, level):
        if level == 1:
            if self.pending:
                self.pending()
                self.pending = None
            self.buf = None
        else:
            self.buf = bytearray()

    def _a(self, b):
        n = self.abytes
        if len(b) < 1 + n:
            return None
        a = int.from_bytes(b[1:1 + n], "big")
        if n == 1 and b[0] & 0x08:
            a |= 0x100
        return a % self.size

    def xfer(self, mosi):
        if self.buf is None:
            return 0xFF
        self.buf.append(mosi)
        b = self.buf
        op = b[0] & 0xF7
        idx = len(b) - 1
        if op == 0x05 and idx >= 1:
            v = (1 if self.busy else 0) | (2 if self.wel else 0)
            if self.busy:
                self.busy -= 1
            return v
        if op == 0x06 and idx == 0:
            self.pending = lambda: setattr(self, "wel", True)
        if op == 0x01 and idx == 1:
            self.pending = lambda: setattr(self, "wel", False)
        if op == 0x03:
            a = self._a(b)
            if a is not None and idx > self.abytes:
                return self.mem[(a + idx - 1 - self.abytes) % self.size]
        if op == 0x02 and self.wel and idx >= self.abytes + 1:
            a = self._a(b)
            snap = bytes(b)

            def wr():
                base = a - a % self.page
                for k, d in enumerate(snap[1 + self.abytes:]):
                    self.mem[base + (a - base + k) % self.page] = d
                self.wel = False
                self.busy = 2
            self.pending = wr
        return 0xFF


class I2cEepromSim:
    def __init__(self, size=256, page=8, addrtype=1, base=0x50):
        self.size, self.page, self.at = size, page, addrtype
        self.abytes = 2 if addrtype >= 5 else 1
        self.bbits = {1: 0, 2: 1, 3: 2, 4: 3, 5: 0, 6: 1, 7: 2}[addrtype]
        self.base = base
        self.mem = bytearray(b"\xff" * size)
        self.state = "idle"
        self.ptr = 0
        self.busy = 0
        self.wbuf = None

    def start(self):
        self._commit()
        self.state = "addr"

    def stop(self):
        self._commit()
        self.state = "idle"

    def _commit(self):
        if self.wbuf:
            start, data = self.wbuf
            base = start - start % self.page
            for k, d in enumerate(data):
                self.mem[base + (start - base + k) % self.page] = d
            self.busy = 2
        self.wbuf = None

    def write(self, b):
        if self.state == "addr":
            a7 = b >> 1
            mask = ~((1 << self.bbits) - 1) & 0x7F
            if (a7 & mask) != (self.base & mask):
                self.state = "nack"
                return False
            if self.busy:
                self.busy -= 1
                self.state = "nack"
                return False
            blk = a7 & ((1 << self.bbits) - 1)
            self.blk = blk
            if b & 1:
                self.state = "read"
            else:
                self.state = "waddr"
                self.abuf = []
            return True
        if self.state == "waddr":
            self.abuf.append(b)
            if len(self.abuf) == self.abytes:
                a = int.from_bytes(bytes(self.abuf), "big") | (self.blk << (8 * self.abytes))
                self.ptr = a % self.size
                self.state = "wdata"
                self.wbuf = None
            return True
        if self.state == "wdata":
            if self.wbuf is None:
                self.wbuf = (self.ptr, bytearray())
            self.wbuf[1].append(b)
            return True
        return False

    def read(self, ack):
        if self.state != "read":
            return 0xFF
        v = self.mem[self.ptr]
        self.ptr = (self.ptr + 1) % self.size
        return v


class MicrowireSim:
    """93Cxx com CS ativo em nível alto. Modelo: em cada borda de subida o
    mestre amostra DO (estado atual) e depois o chip processa DI."""

    def __init__(self, size=512, addrbits=8, org=16):
        self.size, self.abits, self.org = size, addrbits, org
        self.mem = bytearray(b"\xff" * size)
        self.active = False
        self.ewen = False
        self.busy = 0
        self.reset()

    def reset(self):
        self.state = "wait"
        self.bits = []
        self.do = 1 if not self.busy else 0
        self.pending = None

    def cs(self, level):
        if level == 1:
            self.active = True
            self.reset()
        else:
            if self.pending:
                self.pending()
            self.active = False
            self.pending = None

    def xfer(self, mosi):
        out = 0
        for i in range(8):
            bit = (mosi >> (7 - i)) & 1
            out = (out << 1) | self._clock(bit)
        return out

    def _word(self, a):
        w = self.org // 8
        return int.from_bytes(self.mem[a * w:(a + 1) * w], "big")

    def _clock(self, di):
        if not self.active:
            return 1
        sample = self.do
        if self.state == "wait":
            if self.busy:
                self.busy -= 1
                self.do = 0 if self.busy else 1
                return sample
            if di == 1:
                self.state = "cmd"
                self.bits = []
            return sample
        if self.state == "cmd":
            self.bits.append(di)
            if len(self.bits) == 2 + self.abits:
                op = self.bits[0] * 2 + self.bits[1]
                addr = int("".join(map(str, self.bits[2:])), 2)
                self.op, self.addr = op, addr
                if op == 0b10:  # READ
                    self.state = "read"
                    self.do = 0  # dummy
                    self.rword = self._word(addr)
                    self.rbit = self.org
                elif op == 0b01:
                    self.state = "wdata"
                    self.bits = []
                elif op == 0b11:  # ERASE
                    self.state = "done"
                    self._arm(lambda: self._store(addr, (1 << self.org) - 1))
                else:
                    top = addr >> (self.abits - 2)
                    self.state = "done"
                    if top == 0b11:
                        self.ewen = True
                    elif top == 0b00:
                        self.ewen = False
                    elif top == 0b10:
                        self._arm(lambda: self.mem.__setitem__(slice(None), b"\xff" * self.size))
            return sample
        if self.state == "read":
            if self.rbit == 0:
                self.addr = (self.addr + 1) % (self.size * 8 // self.org)
                self.rword = self._word(self.addr)
                self.rbit = self.org
            self.rbit -= 1
            self.do = (self.rword >> self.rbit) & 1
            return sample
        if self.state == "wdata":
            self.bits.append(di)
            if len(self.bits) == self.org:
                v = int("".join(map(str, self.bits)), 2)
                a = self.addr
                self.state = "done"
                self._arm(lambda: self._store(a, v))
            return sample
        return sample

    def _arm(self, fn):
        if not self.ewen:
            return

        def go():
            fn()
            self.busy = 3
        self.pending = go

    def _store(self, a, v):
        w = self.org // 8
        self.mem[a * w:(a + 1) * w] = v.to_bytes(w, "big")
