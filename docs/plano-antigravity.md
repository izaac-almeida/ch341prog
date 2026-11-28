# Plano sugerido pelo Antigravity (Gemini) — 2026-11-27 21:47

> Copiado da conversa agy 2ada7d58-1e45-403b-bef0-19a9170b8444, passo 27.

### 1. Ajustes pontuais no que já existe ([usb.py](../ch341prog/usb.py))
- **Context manager (`__enter__` / `__exit__`):** adicionar em `BulkDevice` para garantir `close()` mesmo em caso de erro/Ctrl+C.
- **Short reads:** em `libusb_bulk_transfer`, uma leitura pode retornar menos bytes que o pedido; a camada acima precisa acumular até completar o tamanho esperado.
- **Recuperação de stall:** expor `libusb_clear_halt` para limpar `pipe/stall` (`-9`) sem precisar reabrir o dispositivo.

---

### 2. Próximos módulos (ordem sugerida)

1. **`ch341prog/ch341.py` — Protocolo CH341A (EPP/SPI: `VID=0x1A86`, `PID=0x5512`, `EP_OUT=0x02`, `EP_IN=0x82`)**
   - **Bit-reversal obrigatório:** o hardware do CH341A envia/recebe SPI **LSB-first**; usar uma lookup table de 256 bytes para inverter os bits na ida e na volta.
   - **Comandos:** `0xA1` (`UIO_STREAM` para baixar/subir `CS#`), `0xA8` (`SPI_STREAM`, máx. 31 bytes de payload por comando em pacotes de 32 bytes) e configuração de clock via `0xAA`/`0xAB` (`I2C_STREAM` set speed).
   - **Pipeline em threads:** aproveitar o release do GIL no `ctypes` (já previsto na docstring de [usb.py](../ch341prog/usb.py#L4-L5)) para leituras grandes sem perder sincronismo entre `write` e `read`.

2. **`ch341prog/chips.py` — Catálogo de chips**
   - Carregar [flashrom_spi.json](../ch341prog/data/flashrom_spi.json) e complementar com parser de [neo_import.xml](../ch341prog/data/neo_import.xml).
   - Busca por JEDEC ID (`RDID` 3 bytes e 4 bytes) + fallback de seleção manual por nome (útil quando há colisão de ID).

3. **`ch341prog/spi_flash.py` — Operações SPI NOR**
   - `rdid()` (`0x9F`), `read_status()` (`0x05`/`0x35`), `write_enable()` (`0x06`) e polling de `WIP`/`BUSY`.
   - Limpeza opcional/avisada dos bits de proteção (`BP0..BP3`) antes de apagar/gravar.
   - Leitura (`0x03`/`0x0B`) e escrita paginada (`0x02`, respeitando `page` de 256 B e pulando páginas `0xFF`).
   - Suporte a **4-byte addressing (`4ba`)** para chips > 16 MB (`0x13`/`0x12`/`0xDC` ou `EN4B` `0xB7`).
   - Seleção do melhor opcode de erase a partir de `erase` no JSON (`20`, `52`, `D8`, `C7`) + verificação obrigatória pós-escrita.

4. **`ch341prog/cli.py` + `ch341prog/__main__.py` — CLI**
   - Usar `argparse` (stdlib) com subcomandos: `probe`, `read`, `write`, `erase`, `verify`, `status`, e flag `--chip` para override manual.

5. **`tests/` — Testes com `unittest` (stdlib)**
   - Como `pytest` não está instalado, usar `python3 -m unittest` com um mock de `BulkDevice` cobrindo: bit-reversal, `CS#`, chunking de 31 bytes, paginação, `4ba`, escolha de eraser e carregamento dos dados de `data/`.

---

## Situação de cada item (Claude, 2026-11-27)

| Item do plano | Situação |
|---|---|
| Context manager em `BulkDevice` | **Feito** agora (`usb.py`). `CH341` já tinha. |
| Short reads | Já tratado: `CH341._xfer` acumula pacotes até completar o tamanho esperado. |
| `libusb_clear_halt` | **Feito** agora: `BulkDevice.clear_halt()`. |
| Opcodes do CH341 | **Correção:** `0xA1` é `SET_OUTPUT`, não UIO; o CS é controlado por `0xAB` (`UIO_STREAM`); a velocidade vai em `0xAA 0x6x` (`I2C_STREAM` + `STM_SET`). O código segue o `programmers/ch341a_spi.c` do flashrom. |
| Bit-reversal / chunk de 31 B / pipeline em threads | Feito em `ch341.py`. |
| Catálogo (`chips.py`) | Feito como `chipdb.py`: flashrom (446) + Neo + 24Cxx/93Cxx/25xxx genéricos. Nomes com `/` e curinga `.` do flashrom. |
| SPI NOR (RDID, WIP, BP, 4BA, erase, verify) | Feito em `memories.py` (`SpiNor`), com gravação "smart" igual ao flashrom. 4BA via `EN4B`/`EX4B`. |
| CLI com argparse | Próximo passo (flags no estilo do flashrom: `-r/-w/-v/-E`). |
| Testes `unittest` com mock | Feito, e indo além de um mock: `tests/fake_ch341.py` emula os pacotes do CH341 + chips SPI NOR, 25xx, 24Cxx e 93Cxx. 22 testes passando. |
