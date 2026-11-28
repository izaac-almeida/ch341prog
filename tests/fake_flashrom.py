#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Imita a saída do flashrom 1.8 para testar o parser do motor flashrom.

Estado: imagem do chip em $FAKE_FLASHROM_IMG. $FAKE_FLASHROM_MULTI=1 simula
dois chips do banco com o mesmo ID (exige -c).
"""
import os
import sys

args = sys.argv[1:]
img_path = os.environ["FAKE_FLASHROM_IMG"]
size = os.path.getsize(img_path)
chip = args[args.index("-c") + 1] if "-c" in args else None

if args == ["-R"]:
    print("flashrom v1.8.0 (git:v1.8.0) on Linux")
    sys.exit(0)
print("flashrom v1.8.0 (git:v1.8.0) on Linux 7.3 (x86_64)")
print("flashrom is free software, get the source code at https://flashrom.org\n")
if os.environ.get("FAKE_FLASHROM_MULTI") and not chip:
    print('Multiple flash chip definitions match the detected chip(s): "W25Q80BV/W25Q80DV", "W25Q80RV"')
    print("Please specify which chip definition to use with the -c <chipname> option.")
    sys.exit(1)
name = chip or "W25Q80BV/W25Q80DV"
print(f'Found Winbond flash chip "{name}" ({size // 1024} kB, SPI) on ch341a_spi.')


def bar(tag):
    for p in (0, 25, 50, 75, 100):
        sys.stdout.write(f"[{tag}: {p:3d}%]..." + "\b \b" * 40)
    sys.stdout.write("done.\n")


if "--flash-size" in args:
    print(size)
elif "-r" in args:
    out = args[args.index("-r") + 1]
    print("Reading flash... ", end="")
    bar("READ")
    with open(img_path, "rb") as f, open(out, "wb") as g:
        g.write(f.read())
elif "-w" in args:
    src = open(args[args.index("-w") + 1], "rb").read()
    print("Reading old flash chip contents... done.")
    bar("WRITE")
    open(img_path, "wb").write(src)
elif "-E" in args:
    bar("ERASE")
    open(img_path, "wb").write(b"\xff" * size)
elif "-v" in args:
    ref = open(args[args.index("-v") + 1], "rb").read()
    cur = open(img_path, "rb").read()
    print("Verifying flash... ", end="")
    bar("READ")
    for i, (a, b) in enumerate(zip(ref, cur)):
        if a != b:
            sys.stderr.write(f"FAILED at 0x{i:08x}! Expected=0x{a:02x}, Found=0x{b:02x}, failed byte count from 0x00000000-0x{size - 1:08x}: 0x1\n")
            print("Your flash chip is in an unknown state.")
            sys.exit(3)
    print("VERIFIED.")
sys.exit(0)
