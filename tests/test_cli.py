# SPDX-License-Identifier: GPL-2.0-or-later
"""CLI ponta a ponta contra o emulador (chip pequeno para ser rápido)."""
import contextlib
from pathlib import Path
import io
import os
import random
import sys
import tempfile
import unittest

# os testes conferem mensagens em português, qualquer que seja o idioma do sistema
os.environ["CH341PROG_LANG"] = "pt"

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from ch341prog.cli import main  # noqa: E402
from fake_ch341 import FakeCH341, I2cEepromSim, SpiNorSim  # noqa: E402


def run(argv, transport):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = main(argv + ["-q"], transport)
    return rc, out.getvalue()


class TestCli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sim = SpiNorSim(b"\xEF\x40\x14", 1 << 20)  # W25Q80
        self.fake = FakeCH341(spi=self.sim)

    def tearDown(self):
        self.tmp.cleanup()

    def path(self, n):
        return os.path.join(self.tmp.name, n)

    def test_detect(self):
        rc, out = run([], self.fake)
        self.assertEqual(rc, 0)
        self.assertIn("W25Q80", out)

    def test_write_read_verify(self):
        data = random.Random(7).randbytes(1 << 20)
        Path(self.path("in.bin")).write_bytes(data)
        rc, out = run(["-w", self.path("in.bin")], self.fake)
        self.assertEqual(rc, 0, out)
        self.assertIn("Verificado OK", out)
        rc, out = run(["-r", self.path("out.bin")], self.fake)
        self.assertEqual(rc, 0)
        self.assertEqual(Path(self.path("out.bin")).read_bytes(), data)

    def test_verify_fail(self):
        Path(self.path("z.bin")).write_bytes(b"\x00" * (1 << 20))
        rc, out = run(["-v", self.path("z.bin")], self.fake)
        self.assertEqual(rc, 3)
        self.assertIn("FALHOU", out)

    def test_size_mismatch(self):
        Path(self.path("s.bin")).write_bytes(b"\x00" * 100)
        with self.assertRaises(SystemExit):
            run(["-w", self.path("s.bin")], self.fake)

    def test_i2c(self):
        sim = I2cEepromSim(256, 8, 1)
        fake = FakeCH341(i2c=sim)
        data = bytes(range(256))
        Path(self.path("e.bin")).write_bytes(data)
        rc, out = run(["-t", "i2c", "-c", "24C02", "-w", self.path("e.bin")], fake)
        self.assertEqual(rc, 0, out)
        self.assertEqual(bytes(sim.mem), data)
        rc, out = run(["-t", "i2c", "--scan"], fake)
        self.assertIn("0x50", out)


if __name__ == "__main__":
    unittest.main()
