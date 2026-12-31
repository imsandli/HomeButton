"""Album covers: when they are fetched, sent and repeated. Home Assistant is replaced by stand-ins."""
import asyncio, io, json, sys, types
from pathlib import Path
from unittest.mock import MagicMock

from PIL import Image

for name in ("aiohttp", "voluptuous", "homeassistant", "homeassistant.components", "homeassistant.components.http",
             "homeassistant.components.media_player", "homeassistant.const", "homeassistant.core", "homeassistant.exceptions", "homeassistant.helpers", "homeassistant.helpers.dispatcher",
             "homeassistant.helpers.event", "homeassistant.helpers.storage", "homeassistant.helpers.template",
             "homeassistant.util", "homeassistant.util.yaml"):
    sys.modules[name] = MagicMock()
sys.modules["homeassistant.core"].callback = lambda f: f
sys.modules["homeassistant.components.http"].HomeAssistantView = object
sys.modules["homeassistant.exceptions"].HomeAssistantError = type("HomeAssistantError", (Exception,), {})
sys.modules["homeassistant.exceptions"].TemplateError = type("TemplateError", (Exception,), {})

STATES = {}
class Template:
    def __init__(self, text, hass): self.template = text
    def async_render(self, parse_result): return STATES[self.template]
sys.modules["homeassistant.helpers.template"].Template = Template

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
import buttonplus_panel as bp

class Hass:
    def __init__(self):
        self.config = types.SimpleNamespace(path=lambda p: p)
        self.data = {bp.DOMAIN_ICONS: {}}
        self.loop = asyncio.get_running_loop()
        self.tasks = []
    def async_create_task(self, coro):
        self.tasks.append(asyncio.ensure_future(coro))
    async def async_add_executor_job(self, func, *args):
        await asyncio.sleep(0.3 if func is bp._build_icon else 0)  # drawing an icon takes its time
        return func(*args)

class Ws:
    closed = False
    def __init__(self): self.sent = []
    async def send_str(self, text): self.sent.append(json.loads(text))
    async def send_bytes(self, data): self.sent.append(data)

ADDRESS = "/api/media_player_proxy/media_player.x?token=SECRET&cache="
RED, GREEN = b"\xf8\x00", b"\x07\xe0"  # RGB565, high byte first
HEADER = 41

class Player:
    """Media player of Home Assistant: `picture` is what it delivers, an exception is raised."""
    def __init__(self):
        self.picture = None
        self.delay = 0
        self.fetched = 0
    async def async_get_media_image(self):
        self.fetched += 1
        await asyncio.sleep(self.delay)
        if isinstance(self.picture, Exception):
            raise self.picture
        return self.picture, "image/png"

def png(color):
    out = io.BytesIO()
    Image.new("RGB", (300, 200), color).save(out, "PNG")
    return out.getvalue()

def pictures(ws):
    return [m for m in ws.sent if isinstance(m, bytes)]

def shown(ws):
    """The cover name in the last message."""
    payload = ws.sent[-1]["payload"]
    assert payload["page"] == "music" and set(payload["widgets"]) == {"p"}, payload
    assert set(payload["widgets"]["p"]) == {"cover_asset_id"}, payload
    return payload["widgets"]["p"]["cover_asset_id"]

def change(panel, text, value):
    STATES[text] = value
    panel._templates_changed(None, [types.SimpleNamespace(template=panel._templates[text])])

def new_cover(panel, number):
    change(panel, "{{ cover }}", f"{ADDRESS}{number}")

def open_page(panel):
    payload = {"page": "music", "config_rev": panel.layout.rev}
    panel._handle_text(json.dumps({"type": "ui.page_active", "payload": payload}))

async def settle(hass):
    await asyncio.sleep(bp.PATCH_DEBOUNCE + 0.05)
    await asyncio.gather(*hass.tasks)

async def all_retries(hass):
    await asyncio.sleep(0.5)
    await asyncio.gather(*hass.tasks)

async def connected_panel(player):
    hass = Hass()
    bp.media_player.DATA_COMPONENT = "media_player"
    hass.data["media_player"] = types.SimpleNamespace(get_entity={"media_player.x": player}.get)
    widget = {"id": "p", "type": "media_player", "cover": "{{ cover }}", "cover_size": 80, "title": "{{ title }}"}
    raw = {"global": {}, "pages": [{"id": "start"}, {"id": "music", "main": {"widgets": [widget]}}]}
    STATES.update({"{{ cover }}": ADDRESS + "1", "{{ title }}": "one"})
    bp.load_yaml = lambda path: raw
    panel = bp.Panel(hass, {"name": "t", "mac": "0", "layout": "x"}, "token", "UTC")
    await panel.async_load_layout()
    panel.ws, panel.split = Ws(), True
    await panel._async_sync(None)
    await settle(hass)
    return hass, panel, panel.ws

