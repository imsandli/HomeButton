import sys, json, struct
import os; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'server', 'buttonplus_panel'))
from icons import ids_in
from layout import Layout, LayoutError, Slot
from screenshot import Screenshot
from PIL import Image
import io

raw = {
 "global": {"main": {"widgets": [{"id": "uhr", "type": "clock", "fmt": "%H:%M"}]},
            "buttons": {"main_r": {"short": {"local": "page_next"}}}},
 "pages": [
  {"id": "start", "name": "Start",
   "main": {"widgets": [
     {"id": "outside", "type": "stat_block", "label": "Aussen", "value": "{{ t }}", "unit": "°C"},
     {"id": "weather", "type": "label", "text": {"text": "{{ w }}", "size": 18}},
     {"id": "preis", "type": "bar_graph", "bars": "{{ bars }}"}]},
   "bars": {"bar1_l": {"label": "Licht", "sub": "{{ t }}"}, "bar1_r": None}},
  {"id": "weather", "main": {"widgets": [{"id": "x", "type": "label", "text": "fix"}]}}],
 "leds_dynamic": {0: "{{ led }}", 3: "#112233"},
}
vals = {"{{ t }}": "3.5", "{{ w }}": "dull", "{{ bars }}": '[{"v":1,"c":"#ff0000"}]', "{{ led }}": "#FF8800"}
L = Layout(raw)
look = vals.__getitem__
assert sorted(L.templates) == sorted(vals), L.templates
cfg = L.config_message(look)
p = cfg["payload"]
assert p["config_rev"] == L.rev and "leds_dynamic" not in p
w = p["pages"][0]["main"]["widgets"]
assert w[0]["value"] == "3.5" and w[1]["text"] == {"text": "dull", "size": 18} and w[2]["bars"] == [{"v": 1, "c": "#ff0000"}]
assert p["pages"][0]["bars"] == {"bar1_l": {"label": "Licht", "sub": "3.5"}, "bar1_r": None}
assert p["global"]["buttons"]["main_r"]["short"]["local"] == "page_next"
# split layout: pages one by one, the list last
sm = L.split_messages(look)
assert [m["type"] for m in sm] == ["ui.page_data", "ui.page_data", "ui.config"]
assert sm[0]["payload"]["rev"] == L.rev and sm[0]["payload"]["index"] == 0 and sm[0]["payload"]["page"] == p["pages"][0]
assert sm[2]["payload"] == {"config_rev": L.rev, "split": True, "global": p["global"], "pages": [{"id": "start", "name": "Start"}, {"id": "weather"}]}
assert set(L.slots_of_page("start")) == set(L.slots) and L.slots_of_page("weather") == []
# rev: independent of values and LEDs, dependent on the structure
assert Layout(json.loads(json.dumps(raw))).rev == L.rev
raw2 = json.loads(json.dumps(raw)); raw2["pages"][0]["name"] = "Anders"
assert Layout(raw2).rev != L.rev
# patch: one template in two slots
slots = L.slots_for("{{ t }}")
assert set(slots) == {Slot("start", "widgets", "outside", "value"), Slot("start", "bars", "bar1_l", "sub")}
msgs = L.patch_messages(slots, look)
assert msgs == [{"v": 1, "type": "ui.patch", "payload": {"page": "start", "widgets": {"outside": {"value": "3.5"}}, "bars": {"bar1_l": {"sub": "3.5"}}}}], msgs
assert L.patch_messages(L.slots_for("{{ w }}"), look)[0]["payload"]["widgets"] == {"weather": {"text": {"text": "dull", "size": 18}}}
assert len(L.all_patches(look)) == 1
bad = dict(vals); bad["{{ bars }}"] = "kaputt"
assert L.patch_messages(L.slots_for("{{ bars }}"), bad.__getitem__)[0]["payload"]["widgets"]["preis"]["bars"] == []
# LEDs
# Full send: unassigned LEDs go along as off, so that removed ones do not stay lit.
full = {str(n): "#000000" for n in range(13)} | {"0": "#FF8800", "3": "#112233"}
assert L.led_message(look) == {"v": 1, "type": "ui.leds", "payload": full}
assert L.led_message({**vals, "{{ led }}": ""}.__getitem__, [0]) == {"v": 1, "type": "ui.leds", "payload": {"0": "#000000"}}
assert L.led_numbers_for("{{ led }}") == [0]
# an effect after the colour goes through; anything else is off
for value, sent in (("#FF0000 blink", "#FF0000 blink"), ("#ff0000  pulse", "#ff0000 pulse"), ("#FF0000 strobe", "#000000"), ("red", "#000000")):
    assert L.led_message({**vals, "{{ led }}": value}.__getitem__, [0])["payload"] == {"0": sent}, value
