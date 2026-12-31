"""Button+ Panel: server for a Button+ running the HomeButton firmware fork.

The panel connects by WebSocket to /api/buttonplus_panel/ws and identifies itself with MAC and
token. It receives its layout (ui.config) and afterwards only changed values (ui.patch). The
layout is a YAML file in the config folder; texts on widgets and bars may be templates (layout.py).

    buttonplus_panel:
      ota_base_url: https://ha.example.org       # only for firmware updates
      firmware_repo: owner/repo                  # GitHub releases offered as updates (see update.py)
      panels:
        - name: hall
          mac: aabbccddeeff
          layout: buttonplus/panel.yaml

Key press → event `buttonplus_panel_button` (panel, slot, gesture, page).
State → sensor.buttonplus_<name> (connected/disconnected, reset reason, memory …).
Firmware → update.buttonplus_<name>_firmware (latest GitHub release, installed on request).
Services: reload, screenshot, export, page, restart, boot_original, ota. The token is kept in
.storage/buttonplus_panel.

Documentation: server/README.md
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
from pathlib import Path
import re
import secrets
import time
from typing import Any
from urllib.parse import urlsplit

from aiohttp import WSMsgType, web
import voluptuous as vol

from homeassistant.components import media_player
from homeassistant.components.http import HomeAssistantView
from homeassistant.const import EVENT_CORE_CONFIG_UPDATE
from homeassistant.core import Event, HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError, TemplateError
from homeassistant.helpers import config_validation as cv, discovery
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import TrackTemplate, async_track_template_result
from homeassistant.helpers.storage import Store
from homeassistant.helpers.template import Template
from homeassistant.util.yaml import load_yaml

from . import covers, icons
from .layout import Cover, Layout, LayoutError, Slot, is_template
from .screenshot import Screenshot
from .timezone import posix_tz

DOMAIN = "buttonplus_panel"
DOMAIN_ICONS = "buttonplus_panel_icons"  # rasterised icons, for all panels
EVENT_BUTTON = "buttonplus_panel_button"
SIGNAL_UPDATE = "buttonplus_panel_update_{}"
DOMAIN_CONF = "buttonplus_panel_conf"
DEFAULT_REPO = "imsandli/HomeButton"  # the fork this integration belongs to
DEFAULT_TZ = "CET-1CEST,M3.5.0,M10.5.0/3"  # only if Home Assistant's zone has no POSIX rule
HELLO_TIMEOUT = 10
PATCH_DEBOUNCE = 0.2
WELCOME_EVERY = 6 * 3600  # resets the panel's clock
SCREENSHOT_TIMEOUT = 20
COVER_TIMEOUT = 10
COVER_RETRIES = (3, 6, 12, 20)  # seconds to wait before each further attempt at a cover
PLAYER_PICTURE = "/api/media_player_proxy/"  # entity_picture of a media player: this + entity id
FIRMWARE_STALL_SECONDS = 300
MAX_MESSAGE = 512 * 1024
MAC = re.compile(r"^[0-9a-f]{12}$")
_LOGGER = logging.getLogger(__name__)

PANEL_SCHEMA = vol.Schema(
    {
        vol.Required("name"): cv.slug,
        vol.Required("mac"): vol.All(cv.string, vol.Lower, lambda m: m.replace(":", ""), cv.matches_regex(MAC.pattern)),
        vol.Required("layout"): cv.string,
    }
)
CONFIG_SCHEMA = vol.Schema(
    {
        DOMAIN: vol.Schema(
            {
                vol.Optional("ota_base_url"): cv.url,
                # "" switches the update entity off (no request to GitHub at all)
                vol.Optional("firmware_repo", default=DEFAULT_REPO): vol.Any("", cv.matches_regex(r"^[\w.-]+/[\w.-]+$")),
                # without it: Home Assistant's own time zone
                vol.Optional("tz_posix"): cv.string,
                vol.Required("panels"): vol.All(cv.ensure_list, [PANEL_SCHEMA]),
            }
        )
    },
    extra=vol.ALLOW_EXTRA,
)


def _build_icon(asset_id: str) -> bytes:
    return icons.build(icons.find_mdi_dir(), asset_id)


class Panel:
    """One panel: layout, template tracking and the connection, if there is one."""

    def __init__(self, hass: HomeAssistant, conf: dict, token: str, tz: str) -> None:
        self.hass = hass
        self.name: str = conf["name"]
        self.mac: str = conf["mac"]
        self.layout_path = Path(hass.config.path(conf["layout"]))
        self.token = token
        self.tz = tz
        self.layout: Layout | None = None
        self.layout_error: str | None = None
        self.ws: web.WebSocketResponse | None = None
        self.info: dict[str, Any] = {}
        self.connected_since: float | None = None
        self._values: dict[str, str] = {}
        self._templates: dict[str, Template] = {}
        self._untrack = None
        self._dirty_slots: list[Slot] = []
        self._dirty_leds: list[int] = []
        self._dirty_brightness = False
        self._flush_handle: asyncio.TimerHandle | None = None
        # Held while values are taken from the templates and sent. Without it a change during a
        # layout send overtakes the layout and is then overwritten by the older value in it.
        # A new one per connection, so a dead connection cannot hold up the next one.
        self._send_lock = asyncio.Lock()
        self._shot: Screenshot | None = None
        self._shot_done: asyncio.Event | None = None
        self.firmware: tuple[str, bytes] | None = None  # (sha256, content) of the update in progress
        self.firmware_stall_after: int | None = None  # test: stop sending after this many bytes
        self._device_icons: set[str] = set()  # what the panel has stored already
        self._covers: dict[str, tuple[str, bytes]] = {}  # asset id → (address, message for the panel)
        self._device_covers: dict[str, bytes] = {}  # asset id → what this connection has sent
        self._cover_tries = 0
        self._cover_retry: asyncio.TimerHandle | None = None
        # Split layout (the firmware reports split_pages): the panel keeps only the visible page
        # in memory and reports it (ui.page_active); only its values and the global ones are sent.
        self.split = False
        self.active_page: str | None = None

    # -- Layout and templates ----------------------------------------------------------------

    async def async_load_layout(self) -> None:
        """Read the layout. On an error the previous one stays in force."""
        try:
            raw = await self.hass.async_add_executor_job(load_yaml, str(self.layout_path))
            layout = Layout(raw)
        except (LayoutError, HomeAssistantError, OSError) as err:
            self.layout_error = str(err)
            _LOGGER.error("%s: layout %s is invalid: %s", self.name, self.layout_path, err)
            self._notify()
            return
        self.layout_error = None
        self.layout = layout
        self._clear_dirty()  # they belong to the old layout
        self._covers = {}  # the size may have changed
        if self._untrack:
            self._untrack.async_remove()
            self._untrack = None
        self._templates = {text: Template(text, self.hass) for text in layout.templates}
        self._values = {text: self._render(text) for text in self._templates}
        if self._templates:
            self._untrack = async_track_template_result(
                self.hass, [TrackTemplate(tpl, None) for tpl in self._templates.values()], self._templates_changed
            )
        _LOGGER.info("%s: layout loaded (rev %s, %d templates)", self.name, layout.rev, len(self._templates))
        self._notify()
        if self.ws is not None:
            await self._async_sync(device_rev=None)

    def _render(self, text: str) -> str:
        # parse_result=False: "0.20" is to stay "0.20" and not become the number 0.2
        try:
            return str(self._templates[text].async_render(parse_result=False)).strip()
        except TemplateError as err:
            _LOGGER.warning("%s: template error in %r: %s", self.name, text[:60], err)
            return "?"

    def _lookup(self, text: str) -> str:
        return self._values.get(text, "?")

    @callback
    def _templates_changed(self, event, updates) -> None:
        if self.layout is None:
            return
        for update in updates:
            text = update.template.template
            if text not in self._templates:
                continue
            value = self._render(text)
            if value == self._values.get(text):
                continue
            self._values[text] = value
            if self.ws is None:
                continue  # the panel gets all current values when it connects
            self._dirty_slots.extend(self.layout.slots_for(text))
            self._dirty_leds.extend(self.layout.led_numbers_for(text))
            self._dirty_brightness = self._dirty_brightness or self.layout.is_brightness(text)
            if self.layout.is_cover(text):
                self.hass.async_create_task(self._async_send_covers())
        if (self._dirty_slots or self._dirty_leds or self._dirty_brightness) and self._flush_handle is None:
            self._flush_handle = self.hass.loop.call_later(PATCH_DEBOUNCE, self._flush)

    @callback
    def _flush(self) -> None:
        self._flush_handle = None
        self.hass.async_create_task(self._async_flush())

    def _clear_dirty(self) -> None:
        self._dirty_slots = []
        self._dirty_leds = []
        self._dirty_brightness = False

    async def _async_flush(self) -> None:
        """Send what has changed, with the values of the moment it is sent."""
        lock = self._send_lock
        async with lock:
            if lock is not self._send_lock:
                return  # a new connection came meanwhile and gets everything on its own
            slots, leds, brightness = self._dirty_slots, self._dirty_leds, self._dirty_brightness
            self._clear_dirty()
            if self.layout is None or self.ws is None:
                return
            messages = self.layout.patch_messages(self._wanted(slots), self._lookup)
            led_message = self.layout.led_message(self._lookup, list(dict.fromkeys(leds))) if leds else None
            if led_message:
                messages.append(led_message)
            brightness_message = self.layout.brightness_message(self._lookup) if brightness else None
            if brightness_message:
                messages.append(brightness_message)
            await self._async_send_all(messages)

    async def _async_send_page(self, page: str) -> None:
        """Send the current values of a page that has just become visible."""
        lock = self._send_lock
        async with lock:
            if lock is not self._send_lock:
                return  # a new connection came meanwhile and gets everything on its own
            if self.layout is not None and self.active_page == page:
                await self._async_send_all(self.layout.patch_messages(self.layout.slots_of_page(page), self._lookup))
        await self._async_send_covers()

    # -- Covers -----------------------------------------------------------------------------------

    def _cover_address(self, cover: Cover) -> str:
        return self._lookup(cover.source) if is_template(cover.source) else cover.source

    async def _async_cover(self, layout: Layout, cover: Cover, address: str) -> bytes | None:
        """The cover as a message for the panel; None when there is none or it cannot be read."""
        known = self._covers.get(cover.asset_id)
        if known is not None and known[0] == address:
            return known[1]
        data = None
        try:
            async with asyncio.timeout(COVER_TIMEOUT):
                if address.startswith(PLAYER_PICTURE):
                    entity_id = urlsplit(address).path.removeprefix(PLAYER_PICTURE)
                    player = self.hass.data[media_player.DATA_COMPONENT].get_entity(entity_id)
                    if player is not None:
                        data, _ = await player.async_get_media_image()
                elif address.startswith(("http://", "https://")):
                    data, _ = await media_player.async_fetch_image(_LOGGER, self.hass, address)
            if not data:
                return None
            message = await self.hass.async_add_executor_job(covers.build, cover.asset_id, data, cover.size)
        except Exception as err:  # noqa: BLE001  the player's integration may raise anything
            # without the address: it contains the player's access token
            _LOGGER.warning("%s: no cover for %s/%s: %s", self.name, cover.page, cover.widget, str(err) or type(err).__name__)
            return None
        if layout is self.layout:
            self._covers[cover.asset_id] = (address, message)
        return message

    def _cover_visible(self, cover: Cover) -> bool:
        return not self.split or cover.page in ("global", self.active_page)

    def _stop_cover_retry(self) -> None:
        if self._cover_retry is not None:
            self._cover_retry.cancel()
            self._cover_retry = None

    def _retry_covers_later(self) -> None:
        """A player on a weak WiFi link often delivers its picture on a later attempt."""
        self._stop_cover_retry()
        if self._cover_tries >= len(COVER_RETRIES):
            return

        def retry() -> None:
            self._cover_retry = None
            self.hass.async_create_task(self._async_send_covers(retry=True))

        self._cover_retry = self.hass.loop.call_later(COVER_RETRIES[self._cover_tries], retry)
        self._cover_tries += 1

    async def _async_send_covers(self, retry: bool = False) -> None:
        """Send the covers of the visible page. The picture goes first, then its name.

        Only for the visible page: the panel writes every cover to flash.
        """
        if not retry:  # a new title, or the page was opened: count from the start
            self._stop_cover_retry()
            self._cover_tries = 0
        failed = False
        layout, ws = self.layout, self.ws
        if layout is None or ws is None:
            return
        for cover in layout.covers:
            if not self._cover_visible(cover):
                continue
            address = self._cover_address(cover)
            message = await self._async_cover(layout, cover, address)  # may take seconds: not under the lock
            lock = self._send_lock
            async with lock:
                if self.ws is not ws or self.layout is not layout or lock is not self._send_lock:
                    return  # a new connection or layout sends its own
                if address != self._cover_address(cover) or not self._cover_visible(cover):
                    continue  # the next title is already on its way, or the page was left
                if message is None:
                    failed = failed or bool(address)  # no address = no picture, nothing to repeat
                    layout.with_picture.discard(cover.asset_id)
                else:
                    layout.with_picture.add(cover.asset_id)
                    if self._device_covers.get(cover.asset_id) != message:
                        try:
                            await ws.send_bytes(message)
                        except (ConnectionError, RuntimeError):
                            return
                        self._device_covers[cover.asset_id] = message
                await self._async_send(layout.cover_message(cover))
        if failed:
            self._retry_covers_later()

    def _wanted(self, slots: list[Slot]) -> list[Slot]:
        """With a split layout only values of the visible page and the global ones."""
        if not self.split:
            return slots
        return [slot for slot in slots if slot.page in ("global", self.active_page)]

    # -- Connection -----------------------------------------------------------------------------

    async def _async_send(self, message: dict) -> None:
        ws = self.ws
        if ws is None or ws.closed:
            return
        try:
            await ws.send_str(json.dumps(message, ensure_ascii=False, separators=(",", ":")))
        except (ConnectionError, RuntimeError) as err:
            _LOGGER.debug("%s: sending failed: %s", self.name, err)

    async def _async_send_all(self, messages: list[dict]) -> None:
        """Send messages; icons the panel does not have yet go first. Stops when the connection changes."""
        ws, device_icons = self.ws, self._device_icons
        for asset_id in icons.ids_in(messages):
            if asset_id in device_icons:
                continue
            device_icons.add(asset_id)  # also on an error: do not retry on every change
            cache: dict[str, bytes] = self.hass.data[DOMAIN_ICONS]
            try:
                if asset_id not in cache:
                    cache[asset_id] = await self.hass.async_add_executor_job(_build_icon, asset_id)
            except (icons.IconError, OSError, ValueError) as err:
                _LOGGER.warning("%s: icon %s is not available: %s", self.name, asset_id, err)
                continue
            if self.ws is not ws:
                return
            if ws is not None and not ws.closed:
                try:
                    await ws.send_bytes(cache[asset_id])
                except (ConnectionError, RuntimeError):
                    return
        for message in messages:
            if self.ws is not ws:
                return
            await self._async_send(message)

    async def _async_welcome(self, sync_required: bool) -> None:
        await self._async_send(
            {
                "v": 1,
                "type": "server.welcome",
                "payload": {"ts": int(time.time()), "tz": self.tz, "sync_required": sync_required, "missing_icons": []},
            }
        )

    async def _async_sync(self, device_rev: int | None) -> None:
        """Send the layout when the panel has a different one, otherwise only the current values."""
        lock = self._send_lock
        async with lock:
            if lock is not self._send_lock:
                return  # a new connection came meanwhile and gets everything on its own
            layout = self.layout
            if layout is None:
                return
            try:
                if device_rev == layout.rev:
                    messages = layout.patch_messages(self._wanted(list(layout.slots)), self._lookup)
                elif self.split:
                    messages = layout.split_messages(self._lookup)
                else:
                    messages = [layout.config_message(self._lookup)]
            except LayoutError as err:
                self.layout_error = str(err)
                _LOGGER.error("%s: %s", self.name, err)
                self._notify()
                return
            messages.append(layout.led_message(self._lookup))
            messages.append(layout.brightness_message(self._lookup, full=True))
            await self._async_send_all(messages)
            if device_rev != layout.rev:
                _LOGGER.info("%s: layout rev %s sent (the panel had %s)", self.name, layout.rev, device_rev)
        if not self.split:  # otherwise when the panel reports its visible page
            self.hass.async_create_task(self._async_send_covers())

    async def async_handle(self, ws: web.WebSocketResponse, hello: dict) -> None:
        """Runs as long as the panel is connected."""
        if self.ws is not None and not self.ws.closed:
            await self.ws.close()
        self.ws = ws
        self._send_lock = asyncio.Lock()
        self._clear_dirty()  # the sync below sends all values
        self.connected_since = time.time()
        self.info = {k: v for k, v in hello.items() if k not in ("token", "cached_icons", "mcp_addrs")}
        self.split = hello.get("split_pages") is True
        self.active_page = None
        cached = hello.get("cached_icons")
        self._device_icons = {str(i) for i in cached} if isinstance(cached, list) else set()
        self._device_covers = {}
        if hello.get("watchdog_reason") or hello.get("reset_reason") not in ("power_on", "software", None):
            _LOGGER.warning(
                "%s: the panel restarted: %s / %s",
                self.name, hello.get("reset_reason"), hello.get("watchdog_reason") or "-",
            )
        self._notify()
        try:
            rev = hello.get("config_rev")
            wanted = self.layout.rev if self.layout else None
            await self._async_welcome(sync_required=rev != wanted)
            await self._async_sync(device_rev=rev if isinstance(rev, int) else None)
            last_welcome = time.monotonic()
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    self._handle_text(msg.data)
                elif msg.type == WSMsgType.BINARY:
                    if self._shot is not None:
                        self._shot.pixels(msg.data)
                elif msg.type in (WSMsgType.ERROR, WSMsgType.CLOSE):
                    break
                if time.monotonic() - last_welcome > WELCOME_EVERY:
                    last_welcome = time.monotonic()
                    await self._async_welcome(sync_required=False)
        finally:
            if self.ws is ws:
                self.ws = None
                self.connected_since = None
                self._notify()

    def _handle_text(self, data: str) -> None:
        try:
            message = json.loads(data)
            kind = message["type"]
            payload = message.get("payload") or {}
        except (ValueError, KeyError, TypeError, AttributeError):
            return
        if not isinstance(payload, dict):
            return
        if kind == "btn.event":
            self.info["page"] = payload.get("page")
            self.hass.bus.async_fire(
                EVENT_BUTTON,
                {
                    "panel": self.name,
                    "slot": str(payload.get("slot", "")),
                    "gesture": str(payload.get("event_type", "")),
                    "page": str(payload.get("page", "")),
                },
            )
            self._notify()
        elif kind == "ui.page_active":
            page = str(payload.get("page", ""))
            self.info["page"] = page
            self._notify()
            layout = self.layout
            # only when the panel already has the current layout; otherwise one is on its way anyway
            if self.split and layout is not None and payload.get("config_rev") == layout.rev:
                self.active_page = page
                self.hass.async_create_task(self._async_send_page(page))
        elif kind == "device.health":
            self.info.update(payload)
            self._notify()
        elif kind == "shot.chunk" and self._shot is not None:
            self._shot.header(payload)
        elif kind == "shot.done" and self._shot_done is not None:
            self._shot_done.set()

    @callback
    def _notify(self) -> None:
        async_dispatcher_send(self.hass, SIGNAL_UPDATE.format(self.name))

    # -- Services ---------------------------------------------------------------------------------

    def _require_connection(self) -> None:
        if self.ws is None or self.ws.closed:
            raise HomeAssistantError(f"panel {self.name} is not connected")

    async def async_screenshot(self) -> bytes:
        self._require_connection()
        if self._shot is not None:
            raise HomeAssistantError("a screenshot is already in progress")
        self._shot, self._shot_done = Screenshot(), asyncio.Event()
        try:
            await self._async_send({"v": 1, "type": "device.screenshot"})
            try:
                async with asyncio.timeout(SCREENSHOT_TIMEOUT):
                    await self._shot_done.wait()
            except TimeoutError as err:
                raise HomeAssistantError("the panel sent no screenshot") from err
            png = await self.hass.async_add_executor_job(self._shot.png)
        finally:
            self._shot = self._shot_done = None
        if png is None:
            raise HomeAssistantError("the screenshot is empty")
        return png

    async def async_send_command(self, kind: str, payload: dict | None = None) -> None:
        self._require_connection()
        message: dict[str, Any] = {"v": 1, "type": kind}
        if payload is not None:
            message["payload"] = payload
        await self._async_send(message)

    async def async_start_ota(self, base: str | None, content: bytes, stall_after: int | None = None) -> dict:
        """Offer the panel a firmware image; it downloads it from us and checks the SHA-256."""
        self._require_connection()
        if not base:
            raise HomeAssistantError("ota_base_url is missing in the configuration")
        sha = hashlib.sha256(content).hexdigest()
        self.firmware = (sha, content)
        self.firmware_stall_after = stall_after
        url = f"{base.rstrip('/')}/api/buttonplus_panel/firmware/{self.name}/{sha}.bin"
        await self.async_send_command("device.ota", {"url": url, "sha256": sha})
        return {"url": url, "sha256": sha, "bytes": len(content)}

    def async_unload(self) -> None:
        if self._untrack:
            self._untrack.async_remove()
        if self._flush_handle:
            self._flush_handle.cancel()
        self._stop_cover_retry()


class PanelSocketView(HomeAssistantView):
    """WebSocket for the panels. No Home Assistant login: the panel identifies itself with MAC and token."""

    url = "/api/buttonplus_panel/ws"
    name = "api:buttonplus_panel:ws"
    requires_auth = False

    def __init__(self, panels: dict[str, Panel]) -> None:
        self.by_mac = {panel.mac: panel for panel in panels.values()}

    async def get(self, request: web.Request) -> web.StreamResponse:
        ws = web.WebSocketResponse(heartbeat=30, max_msg_size=MAX_MESSAGE)
        await ws.prepare(request)
        try:
            first = await ws.receive(timeout=HELLO_TIMEOUT)
            message = json.loads(first.data) if first.type == WSMsgType.TEXT else {}
            hello = message.get("payload") if message.get("type") == "device.hello" else None
        except (TimeoutError, ValueError, AttributeError):
            hello = None
        panel = self.by_mac.get(str(hello.get("mac", "")).lower()) if isinstance(hello, dict) else None
        token = hello.get("token") if isinstance(hello, dict) else None
        if panel is None or not isinstance(token, str) or not hmac.compare_digest(token, panel.token):
            _LOGGER.warning("panel from %s refused (unknown MAC or token)", request.remote)
            await ws.send_str(json.dumps({"v": 1, "type": "error", "payload": {"code": "unauthorized"}}))
            await ws.close(code=1008)
            return ws
        _LOGGER.info("%s: connected from %s (firmware %s)", panel.name, request.remote, hello.get("firmware_version"))
        await panel.async_handle(ws, hello)
        return ws


class FirmwareView(HomeAssistantView):
    """Serves the panel the firmware image of an update in progress (the address contains the checksum)."""

    url = "/api/buttonplus_panel/firmware/{name}/{sha}.bin"
    name = "api:buttonplus_panel:firmware"
    requires_auth = False

    def __init__(self, panels: dict[str, Panel]) -> None:
        self.panels = panels

    async def get(self, request: web.Request, name: str, sha: str) -> web.Response:
        panel = self.panels.get(name)
        if panel is None or panel.firmware is None or not hmac.compare_digest(panel.firmware[0], sha):
            return web.Response(status=404)
        content = panel.firmware[1]
        stall_after = panel.firmware_stall_after
        if stall_after is None:
            return web.Response(body=content, content_type="application/octet-stream")
        # Test of the panel's recovery (service ota, test_stall_after): the download stops moving
        # after that many bytes while the connection stays open, as it did on a weak WiFi link.
        panel.firmware_stall_after = None
        response = web.StreamResponse(headers={"Content-Type": "application/octet-stream", "Content-Length": str(len(content))})
        await response.prepare(request)
        await response.write(content[:stall_after])
        _LOGGER.warning("%s: firmware download stalled on purpose after %d bytes", name, stall_after)
        await asyncio.sleep(FIRMWARE_STALL_SECONDS)
        return response


async def _async_timezone(hass: HomeAssistant) -> str:
    """Home Assistant's time zone in the firmware's notation."""
    rule = await hass.async_add_executor_job(posix_tz, hass.config.time_zone)
    if rule is None:
        _LOGGER.warning("no rule for the time zone %s, the panels use Central European time; set tz_posix", hass.config.time_zone)
    return rule or DEFAULT_TZ


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    conf = config[DOMAIN]
    tz = conf.get("tz_posix") or await _async_timezone(hass)
    store: Store = Store(hass, 1, DOMAIN)
    stored = await store.async_load() or {}
    tokens: dict[str, str] = stored.get("tokens", {})
    panels: dict[str, Panel] = {}
    for panel_conf in conf["panels"]:
        token = tokens.setdefault(panel_conf["mac"], secrets.token_hex(24))
        panels[panel_conf["name"]] = Panel(hass, panel_conf, token, tz)
    await store.async_save({"tokens": tokens})
    hass.data[DOMAIN] = panels
    hass.data[DOMAIN_CONF] = conf
    hass.data[DOMAIN_ICONS] = {}

    for panel in panels.values():
        await panel.async_load_layout()
    if not conf.get("tz_posix"):

        async def config_changed(event: Event) -> None:
            """The time zone was changed in Home Assistant's settings."""
            new = await _async_timezone(hass)
            for panel in panels.values():
                if panel.tz != new:
                    panel.tz = new
                    await panel._async_welcome(sync_required=False)

        hass.bus.async_listen(EVENT_CORE_CONFIG_UPDATE, config_changed)
    hass.http.register_view(PanelSocketView(panels))
    hass.http.register_view(FirmwareView(panels))

    def panel_of(call: ServiceCall) -> Panel:
        panel = panels.get(call.data["panel"])
        if panel is None:
            raise HomeAssistantError(f"unknown panel: {call.data['panel']}")
        return panel

    async def reload(call: ServiceCall) -> None:
        for panel in panels.values():
            await panel.async_load_layout()
        errors = {p.name: p.layout_error for p in panels.values() if p.layout_error}
        if errors:
            raise HomeAssistantError(f"invalid layout, the previous one stays: {errors}")

    async def screenshot(call: ServiceCall) -> ServiceResponse:
        panel = panel_of(call)
        png = await panel.async_screenshot()
        # not under www/: that would be readable without a login, and the picture may show private data
        folder = Path(hass.config.path("buttonplus", "shots"))
        target = folder / f"{panel.name}.png"

        def write() -> None:
            folder.mkdir(parents=True, exist_ok=True)
            target.write_bytes(png)

        await hass.async_add_executor_job(write)
        return {"path": str(target), "bytes": len(png)}

    async def export(call: ServiceCall) -> ServiceResponse:
        """The layout with its current values and its icons as files, for the simulator."""
        panel = panel_of(call)
        if panel.layout is None:
            raise HomeAssistantError(f"no valid layout: {panel.layout_error}")
        layout, pictures = panel.layout, {}
        for cover in layout.covers:
            picture = await panel._async_cover(layout, cover, panel._cover_address(cover))
            if picture is None:
                layout.with_picture.discard(cover.asset_id)
            else:
                layout.with_picture.add(cover.asset_id)
                pictures[cover.asset_id] = picture
        try:
            message = panel.layout.config_message(panel._lookup)
            split = panel.layout.split_messages(panel._lookup)
        except LayoutError as err:
            raise HomeAssistantError(str(err)) from err
        folder = Path(hass.config.path("buttonplus", "export", panel.name))

        def write() -> list[str]:
            missing = []
            (folder / "icons").mkdir(parents=True, exist_ok=True)
            for old in (folder / "icons").glob("*.obic"):
                old.unlink()
            (folder / "config.json").write_text(json.dumps(message, ensure_ascii=False))
            (folder / "split.json").write_text(json.dumps(split, ensure_ascii=False))
            for asset_id, picture in pictures.items():
                (folder / "icons" / f"{asset_id}.obic").write_bytes(picture)
            mdi_dir = icons.find_mdi_dir()
            for asset_id in icons.ids_in(message):
                try:
                    (folder / "icons" / f"{asset_id}.obic").write_bytes(icons.build(mdi_dir, asset_id))
                except (icons.IconError, OSError, ValueError) as err:
                    missing.append(f"{asset_id}: {err}")
            return missing

        missing = await hass.async_add_executor_job(write)
        return {"path": str(folder), "pages": [p["id"] for p in panel.layout.raw["pages"]], "missing_icons": missing}

    async def page(call: ServiceCall) -> None:
        await panel_of(call).async_send_command("ui.page", {"page": call.data["page"], "wake": True})

    async def restart(call: ServiceCall) -> None:
        await panel_of(call).async_send_command("device.restart")

    async def boot_original(call: ServiceCall) -> None:
        """Dual boot: the panel starts the vendor firmware again (a way back without USB)."""
        await panel_of(call).async_send_command("device.boot_original")

    async def ota(call: ServiceCall) -> ServiceResponse:
        panel = panel_of(call)
        folder = Path(hass.config.path("buttonplus", "firmware")).resolve()
        source = (folder / call.data["file"]).resolve()
        if folder not in source.parents or not source.is_file():
            raise HomeAssistantError(f"no file {call.data['file']} in {folder}")
        content = await hass.async_add_executor_job(source.read_bytes)
        return await panel.async_start_ota(conf.get("ota_base_url"), content, call.data.get("test_stall_after"))

    one_panel = vol.Schema({vol.Required("panel"): cv.string})
    hass.services.async_register(DOMAIN, "reload", reload)
    hass.services.async_register(DOMAIN, "screenshot", screenshot, one_panel, supports_response=SupportsResponse.OPTIONAL)
    hass.services.async_register(DOMAIN, "export", export, one_panel, supports_response=SupportsResponse.OPTIONAL)
    hass.services.async_register(DOMAIN, "page", page, one_panel.extend({vol.Required("page"): cv.string}))
    hass.services.async_register(DOMAIN, "restart", restart, one_panel)
    hass.services.async_register(DOMAIN, "boot_original", boot_original, one_panel)
    hass.services.async_register(
        DOMAIN,
        "ota",
        ota,
        one_panel.extend({vol.Required("file"): cv.string, vol.Optional("test_stall_after"): cv.positive_int}),
        supports_response=SupportsResponse.OPTIONAL,
    )

    hass.async_create_task(discovery.async_load_platform(hass, "sensor", DOMAIN, {}, config))
    if conf["firmware_repo"]:
        hass.async_create_task(discovery.async_load_platform(hass, "update", DOMAIN, {}, config))
    return True
