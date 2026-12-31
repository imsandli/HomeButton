"""Order and completeness of what Panel sends. Home Assistant itself is replaced by stand-ins."""
import asyncio, json, sys, types
from pathlib import Path
from unittest.mock import MagicMock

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

def layout(value=True, **more):
    widgets = [{"id": "w", "type": "label", "icon": "mdi_x_48", **({"text": "{{ a }}"} if value else {})}]
    return {"global": {"main": {"widgets": widgets}}, "pages": [{"id": "p"}], "leds_dynamic": {0: "{{ led }}"}, **more}

def change(panel, text, value):
    STATES[text] = value
    panel._templates_changed(None, [types.SimpleNamespace(template=panel._templates[text])])

async def settle(hass):
    await asyncio.sleep(bp.PATCH_DEBOUNCE + 0.05)
    await asyncio.gather(*hass.tasks)

async def main():
    current = {}
    bp.load_yaml = lambda path: current["raw"]
    bp._build_icon = lambda asset_id: b"icon"
    STATES.update({"{{ a }}": "Closed", "{{ led }}": "#FF0000"})
    hass = Hass()
    panel = bp.Panel(hass, {"name": "t", "mac": "0", "layout": "x"}, "token", "UTC")
    current["raw"] = layout()
    await panel.async_load_layout()

    # not connected: nothing is collected, the value is kept
    change(panel, "{{ a }}", "Ajar")
    assert panel._dirty_slots == [] and panel._flush_handle is None and panel._lookup("{{ a }}") == "Ajar"

    # a change while the layout is being sent arrives after the layout
    panel.ws = ws = Ws()
    panel.split = True
    sync = asyncio.ensure_future(panel._async_sync(None))
    await asyncio.sleep(0.05)
    change(panel, "{{ a }}", "Open")
    await sync
    await settle(hass)
    kinds = [m["type"] for m in ws.sent if isinstance(m, dict)]
    assert kinds == ["ui.page_data", "ui.config", "ui.leds", "ui.brightness", "ui.patch"], kinds
    assert ws.sent[2]["payload"]["global"]["main"]["widgets"][0]["text"] == "Ajar"
    assert ws.sent[-1]["payload"]["widgets"] == {"w": {"text": "Open"}}

    # a change queued for a widget the new layout no longer has does not hold up the others
    change(panel, "{{ a }}", "Closed")
    current["raw"] = layout(value=False)
    await panel.async_load_layout()
    ws.sent.clear()
    change(panel, "{{ led }}", "#00FF00")
    await settle(hass)
    assert ws.sent == [{"v": 1, "type": "ui.leds", "payload": {"0": "#00FF00"}}], ws.sent

    # a send that began on the old connection does not continue on the new one
    panel._device_icons = set()
    hass.data[bp.DOMAIN_ICONS].clear()
    sync = asyncio.ensure_future(panel._async_sync(None))
    await asyncio.sleep(0.05)
    panel.ws, panel._send_lock = new, _ = Ws(), asyncio.Lock()
    await sync
    assert new.sent == []
    print("ok")

asyncio.run(main())
