# ch341prog

Programador **CH341A** para Linux, substituto do NeoProgrammer: CLI no estilo do
flashrom + interface GTK4. Só Python 3 + libusb-1.0 (via ctypes) + PyGObject
para a interface. Nada para instalar com pip.

| Tipo (`-t`) | Memórias | Como identifica |
|---|---|---|
| `spi` (padrão) | SPI NOR 25xx (W25Q, MX25L, GD25Q, EN25...) | JEDEC ID; banco do flashrom (446) + Neo (opcional) |
| `spi_eeprom` | 25010 … 25M02, FRAM 25xx | escolher com `-c` |
| `i2c` | 24C00 … 24C2048, FRAM 24xx | `-c`; detecção por ACK em 0x50–0x57 |
| `mw` | 93C06/46/56/57/66/76/86 x8/x16 | `-c`; **precisa do adaptador Microwire** |

## Uso

```sh
./ch341prog.sh                       # detecta chip SPI
./ch341prog.sh -r dump.bin           # lê
./ch341prog.sh -w bios.bin           # grava só o que mudou + verifica
./ch341prog.sh -w bios.bin --erase-first   # apaga tudo antes
./ch341prog.sh -v bios.bin           # verifica
./ch341prog.sh -E                    # apaga e confere vazio
./ch341prog.sh --status              # SR1/SR2/SR3 e bits de proteção
./ch341prog.sh -t i2c -c 24C02 -r eeprom.bin
./ch341prog.sh -t i2c --scan
./ch341prog.sh -t mw -c "93C66 x16" -r x.bin   # --mw-le para palavras little-endian
./ch341prog.sh -L -t spi | grep W25Q
./ch341prog.sh gui                   # interface gráfica
```

Códigos de saída: 0 ok, 1 erro de dispositivo/argumento, 3 verificação ou checagem de vazio falhou.

### Motor flashrom (SPI NOR)
`--engine flashrom` (CLI) ou **Motor SPI: flashrom** (GUI) faz as operações de
SPI NOR com o `flashrom -p ch341a_spi` instalado, mantendo a mesma interface,
o mesmo progresso e a mesma verificação. Use para chips com tratamento especial
no flashrom (SST AAI, SFDP, unlock por fabricante). Só aceita chips do banco do
flashrom (ou Auto); I2C/Microwire/25xxx continuam no motor ch341prog.

```sh
./ch341prog.sh --engine flashrom -r dump.bin
```

### Gravação "como o flashrom"
Em SPI NOR, `-w` lê o chip, apaga só os setores de 4 KiB (ou blocos de 64 KiB)
que precisam ir de 0 para 1, grava só as páginas alteradas e verifica tudo no
final. Bits BP de proteção são limpos automaticamente. Chips maiores que 16 MiB
usam endereço de 4 bytes (`EN4B`/`EX4B`).

## Windows
Build do `.exe` (GUI + CLI) com PyInstaller no MSYS2 ou no GitHub Actions:
veja [packaging/windows/README-windows.md](packaging/windows/README-windows.md).
No Windows o CH341A precisa do driver **WinUSB** (Zadig).

## Permissão sem root

```sh
sudo cp 99-ch341a.rules /etc/udev/rules.d/ && sudo udevadm control --reload
# depois desconecte e reconecte o CH341A
```

## Cuidados de hardware
- O CH341A "preto" comum manda **5 V nos sinais** mesmo com o jumper em 3.3 V
  (o pino 9 do CH341 fica ligado a 5 V). Veja o `3.3V_Fix.jpg` no pacote do Neo.
- Chips de **1.8 V** (W25Q..W, MX25U, GD25LQ) precisam de adaptador de 1.8 V.
  A CLI avisa quando o banco marca o chip como 1.8 V.
- 24Cxx vai no lado I2C do soquete (pinos 1–8 marcados "24xx"); 93Cxx precisa
  do adaptador Microwire (CS→CS, SK→CLK, DI→MOSI, DO→MISO).

## Estrutura

```
ch341prog/usb.py       libusb-1.0 via ctypes (bulk síncrono, thread-safe)
ch341prog/ch341.py     protocolo do CH341A (UIO/CS, SPI stream em pipeline, I2C stream)
ch341prog/memories.py  SpiNor, SpiEeprom, I2cEeprom, Microwire (mesma interface)
ch341prog/chipdb.py    banco: data/flashrom_spi.json + data/neo_import.xml + genéricos
ch341prog/cli.py       CLI
ch341prog/flashrom_backend.py  motor flashrom (subprocess)
ch341prog/gui.py       interface GTK4
tools/gen_flashrom_db.py  regera o JSON a partir do fonte do flashrom
tests/                 emulador do CH341A no nível de pacote + testes
```

Testes (sem hardware): `python3 -m unittest discover -s tests`

## Situação
- Protocolo SPI/UIO copiado do `ch341a_spi.c` do flashrom. Todo o resto foi
  testado só contra o emulador. **Falta validar no CH341A real**, em especial:
  I2C (o bit de ACK no `OUT` de tamanho 0) e o alinhamento do bit dummy no
  Microwire.
- Não suportado: SPI NAND, AT45DB, EC ENE KB90xx, AVR/MCU, scripts `.pas` do Neo.

## Licença
GPL-2.0-or-later (`LICENSE`), a mesma do flashrom, do qual derivam o protocolo
do CH341A e o banco de chips SPI. Binários e dados de terceiros: `THIRD_PARTY.md`.
O banco do NeoProgrammer é opcional e não vem no repositório (sem licença declarada).

