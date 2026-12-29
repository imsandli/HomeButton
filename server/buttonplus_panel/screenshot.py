"""Screenshot: assembles the pieces the panel sends while it redraws.

Each piece is a rectangle of one display in RGB565 (little endian). Display 0 is the large one
(320×240), 1 and 2 are the left and right display of the first bar, 3 and 4 those of the second,
and so on. The picture shows them as on the device: large display on top, the bars below.
"""
from __future__ import annotations

import io

from PIL import Image

GAP = 6
BACKGROUND = (40, 40, 40)


class Screenshot:
    def __init__(self) -> None:
        self.displays: dict[int, Image.Image] = {}
        self.pending: dict | None = None

    def header(self, payload: dict) -> None:
        """shot.chunk: rectangle whose pixels arrive as the next binary message."""
        try:
            head = {k: int(payload[k]) for k in ("display", "w", "h", "x1", "y1", "x2", "y2", "len")}
        except (KeyError, TypeError, ValueError):
            self.pending = None
            return
        width, height = head["x2"] - head["x1"] + 1, head["y2"] - head["y1"] + 1
        ok = (
            0 <= head["display"] <= 6
            and 0 < head["w"] <= 320
            and 0 < head["h"] <= 240
            and width > 0
            and height > 0
            and head["x2"] < head["w"]
            and head["y2"] < head["h"]
            and head["len"] == width * height * 2
        )
        self.pending = head if ok else None

    def pixels(self, data: bytes) -> None:
        head, self.pending = self.pending, None
        if head is None or len(data) != head["len"]:
            return
        width, height = head["x2"] - head["x1"] + 1, head["y2"] - head["y1"] + 1
        part = Image.frombytes("RGB", (width, height), data, "raw", "BGR;16")
        image = self.displays.get(head["display"])
        if image is None:
            image = self.displays[head["display"]] = Image.new("RGB", (head["w"], head["h"]))
        image.paste(part, (head["x1"], head["y1"]))

    def png(self) -> bytes | None:
        if not self.displays:
            return None
        main = self.displays.get(0)
        bars = sorted(n for n in self.displays if n > 0)
        rows = sorted({(n - 1) // 2 for n in bars})
        width = max([main.width if main else 0] + [2 * 160 + GAP for _ in rows])
        height = (main.height if main else 0) + sum(80 + GAP for _ in rows)
        out = Image.new("RGB", (width, height), BACKGROUND)
        y = 0
        if main:
            out.paste(main, ((width - main.width) // 2, 0))
            y = main.height + GAP
        for row in rows:
            for side in (0, 1):
                image = self.displays.get(row * 2 + side + 1)
                if image:
                    out.paste(image, (side * (160 + GAP), y))
            y += 80 + GAP
        buffer = io.BytesIO()
        out.save(buffer, "PNG")
        return buffer.getvalue()
