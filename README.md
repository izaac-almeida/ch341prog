# CH341 PROGRAMMER

**Português** · [English](README.en.md)

Programador de memórias para o **CH341A** (USB `1a86:5512`), de código aberto, para
**Windows e Linux**. Tem interface gráfica (GTK4) e linha de comando no estilo do
flashrom. Lê, grava, apaga e verifica SPI NOR (25xx), SPI EEPROM (25xxx), I2C (24Cxx)
e Microwire (93Cxx).

![CH341 PROGRAMMER detectando um chip SPI NOR](docs/img/gui.png)

**Download (Windows):** [última versão em Releases](https://github.com/izaac-almeida/ch341prog/releases/latest)
— instalador `ch341prog-<versão>-setup-x64.exe` ou ZIP portátil.

> O comando e o pacote Python se chamam `ch341prog`; "CH341 PROGRAMMER" é o nome do programa.

## Por que usar em vez do NeoProgrammer

O NeoProgrammer é um freeware de código fechado que roda só no Windows com o driver
da WCH. O CH341 PROGRAMMER cobre o mesmo uso do dia a dia com estas vantagens:

| | CH341 PROGRAMMER | NeoProgrammer |
|---|---|---|
| Código | aberto (GPL-2.0-or-later) | fechado |
| Sistemas | Windows 10/11 e Linux | só Windows |
| Driver no Windows | WinUSB (o mesmo do flashrom), com o Zadig no pacote | CH341PAR da WCH |
| Linha de comando | sim, com códigos de saída para scripts | não |
| Banco de chips SPI | o do flashrom (446 chips) + o do Neo, se você tiver o `Import.xml` | próprio |
| Motor alternativo | pode usar o próprio `flashrom` para SPI NOR, na mesma interface | não |

Outras melhorias:

- **Gravação inteligente:** lê o chip, apaga só os setores que mudaram (4 KiB, ou
  64 KiB quando o bloco inteiro mudou), grava só as páginas alteradas e verifica
  tudo no final. Com poucas mudanças, grava e apaga só uma fração do chip, o que economiza
  tempo e ciclos de escrita.
- **Detecção à prova de mau contato:** o ID JEDEC é lido 5 vezes e precisa de
  consenso; `FFFFFF`/`000000` não contam. A assinatura SFDP é conferida, e os
  primeiros 4 KiB são lidos duas vezes. Se as leituras diferirem, gravar e apagar
  ficam bloqueados até o contato ser corrigido.
- **Proteção contra o "bug dos 5 V":** os pinos do CH341A só ficam como saída
  durante a operação. No resto do tempo, e também em erro, Ctrl+C ou kill, ficam em
  alta impedância. O programa avisa sobre os 5 V da placa preta e mostra a tensão
  esperada do chip (alerta para chips de 1,8 V).
- **Destrava o CH341A sozinho:** se um programa morreu no meio de uma transferência,
  o CH341A fica travado (timeout no USB). Ao abrir, o CH341 PROGRAMMER limpa as
  respostas presas, sem precisar desconectar.
- **Proteção de escrita:** limpa os bits BP do status register automaticamente.
  Chips acima de 16 MiB usam endereço de 4 bytes.
- **Português e inglês:** seletor de idioma na interface (Sistema / Português / English) e
  `--lang pt|en` na linha de comando. Por padrão, segue o idioma do sistema.
- **Editor hexadecimal**, busca de chip por nome, fabricante ou ID, e tema claro/escuro.

Validado em hardware real, no Linux e no Windows: W25Q128 e MX25L3205. Em todos os casos,
as leituras bateram byte a byte com o flashrom.

## Instalação no Windows (10/11, x64)

1. Baixe o instalador `ch341prog-<versão>-setup-x64.exe` em
   [Releases](https://github.com/izaac-almeida/ch341prog/releases/latest) e execute.
   Ele instala só para o seu usuário (sem admin). Se preferir, use o ZIP portátil.
2. Conecte o CH341A.
3. **Instale o driver WinUSB (só na primeira vez):** menu Iniciar →
   **CH341 PROGRAMMER → Instalar driver USB (Zadig)**. Ele pede permissão de administrador.
   - Se o CH341A não aparecer na lista, use **Options → List All Devices**.
   - Escolha o dispositivo cujo **USB ID** é **1A86 5512**.
   - Do lado direito, deixe **WinUSB** e clique em **Install Driver** (ou **Replace Driver**).
4. Abra **CH341 PROGRAMMER** pelo menu Iniciar ou pela área de trabalho.
5. Coloque o chip no soquete ou na garra (pino 1 no lugar certo) e clique em **Detectar**.

> Com o WinUSB, programas que usam o driver da WCH (NeoProgrammer, ASProgrammer)
> deixam de enxergar o CH341A. Para voltar, use o Gerenciador de Dispositivos →
> Atualizar driver → escolher o CH341PAR. Detalhes em
> [packaging/windows/README-windows.md](packaging/windows/README-windows.md).

Linha de comando no Windows: `ch341prog.exe` fica na pasta de instalação. Marque
"Adicionar ao PATH" no instalador para chamá-lo de qualquer terminal.

## Instalação no Linux

1. Instale as dependências (Python 3, PyGObject com GTK4 e libusb-1.0):

   ```sh
   # Arch / CachyOS / Manjaro
   sudo pacman -S --needed python python-gobject gtk4 libusb git
   # Debian / Ubuntu / Mint
   sudo apt install python3 python3-gi gir1.2-gtk-4.0 libusb-1.0-0 git
   # Fedora
   sudo dnf install python3 python3-gobject gtk4 libusb1 git
   ```

   Opcional: `flashrom`, para usar o motor flashrom.

2. Baixe o programa:

   ```sh
   git clone https://github.com/izaac-almeida/ch341prog.git
   cd ch341prog
   ```

3. Permita o acesso ao CH341A sem root (só na primeira vez):

   ```sh
   sudo cp 99-ch341a.rules /etc/udev/rules.d/
   sudo udevadm control --reload
   ```

   Depois desconecte e reconecte o CH341A.

4. Abra a interface gráfica ou use a linha de comando:

   ```sh
   ./ch341prog.sh gui        # interface gráfica
   ./ch341prog.sh            # detecta o chip SPI pela linha de comando
   ```

Não é preciso `pip install`: o programa usa só a biblioteca padrão do Python, a
libusb (via ctypes) e o PyGObject.

## Passo a passo: fazer backup e gravar

Na interface gráfica:

1. **Detectar:** confere o chip e mostra fabricante, modelo, tamanho e tensão.
2. **Ler**, depois **Salvar arquivo:** guarde sempre o backup do conteúdo original antes de gravar.
3. **Abrir arquivo:** carrega a imagem que você quer gravar.
4. **Gravar:** grava só o que mudou e verifica no final.
5. **Verificar** ou **Checar vazio**, quando quiser conferir.

Na linha de comando:

```sh
./ch341prog.sh -r backup.bin            # lê o chip inteiro
./ch341prog.sh -w nova.bin              # grava só o que mudou e verifica
./ch341prog.sh -w nova.bin --erase-first   # apaga tudo antes de gravar
./ch341prog.sh -v nova.bin              # só verifica
./ch341prog.sh -E                       # apaga e confere se ficou vazio
./ch341prog.sh --status                 # SR1/SR2/SR3 e bits de proteção
./ch341prog.sh -t i2c -c 24C02 -r eeprom.bin
./ch341prog.sh -t i2c --scan
./ch341prog.sh -t mw -c "93C66 x16" -r x.bin   # --mw-le para palavras little-endian
./ch341prog.sh -L -t spi | grep W25Q    # lista chips do banco
./ch341prog.sh --engine flashrom -r dump.bin   # usa o flashrom instalado
./ch341prog.sh --lang en -r backup.bin  # mensagens em inglês
```

No Windows, troque `./ch341prog.sh` por `ch341prog.exe`.
Códigos de saída: 0 ok, 1 erro de dispositivo ou argumento, 3 falha na verificação
ou na checagem de vazio.

| Tipo (`-t`) | Memórias | Como identifica |
|---|---|---|
| `spi` (padrão) | SPI NOR 25xx (W25Q, MX25L, GD25Q, EN25...) | JEDEC ID; banco do flashrom + Neo (opcional) |
| `spi_eeprom` | 25010 … 25M02, FRAM 25xx | escolher com `-c` |
| `i2c` | 24C00 … 24C2048, FRAM 24xx | `-c`; detecção por ACK em 0x50–0x57 |
| `mw` | 93C06/46/56/57/66/76/86 x8/x16 | `-c`; **precisa do adaptador Microwire** |

### Motor flashrom (SPI NOR)
`--engine flashrom` (CLI) ou **Motor SPI: flashrom** (GUI) faz as operações de
SPI NOR pelo `flashrom -p ch341a_spi`, com a mesma interface, o mesmo progresso e a
mesma verificação. Use para chips com tratamento especial no flashrom (SST AAI,
unlock por fabricante). I2C, Microwire e 25xxx continuam no motor próprio.

## Cuidados de hardware

- **5 V nos sinais:** o CH341A "preto" comum manda 5 V em CS/SCK/MOSI mesmo com o
  jumper em 3,3 V, porque o CH341 é alimentado com 5 V. Meça com o multímetro; se der
  5 V, faça o mod que alimenta o CH341 com 3,3 V ou use um conversor de nível. Gravar
  muitas vezes com 5 V pode danificar memórias de 3,3 V.
- **Chips de 1,8 V** (W25Q..W, MX25U, GD25LQ) precisam do adaptador de 1,8 V. O
  programa mostra a tensão esperada e avisa.
- **Orientação:** o pino 1 do chip (bolinha) vai no pino 1 do soquete. Com a garra,
  confira o fio vermelho no pino 1.
- 24Cxx vai no lado I2C do soquete (pinos marcados "24xx"). 93Cxx precisa do
  adaptador Microwire (CS→CS, SK→CLK, DI→MOSI, DO→MISO).

## Limitações

- I2C (24Cxx) e Microwire (93Cxx) foram testados só contra o emulador, ainda não em chip real.
- Não suportado (o NeoProgrammer suporta): SPI NAND, AT45DB, EC ENE KB90xx, AVR/MCU,
  scripts `.pas`.

## Para desenvolvedores

```
ch341prog/usb.py       libusb-1.0 via ctypes
ch341prog/ch341.py     protocolo do CH341A (UIO/CS, SPI stream, I2C stream)
ch341prog/memories.py  SpiNor, SpiEeprom, I2cEeprom, Microwire (mesma interface)
ch341prog/chipdb.py    banco: data/flashrom_spi.json + data/neo_import.xml + genéricos
ch341prog/cli.py       linha de comando
ch341prog/flashrom_backend.py  motor flashrom (subprocess)
ch341prog/gui.py       interface GTK4
ch341prog/i18n.py      tradução: _("frase em pt") + data/en_core.json e data/en_gui.json
tools/gen_flashrom_db.py  regera o JSON a partir do fonte do flashrom
tests/                 emulador do CH341A no nível de pacote + testes
packaging/windows/     build Windows (PyInstaller + MSYS2, Inno Setup, GitHub Actions)
```

Testes (sem hardware): `python3 -m unittest discover -s tests`.
Build Windows: veja [packaging/windows/README-windows.md](packaging/windows/README-windows.md).

## Licença

GPL-2.0-or-later (`LICENSE`), a mesma do flashrom, do qual derivam o protocolo do
CH341A e o banco de chips SPI. Binários e dados de terceiros (libusb, flashrom,
Zadig): veja `THIRD_PARTY.md`. O banco do NeoProgrammer é opcional e não vem no
repositório, porque não tem licença declarada.
