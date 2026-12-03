# CH341 PROGRAMMER

[Português](README.md) · **English**

Open-source memory programmer for the **CH341A** (USB `1a86:5512`), for
**Windows and Linux**. It has a graphical interface (GTK4) and a flashrom-style
command line. It reads, writes, erases and verifies SPI NOR (25xx), SPI EEPROM (25xxx),
I2C (24Cxx) and Microwire (93Cxx).

![CH341 PROGRAMMER detecting an SPI NOR chip](docs/img/gui-en.png)

**Download (Windows):** [latest version in Releases](https://github.com/izaac-almeida/ch341prog/releases/latest)
— installer `ch341prog-<version>-setup-x64.exe` or portable ZIP.

> The command and the Python package are named `ch341prog`; "CH341 PROGRAMMER" is the program's name.

## Why use it instead of NeoProgrammer

NeoProgrammer is closed-source freeware that runs only on Windows with the WCH
driver. CH341 PROGRAMMER covers the same everyday use, with these advantages:

| | CH341 PROGRAMMER | NeoProgrammer |
|---|---|---|
| Source code | open (GPL-2.0-or-later) | closed |
| Systems | Windows 10/11 and Linux | Windows only |
| Windows driver | WinUSB (the same as flashrom), with Zadig included | WCH CH341PAR |
| Command line | yes, with exit codes for scripts | no |
| SPI chip database | flashrom's (446 chips) + Neo's, if you have its `Import.xml` | its own |
| Alternative engine | can use `flashrom` itself for SPI NOR, in the same interface | no |

Other improvements:

- **Smart write:** reads the chip, erases only the sectors that changed (4 KiB, or
  64 KiB when the whole block changed), writes only the modified pages and verifies
  everything at the end. With few changes, it writes and erases only a fraction of the
  chip, which saves time and write cycles.
- **Bad-contact-proof detection:** the JEDEC ID is read 5 times and needs a
  consensus; `FFFFFF`/`000000` do not count. The SFDP signature is checked, and the
  first 4 KiB are read twice. If the reads differ, write and erase are blocked until
  the contact is fixed.
- **Protection against the "5 V bug":** the CH341A pins are only driven as outputs
  during an operation. The rest of the time, and also on error, Ctrl+C or kill, they
  stay in high impedance. The program warns about the black board's 5 V and shows the
  chip's expected voltage (with an alert for 1.8 V chips).
- **Unsticks the CH341A by itself:** if a program died in the middle of a transfer,
  the CH341A gets stuck (USB timeout). On opening, CH341 PROGRAMMER clears the pending
  responses, with no need to unplug it.
- **Write protection:** clears the status register BP bits automatically.
  Chips above 16 MiB use 4-byte addressing.
- **Portuguese and English:** language selector in the interface (System / Português /
  English) and `--lang pt|en` on the command line. By default it follows the system language.
- **Hex editor**, chip search by name, vendor or ID, and light/dark theme.

Validated on real hardware, on Linux and on Windows: W25Q128 and MX25L3205. In every
case, the reads matched flashrom byte for byte.

## Installing on Windows (10/11, x64)

1. Download the installer `ch341prog-<version>-setup-x64.exe` from
   [Releases](https://github.com/izaac-almeida/ch341prog/releases/latest) and run it.
   It installs for your user only (no admin). If you prefer, use the portable ZIP.
   The installer follows the Windows language (Portuguese or English).
2. Plug in the CH341A.
3. **Install the WinUSB driver (first time only):** Start menu →
   **CH341 PROGRAMMER → Install USB driver (Zadig)**. It asks for administrator permission.
   - If the CH341A does not show up in the list, use **Options → List All Devices**.
   - Choose the device whose **USB ID** is **1A86 5512**.
   - On the right side, keep **WinUSB** and click **Install Driver** (or **Replace Driver**).
4. Open **CH341 PROGRAMMER** from the Start menu or the desktop.
5. Put the chip in the socket or the clip (pin 1 in the right place) and click **Detect**.

> With WinUSB, programs that use the WCH driver (NeoProgrammer, ASProgrammer) no
> longer see the CH341A. To switch back, use Device Manager → Update driver → choose
> CH341PAR. Details (in Portuguese) in
> [packaging/windows/README-windows.md](packaging/windows/README-windows.md).

Command line on Windows: `ch341prog.exe` is in the installation folder. Check
"Add installation folder to PATH" in the installer to call it from any terminal.

## Installing on Linux

1. Install the dependencies (Python 3, PyGObject with GTK4 and libusb-1.0):

   ```sh
   # Arch / CachyOS / Manjaro
   sudo pacman -S --needed python python-gobject gtk4 libusb git
   # Debian / Ubuntu / Mint
   sudo apt install python3 python3-gi gir1.2-gtk-4.0 libusb-1.0-0 git
   # Fedora
   sudo dnf install python3 python3-gobject gtk4 libusb1 git
   ```

   Optional: `flashrom`, to use the flashrom engine.

2. Get the program:

   ```sh
   git clone https://github.com/izaac-almeida/ch341prog.git
   cd ch341prog
   ```

3. Allow access to the CH341A without root (first time only):

   ```sh
   sudo cp 99-ch341a.rules /etc/udev/rules.d/
   sudo udevadm control --reload
   ```

   Then unplug and plug the CH341A back in.

4. Open the graphical interface or use the command line:

   ```sh
   ./ch341prog.sh gui        # graphical interface
   ./ch341prog.sh            # detect the SPI chip from the command line
   ```

No `pip install` needed: the program uses only the Python standard library, libusb
(through ctypes) and PyGObject.

## Step by step: back up and write

In the graphical interface:

1. **Detect:** checks the chip and shows vendor, model, size and voltage.
2. **Read**, then **Save file:** always keep a backup of the original contents before writing.
3. **Open file:** loads the image you want to write.
4. **Write:** writes only what changed and verifies at the end.
5. **Verify** or **Blank check**, whenever you want to check.

On the command line:

```sh
./ch341prog.sh -r backup.bin            # read the whole chip
./ch341prog.sh -w new.bin               # write only what changed and verify
./ch341prog.sh -w new.bin --erase-first # erase everything before writing
./ch341prog.sh -v new.bin               # verify only
./ch341prog.sh -E                       # erase and check that it is blank
./ch341prog.sh --status                 # SR1/SR2/SR3 and protection bits
./ch341prog.sh -t i2c -c 24C02 -r eeprom.bin
./ch341prog.sh -t i2c --scan
./ch341prog.sh -t mw -c "93C66 x16" -r x.bin   # --mw-le for little-endian words
./ch341prog.sh -L -t spi | grep W25Q    # list chips in the database
./ch341prog.sh --engine flashrom -r dump.bin   # use the installed flashrom
./ch341prog.sh --lang en -r backup.bin  # messages in English
```

On Windows, replace `./ch341prog.sh` with `ch341prog.exe`.
Exit codes: 0 ok, 1 device or argument error, 3 verification or blank check failed.

| Type (`-t`) | Memories | How it identifies |
|---|---|---|
| `spi` (default) | SPI NOR 25xx (W25Q, MX25L, GD25Q, EN25...) | JEDEC ID; flashrom database + Neo (optional) |
| `spi_eeprom` | 25010 … 25M02, FRAM 25xx | choose with `-c` |
| `i2c` | 24C00 … 24C2048, FRAM 24xx | `-c`; detection by ACK at 0x50–0x57 |
| `mw` | 93C06/46/56/57/66/76/86 x8/x16 | `-c`; **needs the Microwire adapter** |

### flashrom engine (SPI NOR)
`--engine flashrom` (CLI) or **SPI engine: flashrom** (GUI) runs the SPI NOR
operations through `flashrom -p ch341a_spi`, with the same interface, the same
progress and the same verification. Use it for chips that get special handling in
flashrom (SST AAI, vendor-specific unlock). I2C, Microwire and 25xxx stay on the
built-in engine.

## Hardware notes

- **5 V on the signals:** the common "black" CH341A sends 5 V on CS/SCK/MOSI even with
  the jumper at 3.3 V, because the CH341 is powered at 5 V. Measure with a multimeter;
  if you get 5 V, do the mod that powers the CH341 at 3.3 V or use a level shifter.
  Writing many times at 5 V can damage 3.3 V memories.
- **1.8 V chips** (W25Q..W, MX25U, GD25LQ) need the 1.8 V adapter. The program shows
  the expected voltage and warns you.
- **Orientation:** the chip's pin 1 (dot) goes to the socket's pin 1. With the clip,
  check that the red wire is on pin 1.
- 24Cxx goes on the I2C side of the socket (pins marked "24xx"). 93Cxx needs the
  Microwire adapter (CS→CS, SK→CLK, DI→MOSI, DO→MISO).

## Limitations

- I2C (24Cxx) and Microwire (93Cxx) were tested only against the emulator, not yet on a real chip.
- Not supported (NeoProgrammer supports them): SPI NAND, AT45DB, EC ENE KB90xx, AVR/MCU,
  `.pas` scripts.

## For developers

```
ch341prog/usb.py       libusb-1.0 through ctypes
ch341prog/ch341.py     CH341A protocol (UIO/CS, SPI stream, I2C stream)
ch341prog/memories.py  SpiNor, SpiEeprom, I2cEeprom, Microwire (same interface)
ch341prog/chipdb.py    database: data/flashrom_spi.json + data/neo_import.xml + generic
ch341prog/cli.py       command line
ch341prog/flashrom_backend.py  flashrom engine (subprocess)
ch341prog/gui.py       GTK4 interface
ch341prog/i18n.py      translation: _("Portuguese phrase") + data/en_core.json and data/en_gui.json
tools/gen_flashrom_db.py  regenerates the JSON from the flashrom source
tests/                 packet-level CH341A emulator + tests
packaging/windows/     Windows build (PyInstaller + MSYS2, Inno Setup, GitHub Actions)
```

Source strings are in Portuguese; `tests/test_i18n.py` fails if any marked string has
no English translation. Tests (no hardware): `python3 -m unittest discover -s tests`.
Windows build: see [packaging/windows/README-windows.md](packaging/windows/README-windows.md).

## License

GPL-2.0-or-later (`LICENSE`), the same as flashrom, from which the CH341A protocol and
the SPI chip database derive. Third-party binaries and data (libusb, flashrom, Zadig):
see `THIRD_PARTY.md`. The NeoProgrammer database is optional and is not in the
repository, because it has no declared license.
