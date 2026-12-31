<img src="docs/logo.svg" width="96" alt="">

# HallKeys: firmware for Button+ V1

**Your home. One press away.**

Open-source firmware for [Button+™](https://button.plus) **V1** panels, with native Home Assistant
integration. The layout is a YAML file with templates; there is no MQTT and no extra server.

> **Only for the Button+ V1** (ESP32-S3 without PSRAM). Do not flash it onto a V2.
> HallKeys is an independent project and not connected with the maker of Button+.

HallKeys is a fork of [balk77/HomeButton](https://github.com/balk77/HomeButton) and was called
HomeButton until `v0.3.0-imsandli.4`. It adds what a V1 needs to run many pages reliably, and a small
Home Assistant integration takes the place of HomeButton Studio.

The vendor firmware stays on the panel. This firmware is installed next to it, and one service
call switches back.

**[Install it](#install)** · [Ready-made pages](server/example/README.md) ·
[Write a layout](server/README.md#layout-file) · [Troubleshooting](server/TROUBLESHOOTING.md) ·
[All documentation](#documentation) · [Changelog](CHANGELOG.md) ·
[Releases](https://github.com/imsandli/HallKeys/releases)

![Six pages: home, weather, waste, power, music, leaving](docs/screenshots/example-pages.png)

**These six pages are ready to use:** [server/example/](server/example/) has the layout, the
sensors and the automations, and you enter your own entities in one file. The pictures show an
invented house, drawn by the firmware's own UI code in the simulator. Each one shows the large
display and the four key displays of a panel with two bars.

## What you can do with it

**A key can choose what the large display shows.** On the weather page each key stands for one
view; the key whose view is up has a blue background. One helper in Home Assistant holds the
view, the firmware needs no change for it.

![Weather page with rain, wind, UV index and temperature](docs/screenshots/example-weather.png)

**Waste collection.** An overview with a reminder, the next dates of one type, and five weeks at a
glance. A long press says that the bins are outside.

![Waste page: overview, dates of one type, five weeks](docs/screenshots/example-bins.png)

| Power: consumers now, use per hour | Leaving: what is still on or open |
|---|---|
| ![Power page with both views](docs/screenshots/example-power.png) | ![Leaving page before and after](docs/screenshots/example-leaving.png) |

| Music with the album cover | Power prices | Solar | Without the server |
|---|---|---|---|
| ![Music page with an album cover](docs/screenshots/example-music.png) | ![Power price page](docs/screenshots/power.png) | ![Solar page](docs/screenshots/solar.png) | ![Home page with the keys marked offline](docs/screenshots/offline.png) |

The price and solar pages are from [server/demo/](server/demo/), a layout with fixed values to
copy ideas from. Without the server a key switches nothing in the house, so after 20 s the key
displays say so and the dot at the bottom right turns red; paging still works.

Captions and resting icons take the colour of their page (gold, blue for weather, violet for
power), values are white, and a state has the same colour everywhere: green in order, orange
needs attention, red a problem. A key shows the state of what it switches, not a command.

**Other panel sizes.** The firmware finds its bars at start, so the same layout file serves a
panel with no bar, one, two or three; entries for a bar that is not there are ignored. Drawn by
the simulator (`tools/simulate.py --bars=N`); only two bars have run on real hardware.

| No bar | One bar | Three bars |
|---|---|---|
| ![Weather page without a bar](docs/screenshots/bars-0.png) | ![Weather page with one bar](docs/screenshots/bars-1.png) | ![Weather page with three bars](docs/screenshots/bars-3.png) |

> **Three bars on a V1 are not safe with full pages.** Every bar costs memory whatever its keys
> show. With three bars the drawing pool is full (1.6 KB left on the fullest demo page); with a
> larger pool the free heap falls to the watchdog's restart limit during a layout reload. Use
> light pages and the larger pool, or a V2 board. Figures and how they were measured:
> [Memory on a V1 board](#memory-on-a-v1-board).

## Install

You need a Button+ **V1**, a USB cable to the panel for the first installation, Home Assistant, and
a computer with Python. Later updates go over the network. **Not for a V2 board:** the released
image is for V1 only.

The order matters: Home Assistant creates the token that the panel gets in the last step.

**1. Get the tools and the files.** Clone or download this repository, download the files of the
[latest release](https://github.com/imsandli/HallKeys/releases/latest), and install the flash tool:

```bash
pip install esptool
```

**2. Back up the panel and check it.** Keep the backup: it is the way back if something goes wrong.

```bash
esptool --chip esp32s3 read-mac                            # note the MAC for step 4
esptool --chip esp32s3 read-flash 0 0x1000000 backup.bin   # the whole flash, takes a while
python3 tools/check_vendor_slot.py backup.bin              # run in this repository
```

Go on only if the last command says `app0`. Otherwise, or if your vendor firmware is not 3.1.7, read
[Prebuilt firmware](server/README.md#prebuilt-firmware-v1-dual-boot) first: the partition table
has to match your panel.

**3. Flash the three files** from the release:

```bash
esptool --chip esp32s3 write-flash 0x8000 partition-table.bin 0xa000 otadata-app1.bin 0x210000 homebutton.bin
```

> Use exactly these addresses. The command that `idf.py` prints after a build of your own writes
> to 0x10000 and overwrites the vendor firmware.

**4. Set up Home Assistant.** Copy `server/buttonplus_panel/` to
`<config>/custom_components/buttonplus_panel/`, and `server/example-layout.yaml` to
`<config>/buttonplus/panel.yaml`. Add this to `configuration.yaml` and restart Home Assistant:

```yaml
buttonplus_panel:
  panels:
    - name: hall
      mac: aabbccddeeff            # the panel's MAC, without colons
      layout: buttonplus/panel.yaml
```

**5. Connect the panel.** Home Assistant has now written a token for the panel to
`<config>/.storage/buttonplus_panel`. Open the panel's USB port (the name differs per computer) ...

```bash
python3 -m serial.tools.miniterm /dev/ttyACM0 115200       # comes with esptool
```

... and paste this as one line, with your values, then press Enter:

```json
{"cmd": "provision", "ssid": "…", "pass": "…", "name": "hall", "ws_url": "ws://<home-assistant>:8123/api/buttonplus_panel/ws", "ws_token": "…"}
```

The panel answers `"status":"ok"`, restarts and shows the layout. `sensor.buttonplus_hall` is then
`connected`. If Home Assistant is behind a TLS proxy, use `wss://` and its host name.

**6. Make it yours.** Take the [six ready-made pages](server/example/README.md) or
[write your own layout](server/README.md#layout-file).

**Back to the vendor firmware:** call the service `buttonplus_panel.boot_original`, or hold the
CONFIG button for 10 s. Returning to this firmware needs USB; see
[Dual boot](server/README.md#dual-boot-next-to-the-vendor-firmware-v1-16-mb-flash).
To put the panel back exactly as it was, write the backup:
`esptool --chip esp32s3 write-flash 0 backup.bin`.

## Documentation

| You want to | Read |
|---|---|
| use the ready-made pages | [server/example/README.md](server/example/README.md) |
| write or change a layout: templates, LEDs, brightness | [Layout file](server/README.md#layout-file) |
| look up a widget, its settings, or what a key can do | [Widgets and keys](server/WIDGETS.md) |
| set another time zone or other options | [Options](server/README.md#time-zone) |
| solve a problem | [Troubleshooting](server/TROUBLESHOOTING.md) |
| know the services, sensors and events in Home Assistant | [What Home Assistant gets](server/README.md#what-home-assistant-gets) |
| see a layout without the panel | [Simulator](server/README.md#looking-at-a-layout-without-the-panel) |
| update the firmware or the integration | [Updating](server/README.md#updating), [Firmware updates](server/README.md#firmware-updates-over-the-network) |
| see what has changed | [Changelog](CHANGELOG.md) |
| understand flashing and dual boot | [Prebuilt firmware](server/README.md#prebuilt-firmware-v1-dual-boot), [Dual boot](server/README.md#dual-boot-next-to-the-vendor-firmware-v1-16-mb-flash) |
| build the firmware yourself | [Building the firmware](#building-the-firmware) |
| know how much fits on a page | [Memory on a V1 board](#memory-on-a-v1-board) |
| look up pinouts, widget schema and messages | [Specification](docs/homebutton_studio_whitepaper.md) |

**Feedback is welcome**, also a short "it works on my panel":
[open an issue](https://github.com/imsandli/HallKeys/issues/new/choose). For problems there is a
form that asks for the right details; please leave out tokens and private data.

## What is different from upstream

| | Upstream HomeButton | HallKeys |
|---|---|---|
| Server | HomeButton Studio add-on, visual editor | Home Assistant integration `buttonplus_panel`, YAML layout |
| Home Assistant link | WebSocket + MQTT discovery | WebSocket only; key presses arrive as an event |
| Layout in memory | all pages | only the visible page; the others are kept in flash |
| Vendor firmware | replaced | kept, dual boot |
| Server address | `ws://` on the LAN | also `wss://` / `https://` with certificate check, for a TLS proxy |
| Supervision | none | watchdog, health report every minute, screenshots |
| Fonts | ASCII, ° and € | Latin-1, dashes, quotes, arrows, maths symbols |
| Brightness | set through MQTT lights | the panel dims by its own clock and brightens on a key press, also without the server |
| LEDs | per page, or through MQTT lights | from templates, with `blink` and `pulse` run by the panel |
| Without the server | the last values stay | the keys are marked "offline" |
| Album cover | from Studio | fetched, shrunk and sent by Home Assistant while the page is open |
| Failed update | — | the panel reconnects by itself, or restarts if a download stops moving |
| Updates | from Studio | an update entity in Home Assistant offers this repository's releases |

Also new: a key's display lights up briefly when the key goes down, a return to the first page
after a time without a key press, and a simulator that draws a layout with the firmware's own UI
code and reports the memory each page needs.

## Status

The V2 profile (`sdkconfig.defaults.v2`, upstream's: PSRAM, other pins, no dual boot) compiles
with this fork's changes (2026-12-30) and has never run on a board. A V2 display's eight own LEDs
are not reachable from the integration yet, which stops at LED 12.

Runs on one Button+ V1 base with a V1 display and two bars: six pages, `wss://` through a
proxy, screenshots, LEDs, switching to the vendor firmware and back, a firmware update over the
network, and recovery from an update download that stops halfway. Not tested: V2 boards, a
third bar, Ethernet.

HomeButton Studio, upstream's visual editor and Home Assistant add-on, is not part of this fork
(removed on 2026-12-30): it was never tried with this firmware, and its bundled images replace
the vendor firmware. For Studio, use [upstream](https://github.com/balk77/HomeButton).

Like upstream, this code was written with AI and tested by a human on the hardware above.

## Repository layout

```text
├── firmware/               ESP-IDF 5.3 + LVGL 9 firmware source
│   ├── main/               UI engine, networking, updates, watchdog (ob_health.c), fonts
│   ├── components/hw/      drivers: MCP23008, SPI displays, STS35, WS2812, serial provisioning
│   └── partitions_v1_dual.csv   partition table for dual boot on V1
├── server/
│   ├── buttonplus_panel/   the Home Assistant integration (copy of the one in use)
│   ├── example/            six ready-to-use pages: layout, sensors, automations
│   ├── example-layout.yaml a small layout to start from
│   ├── demo/               more page ideas (prices, heating, solar), with fixed values
│   ├── WIDGETS.md          all widgets, key displays and key actions
│   ├── TROUBLESHOOTING.md  problems and remedies
│   └── README.md           installation, layout file, services, dual boot, updates
├── sim/                    the firmware's UI code built for the host (simulator)
├── tools/
│   ├── simulate.py         render a layout export to PNG, with memory figures
│   ├── render_example.py   test server/example/ in a throwaway Home Assistant, draw its pictures
│   ├── example_house/      the invented house for that test
│   ├── render_widgets.py   draw the picture in server/WIDGETS.md from its examples
│   ├── fake_panel.py       plays a panel, to test the integration without hardware
│   ├── test_server_core.py tests of the layout and screenshot code
│   ├── test_server_panel.py    tests of what is sent to the panel, and in which order
│   ├── test_server_cover.py    tests of the album covers
│   ├── test_server_timezone.py tests of the time zone rules
│   ├── check_vendor_slot.py    tells from a backup which slot the vendor firmware runs from
│   ├── export_layout.py    prepare a layout with fixed values for the simulator
│   ├── make_flash_package.py   collect the three files for the first flash
│   └── sync_server.sh      refresh server/buttonplus_panel from a Home Assistant installation
├── docs/                   specification (upstream's, adapted to this fork), screenshots
└── .github/workflows/      builds the firmware for a release
```

## Building the firmware

With Docker, no local ESP-IDF needed:

```bash
docker run --rm -u $(id -u):$(id -g) -e HOME=/tmp -v "$PWD":/project -w /project/firmware \
  espressif/idf:v5.3.2 idf.py -B build_v1 -D SDKCONFIG=build_v1/sdkconfig \
  -D "SDKCONFIG_DEFAULTS=sdkconfig.defaults;sdkconfig.defaults.v1" set-target esp32s3 build

tools/make_flash_package.py out/      # partition table, boot selector, image
```

Releases are built the same way by `.github/workflows/release-firmware.yaml` when a tag like
`v0.3.0-imsandli.1` is pushed.

`sdkconfig.defaults.v1` selects the dual-boot layout (`CONFIG_OB_KEEP_VENDOR_APP`). The V2
profile (`sdkconfig.defaults.v2`) is upstream's and replaces the vendor firmware.

> **Warning, from upstream:** never flash a V1 binary onto a V2 board. GPIO37 is used by the
> Octal PSRAM bus on V2 hardware.

For pinouts, the binary icon format and the widget schema, see upstream's specification, adapted to this fork:
[docs/homebutton_studio_whitepaper.md](docs/homebutton_studio_whitepaper.md). The messages this
fork adds (`device.health`, `ui.page_data`, `ui.page_active`, `ui.leds`, `ui.brightness`,
screenshot chunks, `device.boot_original`) are described in the headers under `firmware/main/include/`.

## Memory on a V1 board

**In short:** no bar, one bar and two bars are fine. Three bars need a larger drawing pool and
light pages, and are not safe with pages as full as the weather page of the demo layout.

A V1 has about 120–140 KB of free internal RAM after start and no PSRAM. With the split layout the
panel holds a 3 KB skeleton plus the visible page (21–38 KB in our layout); with a TLS connection
open, about 65 KB stay free. The lowest point is a firmware download (27 KB free), then a
layout reload (39 KB). The number of pages no longer matters; the size of the largest page
does. `tools/simulate.py` shows the figures per page before anything is flashed.

Every bar costs about 5.6 KB of LVGL's own pool (40 KB on V1, `CONFIG_LV_MEM_SIZE`) and 4.6 KB
of the general heap, whatever its keys show. Simulator, demo layout, fullest page:

| Bars | Pool used | Largest free block in the pool |
|---|---|---|
| 0 | 17.4 KB | 19.9 KB |
| 1 | 23.0 KB | 13.8 KB |
| 2 | 28.7 KB | 7.7 KB |
| 3 | 34.4 KB | 1.6 KB |

Three bars draw correctly in the simulator, but with no room left in the pool: a page with a few
more widgets would fail to draw. Raising `CONFIG_LV_MEM_SIZE` to 48 KB gives three bars the room
two bars have now (largest free block 9.8 KB on the same page). The price is the general heap,
measured on the two-bar panel with such a build (2026-12-30): 57 KB free on the first page in
place of 64 KB, and the lowest point during a layout reload on the heaviest page fell to 12.5 KB,
right at the 12 KB below which the watchdog restarts the panel after a minute. A third bar takes
another 4.6 KB of that heap. So three bars on a V1 want the larger pool *and* light pages; with
pages as full as the weather page here it is not safe. The default pool stays at 40 KB.

## License and credit

[MIT License](LICENSE), as upstream. The firmware, its UI engine and the hardware drivers are the
work of the HomeButton contributors; this fork adds the parts listed above.
