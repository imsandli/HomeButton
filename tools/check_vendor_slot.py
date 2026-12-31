#!/usr/bin/env python3
"""Tell from a full flash backup which slot the vendor firmware runs from (before the first flash).

    tools/check_vendor_slot.py backup.bin

Our firmware goes to app1 (0x210000). A panel whose vendor firmware was updated over the network
may run from there, and the first flash would replace it. Exit code 0: app0, go on. 1: app1, copy
it to app0 first. 2: the backup cannot be judged.
"""
import struct
import sys
import zlib
from pathlib import Path

OTADATA, SECTOR = 0xA000, 0x1000
SLOTS = {"app0": 0x10000, "app1": 0x210000}
SLOT_SIZE = 0x200000
INVALID, ABORTED = 3, 4  # image states the bootloader skips


def table_slots(flash: bytes) -> dict[str, tuple[int, int]]:
    """App partitions in the partition table: name → (offset, size)."""
    found = {}
    for pos in range(0x8000, 0x8C00, 32):
        entry = flash[pos:pos + 32]
        if entry[:2] != b"\xaa\x50":
            break
        if entry[2] == 0:
            found[entry[12:28].rstrip(b"\0").decode("ascii", "replace")] = struct.unpack("<II", entry[4:12])
    return found


def active_slot(flash: bytes) -> str:
    """The rule of the ESP-IDF bootloader: the valid entry with the highest number, else the first slot."""
    best = 0
    for pos in (OTADATA, OTADATA + SECTOR):
        seq, state, crc = struct.unpack("<I20xII", flash[pos:pos + 32])
        if seq in (0, 0xFFFFFFFF) or state in (INVALID, ABORTED):
            continue
        if crc == zlib.crc32(struct.pack("<I", seq), 0xFFFFFFFF):
            best = max(best, seq)
    return "app1" if best and (best - 1) % 2 == 1 else "app0"


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    path = Path(sys.argv[1])
    flash = path.read_bytes()
    if len(flash) < SLOTS["app1"] + SLOT_SIZE:
        print("This is not a backup of the whole flash (16 MB).")
        return 2
    if table_slots(flash) != {name: (offset, SLOT_SIZE) for name, offset in SLOTS.items()}:
        print("The partition table is not the vendor's known one. Do not flash.")
        return 2
    slot = active_slot(flash)
    if flash[SLOTS[slot]] != 0xE9:
        print(f"The boot selector points at {slot}, but there is no firmware. Do not flash.")
        return 2
    print(f"The vendor firmware runs from {slot}.")
    if slot == "app0":
        return 0
    print(
        "Copy it to app0 before the first flash:\n"
        f"  dd if='{path}' of=vendor-app1.bin bs=65536 skip={SLOTS['app1'] // 65536} count={SLOT_SIZE // 65536}\n"
        f"  esptool --chip esp32s3 write-flash {SLOTS['app0']:#x} vendor-app1.bin\n"
        "This replaces the older vendor firmware in app0; the backup still has it."
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
