"""Icons for the panel: draws Material Design Icons as an alpha mask and packs them for the firmware.

In the layout an icon is called `mdi_<name>_<size>`, e.g. `mdi_weather_partly_cloudy_48`
(name as in Home Assistant, hyphens as underscores; size 8–120 pixels; at most 32 characters).
The paths come from the icon set that ships with Home Assistant's frontend. The panel colours
the mask itself (`icon_color`) and stores it; every icon is sent only once.

Without Home Assistant imports. The rasteriser fills by the non-zero rule (as SVG does) and
smooths with four scan lines per pixel and exact coverage within the line.
"""
from __future__ import annotations

import bisect
import json
import math
from pathlib import Path
import re
import struct

ASSET = re.compile(r"^mdi_([a-z0-9_]+)_(\d{1,3})$")
MAX_ASSET_ID = 32
VIEWBOX = 24.0
SUBROWS = 4
_HEADER = struct.Struct("<4s32sHHB")  # "OBIC", id, width, height, format
_FORMAT_A8 = 1
_TOKEN = re.compile(r"([MmLlHhVvCcSsQqTtAaZz])|(-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)")
_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}


class IconError(ValueError):
    """The icon does not exist or its name is invalid."""


def parse_asset(asset_id: str) -> tuple[str, int]:
    """`mdi_weather_sunny_48` → ("weather-sunny", 48)."""
    match = ASSET.match(asset_id) if isinstance(asset_id, str) else None
    if not match or len(asset_id) > MAX_ASSET_ID:
        raise IconError(f"an icon is called mdi_<name>_<size>, at most {MAX_ASSET_ID} characters: {asset_id!r}")
    size = int(match.group(2))
    if not 8 <= size <= 120:
        raise IconError(f"icon size 8–120: {asset_id!r}")
    return match.group(1).replace("_", "-"), size


def find_mdi_dir() -> Path:
    import hass_frontend  # only present inside Home Assistant

    return Path(hass_frontend.__file__).parent / "static" / "mdi"


def load_path(mdi_dir: Path, name: str) -> str:
    """SVG path of an icon from Home Assistant's icon set (split into parts by first letter)."""
    parts = json.loads((mdi_dir / "iconMetadata.json").read_text())["parts"]
    starts = [part.get("start", "") for part in parts]
    part = parts[max(0, bisect.bisect_right(starts, name) - 1)]
    icons = json.loads((mdi_dir / f"{part['file']}.json").read_text())
    if name not in icons:
        raise IconError(f"no Material Design Icon named {name!r}")
    return icons[name]


def _cubic(p0, p1, p2, p3, out, steps=12):
    for i in range(1, steps + 1):
        t = i / steps
        u = 1 - t
        out.append(
            (
                u * u * u * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t * t * t * p3[0],
                u * u * u * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t * t * t * p3[1],
            )
        )


def _arc(p0, rx, ry, rotation, large, sweep, p1, out):
    """SVG arc (endpoint form) as a polyline; conversion as in SVG 1.1, appendix F.6."""
    if rx == 0 or ry == 0 or p0 == p1:
        out.append(p1)
        return
    rx, ry = abs(rx), abs(ry)
    phi = math.radians(rotation)
    cos_phi, sin_phi = math.cos(phi), math.sin(phi)
    dx, dy = (p0[0] - p1[0]) / 2, (p0[1] - p1[1]) / 2
    x1 = cos_phi * dx + sin_phi * dy
    y1 = -sin_phi * dx + cos_phi * dy
    scale = (x1 * x1) / (rx * rx) + (y1 * y1) / (ry * ry)
    if scale > 1:
        rx, ry = rx * math.sqrt(scale), ry * math.sqrt(scale)
    num = rx * rx * ry * ry - rx * rx * y1 * y1 - ry * ry * x1 * x1
    den = rx * rx * y1 * y1 + ry * ry * x1 * x1
    factor = math.sqrt(max(0.0, num / den)) if den else 0.0
    if bool(large) == bool(sweep):
        factor = -factor
    cx1, cy1 = factor * rx * y1 / ry, -factor * ry * x1 / rx
    cx = cos_phi * cx1 - sin_phi * cy1 + (p0[0] + p1[0]) / 2
    cy = sin_phi * cx1 + cos_phi * cy1 + (p0[1] + p1[1]) / 2
    start = math.atan2((y1 - cy1) / ry, (x1 - cx1) / rx)
    end = math.atan2((-y1 - cy1) / ry, (-x1 - cx1) / rx)
    delta = end - start
    if sweep and delta < 0:
        delta += 2 * math.pi
    elif not sweep and delta > 0:
        delta -= 2 * math.pi
    steps = max(4, int(abs(delta) / (math.pi / 16)) + 1)
    for i in range(1, steps + 1):
        angle = start + delta * i / steps
        ex, ey = rx * math.cos(angle), ry * math.sin(angle)
        out.append((cos_phi * ex - sin_phi * ey + cx, sin_phi * ex + cos_phi * ey + cy))
    out[-1] = p1


