#!/usr/bin/env python3
"""Collect what the first flash of a V1 panel needs (dual boot next to the vendor firmware).

    tools/make_flash_package.py <output dir>

Writes three files and prints their SHA-256:
  partition-table.bin  -> 0x8000    vendor table plus our partitions in the unused space
  otadata-app1.bin     -> 0xa000    boot selector pointing at app1 (ours)
  homebutton.bin       -> 0x210000  our firmware (app1)
The bootloader, app0 (vendor firmware), the vendor's nvs and data are not touched.

The boot selector uses sequence number 8: the panel had 7 (app0 of two slots). With the three
slots of the new table the bootloader starts slot (seq - 1) % 3, so 8 means app1 and 7 still
means app0. The image state is left "undefined", which every bootloader simply boots.
"""
import hashlib, shutil, struct, sys, zlib
from pathlib import Path

BUILD = Path(__file__).resolve().parent.parent / "firmware" / "build_v1"
SLOTS, SEQ = 3, 8
APP1_OFFSET, APP_SIZE = 0x210000, 0x200000


def otadata_entry(seq: int) -> bytes:
    crc = zlib.crc32(struct.pack("<I", seq), 0xFFFFFFFF)
    return struct.pack("<I", seq) + b"\xff" * 20 + struct.pack("<II", 0xFFFFFFFF, crc)


def main() -> None:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    assert zlib.crc32(struct.pack("<I", 1), 0xFFFFFFFF) == 0x4743989A  # known otadata CRC for seq 1
    assert (SEQ - 1) % SLOTS == 1
    table = (BUILD / "partition_table" / "partition-table.bin").read_bytes()
    entries = [table[i:i + 32] for i in range(0, len(table), 32) if table[i:i + 2] == b"\xaa\x50"]
    app1 = [e for e in entries if e[12:28].rstrip(b"\0") == b"app1"][0]
    assert struct.unpack("<II", app1[4:12]) == (APP1_OFFSET, APP_SIZE)
    app = (BUILD / "homebutton.bin").read_bytes()
    assert app[0] == 0xE9 and len(app) <= APP_SIZE, "firmware does not fit app1"
    (out / "partition-table.bin").write_bytes(table)
    (out / "homebutton.bin").write_bytes(app)
    entry = otadata_entry(SEQ)
    (out / "otadata-app1.bin").write_bytes(entry + b"\xff" * (0x1000 - len(entry)) + b"\xff" * 0x1000)
    for name in ("partition-table.bin", "otadata-app1.bin", "homebutton.bin"):
        data = (out / name).read_bytes()
        print(f"{hashlib.sha256(data).hexdigest()}  {len(data):8d}  {name}")
    print("otadata CRC for seq 7 (must equal the one in the backup):", hex(zlib.crc32(struct.pack("<I", 7), 0xFFFFFFFF)))


main()
