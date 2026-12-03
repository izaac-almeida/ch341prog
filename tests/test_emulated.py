# SPDX-License-Identifier: GPL-2.0-or-later
"""Testes ponta a ponta contra o emulador de pacotes do CH341A.

python3 -m unittest discover -s tests -v
"""
import os
import random
import sys
import unittest

# os testes conferem mensagens em português, qualquer que seja o idioma do sistema
os.environ["CH341PROG_LANG"] = "pt"

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from ch341prog.ch341 import CH341  # noqa: E402
from ch341prog.chipdb import ChipDB  # noqa: E402
from ch341prog.memories import I2cEeprom, Microwire, SpiEeprom, SpiNor, MemoryError_  # noqa: E402
from fake_ch341 import FakeCH341, I2cEepromSim, MicrowireSim, SpiEepromSim, SpiNorSim  # noqa: E402

DB = ChipDB()
rnd = random.Random(1234)


def rbytes(n):
    return bytes(rnd.getrandbits(8) for _ in range(n))


class TestSpiNor(unittest.TestCase):
    def setUp(self):
        self.sim = SpiNorSim(b"\xEF\x40\x16", 4 << 20)   # W25Q32
        self.fake = FakeCH341(spi=self.sim)
        self.dev = CH341(self.fake)

    def test_detect(self):
        m = SpiNor(self.dev, chipdb=DB)
        txt = m.detect()
        self.assertIn("W25Q32", txt)
        self.assertEqual(m.size, 4 << 20)

    def test_wrong_chip_selected(self):
        with self.assertRaises(MemoryError_):
            SpiNor(self.dev, DB.find("W25Q64FV"), DB).detect()

    def test_no_chip(self):
        self.sim.jedec = b"\xff\xff\xff"
        with self.assertRaises(MemoryError_):
            SpiNor(self.dev, chipdb=DB).detect()

    def test_detect_sfdp_and_consensus(self):
        m = SpiNor(self.dev, chipdb=DB)
        txt = m.detect()
        self.assertTrue(m.sfdp)
        self.assertIn("SFDP=sim", txt)
        self.assertEqual(m.warnings, [])

    def test_detect_isolated_glitch(self):
        # um ID falso isolado (o 20C6BD visto no hardware) não derruba a detecção
        self.sim.id_glitches = [b"\x20\xC6\xBD"]
        m = SpiNor(self.dev, chipdb=DB)
        txt = m.detect()
        self.assertIn("W25Q32", txt)
        self.assertIn("oscilou", txt)

    def test_detect_unstable_id(self):
        self.sim.id_glitches = [b"\x20\xC6\xBD", b"\x12\x34\x56", b"\xAB\xCD\xEF"]
        with self.assertRaisesRegex(MemoryError_, "instável"):
            SpiNor(self.dev, chipdb=DB).detect()

    def test_detect_partial_ff_rejected(self):
        # FFFFFF/000000 não contam como voto
        self.sim.id_glitches = [b"\xff\xff\xff", b"\x00\x00\x00", b"\xff\xff\xff"]
        with self.assertRaises(MemoryError_):
            SpiNor(self.dev, chipdb=DB).detect()

    def test_contact_check_blocks_write(self):
        self.sim.read_noise = 10
        m = SpiNor(self.dev, chipdb=DB)
        self.assertIn("diferiram", m.detect())
        self.assertTrue(m.unstable)
        with self.assertRaisesRegex(MemoryError_, "bloqueado"):
            m.erase()
        with self.assertRaisesRegex(MemoryError_, "bloqueado"):
            m.write(b"\x00" * m.size)
        self.assertEqual(self.sim.counts["ce"], 0)
        m.allow_unstable = True
        m.erase()
        self.assertEqual(self.sim.counts["ce"], 1)

    def test_pins_hiz_after_close(self):
        self.assertEqual(self.fake.dir, 0x3F)
        self.dev.close()
        self.assertEqual(self.fake.dir, 0x00)
        self.dev.close()   # idempotente

    def test_release_all(self):
        from ch341prog.ch341 import release_all
        fake = FakeCH341(spi=SpiNorSim())
        CH341(fake)
        self.assertEqual(fake.dir, 0x3F)
        release_all()
        self.assertEqual(fake.dir, 0x00)

    def test_read_unaligned(self):
        self.sim.mem[:] = rbytes(self.sim.size)
        m = SpiNor(self.dev, chipdb=DB)
        m.detect()
        self.assertEqual(m.read(start=12345, length=70001), bytes(self.sim.mem[12345:12345 + 70001]))
        self.assertEqual(m.read(), bytes(self.sim.mem))

    def test_smart_write(self):
        self.sim.mem[:] = rbytes(self.sim.size)
        m = SpiNor(self.dev, chipdb=DB)
        m.detect()
        new = bytearray(self.sim.mem)
        new[100:110] = b"\x00" * 10          # só 1->0: não precisa apagar
        new[0x10000:0x20000] = rbytes(0x10000)  # um bloco de 64K inteiro
        new[0x300005] = new[0x300005] | 0x01 if new[0x300005] != 0xFF else 0x00
        new[0x300005] ^= 0xFF
        m.write(bytes(new))
        self.assertEqual(bytes(self.sim.mem), bytes(new))
        self.assertEqual(m.verify(bytes(new)), [])
        self.assertEqual(self.sim.counts["ce"], 0)
        self.assertEqual(self.sim.counts["erase64k"], 1)
        self.assertLessEqual(self.sim.counts["erase4k"], 1)

    def test_erase_and_blank(self):
        self.sim.mem[:] = rbytes(self.sim.size)
        m = SpiNor(self.dev, chipdb=DB)
        m.detect()
        m.erase()
        self.assertTrue(m.blank_check())

    def test_unprotect(self):
        self.sim.sr = 0x1C
        m = SpiNor(self.dev, chipdb=DB)
        m.detect()
        data = rbytes(self.sim.size)
        m.write(data, erase_first=True)
        self.assertEqual(bytes(self.sim.mem), data)

    def test_4byte(self):
        sim = SpiNorSim(b"\xC2\x20\x19", 32 << 20)  # MX25L25635F
        dev = CH341(FakeCH341(spi=sim))
        m = SpiNor(dev, chipdb=DB)
        m.detect()
        sim.mem[0x1FFFF00:0x2000000] = rbytes(256)
        self.assertEqual(m.read(start=0x1FFFF00, length=256), bytes(sim.mem[0x1FFFF00:]))
        self.assertFalse(sim.four)  # saiu do modo 4 bytes

    def test_verify_reports_diff(self):
        m = SpiNor(self.dev, chipdb=DB)
        m.detect()
        data = bytearray(b"\xff" * self.sim.size)
        data[777] = 0
        self.assertEqual(m.verify(bytes(data)), [777])


