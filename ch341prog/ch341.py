# SPDX-License-Identifier: GPL-2.0-or-later
"""Driver do CH341A em modo "EPP/I2C/SPI" (VID 1a86, PID 5512).

Protocolo igual ao do flashrom (programmers/ch341a_spi.c) e do SDK da WCH:
pacotes de 32 bytes no EP 0x02, respostas no EP 0x82.

Pinos (bits do registrador UIO):
  D0 = CS0   D1 = CS1   D2 = CS2   D3 = SCK   D4 = DOUT2   D5 = MOSI   D7 = MISO
O hardware SPI do CH341 é LSB-first; invertemos os bits de cada byte em
software para falar MSB-first com as memórias, como o flashrom faz.
"""
import atexit
import threading
import time

from .i18n import _
from .usb import BulkDevice, USBError

VID, PID = 0x1A86, 0x5512
EP_OUT, EP_IN = 0x02, 0x82
PKT = 32

CMD_SPI_STREAM = 0xA8
CMD_I2C_STREAM = 0xAA
CMD_UIO_STREAM = 0xAB

I2C_STA, I2C_STO = 0x74, 0x75
I2C_OUT, I2C_IN = 0x80, 0xC0
I2C_SET, I2C_US, I2C_MS, I2C_END = 0x60, 0x40, 0x50, 0x00

UIO_DIR, UIO_OUT, UIO_END = 0x40, 0x80, 0x20

I2C_SPEEDS = {"20k": 0, "100k": 1, "400k": 2, "750k": 3}

# Estados dos pinos: CS0..2 em 1, SCK em 0, saídas em 1
PINS_IDLE = 0x37   # CS0 = 1
PINS_CS0_LOW = 0x36  # CS0 = 0

# Na placa CH341A preta o CH341 é alimentado com 5 V: CS/SCK/MOSI saem em 5 V
# mesmo com o VCC da memória em 3,3 V. Software não muda isso; o que dá para
# fazer é só manter os pinos como saída durante a operação (Hi-Z no resto).
def logic_5v_note():
    """Aviso do bug dos 5 V, no idioma atual."""
    return _("Aviso: na placa CH341A preta sem modificação, CS/SCK/MOSI saem em 5 V mesmo com "
             "o chip em 3,3 V. Meça com o multímetro; se der 5 V, faça o mod 3,3 V ou use um "
             "conversor de nível (os pinos só ficam ativos durante a operação).")

REV = bytes(int(f"{i:08b}"[::-1], 2) for i in range(256))


class CH341Error(Exception):
    pass


_OPEN = set()   # dispositivos abertos; close() remove


@atexit.register
def release_all():
    """Põe em Hi-Z os pinos de todo CH341 ainda aberto (saída do programa,
    sinal, exceção não tratada). Melhor esforço: ignora erros de USB."""
    for dev in list(_OPEN):
        dev.close()


