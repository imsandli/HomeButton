import struct, sys, zlib
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_vendor_slot import active_slot

def entry(seq, state=0xFFFFFFFF, crc=None):
    return struct.pack("<I20xII", seq, state, zlib.crc32(struct.pack("<I", seq), 0xFFFFFFFF) if crc is None else crc)

def flash(first=b"", second=b""):
    return b"\xff" * 0xA000 + first.ljust(0x1000, b"\xff") + second.ljust(0x1000, b"\xff")

assert active_slot(flash()) == "app0"  # never updated
assert active_slot(flash(entry(1))) == "app0"
assert active_slot(flash(entry(7), entry(6))) == "app0"
assert active_slot(flash(entry(7), entry(8))) == "app1"
assert active_slot(flash(entry(7), entry(8, crc=1))) == "app0"  # damaged entry
assert active_slot(flash(entry(7), entry(8, state=4))) == "app0"  # aborted update
print("ok")