class TestSpiEeprom(unittest.TestCase):
    def roundtrip(self, name, size, page):
        sim = SpiEepromSim(size, page)
        m = SpiEeprom(CH341(FakeCH341(spi=sim)), DB.find(name, "spi_eeprom"))
        data = rbytes(size)
        m.write(data)
        self.assertEqual(bytes(sim.mem), data)
        self.assertEqual(m.read(), data)

    def test_25040_a8_bit(self):
        self.roundtrip("25040", 512, 16)

    def test_25640(self):
        self.roundtrip("25640", 8192, 32)

    def test_25M02(self):
        self.roundtrip("25M02", 262144, 256)


class TestI2c(unittest.TestCase):
    def roundtrip(self, name):
        chip = DB.find(name, "i2c")
        sim = I2cEepromSim(chip.size, chip.page, chip.extra["addrtype"])
        m = I2cEeprom(CH341(FakeCH341(i2c=sim)), chip)
        self.assertIn(name, m.detect())
        data = rbytes(chip.size)
        m.write(data)
        self.assertEqual(bytes(sim.mem), data)
        self.assertEqual(m.read(), data)
        self.assertEqual(m.verify(data), [])

    def test_24c02(self):
        self.roundtrip("24C02")

    def test_24c16_block_bits(self):
        self.roundtrip("24C16")

    def test_24c256(self):
        self.roundtrip("24C256")

    def test_24c1024(self):
        self.roundtrip("24C1024")

    def test_absent(self):
        m = I2cEeprom(CH341(FakeCH341(i2c=I2cEepromSim(base=0x20))), DB.find("24C02", "i2c"))
        with self.assertRaises(MemoryError_):
            m.detect()

    def test_scan(self):
        dev = CH341(FakeCH341(i2c=I2cEepromSim(2048, 16, 4)))
        self.assertEqual(dev.i2c_scan(), list(range(0x50, 0x58)))


class TestMicrowire(unittest.TestCase):
    def roundtrip(self, name, le=False):
        chip = DB.find(name, "mw")
        sim = MicrowireSim(chip.size, chip.extra["addrbits"], chip.extra["org"])
        m = Microwire(CH341(FakeCH341(spi=sim)), chip, little_endian=le)
        data = rbytes(chip.size)
        m.write(data)
        stored = bytes(sim.mem) if not le else b"".join(bytes(sim.mem[i:i + 2])[::-1]
                                                           for i in range(0, chip.size, 2))
        self.assertEqual(stored, data)
        self.assertEqual(m.read(), data)
        m.erase()
        self.assertTrue(m.blank_check())

    def test_93c46_x16(self):
        self.roundtrip("93C46 x16")

    def test_93c46_x8(self):
        self.roundtrip("93C46 x8")

    def test_93c66_x16_le(self):
        self.roundtrip("93C66 x16", le=True)

    def test_93c86_x8(self):
        self.roundtrip("93C86 x8")


if __name__ == "__main__":
    unittest.main()
