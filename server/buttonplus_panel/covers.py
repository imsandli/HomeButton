"""Album covers for the media_player widget: turns a picture into the panel's format.

The panel draws a cover as RGB565 (high byte first) behind the same 41 byte header as an icon
(icons.py). It stores it in flash and reads it from there strip by strip while drawing, so the
size costs flash and transfer time but hardly any memory.

Without Home Assistant imports.
"""
from __future__ import annotations

import io

from PIL import Image, ImageOps

from .icons import HEADER

FORMAT_RGB565 = 2
MAX_PIXELS = 40_000_000  # refuse absurd pictures before they are decoded


class CoverError(ValueError):
    """The picture cannot be used."""


def build(asset_id: str, data: bytes, size: int) -> bytes:
    """Picture file → binary message for the panel, cropped to a square of size×size pixels."""
    try:
        with Image.open(io.BytesIO(data)) as source:
            if source.width * source.height > MAX_PIXELS:
                raise CoverError(f"the picture is too large: {source.width}×{source.height}")
            source.draft("RGB", (size * 2, size * 2))  # JPEG: decode at a reduced size already
            picture = source.convert("RGBA")
    except (OSError, SyntaxError, Image.DecompressionBombError) as err:
        raise CoverError(f"not a readable picture: {err}") from err
    picture = Image.alpha_composite(Image.new("RGBA", picture.size, "black"), picture).convert("RGB")
    rgb = ImageOps.fit(picture, (size, size), Image.Resampling.LANCZOS).tobytes()
    pixels = bytearray(size * size * 2)
    for i in range(size * size):
        r, g, b = rgb[i * 3 : i * 3 + 3]
        pixels[i * 2] = (r & 0xF8) | (g >> 5)
        pixels[i * 2 + 1] = ((g << 3) & 0xE0) | (b >> 3)
    return HEADER.pack(b"OBIC", asset_id.encode(), size, size, FORMAT_RGB565) + bytes(pixels)
