#!/usr/bin/env python3
"""Stands in for a panel to test the HA integration buttonplus_panel without hardware.

Speaks the firmware's side of the protocol: device.hello, then answers what the server sends.
Run inside the HA container (it has aiohttp and can read the token):

    docker exec -i -e SECONDS=60 homeassistant python - < tools/fake_panel.py

Prints one line per message. SECONDS = how long to stay connected, REV = config_rev to claim,
SPLIT=1 = behave like our firmware: accept a split layout and report the visible page (PAGE, or the
first one) so the server sends only that page's values.
"""
import asyncio, hashlib, json, os, struct, sys, time

import aiohttp

URL = os.environ.get("URL", "http://127.0.0.1:8123/api/buttonplus_panel/ws")
MAC = os.environ.get("MAC", "aabbccddeeff")
SECONDS = float(os.environ.get("SECONDS", "20"))
REV = int(os.environ.get("REV", "0"))
SPLIT = os.environ.get("SPLIT") == "1"
PAGE = os.environ.get("PAGE", "")
TOKEN = os.environ.get("TOKEN") or json.load(open("/config/.storage/buttonplus_panel"))["data"]["tokens"][MAC]
T0 = time.time()


def log(*parts):
    print(f"{time.time() - T0:6.1f}", *parts, flush=True)


def hello(token, rev):
    return {"v": 1, "type": "device.hello", "payload": {
        **({"split_pages": True} if SPLIT else {}),
        "mac": MAC, "token": token, "firmware_version": "fake", "board": "v1", "psram_free": 0, "bar_count": 2,
        "config_rev": rev, "cached_icons": [], "reset_reason": "task_watchdog", "watchdog_reason": "",
        "watchdog_restarts": 0, "uptime_s": 3, "heap_free": 150000, "heap_min": 120000, "heap_largest": 90000}}


async def send_screenshot(ws):
    async def chunk(display, w, h, y1, y2, color):
        n = w * (y2 - y1 + 1)
        await ws.send_json({"v": 1, "type": "shot.chunk", "payload": {
            "display": display, "w": w, "h": h, "x1": 0, "y1": y1, "x2": w - 1, "y2": y2, "len": n * 2}})
        await ws.send_bytes(struct.pack("<H", color) * n)
    for i in range(10):  # main display in 10 strips, red fading in
        await chunk(0, 320, 240, i * 24, i * 24 + 23, (i * 3) << 11)
    for display, color in ((1, 0x07E0), (2, 0x001F), (3, 0xFFE0), (4, 0xFFFF)):
        await chunk(display, 160, 80, 0, 79, color)
    await ws.send_json({"v": 1, "type": "shot.done", "payload": {"displays": 5}})


async def main():
    async with aiohttp.ClientSession() as session:
        # 1. wrong token must be refused
        async with session.ws_connect(URL) as ws:
            await ws.send_json(hello("wrong", 0))
            msg = await ws.receive(timeout=5)
            closed = await ws.receive(timeout=5)
            log("wrong token ->", msg.data if msg.type == aiohttp.WSMsgType.TEXT else msg.type, "| then", closed.type.name)

        # 2. real session
        async with session.ws_connect(URL, max_msg_size=1 << 20) as ws:
            await ws.send_json(hello(TOKEN, REV))
            end = time.time() + SECONDS
            sent_extras = False
            while time.time() < end:
                try:
                    msg = await ws.receive(timeout=1)
                except asyncio.TimeoutError:
                    if not sent_extras:
                        sent_extras = True
                        await ws.send_json({"v": 1, "type": "device.health", "payload": {
                            "uptime_s": 61, "heap_free": 140000, "heap_min": 118000, "rssi": -55, "ip": "192.168.0.50",
                            "page": "start", "temp_c": 21.5}})
                        await ws.send_json({"v": 1, "type": "btn.event", "payload": {
                            "slot": "bar1_l", "event_type": "short", "page": "weather", "seq": 1}})
                        log("sent device.health and btn.event")
                    continue
                if msg.type == aiohttp.WSMsgType.BINARY:
                    log("icon", msg.data[4:36].rstrip(b"\0").decode(), len(msg.data), "bytes") if msg.data[:4] == b"OBIC" else log("binary?", len(msg.data))
                    continue
                if msg.type != aiohttp.WSMsgType.TEXT:
                    log("non-text:", msg.type.name)
                    break
                data = json.loads(msg.data)
                kind, payload = data.get("type"), data.get("payload") or {}
                if kind == "ui.page_data":
                    log("ui.page_data index", payload["index"], payload["page"]["id"], len(msg.data), "bytes")
                elif kind == "ui.config" and payload.get("split"):
                    log("ui.config (split) rev", payload["config_rev"], "bytes", len(msg.data), "pages", payload["pages"])
                    await ws.send_json({"v": 1, "type": "ui.page_active", "payload": {
                        "page": PAGE or payload["pages"][0]["id"], "config_rev": payload["config_rev"]}})
                elif kind == "ui.config":
                    text = json.dumps(payload, ensure_ascii=False)
                    start = payload["pages"][0]
                    values = {w["id"]: (w.get("value") or w.get("text")) for w in start["main"]["widgets"] if "value" in w or "text" in w}
                    log("ui.config rev", payload["config_rev"], "bytes", len(msg.data), "templates left:", "{{" in text or "{%" in text)
                    log("  start page:", json.dumps(values, ensure_ascii=False)[:600])
                    log("  bars:", json.dumps(start.get("bars"), ensure_ascii=False)[:300])
                elif kind == "device.screenshot":
                    log("device.screenshot -> sending 14 chunks")
                    await send_screenshot(ws)
                elif kind == "device.ota":
                    async with session.get(payload["url"]) as resp:
                        body = await resp.read()
                    log("device.ota: HTTP", resp.status, len(body), "bytes, sha matches:", hashlib.sha256(body).hexdigest() == payload["sha256"])
                else:
                    log(kind, json.dumps(payload, ensure_ascii=False)[:400])
            log("done")


asyncio.run(main())
