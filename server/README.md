# Home Assistant server for the panel (`buttonplus_panel`)

This fork runs a Button+ V1 panel (ESP32-S3, no PSRAM) without HomeButton Studio. A small Home
Assistant integration takes Studio's place: it holds the layout as a YAML file, renders the
templates in it and sends the panel only the values that change. MQTT is not used.

`server/buttonplus_panel/` is a copy of that integration. It is developed inside a Home
Assistant installation; `tools/sync_server.sh <config folder>` refreshes the copy.

## What the fork changes in the firmware

- Fonts with Latin-1 characters, dashes, quotes, arrows and maths symbols.
- A watchdog that restarts the panel when the network or the server stays away, and a health
  report every minute (reset reason, uptime, free heap, RSSI, visible page).
- Screenshots of all displays, sent to the server on request.
- Direct LED control (`ui.leds`) next to the per-page LED settings.
- Split layout: every page is stored in flash and only the visible page is kept in memory, so
  the memory used no longer grows with the number of pages.
- Return to the first page after a time without a key press (`global.home_after_s`).
- `wss://` and `https://` with certificate verification, for a server behind a TLS proxy.
- Dimming by the panel's own clock and brightening on a key press (`global.brightness`), also
  without the server.
- LED effects run by the panel (`blink`, `pulse`), so the server sends nothing while an LED blinks.
- The key displays say "offline" after 20 s without the server, and a key's display lights up
  briefly when the key goes down.
- An update download that fails or stops moving no longer strands the panel: the server link is
  reopened, and a supervisor restarts the panel if that does not help.
- A page of a split layout goes to flash as the text it arrives as (no parse and print), which
  raised the lowest free heap during a layout reload from about 14 KB to 39 KB on a V1 board.
- Dual boot next to the vendor firmware, see below.

## Install