class CH341:
    """Acesso de baixo nível ao CH341A.

    `transport` precisa ter write(bytes) e read(n) -> bytes (um pacote por
    leitura). Por padrão abre o dispositivo real via libusb; os testes passam
    um emulador.
    """

    def __init__(self, transport=None, i2c_speed="100k"):
        self.t = transport or BulkDevice(VID, PID, EP_OUT, EP_IN)
        self._cs_active = False
        self._cs_high_active = False  # True em Microwire (CS ativo em nível alto)
        self._closed = False
        try:
            self.stale_bytes = self.t.drain() if hasattr(self.t, "drain") else 0
            self.set_speed(i2c_speed)
            _OPEN.add(self)
            self.enable_pins(True)
        except BaseException:
            self.close()
            raise

    # ------------------------------------------------------------ básico
    def close(self):
        """Solta os pinos (Hi-Z) e fecha o USB. Pode ser chamado mais de uma vez."""
        if self._closed:
            return
        self._closed = True
        _OPEN.discard(self)
        try:
            self._uio(UIO_OUT | PINS_IDLE, UIO_DIR | 0x00)
        except Exception:  # noqa: BLE001 - USB pode já ter caído; fecha assim mesmo
            pass
        self.t.close()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def set_speed(self, speed="100k"):
        """Velocidade do I2C (também afeta o clock do stream SPI)."""
        code = I2C_SPEEDS[speed] if isinstance(speed, str) else int(speed)
        self.t.write(bytes([CMD_I2C_STREAM, I2C_SET | (code & 7), I2C_END]))

    def _uio(self, *ops):
        self.t.write(bytes([CMD_UIO_STREAM, *ops, UIO_END]))

    def enable_pins(self, on=True):
        self._uio(UIO_OUT | PINS_IDLE, UIO_DIR | (0x3F if on else 0x00))
        self._cs_active = False

    # --------------------------------------------------------- SPI / CS
    def cs_mode(self, active_high=False):
        """active_high=True para Microwire (93Cxx), onde CS ativo é nível 1."""
        self.release()
        self._cs_high_active = active_high
        self._uio(UIO_OUT | self._idle(), UIO_DIR | 0x3F)

    def _idle(self):
        return PINS_CS0_LOW if self._cs_high_active else PINS_IDLE

    def _active(self):
        return PINS_IDLE if self._cs_high_active else PINS_CS0_LOW

    def _pluck_packet(self):
        """Pacote UIO que desativa e reativa o CS (mínimo ~2 µs desativado)."""
        idle, act = UIO_OUT | self._idle(), UIO_OUT | self._active()
        p = bytes([CMD_UIO_STREAM, idle, idle, idle, act, UIO_END])
        return p + bytes(PKT - len(p))  # padding para pacote cheio

    def release(self):
        """Solta o CS (fim da transação SPI)."""
        if self._cs_active:
            self._uio(UIO_OUT | self._idle())
            self._cs_active = False

    def spi(self, tx=b"", rx_len=0, fill=0xFF, begin=True, end=True):
        """Transação SPI full-duplex. Retorna os `rx_len` bytes lidos depois de `tx`.

        begin=False continua uma transação com o CS já ativo (leituras longas
        em vários blocos). end=True solta o CS ao final.
        """
        data = bytes(tx) + bytes([fill]) * rx_len
        resp = self.spi_raw(data, begin=begin)
        if end:
            self.release()
        return resp[len(tx):]

    def spi_raw(self, data, begin=True):
        """Envia `data` pelo SPI e devolve o que foi lido em MISO (mesmo tamanho)."""
        out = bytearray()
        if begin:
            out += self._pluck_packet()
            self._cs_active = True
        elif not self._cs_active:
            raise CH341Error("spi(begin=False) sem transação ativa")
        wire = data.translate(REV)
        for i in range(0, len(wire), PKT - 1):
            out.append(CMD_SPI_STREAM)
            out += wire[i:i + PKT - 1]
        resp = self._xfer(bytes(out), len(data))
        return resp.translate(REV)

    def _xfer(self, wbuf, nresp):
        """Escreve wbuf e, em paralelo, lê nresp bytes de resposta.

        O CH341 só aceita novos pacotes depois que as respostas anteriores
        forem lidas, então a leitura roda numa thread enquanto a escrita
        bloqueia (é o que o flashrom faz com transferências assíncronas).
        """
        timeout = 2000 + len(wbuf) // 8
        if nresp == 0:
            self.t.write(wbuf, timeout)
            return b""
        got = bytearray()
        err = []

        def reader():
            try:
                while len(got) < nresp:
                    chunk = self.t.read(PKT, timeout)
                    if not chunk:
                        raise CH341Error(_("CH341 parou de responder"))
                    got.extend(chunk)
            except Exception as e:  # noqa: BLE001 - repassado para a thread principal
                err.append(e)

        th = threading.Thread(target=reader, daemon=True)
        th.start()
        try:
            self.t.write(wbuf, timeout)
        finally:
            th.join(timeout / 1000 + 1)
        if err:
            raise err[0]
        if th.is_alive() or len(got) < nresp:
            raise CH341Error(_("resposta incompleta ({got}/{total})").format(got=len(got), total=nresp))
        return bytes(got[:nresp])

    # ---------------------------------------------------------------- I2C
    def i2c(self, ops):
        """Executa uma sequência de operações I2C e devolve os bytes lidos.

        ops: lista de tuplas
          ("start",) ("stop",)
          ("write", bytes)     envia bytes sem conferir ACK
          ("probe", byte)      envia 1 byte e devolve o status de ACK (0 = ACK)
          ("read", n)          lê n bytes com ACK em todos
          ("read_last",)       lê 1 byte com NACK (fim de leitura)
          ("delay_ms", n)
        """
        pkts = []          # (bytes, n_resp)
        cur = bytearray([CMD_I2C_STREAM])
        nresp = 0

        def flush():
            nonlocal cur, nresp
            if len(cur) > 1:
                cur.append(I2C_END)
                pkts.append((bytes(cur), nresp))
            cur = bytearray([CMD_I2C_STREAM])
            nresp = 0

        def room(n_cmd, n_resp=0):
            if len(cur) + n_cmd + 1 > PKT or nresp + n_resp > PKT:
                flush()

        for op in ops:
            kind = op[0]
            if kind == "start":
                room(1); cur.append(I2C_STA)
            elif kind == "stop":
                room(1); cur.append(I2C_STO)
            elif kind == "delay_ms":
                n = op[1]
                while n > 0:
                    k = min(n, 15)
                    room(1); cur.append(I2C_MS | k)
                    n -= k
            elif kind == "write":
                data = bytes(op[1])
                while data:
                    room(3)
                    k = min(len(data), PKT - len(cur) - 2)
                    cur.append(I2C_OUT | k)
                    cur += data[:k]
                    data = data[k:]
            elif kind == "probe":
                room(2, 1); cur += bytes([I2C_OUT, op[1] & 0xFF]); nresp += 1
            elif kind == "read":
                n = op[1]
                while n > 0:
                    room(1, 1)
                    k = min(n, PKT - nresp, 0x3F)
                    cur.append(I2C_IN | k); nresp += k
                    n -= k
            elif kind == "read_last":
                room(1, 1); cur.append(I2C_IN); nresp += 1
            else:
                raise ValueError(kind)
        flush()

        result = bytearray()
        for p, n in pkts:
            self.t.write(p)
            if n:
                r = self.t.read(PKT)
                if len(r) < n:
                    raise CH341Error(_("I2C: resposta curta ({got}/{total})").format(got=len(r), total=n))
                result += r[:n]
        return bytes(result)

    def i2c_ack(self, addr7):
        """True se algum dispositivo responde ACK no endereço de 7 bits."""
        r = self.i2c([("start",), ("probe", addr7 << 1), ("stop",)])
        return not (r[0] & 0x80)

    def i2c_scan(self, first=0x08, last=0x77):
        return [a for a in range(first, last + 1) if self.i2c_ack(a)]


def sleep_us(us):
    time.sleep(us / 1e6)
