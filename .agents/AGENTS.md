# HallKeys — Workspace Rules

Follow the full system specification in @docs/homebutton_studio_whitepaper.md (v1.3) as the single source of truth for hardware pins, protocols, schemas, and architecture.

## 1. Non-Negotiable Hardware & Naming Invariants
- **Project Naming:** The project is `HallKeys`, a firmware for Button+ V1 panels; do not name the project itself "Button+" or "buttonplus". `HomeButton` means the upstream project. Exceptions:
  - Technical names keep `homebutton`: the image `homebutton.bin` (installed versions look for it in a release), the CMake project, log tags and the mDNS service.
  - The Home Assistant integration is called `buttonplus_panel`, with its entities, events, services and URLs. Do not rename it: existing installations depend on the names.
  - "Button+" means the vendor's hardware and its original firmware, and may be used for those anywhere.
- **Server:** The server is the Home Assistant integration in `server/buttonplus_panel/`. Upstream's HomeButton Studio add-on is not part of this fork; do not add code or documentation that needs it.
- **No Runtime GPIO37 Probing:** Never probe or toggle `GPIO37` at runtime. Toggling `GPIO37` on an Octal-PSRAM V2 board corrupts the PSRAM bus. Board variants (`V1` vs `V2`) must be selected strictly via compile-time Kconfig profiles (`sdkconfig.defaults.v1` and `sdkconfig.defaults.v2`).
- **Verified Revision-Specific Pin & Bus Mapping:**
  - **Button+ V1 (No PSRAM):**
    - Shared SPI: `CLK=GPIO36`, `MOSI=GPIO35`, `DC=GPIO37`, Dummy `CS=GPIO38`.
    - MCP23008 I2C (`0x20`–`0x23`, `400 kHz`): `SDA=GPIO47`, `SCL=GPIO48`.
    - STS35 Temp I2C (`0x4A`): `SDA=GPIO1`, `SCL=GPIO2`.
  - **Button+ V2 (Octal PSRAM):**
    - Shared SPI: `CLK=GPIO6`, `MOSI=GPIO5`, `DC=GPIO7`, Dummy `CS=GPIO38`.
    - MCP23008 I2C (`0x20`–`0x23`, `400 kHz`): `SDA=GPIO1`, `SCL=GPIO2`.
    - STS35 Temp I2C (`0x4A`): `SDA=GPIO47`, `SCL=GPIO48`.
  - **Shared Across V1 & V2:**
    - **MCP23008 Addressing:** Bottom-up `0x20`–`0x23` (`main` is the lowest responding address; `bar_count = detected_mcps - 1`). Guard all transactions with `i2c_bus_mutex` and `olat_shadow[4]` initialized to `0xFF`.
    - **WS2812 LEDs:** 13 NeoPixels (`RGB`) on `GPIO4` via RMT (`0–11` bars front/back + `12` status).
    - **Backlights (LEDC PWM, `500 Hz`, `inverted: true`):** `GPIO3` (Main `320x240` ILI9341, `max_power=1.0`), `GPIO46` (Bars `160x80` ST7735S, `max_power=0.6`).
- **Display Initialization & Orientation:**
  - Displays have no hardware `RST` pin. Always issue `SWRESET` (`0x01` + `150 ms` delay) per display CS before `SLPOUT` (`0x11` + `120 ms` delay) and `DISPON` (`0x29`).
  - **Main Display (`320x240` ILI9341):** RGB, `invert_colors=false`, `rotation=180°`.
  - **Bar Displays (`160x80` ST7735S):** BGR, `offset_width=24`, `invert_colors=false`; Left bar `rotation=270°`, Right bar `rotation=90°`.
- **V1 SRAM Budget:** Keep active per-page icon + canvas SRAM usage under `80 KB` on V1. Load only the active page's icons from LittleFS on V1; preload all cached icons into PSRAM on V2.

## 2. Architecture, Typography & Protocol Standards
- **Dual-Core FreeRTOS Split (ESP32-S3):** Pin I2C polling (`10 ms`), Wi-Fi, and WebSocket to **Core 0**. Pin LVGL 9 rendering, shared DMA SPI flushing, and LittleFS access to **Core 1**. Never invoke LVGL APIs directly from Core 0 network tasks—use a FreeRTOS UI queue.
- **Zero-Lag Gesture State Machine:** Only wait for a `250 ms` double-tap window on button release if `"double"` is bound on that button in either `active_page.buttons` or `global.buttons`; otherwise emit `"short"` immediately on release.
- **Unified Layer Resolution:** `global` and `pages[]` must share identical schema keys (`main`, `bars`, `buttons`, `leds`):
  - `main.widgets`: Additive (`global` renders on `lv_layer_top()`).
  - `bars`: Slot override (`page.bars[slot] ?? global.bars[slot]`, `null` explicitly blanks a global slot).
  - `buttons`: Per-action fallback (`page.buttons[btn][action] ?? global.buttons[btn][action]`).
  - `leds`: Index merge (`page.leds[n] ?? global.leds[n]`).
- **Per-Element Typography (`font`, `size`, `color`):** Support explicit `font` family, `size`, and hex `color` on all text widgets (`stat_block` label/value/unit, `clock`, `bar`, `media_player`):
  - `montserrat` (bpp 8): sizes `14`, `16`, `18`, `24`, `28` (glyph range `0x20-0x7E,0xB0,0x20AC` for `°` and `€`).
  - `7segment` (bpp 4): sizes `24`, `64`.
- **Binary Asset Frames (`OBIC`):** Pack binary WebSocket frames (`opcode 0x02`) with the 41-byte `OBIC` header (`4B` `"OBIC"`, `32B` null-padded `asset_id`, `uint16` width, `uint16` height, `uint8` format `0x01=A8` / `0x02=RGB565`).
- **Media Player Widget:** Album art comes from the server as an `OBIC` frame (byte-swapped `RGB565`, `cover_size` 32–160 pixels, `asset_id` beginning with `media_cover`)—never perform direct HTTPS image fetches on the ESP32. The address of a picture contains an access token: never send it to the panel or log it.
- **Server Endpoints:** The integration serves the device WebSocket (`/api/buttonplus_panel/ws`, authenticated with MAC and `ws_token`) and firmware images (`/api/buttonplus_panel/firmware/…`) on Home Assistant's own address, without a port of its own. Never log or commit a `ws_token`.

## 3. Build & Verification Workflow
- **Isolated Kconfig Builds:** Keep `Kconfig.projbuild` inside `firmware/main/` (never at `firmware/` root) and always pass `-D SDKCONFIG="build_v1/sdkconfig"` or `-D SDKCONFIG="build_v2/sdkconfig"` to `idf.py` so V1 and V2 configs never overwrite each other.
- **Edit-First Discipline:** Do not run `idf.py`, `npm`, or `pytest` loops unless explicitly requested; when asked to verify, run only the relevant command.
- **No Unprompted SSH to `blue`:** Never connect to host `blue` over SSH, `scp`, or `rsync` without explicitly asking the user for permission first.