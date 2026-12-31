---
title: "HallKeys: Architectural White Paper & System Specification"
project: "HallKeys"
server: "Home Assistant integration buttonplus_panel"
version: "1.3.0"
status: "Verified V2 Hardware Pinout + Typography + Media Player Spec"
target_hardware:
  - "Button+ V1 (ESP32-S3, No PSRAM, SPI CLK=36/MOSI=35/DC=37, MCP I2C=47/48)"
  - "Button+ V2 (ESP32-S3, Octal PSRAM, SPI CLK=6/MOSI=5/DC=7, MCP I2C=1/2)"
target_platform: "Home Assistant (custom integration, any installation type)"
---

# HallKeys: Architectural White Paper & System Specification

This is the specification of the upstream project HomeButton, adapted to HallKeys. The server here is the Home Assistant integration `buttonplus_panel`. Upstream's HomeButton Studio add-on is not part of the fork; the file keeps its name so that upstream's changes still merge.

## 1. Executive Problem Statement & Design Goals

ESPHome provides rapid initial bring-up for ESP32 hardware, but using it as a rich multi-display UI framework introduces severe operational friction: every layout adjustment, font tweak, icon addition, or graph threshold change requires recompiling C++ firmware and reflashing the microcontroller.

**HallKeys** eliminates compile-and-flash iteration cycles by splitting the system into two decoupled tiers:

1. **Static Hardware-Driver Firmware (ESP32-S3):** Flashed once per board revision (`homebutton-v1.bin` or `homebutton-v2.bin`). It auto-discovers attached bar modules at boot, manages shared SPI/I2C bus arbitration, renders hardware-accelerated LVGL 9 primitives, caches assets in LittleFS flash, and handles local tactile feedback.
2. **Server (Home Assistant integration `buttonplus_panel`):** Runs inside Home Assistant. It reads the layout from a YAML file, renders the Home Assistant templates in it, sends the panel the layout and afterwards only the values that change, and rasterizes Material Design icons on demand. Key presses reach Home Assistant as events.

---

## 2. Verified Hardware Reference & V1 vs. V2 Revision Matrix

### Critical V1 vs. V2 Pin Mapping (Verified from Working V2 Config)

| Subsystem | Button+ V1 (`sdkconfig.defaults.v1`) | Button+ V2 (`sdkconfig.defaults.v2`) | Engineering Rationale |
| :--- | :--- | :--- | :--- |
| **PSRAM** | None (`512 KB` internal SRAM only) | **Octal PSRAM (`8 MB`)** | `GPIO35–37` are reserved internally for Octal PSRAM on V2 modules. |
| **SPI `CLK` / `MOSI` / `DC`** | `CLK=36`, `MOSI=35`, `DC=37` | **`CLK=6`, `MOSI=5`, `DC=7`** | **Critical:** Using `GPIO35/36` on V2 prevents SPI signals from reaching the LCDs. |
| **SPI Dummy `CS`** | `GPIO38` (unconnected) | `GPIO38` (unconnected) | Real display chip-selects are toggled via MCP23008 `OLAT`. |
| **MCP23008 I2C Bus (Buttons & CS)** | `SDA=GPIO47`, `SCL=GPIO48` (`400 kHz`) | **`SDA=GPIO1`, `SCL=GPIO2` (`400 kHz`)** | Swapped between V1 and V2 PCB revisions. |
| **STS35 Temp I2C Bus (`0x4A`)** | `SDA=GPIO1`, `SCL=GPIO2` | **`SDA=GPIO47`, `SCL=GPIO48`** | Swapped between V1 and V2 PCB revisions. |
| **Main Display (`320×240` ILI9341)** | RGB, `rotation=180°` | RGB, **`rotation=180°`**, `invert=false` | Mounted inverted in the top housing. |
| **Bar Displays (`160×80` ST7735S)** | BGR, `offset_width=24` | BGR, **`offset_width=24`**, `invert=false` | Left screen: **`rotation=270°`**; Right screen: **`rotation=90°`**. |
| **Backlights (LEDC PWM, `500 Hz`)** | `GPIO3` (Main), `GPIO46` (Bars) | `GPIO3` (Main, `max=1.0`), `GPIO46` (Bars, **`max=0.6`**) | **Inverted PWM (`inverted: true`)** on both channels. |
| **WS2812 NeoPixels** | `GPIO4`, `13` LEDs (`RGB`) | `GPIO4`, `13` LEDs (`RGB`) | Driven via ESP32 RMT peripheral (`0–11` for 3 bars front/back + `12` status). |

