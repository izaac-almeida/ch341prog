# SPDX-License-Identifier: GPL-2.0-or-later
"""Motor flashrom contra um flashrom falso (parser de saída/progresso/erros)."""
import os
import random
import sys
import tempfile
import unittest

# os testes conferem mensagens em português, qualquer que seja o idioma do sistema
os.environ["CH341PROG_LANG"] = "pt"
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))

from ch341prog.chipdb import Chip, ChipDB  # noqa: E402
from ch341prog.flashrom_backend import FlashromSpi  # noqa: E402
from ch341prog.memories import MemoryError_  # noqa: E402

DB = ChipDB()
# via interpretador: no Windows um .py não é executável direto
FAKE = [sys.executable, str(HERE / "fake_flashrom.py")]


class TestFlashromBackend(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.img = Path(self.tmp.name) / "chip.bin"
        self.img.write_bytes(b"\xff" * 65536)
        os.environ["FAKE_FLASHROM_IMG"] = str(self.img)
        os.environ.pop("FAKE_FLASHROM_MULTI", None)

    def tearDown(self):
        self.tmp.cleanup()

    def mem(self, chip=None):
        return FlashromSpi(chip, DB, binary=FAKE)

    def test_detect_and_progress(self):
        m = self.mem()
        self.assertIn("W25Q80BV/W25Q80DV", m.detect())
        self.assertEqual(m.size, 65536)
        calls = []
        data = m.read(lambda *a: calls.append(a))
        self.assertEqual(data, b"\xff" * 65536)
        self.assertEqual([c[1] for c in calls], [0, 16384, 32768, 49152, 65536])

    def test_write_verify_cycle(self):
        m = self.mem()
        m.detect()
        data = random.Random(1).randbytes(65536)
        m.write(data)
        self.assertEqual(self.img.read_bytes(), data)
        self.assertEqual(m.verify(data), [])
        bad = bytearray(data)
        bad[0x1234] ^= 0xFF
        self.assertEqual(m.verify(bytes(bad)), [0x1234])
        m.erase()
        self.assertTrue(m.blank_check())

    def test_multiple_matches_picks_first(self):
        os.environ["FAKE_FLASHROM_MULTI"] = "1"
        m = self.mem()
        txt = m.detect()
        self.assertIn("W25Q80RV", txt)
        self.assertEqual(m._chipname, "W25Q80BV/W25Q80DV")

    def test_neo_only_chip_rejected(self):
        # o banco do Neo é opcional (fora do repositório): chip sintético
        neo = Chip("ACE25C512", "ACE", "spi", 65536, 256, "A13110", {"src": "neo"})
        with self.assertRaises(MemoryError_):
            self.mem(neo)


if __name__ == "__main__":
    unittest.main()
