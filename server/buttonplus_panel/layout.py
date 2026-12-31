"""Layout of a panel: validate it, find its templates, build ui.config and ui.patch.

Without Home Assistant imports, so it can be tested on its own. The format is the firmware's
(`global` + `pages`, each with `main.widgets`, `bars`, `buttons`, `leds`), with two additions:

- Any text on a widget or a bar may be a Home Assistant template (value, label, unit, text,
  icon, icon_color, bars, draw, sub, bg …). When its result changes, only that value goes to
  the panel as a ui.patch. Elsewhere the panel cannot change a value, so a template is refused.
- `leds_dynamic`: LED number → template returning "#RRGGBB" (empty = off), optionally followed by
  an effect the panel runs itself: "#FF0000 blink" (0.5 s on, 0.5 s off) or "#FF0000 pulse".
- `brightness_dynamic`: `main`, `bars` (backlight in percent) and `leds` (factor 0…1) as templates,
  for example to dim at night. `global.brightness` stays the value the panel starts with.
- `cover` on a `media_player` widget: a template with the address of the picture (`entity_picture`
  of a media player), empty = none. The server converts the picture (covers.py), sends it and
  gives the panel only its name (`cover_asset_id`).

Documentation: server/README.md
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
import json
import re
from typing import Any, Callable
import zlib

MAX_WIDGETS = 48  # the firmware's MAX_TRACKED_WIDGETS, global + page together
MAX_ID = 31
MAX_CONFIG_BYTES = 200 * 1024  # the firmware accepts at most 256 KiB per message
WARN_CONFIG_BYTES = 24 * 1024  # V1 has no PSRAM: the configuration lives as a tree in RAM
LED_COUNT = 13
MIN_COVER, DEFAULT_COVER, MAX_COVER = 32, 120, 160  # pixels, the firmware's limits
BRIGHTNESS_KEYS = ("main", "bars", "leds")
JSON_KEYS = {"bars", "draw", "x_labels", "y_labels"}  # a template returns JSON here
BAR_SLOT = re.compile(r"^bar[1-3]_[lr]$")
BUTTON_SLOT = re.compile(r"^(main|bar[1-3])_[lr]$")
COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")
LED_VALUE = re.compile(r"^(#[0-9A-Fa-f]{6})(?:\s+(blink|pulse))?$")

Lookup = Callable[[str], str]


class LayoutError(ValueError):
    """The layout is invalid."""


def is_template(value: Any) -> bool:
    return isinstance(value, str) and ("{{" in value or "{%" in value)


def _templates_in(tree: Any) -> list[str]:
    if is_template(tree):
        return [tree]
    if isinstance(tree, dict):
        return [t for v in tree.values() for t in _templates_in(v)]
    if isinstance(tree, list):
        return [t for v in tree for t in _templates_in(v)]
    return []


def _render(tree: Any, lookup: Lookup) -> Any:
    if is_template(tree):
        return lookup(tree)
    if isinstance(tree, dict):
        return {k: _render(v, lookup) for k, v in tree.items()}
    if isinstance(tree, list):
        return [_render(v, lookup) for v in tree]
    return copy.copy(tree)


def _render_key(key: str, value: Any, lookup: Lookup) -> Any:
    """Value of a key; for JSON_KEYS the whole field may be a template that returns JSON."""
    if key in JSON_KEYS and is_template(value):
        try:
            parsed = json.loads(lookup(value))
        except (ValueError, TypeError):
            return []
        return parsed if isinstance(parsed, list) else []
    return _render(value, lookup)


@dataclass(frozen=True)
class Slot:
    """One value that can change on its own: page, kind (widgets/bars), element, key."""

    page: str
    kind: str
    elem: str
    key: str


@dataclass(frozen=True)
class Cover:
    """The album cover of a media_player widget."""

    page: str
    widget: str
    size: int
    source: str  # template (or fixed text) with the address of the picture

    @property
    def asset_id(self) -> str:
        # The firmware treats names that begin with media_cover as covers. One per widget.
        return f"media_cover_{zlib.crc32(f'{self.page}/{self.widget}'.encode()):08x}"


class Layout:
    def __init__(self, raw: Any) -> None:
        if not isinstance(raw, dict):
            raise LayoutError("the layout must be a mapping")
        self.raw = raw
        self.slots: dict[Slot, Any] = {}
        self.leds: dict[int, str] = {}
        self.brightness: dict[str, str] = {}
        self.covers: list[Cover] = []
        self.with_picture: set[str] = set()  # asset ids of the covers that have a picture now
        self._by_template: dict[str, list[Slot]] = {}
        self._validate()
        text = json.dumps(self._static(), sort_keys=True, ensure_ascii=False)
        self.rev = (zlib.crc32(text.encode()) & 0x7FFFFFFF) or 1

    # -- Validation -------------------------------------------------------------------------

    def _layers(self) -> list[tuple[str, dict]]:
        return [("global", self.raw.get("global") or {})] + [(p["id"], p) for p in self.raw["pages"]]

    def _validate(self) -> None:
        raw = self.raw
        unknown = set(raw) - {"global", "pages", "leds_dynamic", "brightness_dynamic"}
        if unknown:
            raise LayoutError(f"unknown keys: {sorted(unknown)}")
        if not isinstance(raw.get("global") or {}, dict):
            raise LayoutError("global must be a mapping")
        pages = raw.get("pages")
        if not isinstance(pages, list) or not pages:
            raise LayoutError("pages must be a list with at least one page")
        seen: set[str] = set()
        for page in pages:
            pid = page.get("id") if isinstance(page, dict) else None
            if not isinstance(pid, str) or not pid or len(pid) > MAX_ID or pid == "global":
                raise LayoutError(f"a page needs an id (1–{MAX_ID} characters, not 'global'): {pid!r}")
            if pid in seen:
                raise LayoutError(f"duplicate page id: {pid}")
            seen.add(pid)

        n_global = 0
        for name, layer in self._layers():
            main = layer.get("main") or {}
            if not isinstance(main, dict):
                raise LayoutError(f"{name}: main must be a mapping")
            fixed = {k: v for k, v in layer.items() if k not in ("main", "bars")}
            fixed.update({f"main.{k}": v for k, v in main.items() if k != "widgets"})
            for key, value in fixed.items():
                if _templates_in(value):
                    raise LayoutError(f"{name}: a template works only on a widget or a bar, not in {key}")
            widgets = main.get("widgets") or []
            if not isinstance(widgets, list):
                raise LayoutError(f"{name}: main.widgets must be a list")
            ids: set[str] = set()
            for w in widgets:
                wid = w.get("id") if isinstance(w, dict) else None
                if not isinstance(wid, str) or not wid or len(wid) > MAX_ID:
                    raise LayoutError(f"{name}: a widget needs an id (1–{MAX_ID} characters): {w!r}")
                if not isinstance(w.get("type"), str):
                    raise LayoutError(f"{name}/{wid}: type is missing")
                if wid in ids:
                    raise LayoutError(f"{name}: duplicate widget id: {wid}")
                ids.add(wid)
                for key, value in w.items():
                    if key == "cover":
                        self._add_cover(name, w)
                    else:
                        self._add_slot(Slot(name, "widgets", wid, key), value)
            if name == "global":
                n_global = len(widgets)
            elif n_global + len(widgets) > MAX_WIDGETS:
                raise LayoutError(f"{name}: {n_global + len(widgets)} widgets including global, at most {MAX_WIDGETS}")

            bars = layer.get("bars") or {}
            if not isinstance(bars, dict):
                raise LayoutError(f"{name}: bars must be a mapping")
            for slot, cfg in bars.items():
                if not BAR_SLOT.match(str(slot)):
                    raise LayoutError(f"{name}: a bar is called bar1_l … bar3_r, not {slot!r}")
                if cfg is None:
                    continue
                if not isinstance(cfg, dict):
                    raise LayoutError(f"{name}/{slot}: must be a mapping or empty")
                for key, value in cfg.items():
                    self._add_slot(Slot(name, "bars", slot, key), value)

            for slot in (layer.get("buttons") or {}):
                if not BUTTON_SLOT.match(str(slot)):
                    raise LayoutError(f"{name}: a key is called main_l, main_r, bar1_l … bar3_r, not {slot!r}")

        leds = raw.get("leds_dynamic") or {}
        if not isinstance(leds, dict):
            raise LayoutError("leds_dynamic must be a mapping")
        for idx, tpl in leds.items():
            try:
                number = int(idx)
            except (TypeError, ValueError):
                number = -1
            if not 0 <= number < LED_COUNT or not isinstance(tpl, str):
                raise LayoutError(f"leds_dynamic: LED 0–{LED_COUNT - 1} → text, not {idx!r}")
            self.leds[number] = tpl

        brightness = raw.get("brightness_dynamic") or {}
        if not isinstance(brightness, dict) or set(brightness) - set(BRIGHTNESS_KEYS):
            raise LayoutError(f"brightness_dynamic: a mapping with {', '.join(BRIGHTNESS_KEYS)}")
        self.brightness = {key: str(value) for key, value in brightness.items()}

    def _add_cover(self, page: str, widget: dict) -> None:
        where = f"{page}/{widget['id']}"
        if widget["type"] != "media_player" or not isinstance(widget["cover"], str):
            raise LayoutError(f"{where}: cover is a text and only for a media_player")
        size = widget.get("cover_size", DEFAULT_COVER)
        if not isinstance(size, int) or not MIN_COVER <= size <= MAX_COVER:
            raise LayoutError(f"{where}: cover_size {MIN_COVER}–{MAX_COVER}, not {size!r}")
        self.covers.append(Cover(page, widget["id"], size, widget["cover"]))

    def _add_slot(self, slot: Slot, value: Any) -> None:
        found = _templates_in(value)
        if not found:
            return
        self.slots[slot] = value
        for tpl in found:
            self._by_template.setdefault(tpl, []).append(slot)

    def _static(self) -> dict:
        return {k: v for k, v in self.raw.items() if k not in ("leds_dynamic", "brightness_dynamic")}

    # -- Queries ----------------------------------------------------------------------------

    @property
    def templates(self) -> list[str]:
        """All templates whose change has to reach the panel."""
        out = dict.fromkeys(self._by_template)
        out.update(dict.fromkeys(t for t in self.leds.values() if is_template(t)))
        out.update(dict.fromkeys(t for t in self.brightness.values() if is_template(t)))
        out.update(dict.fromkeys(c.source for c in self.covers if is_template(c.source)))
        return list(out)

    def slots_for(self, template: str) -> list[Slot]:
        return self._by_template.get(template, [])

    def led_numbers_for(self, template: str) -> list[int]:
        return [n for n, t in self.leds.items() if t == template]

    def is_cover(self, template: str) -> bool:
        return any(cover.source == template for cover in self.covers)

    def is_brightness(self, template: str) -> bool:
        return template in self.brightness.values()

    # -- Messages ---------------------------------------------------------------------------

    def _cover_name(self, cover: Cover) -> str:
        return cover.asset_id if cover.asset_id in self.with_picture else ""

    def cover_message(self, cover: Cover) -> dict:
        """ui.patch that shows the cover, or the placeholder when there is no picture."""
        widgets = {cover.widget: {"cover_asset_id": self._cover_name(cover)}}
        return {"v": 1, "type": "ui.patch", "payload": {"page": cover.page, "widgets": widgets}}

    def _rendered(self, lookup: Lookup) -> dict[str, dict]:
        rendered = {}
        covers = {(cover.page, cover.widget): self._cover_name(cover) for cover in self.covers}
        for name, layer in self._layers():
            out = _render({k: v for k, v in layer.items() if k not in ("main", "bars")}, lookup)
            if layer.get("main"):
                main = _render({k: v for k, v in layer["main"].items() if k != "widgets"}, lookup)
                main["widgets"] = [
                    {k: _render_key(k, v, lookup) for k, v in w.items() if k != "cover"}
                    | ({"cover_asset_id": covers[name, w["id"]]} if (name, w["id"]) in covers else {})
                    for w in (layer["main"].get("widgets") or [])
                ]
                out["main"] = main
            if layer.get("bars"):
                out["bars"] = {
                    slot: None if cfg is None else {k: _render_key(k, v, lookup) for k, v in cfg.items()}
                    for slot, cfg in layer["bars"].items()
                }
            rendered[name] = out
        return rendered

    @staticmethod
    def _check_size(message: dict) -> dict:
        size = len(json.dumps(message, ensure_ascii=False).encode())
        if size > MAX_CONFIG_BYTES:
            raise LayoutError(f"{message['type']} is {size} bytes, at most {MAX_CONFIG_BYTES}")
        return message

    def config_message(self, lookup: Lookup) -> dict:
        """ui.config in one piece, with the current values. Raises LayoutError when too large."""
        rendered = self._rendered(lookup)
        payload = {
            "config_rev": self.rev,
            "global": rendered["global"],
            "pages": [rendered[p["id"]] for p in self.raw["pages"]],
        }
        return self._check_size({"v": 1, "type": "ui.config", "payload": payload})

    def split_messages(self, lookup: Lookup) -> list[dict]:
        """Split layout: every page on its own (ui.page_data), then ui.config with the page list.

        The panel stores the pages in flash and keeps only the visible one in memory, so its
        memory use does not grow with the number of pages. It adopts the ui.config only once
        all pages have arrived, which is why that comes last.
        """
        rendered = self._rendered(lookup)
        messages = []
        stubs = []
        for index, page in enumerate(self.raw["pages"]):
            content = rendered[page["id"]]
            messages.append(
                self._check_size(
                    {"v": 1, "type": "ui.page_data", "payload": {"rev": self.rev, "index": index, "page": content}}
                )
            )
            stubs.append({k: content[k] for k in ("id", "name") if k in content})
        payload = {"config_rev": self.rev, "split": True, "global": rendered["global"], "pages": stubs}
        messages.append(self._check_size({"v": 1, "type": "ui.config", "payload": payload}))
        return messages

    def slots_of_page(self, page: str) -> list[Slot]:
        return [slot for slot in self.slots if slot.page == page]

    def patch_messages(self, slots: list[Slot], lookup: Lookup) -> list[dict]:
        """One ui.patch message per page with the given values."""
        pages: dict[str, dict[str, dict[str, dict]]] = {}
        for slot in dict.fromkeys(slots):
            value = _render_key(slot.key, self.slots[slot], lookup)
            pages.setdefault(slot.page, {}).setdefault(slot.kind, {}).setdefault(slot.elem, {})[slot.key] = value
        return [{"v": 1, "type": "ui.patch", "payload": {"page": page, **kinds}} for page, kinds in pages.items()]

    def all_patches(self, lookup: Lookup) -> list[dict]:
        return self.patch_messages(list(self.slots), lookup)

    def led_message(self, lookup: Lookup, numbers: list[int] | None = None) -> dict | None:
        chosen = self.leds if numbers is None else {n: self.leds[n] for n in numbers if n in self.leds}
        # Full send (connection, new layout): the unassigned LEDs too, as off. Otherwise an LED
        # removed from the layout stays lit until the panel restarts.
        payload = {str(n): "#000000" for n in range(LED_COUNT)} if numbers is None else {}
        if not chosen and not payload:
            return None
        for number, tpl in chosen.items():
            found = LED_VALUE.match((lookup(tpl) if is_template(tpl) else tpl).strip())
            payload[str(number)] = " ".join(part for part in found.groups() if part) if found else "#000000"
        return {"v": 1, "type": "ui.leds", "payload": payload}

    def brightness_message(self, lookup: Lookup, full: bool = False) -> dict | None:
        """ui.brightness with what brightness_dynamic gives; a value that is not a number is left out.

        Full send (connection, new layout): the levels without a value too, as null. Otherwise a
        level removed from the layout stays in force until the panel restarts.
        """
        payload: dict[str, float | int | None] = dict.fromkeys(BRIGHTNESS_KEYS) if full else {}
        for key, tpl in self.brightness.items():
            try:
                number = float(lookup(tpl) if is_template(tpl) else tpl)
            except ValueError:
                continue
            if key == "leds":
                payload[key] = round(min(1.0, max(0.0, number)), 2)
            else:
                payload[key] = int(min(100, max(0, number)))
        return {"v": 1, "type": "ui.brightness", "payload": payload} if payload else None