The whole installation step by step, with flashing, is in the [main README](../README.md#install).
This is the Home Assistant part with all options.

1. Copy `server/buttonplus_panel/` to `<config>/custom_components/buttonplus_panel/`.
2. Put a layout file into the config folder, for example `buttonplus/panel.yaml`
   (start from `server/example-layout.yaml`, or take the six ready-made pages in
   [example/](example/)).
3. Add to `configuration.yaml` and restart Home Assistant:

   ```yaml
   buttonplus_panel:
     ota_base_url: https://ha.example.org   # only for firmware updates, as the panel reaches it
     panels:
       - name: hall
         mac: aabbccddeeff                  # the panel's MAC, without colons
         layout: buttonplus/panel.yaml
   ```

4. The integration creates a token per panel in `<config>/.storage/buttonplus_panel`. Give the
   panel its WiFi, the server address and that token once, as one JSON line over USB serial
   (115200 baud):

   ```json
   {"cmd": "provision", "ssid": "…", "pass": "…", "name": "hall", "ws_url": "wss://ha.example.org/api/buttonplus_panel/ws", "ws_token": "…"}
   ```

   Use `ws://<host>:8123/…` when the panel reaches Home Assistant directly.

The panel connects to `/api/buttonplus_panel/ws` and identifies itself with MAC and token. That
endpoint and the firmware download need no Home Assistant login; the token is the only check.

**All options** under `buttonplus_panel:`

| Key | Meaning |
|---|---|
| `panels` | required: a list with `name` (small letters, digits, underscores), `mac` and `layout` |
| `tz_posix` | time zone of the panels, see below. Default: Central Europe |
| `ota_base_url` | address under which the panel reaches Home Assistant, for firmware updates |
| `firmware_repo` | where the update entity looks for releases; `""` switches it off |

### Time zone

The panel shows the clock and dims by itself, so it has to know its time zone. **It does not take it
from Home Assistant:** without `tz_posix` it uses Central European time. The value is in POSIX
notation, with the rules for daylight saving time:

| Region | `tz_posix` |
|---|---|
| Central Europe (default) | `CET-1CEST,M3.5.0,M10.5.0/3` |
| United Kingdom, Ireland, Portugal | `GMT0BST,M3.5.0/1,M10.5.0` |
| Finland, Greece, Baltic states | `EET-2EEST,M3.5.0/3,M10.5.0/4` |
| New York | `EST5EDT,M3.2.0,M11.1.0` |
| Los Angeles | `PST8PDT,M3.2.0,M11.1.0` |
| Sydney | `AEST-10AEDT,M10.1.0,M4.1.0/3` |

For any other zone, the last line of its file on a Linux system has it:
`tail -n 1 /usr/share/zoneinfo/Asia/Tokyo`. Write the value in quotes and restart Home Assistant.

## Layout file

`global` holds what every page shares, `pages` the pages, `leds_dynamic` the LEDs. A page has
`main.widgets` for the large display and `bars` for the small displays (`bar1_l`, `bar1_r`,
`bar2_l`, …), each with `icon`, `sub` (small line) and `label` (large line).

- **All widget types with their settings, key displays and key actions: [WIDGETS.md](WIDGETS.md).**
  Every widget needs an `id`; at most 48 widgets per page including the global ones.
- Any text on a widget or a bar may be a template. The server watches the entities in it and
  sends a patch when the result changes. Elsewhere (page name, `main.bg`, `leds`, `buttons`,
  `global.brightness`) a template is refused, because the panel cannot change those values. A template for `bars`, `draw`, `x_labels` or `y_labels` must return JSON.
- `x`/`y` are distances inward from the edge or corner named by `align`, always positive.
- `bar_graph` values must be between 0 and 1, and `y_labels` is `[bottom, top]`.
- Icons are Material Design Icons from Home Assistant's own set, rasterised by the server and
  cached on the panel: `mdi_<name>_<size>`.
- `media_player` shows `title`, `artist`, `album` and `state` of a player, and its album cover:
  `cover` is a template with the address of the picture (the player's `entity_picture`; empty =
  no picture), `cover_size` its size in pixels (32–160, default 120).

  ```yaml
  - id: player
    type: media_player
    cover_size: 80
    cover: "{{ state_attr('media_player.living_room', 'entity_picture') or '' if has_value('media_player.living_room') else '' }}"
    state: "{{ states('media_player.living_room') }}"
    title: "{{ state_attr('media_player.living_room', 'media_title') or '' }}"
  ```

  The server fetches the picture, crops and shrinks it and sends it to the panel, only while the
  page is visible, because the panel writes every cover to flash. The panel never gets the
  address: it contains an access token. Without a picture the panel shows a music note. A failed
  fetch is repeated after 3, 6, 12 and 20 s while the page is open. `show_cover: false` hides the
  cover and the note; leave `cover` out as well then, or the picture is still sent.
- LEDs: four per bar (left front, left back, right front, right back), bar 1 is 0–3, bar 2 is
  4–7. A V1 display has no LEDs of its own. An empty template result switches the LED
  off, or back to the colour the page gives it in `leds`.
  After the colour an effect may follow, which the panel runs itself: `"#FF0000 blink"` (0.5 s
  on, 0.5 s off) or `"#FF0000 pulse"` (slow breathing).
- Brightness: `global.brightness` with `main` and `bars` (percent). The panel can dim by itself:
  `idle_timeout_s` seconds after the last key press it goes to `main_dim` / `bars_dim` and the
  LEDs to `led_idle_scale` (factor 0…1); a key press makes it bright at once. With `dim_from_h`
  and `dim_to_h` (hours of the panel's clock, for example 22 and 6) it dims only between them.
  The clock comes from the server; a panel that has not reached it since power-on stays bright.
  The time zone is stored, so the hours stay right when the panel restarts without the server.
- `brightness_dynamic` with `main`, `bars` and `leds` takes templates, for a level that depends
  on something in Home Assistant. It replaces the resting level while the server is connected;
  a key press still brightens for `idle_timeout_s`. Two minutes without the server and the
  panel's own rule applies again.

After editing, call the service `buttonplus_panel.reload`. A layout with an error is refused and
the previous one stays; the error is shown in the `layout_error` attribute of the sensor.

## What Home Assistant gets

- Event `buttonplus_panel_button` for every key press, with `panel`, `slot` (`main_l`, `bar1_r`,
  …), `gesture` and `page`.
- `sensor.buttonplus_<name>`: `connected` or `disconnected`, with the health report as
  attributes.

| Service | Does |
|---|---|
| `reload` | reads the layout files again and sends them |
| `page` | shows the page with the given id |
| `screenshot` | saves all displays as `buttonplus/shots/<panel>.png` |
| `export` | writes the layout with current values and its icons to `buttonplus/export/<panel>/` for the simulator |
| `restart` | restarts the panel |
| `ota` | sends a firmware image from `buttonplus/firmware/` for download |
| `boot_original` | dual boot: starts the vendor firmware again |

And `update.buttonplus_<name>_firmware`, see "Firmware updates over the network".

## Looking at a layout without the panel

`tools/simulate.py` renders an export with the firmware's real UI code, built for the host
(`sim/`), and reports how much memory each page needs. Set `HA_CONFIG` to the Home Assistant
config folder and `PANEL` to the panel's name. `tools/fake_panel.py` stands in for a panel to test the server, and
`tools/test_server_core.py`, `test_server_panel.py` and `test_server_cover.py` test the layout,
the sending and the covers without Home Assistant.

`tools/simulate.py --page=ID` draws a single page. `tools/render_example.py` tests the ready-made
pages in [example/](example/) in a throwaway Home Assistant and draws their pictures.

`server/demo/demo-layout.yaml` is a layout with five pages (home, weather, power prices,
heating, solar) and fixed values; the screenshots in `docs/screenshots/` without `example-` in their name are made from it:

```bash
python3 server/demo/make_demo_layout.py            # writes demo-layout.yaml
python3 server/demo/make_demo_layout.py wind       # the weather page after a press on the wind key
docker exec -i homeassistant python - /config/demo-layout.yaml /config/demo-export < tools/export_layout.py
tools/simulate.py <config folder>/demo-export out/  # PNG per page, and all pages side by side
```

`tools/simulate.py --bars=N` draws a panel with N bars (0 to 3). Check a three-bar layout this
way before using it on a V1: the bars alone nearly fill the drawing pool, see "Memory on a V1
board" in the main README. `SIM_ENV` passes settings to the simulator: `SIM_ENV="SIM_OFFLINE=1 SIM_WAIT_S=21"` shows the keys
marked offline, `SIM_ENV="SIM_PRESS=1r"` a press on the right key of bar 1.

The export step runs with Home Assistant's Python because the icons come from its frontend.

## Dual boot next to the vendor firmware (V1, 16 MB flash)

The vendor firmware stays in `app0` with its settings; this firmware lives in `app1` and `app2`
and keeps its own settings and files in flash that the vendor leaves unused
(`firmware/partitions_v1_dual.csv`). The vendor bootloader is kept.

- Read the whole flash first, keep the backup, and check with `tools/check_vendor_slot.py` that
  the vendor firmware runs from `app0` (see "Prebuilt firmware" below).
- `tools/make_flash_package.py <dir>` collects the three files for the first flash: partition
  table (0x8000), boot selector (0xa000) and firmware (0x210000).
- Back to the vendor firmware: service `boot_original`, hold the CONFIG button for 10 s, or erase
  the boot selector (`esptool erase-region 0xa000 0x2000`).
- Back to this firmware: write the boot selector file to 0xa000 again over USB.
- Do not run a firmware update from the vendor's web page while both are installed: it writes
  into `app1`.

## Prebuilt firmware (V1, dual boot)

Every release on this repo's GitHub **Releases** page carries the firmware built for a V1 board
(no PSRAM) in the dual-boot layout above, with a `SHA256SUMS` file. It is built by
`.github/workflows/release-firmware.yaml` from the tagged source; tags look like
`v0.3.0-imsandli.1`, and the image reports its tag as its version. Upstream's own images, the
ones HomeButton Studio flashes, are a different thing: they replace the vendor firmware.

| File | Write to |
|---|---|
| `partition-table.bin` | 0x8000 |
| `otadata-app1.bin` | 0xa000 |
| `homebutton.bin` | 0x210000 |

```bash
esptool --chip esp32s3 write-flash 0x8000 partition-table.bin 0xa000 otadata-app1.bin 0x210000 homebutton.bin
```

The partition table repeats the vendor's six entries as read from a panel with vendor firmware
3.1.7 (two 2 MB app slots from 0x10000, `nvs` at 0x410000, `data` at 0x414000) and adds ours
behind them. Read your panel's table first and compare; if it differs, do not write this one.

**Check which slot the vendor firmware runs from before the first flash.** 0x210000 is the
vendor's second slot, `app1`. After an update from the vendor's web page the running firmware may
be there, and the command above would replace it:

```bash
esptool --chip esp32s3 read-flash 0 0x1000000 backup.bin   # the whole flash; keep this file
python3 tools/check_vendor_slot.py backup.bin
```

It says `app0` when you can go on. When it says `app1`, it prints the commands that copy the
vendor firmware from `app1` to `app0` first (not yet tried on a panel). Do this check only
before the first flash: afterwards the boot selector is ours.

For a later update over the network use `homebutton.bin` alone.

## Firmware updates over the network

**From the GitHub releases.** `update.buttonplus_<name>_firmware` shows the firmware the panel
reports and the latest release of this repository, with its notes and an Install button. On
Install, Home Assistant downloads `homebutton.bin` and `SHA256SUMS` from the release, checks the
image against the checksum and offers it to the panel as described below; the panel itself never
talks to GitHub and needs no internet access. Nothing installs by itself, because an update
restarts the panel for about a minute. Install is refused when the panel is not connected, is
not a V1 board, or its WiFi signal is below −75 dBm. Home Assistant asks GitHub for the release
every six hours, and at once with the action `homeassistant.update_entity` on the entity;
`firmware_repo: ""` in the configuration switches the entity and that request
off, `firmware_repo: owner/repo` points it at another fork. The entity needs firmware
`v0.3.0-imsandli.3` or later to know the installed version; an older image is always offered the
update.

**From a file.** The service `ota` makes the panel download the image from `ota_base_url`, check its SHA-256 and
restart into its other slot (`app1`/`app2`, never `app0`). The panel closes its server
connection for the download, because two TLS connections do not fit into the memory of a V1
board. A failed download leaves the running firmware in place, the panel reopens its server
connection and the sensor shows why (`ota_error`). A supervisor restarts the panel when a
download has not moved for 45 s, takes longer than 10 min, or the server connection is not back
2 min after a failure. `test_stall_after: <bytes>` on the service makes the server stop sending
after that many bytes, to check this on a panel.

## Updating

The firmware and the integration are updated separately. Update the integration first.

**Integration**, from a new version of this repository:

1. Read the [changelog](../CHANGELOG.md).
2. Move the old folder `<config>/custom_components/buttonplus_panel/` out of `custom_components`
   and keep it until the new one works.
3. Copy `server/buttonplus_panel/` from the new version to its place and restart Home Assistant.

Layout and token stay as they are; the panel reconnects by itself. The ready-made pages are your own
copy: later changes in [example/](example/) don't reach you by themselves.

**Firmware:** see "Firmware updates over the network" above.

| Feature | Needs firmware |
|---|---|
| Installed version shown in the update entity | `v0.3.0-imsandli.3` |
| Complete album covers, "offline" mark, time zone kept after a restart | the release after `v0.3.0-imsandli.4` |

## Tested on

One Button+ V1 base with a V1 display and two bars: boot from `app1`, `wss://` through a TLS
proxy, six pages, screenshots, LEDs, switching to the vendor firmware and back, an update over
the network, and an update download stopped on purpose after 226 KB (the panel was back on the
server 36 s later). Album covers with real pictures at 80×80 pixels; not on the panel: other
sizes, a repeated fetch that succeeds (only with a simulated player). Not confirmed by eye yet: dimming at night, the LED effects. Not tested: V2 boards, a third bar (on a V1 not safe with full pages, see the main README), Ethernet.