def flatten(path: str) -> list[list[tuple[float, float]]]:
    """SVG path → closed polylines in viewbox coordinates."""
    tokens = [(m.group(1), m.group(2)) for m in _TOKEN.finditer(path)]
    polygons: list[list[tuple[float, float]]] = []
    current: list[tuple[float, float]] = []
    pos = start = (0.0, 0.0)
    last_ctrl: tuple[float, float] | None = None
    last_cmd = ""
    i, cmd = 0, ""
    while i < len(tokens):
        if tokens[i][0]:
            cmd = tokens[i][0]
            i += 1
        elif not cmd:
            raise IconError("the path does not start with a command")
        upper, relative = cmd.upper(), cmd.islower()
        count = _ARGS[upper]
        args = []
        for _ in range(count):
            if i >= len(tokens) or tokens[i][1] is None:
                raise IconError("the path ends in the middle of a command")
            args.append(float(tokens[i][1]))
            i += 1
        ox, oy = pos if relative else (0.0, 0.0)
        if upper == "M":
            if len(current) > 1:
                polygons.append(current)
            pos = start = (args[0] + ox, args[1] + oy)
            current = [pos]
            cmd = "l" if relative else "L"  # further pairs of numbers are lines
        elif upper == "Z":
            if len(current) > 1:
                polygons.append(current)
            pos = start
            current = [pos]
        elif upper == "L":
            pos = (args[0] + ox, args[1] + oy)
            current.append(pos)
        elif upper == "H":
            pos = (args[0] + ox, pos[1])
            current.append(pos)
        elif upper == "V":
            pos = (pos[0], args[0] + oy)
            current.append(pos)
        elif upper in ("C", "S"):
            if upper == "C":
                c1 = (args[0] + ox, args[1] + oy)
                c2 = (args[2] + ox, args[3] + oy)
                end = (args[4] + ox, args[5] + oy)
            else:
                reflect = last_ctrl if last_cmd in ("C", "S") and last_ctrl else pos
                c1 = (2 * pos[0] - reflect[0], 2 * pos[1] - reflect[1])
                c2 = (args[0] + ox, args[1] + oy)
                end = (args[2] + ox, args[3] + oy)
            _cubic(pos, c1, c2, end, current)
            last_ctrl, pos = c2, end
        elif upper in ("Q", "T"):
            if upper == "Q":
                ctrl = (args[0] + ox, args[1] + oy)
                end = (args[2] + ox, args[3] + oy)
            else:
                reflect = last_ctrl if last_cmd in ("Q", "T") and last_ctrl else pos
                ctrl = (2 * pos[0] - reflect[0], 2 * pos[1] - reflect[1])
                end = (args[0] + ox, args[1] + oy)
            c1 = (pos[0] + 2 / 3 * (ctrl[0] - pos[0]), pos[1] + 2 / 3 * (ctrl[1] - pos[1]))
            c2 = (end[0] + 2 / 3 * (ctrl[0] - end[0]), end[1] + 2 / 3 * (ctrl[1] - end[1]))
            _cubic(pos, c1, c2, end, current)
            last_ctrl, pos = ctrl, end
        elif upper == "A":
            end = (args[5] + ox, args[6] + oy)
            _arc(pos, args[0], args[1], args[2], args[3], args[4], end, current)
            pos = end
        last_cmd = upper
    if len(current) > 1:
        polygons.append(current)
    return polygons


def rasterize(path: str, size: int) -> bytes:
    """SVG path (viewbox 24×24) → alpha mask size×size, one byte per pixel."""
    scale = size / VIEWBOX
    edges = []  # (y_top, y_bottom, x at y_top, dx/dy, direction)
    for polygon in flatten(path):
        points = [(x * scale, y * scale) for x, y in polygon]
        for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1]):
            if y0 == y1:
                continue
            direction = 1 if y1 > y0 else -1
            if direction < 0:
                x0, y0, x1, y1 = x1, y1, x0, y0
            edges.append((y0, y1, x0, (x1 - x0) / (y1 - y0), direction))
    coverage = [0.0] * (size * size)
    weight = 1.0 / SUBROWS
    for row in range(size * SUBROWS):
        y = (row + 0.5) / SUBROWS
        crossings = sorted((x0 + (y - y0) * slope, d) for y0, y1, x0, slope, d in edges if y0 <= y < y1)
        base = (row // SUBROWS) * size
        winding = 0
        for (xa, d), (xb, _) in zip(crossings, crossings[1:]):
            winding += d
            if winding == 0:
                continue
            xa, xb = max(0.0, xa), min(float(size), xb)
            if xb <= xa:
                continue
            first, last = int(xa), min(size - 1, int(xb))
            if first == last:
                coverage[base + first] += (xb - xa) * weight
                continue
            coverage[base + first] += (first + 1 - xa) * weight
            for px in range(first + 1, last):
                coverage[base + px] += weight
            coverage[base + last] += (xb - last) * weight
    return bytes(min(255, int(c * 255 + 0.5)) for c in coverage)


def frame(asset_id: str, size: int, pixels: bytes) -> bytes:
    """Binary message for the panel: 41 byte header, then the mask."""
    return _HEADER.pack(b"OBIC", asset_id.encode(), size, size, _FORMAT_A8) + pixels


def build(mdi_dir: Path, asset_id: str) -> bytes:
    name, size = parse_asset(asset_id)
    return frame(asset_id, size, rasterize(load_path(mdi_dir, name), size))


def ids_in(tree) -> list[str]:
    """All icon names in a message (keys `icon`, `alt_icons` and state icons)."""
    found: dict[str, None] = {}

    def walk(node, key=""):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, key if key == "state_icons" else k)  # state → icon name
        elif isinstance(node, list):
            for v in node:
                walk(v, key)
        elif isinstance(node, str) and (key == "icon" or key.endswith("_icon") or key.endswith("icons")) and node:
            found[node] = None

    walk(tree)
    return list(found)
