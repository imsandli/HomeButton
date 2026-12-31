"""Time zone of the panel: "Europe/Zurich" → "CET-1CEST,M3.5.0,M10.5.0/3".

The firmware wants the POSIX notation. Every zone file ends with it (RFC 8536, version 2 and later).
Reads files: not in the event loop. Without Home Assistant imports.
"""
from __future__ import annotations

from importlib import resources
from pathlib import Path
import re
import zoneinfo

MAX_TZ = 63  # the firmware's buffer


def _zone_file(name: str) -> bytes | None:
    if name not in zoneinfo.available_timezones():  # also keeps odd names away from the file system
        return None
    for folder in zoneinfo.TZPATH:
        path = Path(folder, name)
        if path.is_file():
            return path.read_bytes()
    try:
        return resources.files("tzdata").joinpath("zoneinfo", *name.split("/")).read_bytes()
    except (ModuleNotFoundError, OSError):
        return None


def posix_tz(name: str) -> str | None:
    """The rule for a zone name; None when the zone is unknown or has none."""
    data = _zone_file(name)
    if data is None or data[:4] != b"TZif" or data[4:5] < b"2":
        return None
    rule = data.rstrip(b"\n").rsplit(b"\n", 1)[-1].decode("ascii", "replace")
    # Zones without letters of their own are written "<+0530>-5:30". Older C libraries do not know
    # the brackets; the name does not matter here, so it gets plain letters.
    names = iter(("STD", "DST"))
    rule = re.sub(r"<[^>]*>", lambda _: next(names, "DST"), rule)
    # Greenland switches at "-1" (the evening before). The firmware's C library reads that as a huge
    # number; midnight is at most a few hours late, twice a year.
    rule = re.sub(r"/-\d+(:\d+)*", "/0", rule)
    return rule if re.match(r"^[A-Za-z]{3,}[-+]?\d", rule) and len(rule) <= MAX_TZ else None