# Errors
def bad_layout(change, text):
    r = json.loads(json.dumps(raw)); change(r)
    try: Layout(r)
    except LayoutError as e: assert text in str(e), (text, str(e)); return
    raise AssertionError("no error: " + text)
bad_layout(lambda r: r["pages"].clear(), "at least one page")
bad_layout(lambda r: r["pages"][1].update(id="start"), "duplicate")
bad_layout(lambda r: r["pages"][0]["main"]["widgets"].append({"id": "outside", "type": "label"}), "duplicate")
bad_layout(lambda r: r["pages"][0]["bars"].update(bar4_l={}), "a bar is called")
bad_layout(lambda r: r["global"]["buttons"].update(left={}), "a key is called")
bad_layout(lambda r: r.update(leds_dynamic={"13": "x"}), "LED")
bad_layout(lambda r: r.update(extra=1), "unknown keys")
bad_layout(lambda r: r["pages"][0]["main"]["widgets"].extend({"id": f"w{i}", "type": "label"} for i in range(48)), "at most")
bad_layout(lambda r: r["pages"][0].update(main="x"), "main must be a mapping")
# the panel can change values on widgets and bars only
bad_layout(lambda r: r["pages"][0].update(name="{{ t }}"), "not in name")
bad_layout(lambda r: r["pages"][0]["main"].update(bg="{{ t }}"), "not in main.bg")
bad_layout(lambda r: r["global"].update(brightness={"main": "{{ t }}"}), "not in brightness")
# keys left empty in the YAML
empty = Layout({"global": None, "pages": [{"id": "a", "bars": None, "main": None}, {"id": "b", "main": {"widgets": None}}]})
assert [m["type"] for m in empty.split_messages(look)] == ["ui.page_data", "ui.page_data", "ui.config"]
# brightness: a full send clears the levels that are not set
dim = Layout({**raw, "brightness_dynamic": {"main": "{{ t }}"}})
assert dim.brightness_message(look)["payload"] == {"main": 3}
assert dim.brightness_message(look, full=True)["payload"] == {"main": 3, "bars": None, "leds": None}
assert L.brightness_message(look) is None
assert L.brightness_message(look, full=True)["payload"] == {"main": None, "bars": None, "leds": None}
# icons, with the ones per state of a media player
assert ids_in({"icon": "a", "alt_icons": ["b", {"icon": "c", "color": "#fff"}], "state_icons": {"playing": "d", "paused": "e"},
               "label": "x"}) == ["a", "b", "c", "d", "e"]
big = json.loads(json.dumps(raw)); big["pages"][1]["main"]["widgets"][0]["text"] = "x" * 210000
try: Layout(big).config_message(look); raise AssertionError
except LayoutError as e: assert "at most" in str(e)

# Screenshot: RGB565 little endian, red 0xF800, green 0x07E0, blue 0x001F
s = Screenshot()
def chunk(d, w, h, x1, y1, x2, y2, color):
    n = (x2 - x1 + 1) * (y2 - y1 + 1)
    s.header({"display": d, "w": w, "h": h, "x1": x1, "y1": y1, "x2": x2, "y2": y2, "len": n * 2})
    s.pixels(struct.pack("<H", color) * n)
chunk(0, 320, 240, 0, 0, 319, 119, 0xF800)
chunk(0, 320, 240, 0, 120, 319, 239, 0x07E0)
chunk(1, 160, 80, 0, 0, 159, 79, 0x001F)
chunk(4, 160, 80, 0, 0, 159, 79, 0xFFFF)
s.header({"display": 2, "w": 160, "h": 80, "x1": 0, "y1": 0, "x2": 159, "y2": 79, "len": 5}); s.pixels(b"12345")  # wrong length
s.pixels(b"ohne Kopf")
img = Image.open(io.BytesIO(s.png()))
assert img.size == (326, 240 + 2 * 86), img.size
px = img.getpixel
assert px((10, 10)) == (255, 0, 0) or px((10, 10)) == (248, 0, 0), px((10, 10))
assert px((10, 200))[1] > 240 and px((10, 200))[0] == 0
assert px((10, 250))[2] > 240 and px((10, 250))[0] == 0          # bar 1 left blue
assert px((170 + 10, 250)) == (40, 40, 40)                       # bar 1 right missing
assert px((170 + 10, 250 + 86))[0] > 240                         # bar 2 right white
assert Screenshot().png() is None
print("ok", L.rev, px((10, 10)))
