# Componentes de terceiros

O ch341prog é distribuído sob a **GPL-2.0-or-later** (arquivo `LICENSE`).
Partes derivam do flashrom, também GPL-2.0-or-later.

| Componente | Onde | Licença | Fonte |
|---|---|---|---|
| Protocolo do CH341A (`ch341prog/ch341.py`) | derivado de `programmers/ch341a_spi.c` do flashrom | GPL-2.0-or-later | https://github.com/flashrom/flashrom |
| Banco de chips SPI (`ch341prog/data/flashrom_spi.json`) | gerado por `tools/gen_flashrom_db.py` a partir de `flashchips/*.c` e `include/flashchips.h` do flashrom v1.8.0 | GPL-2.0-or-later | https://github.com/flashrom/flashrom/tree/v1.8.0 |
| `packaging/windows/vendor/flashrom.exe` | flashrom v1.8.0 compilado com MinGW (x86_64-w64-mingw32), libusb estática | GPL-2.0-or-later (texto em `LICENSE`) | tag `v1.8.0` em https://github.com/flashrom/flashrom (sem modificações) |
| `packaging/windows/vendor/libusb-1.0.dll` | libusb v1.0.30 compilada com MinGW, `--enable-shared` | LGPL-2.1-or-later (`vendor/COPYING.libusb-LGPL-2.1`) | tag `v1.0.30` em https://github.com/libusb/libusb (sem modificações) |
| `packaging/windows/vendor/zadig.exe` (vai para `driver\` no pacote) | Zadig 2.9 (libwdi v1.5.1), binário oficial assinado pela Akeo Consulting, sem modificações; SHA-256 `4ecaa95df3da3621486a043aef8b3050b8bafe7c901402871e816229ef82039b`. Programa independente, só distribuído junto | GPL-3.0-or-later (`vendor/COPYING.zadig-GPL-3.0`) | tag `v1.5.1` em https://github.com/pbatard/libwdi |
| Banco do NeoProgrammer (`ch341prog/data/neo_import.xml`) | **não incluído**: o `Import.xml` do NeoProgrammer não declara licença | — | veja abaixo |

## Banco de chips do NeoProgrammer (opcional)

O `Import.xml` que acompanha o NeoProgrammer acrescenta ~200 chips SPI e algumas
EEPROMs I2C/Microwire. Como ele não tem licença declarada, não está no repositório
nem no instalador. Para usar no seu computador:

```sh
cp /caminho/do/NeoProgrammer/Import.xml ch341prog/data/neo_import.xml
# ou, sem copiar:
./ch341prog.sh --neo-xml /caminho/do/NeoProgrammer/Import.xml -L
```

Builds pessoais do Windows podem embuti-lo com `CH341PROG_INCLUDE_NEO=1`;
não redistribua esse bundle.