### Physical Slot Addressing (`0x20`–`0x23`)
The modular backplate assigns MCP23008 addresses bottom-up:
* **1-Bar:** `main @ 0x22`, `bar1 @ 0x23` (2 MCPs)
* **2-Bar:** `main @ 0x21`, `bar1 @ 0x22`, `bar2 @ 0x23` (3 MCPs)
* **3-Bar:** `main @ 0x20`, `bar1 @ 0x21`, `bar2 @ 0x22`, `bar3 @ 0x23` (4 MCPs)

Each MCP23008 uses `Pin 5` (`0x20`) = Main/Left CS, `Pin 1` (`0x02`) = Right CS, `Pin 6` (`0x40`) = Left Button, `Pin 2` (`0x04`) = Right Button (`IODIR=0xDD`, `GPPU=0x44`, `OLAT=0x0A`).

---

## 3. System Topology & Asymmetric Communication

```text
┌────────────────────┐                                              ┌─────────────────────┐
│                    │    btn.event, device.health, screenshots     │                     │
│   HallKeys ESP32   │ ───────────────────────────────────────────▶ │        Server       │
│     (V1 or V2)     │         WebSocket (ws:// or wss://)          │  in Home Assistant  │
│                    │ ◀─────────────────────────────────────────── │                     │
│                    │   ui.config, ui.patch, ui.leds, OBIC icons   │                     │
└────────────────────┘                                              └─────────────────────┘
```

The panel opens one WebSocket to the server and uses it in both directions. Only a firmware image is downloaded separately, over HTTP or HTTPS. The firmware has no MQTT client.

---

## 4. ESP32-S3 Firmware Architecture (ESP-IDF v5.x + LVGL 9)

### Dual-Core FreeRTOS Task Allocation
* **Core 0:** `10 ms` MCP23008 button poller, Wi-Fi/LwIP, `esp_websocket_client`, STS35 (`60 s`), WS2812 RMT animations.
* **Core 1:** `lv_timer_handler()`, 1-second RTC clock timer, FreeRTOS UI Patch Queue consumer, LittleFS (`/fs/config.json`, `/fs/icons/*.bin`).

### Embedded Typography (`font`, `size`, `color`)
Every text-bearing element (`stat_block` label/value/unit, `clock`, `bar` label/sub, `media_player`) supports independent **`font`**, **`size`**, and **`color`** (hex string `"#FFFFFF"`):
* **`montserrat`** (bpp 8): sizes `14`, `16`, `18`, `24`, `28`. This fork adds the Latin-1 supplement, dashes, quotes, arrows, maths symbols, triangles and squares (list: `firmware/tools/gen_fonts.py`).
* **`7segment`** (bpp 4): sizes `24`, `64` (optional clock/date styling).

### Shared SPI & MCP23008 Chip-Select Arbitration
* Guard all I2C expander transactions with `i2c_bus_mutex` and an in-memory `olat_shadow[4]` initialized to `0xFF`.
* Pull target CS bit LOW (`0`), set `DC` (`GPIO37` on V1, `GPIO7` on V2), run SPI DMA transfer, return CS bit HIGH (`1`), and release mutex.
* **Software Reset Sequence:** No hardware `RST` pin exists; issue `SWRESET` (`0x01` + `150 ms` delay), `SLPOUT` (`0x11` + `120 ms` delay), and `DISPON` (`0x29`) individually per display CS at boot.

---

## 5. Protocol & JSON Widget Schemas

### Binary Asset Frames (`OBIC` — Icons & Live Album Art)
Binary WebSocket frames (`opcode 0x02`) use a fixed 41-byte header:
* `4B` Magic: `"OBIC"`
* `32B` Null-padded `asset_id` (e.g., `"mdi_solar_power_48"` or `"media_cover_1a2b3c4d"`)
* `uint16` `width`, `uint16` `height`
* `uint8` `format`: `0x01` = LVGL `A8` alpha mask (tintable with hex `color`), `0x02` = LVGL `RGB565` (full-color album art).

For **Media Player album art**, the firmware shows a square, byte-swapped `RGB565` image of `cover_size` pixels (32–160, default 120) that the server sends as an `OBIC` frame, so the ESP32 never fetches images itself. A name that begins with `media_cover` marks the frame as a cover, and the widget's `cover_asset_id` says which one it shows (`media_cover_active` if the key is missing, empty = the music note). The integration names covers `media_cover_<crc32>`, one per widget. It sends them only while their page is visible: first the picture, then the name in a `ui.patch`. A V1 stores the cover in flash and draws it from there in strips of 8 lines.