async def check_sending(hass, panel, ws, player):
    # the page is not visible: nothing is fetched, and the panel never gets the address
    assert pictures(ws) == [] and player.fetched == 0
    assert "SECRET" not in str(ws.sent) and '"cover":' not in json.dumps(ws.sent)
    name = panel.layout.covers[0].asset_id
    assert name.startswith("media_cover_") and len(name) <= 32
    assert ws.sent[1]["payload"]["page"]["main"]["widgets"][0]["cover_asset_id"] == ""

    # the page is opened: first the picture, then its name
    ws.sent.clear()
    open_page(panel)
    await settle(hass)
    [picture] = pictures(ws)
    assert picture[:4] == b"OBIC" and picture[40] == 2  # format RGB565
    assert len(picture) == HEADER + 80 * 80 * 2 and picture[HEADER:HEADER + 2] == RED
    assert shown(ws) == name and ws.sent.index(picture) == len(ws.sent) - 2

    # opened again: the same picture is neither fetched nor sent twice
    ws.sent.clear()
    open_page(panel)
    await settle(hass)
    assert pictures(ws) == [] and player.fetched == 1

    # next title
    ws.sent.clear()
    player.picture = png("lime")
    new_cover(panel, 2)
    change(panel, "{{ title }}", "two")
    await settle(hass)
    assert pictures(ws)[0][HEADER:HEADER + 2] == GREEN

    # titles skipped quickly: only the last picture is sent
    ws.sent.clear()
    player.picture, player.delay = png("blue"), 0.1
    new_cover(panel, 3)
    new_cover(panel, 4)
    await settle(hass)
    assert len(pictures(ws)) == 1
    player.delay = 0

async def check_no_picture(hass, panel, ws, player):
    # not a picture, a failing player, none at all: the panel shows its music note
    for number, bad in enumerate((b"no picture", RuntimeError("x"), None)):
        ws.sent.clear()
        player.picture = bad
        new_cover(panel, f"bad{number}")
        await settle(hass)
        assert shown(ws) == "" and pictures(ws) == [], bad
    ws.sent.clear()
    change(panel, "{{ cover }}", "")
    await settle(hass)
    assert shown(ws) == ""

async def check_retries(hass, panel, ws, player):
    bp.COVER_RETRIES = (0.05, 0.05, 0.05)
    name = panel.layout.covers[0].asset_id

    # repeated until it works
    player.picture, player.fetched = RuntimeError("down"), 0
    ws.sent.clear()
    new_cover(panel, "r1")
    await asyncio.sleep(0.07)
    player.picture = png("red")
    await all_retries(hass)
    assert len(pictures(ws)) == 1 and shown(ws) == name and 2 <= player.fetched <= 3, player.fetched

    # but not for ever
    player.picture, player.fetched = RuntimeError("down"), 0
    new_cover(panel, "r2")
    await all_retries(hass)
    assert player.fetched == 4 and panel._cover_retry is None, player.fetched

    # opening the page starts again
    player.fetched = 0
    open_page(panel)
    await all_retries(hass)
    assert player.fetched == 4, player.fetched

    # not after the page was left
    player.fetched = 0
    new_cover(panel, "r3")
    await asyncio.sleep(0.02)
    panel.active_page = "start"
    await all_retries(hass)
    assert player.fetched == 1, player.fetched

    # not without an address
    panel.active_page = "music"
    player.fetched = 0
    change(panel, "{{ cover }}", "")
    await all_retries(hass)
    assert player.fetched == 0 and panel._cover_retry is None

async def check_page_left_while_loading(hass, panel, ws, player):
    ws.sent.clear()
    player.picture, player.delay = png("red"), 0.1
    new_cover(panel, 9)
    await asyncio.sleep(0.02)
    panel.active_page = "start"
    await settle(hass)
    assert ws.sent == [], ws.sent

def check_invalid_layouts():
    for widget in ({"type": "label", "cover": "x"},
                   {"type": "media_player", "cover": "x", "cover_size": 500},
                   {"type": "media_player", "cover": 1}):
        try:
            bp.Layout({"pages": [{"id": "a", "main": {"widgets": [{"id": "w", **widget}]}}]})
        except bp.LayoutError:
            continue
        raise AssertionError(f"no error: {widget}")

async def main():
    player = Player()
    player.picture = png("red")
    hass, panel, ws = await connected_panel(player)
    await check_sending(hass, panel, ws, player)
    await check_no_picture(hass, panel, ws, player)
    await check_retries(hass, panel, ws, player)
    await check_page_left_while_loading(hass, panel, ws, player)
    check_invalid_layouts()
    print("ok")

asyncio.run(main())