### Typography-Enabled `stat_block` Schema
```json
{
  "id": "w_outside_temp",
  "type": "stat_block",
  "align": "top_mid",
  "x": 0,
  "y": 2,
  "label": { "text": "Outside", "font": "montserrat", "size": 16, "color": "#FF7F00" },
  "value": { "text": "12.4", "font": "montserrat", "size": 28, "color": "#FFFFFF" },
  "unit":  { "text": "°C",   "font": "montserrat", "size": 16, "color": "#A6A6A6" }
}
```

### `media_player` Widget Schema
Supports state icon mapping (`playing`, `paused`, `idle`, `off`, `buffering`), live album art (`OBIC`), album/artist/title lines with custom `font`/`size`/`color`:

```json
{
  "id": "media_livingroom",
  "type": "media_player",
  "entity_id": "media_player.living_room_speaker",
  "align": "top_left",
  "x": 20,
  "y": 125,
  "show_cover": true,
  "cover_size": 120,
  "icon_color": "#FF7F00",
  "text_font": "montserrat",
  "text_size": 18,
  "text_color": "#FFFFFF"
}
```

The keys have no media actions of their own: a Home Assistant automation reacts to the key event (section 6). With the integration, the picture comes from the key `cover` in the YAML layout (see [server/README.md](../server/README.md)); set `show_cover` to `false` for a widget without one.

### Canonical `ui.config` Envelope & Bar Rotation
Both `global` and `pages[]` share `main`, `bars`, `buttons`, and `leds`:
* `global.main.widgets` render on `lv_layer_top()`.
* `bars`: `page.bars[slot] ?? global.bars[slot]` (`null` blanks a global slot).
* `buttons`: `page.buttons[btn][action] ?? global.buttons[btn][action]`.
* `leds`: `page.leds[n] ?? global.leds[n]`.

---

## 6. Server: Home Assistant Integration (`buttonplus_panel`)

Installation, layout file, services and updates are described in [server/README.md](../server/README.md). In short:

* **WebSocket:** `/api/buttonplus_panel/ws` on Home Assistant's own address, `ws://` or `wss://`. No Home Assistant login; the panel identifies itself with its MAC and `ws_token`. The address is provisioned over USB serial. Without one the firmware looks for `_homebutton._tcp.local` over mDNS, which the integration does not announce.
* **Layout:** a YAML file with `global` and `pages[]` (section 5), plus `leds_dynamic` and `brightness_dynamic`. Templates are allowed there and on widgets and bars; elsewhere the layout is refused, because the panel cannot update those values.
* **Sending:** every page goes separately (`ui.page_data`), then `ui.config` with the page list. The panel keeps the pages in flash and only the visible one in memory, and reports it with `ui.page_active`. Changed values of the visible page and of `global` follow as `ui.patch`, LEDs as `ui.leds`, brightness as `ui.brightness`.
* **Key presses:** `btn.event` from the panel becomes the Home Assistant event `buttonplus_panel_button` (`panel`, `slot`, `gesture`, `page`). Paging (`page_prev`, `page_next`, `page_goto`) is done by the panel itself.
* **Entities:** a sensor with the connection state and the health report, and an update entity for firmware releases.
* **Firmware images:** `/api/buttonplus_panel/firmware/<name>/<sha256>.bin`; the panel checks the SHA-256.
* **Icons:** rasterized from Home Assistant's own Material Design Icons (`mdi_<name>_<size>`) and cached on the panel.

---

## 7. Build & Verification Checklist

```bash
cd firmware

# Button+ V2 (Octal PSRAM, SPI CLK=6/MOSI=5/DC=7, MCP I2C=1/2)
idf.py -B build_v2 -D SDKCONFIG="build_v2/sdkconfig" -D SDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.defaults.v2" set-target esp32s3 build
idf.py -B build_v2 merge-bin -o homebutton-v2.bin

# Button+ V1 (No PSRAM, SPI CLK=36/MOSI=35/DC=37, MCP I2C=47/48)
idf.py -B build_v1 -D SDKCONFIG="build_v1/sdkconfig" -D SDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.defaults.v1" set-target esp32s3 build
```

**Do not use `merge-bin` or the flash command that `idf.py` prints for V1.** Both put the firmware at 0x10000, where the vendor firmware is. `tools/make_flash_package.py` collects the three files for the dual-boot installation, see [server/README.md](../server/README.md#dual-boot-next-to-the-vendor-firmware-v1-16-mb-flash). The V2 build has no dual boot: its merged image replaces everything on the panel.