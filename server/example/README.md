# Example panel: six pages you can use

A complete setup for Home Assistant: layout, sensors and automations. You enter your own entities
in one file; the rest reads them from there.

![Home, weather, waste, power, music and leaving page](../../docs/screenshots/example-pages.png)

The pictures show an invented house. They are drawn by the firmware's own UI code from exactly
these files, see [Tested how](#tested-how).

## Install

First install the integration and connect the panel ([../README.md](../README.md)). Then:

1. Copy three files into the Home Assistant config folder:

   | File | To |
   |---|---|
   | `panel.jinja` | `custom_templates/panel.jinja` |
   | `package.yaml` | `packages/panel.yaml` |
   | `layout.yaml` | `buttonplus/panel.yaml` |

2. Enter your entities in the first part of `custom_templates/panel.jinja`.
3. In `configuration.yaml`, load packages (if you don't yet) and name the layout:

   ```yaml
   homeassistant:
     packages: !include_dir_named packages

   buttonplus_panel:
     panels:
       - name: hall
         mac: aabbccddeeff          # your panel's MAC, without colons
         layout: buttonplus/panel.yaml
   ```

4. If your panel is not called `hall`, replace `hall` in `packages/panel.yaml` and
   `sensor.buttonplus_hall` at the end of `buttonplus/panel.yaml`.
5. Restart Home Assistant.

An entity you don't have is not an error: its value is then a dash. To leave out a whole page,
delete it from the layout.

After later edits: `homeassistant.reload_custom_templates` for `panel.jinja`,
`buttonplus_panel.reload` for the layout, `template.reload` and `automation.reload` for the package.

## The pages

### Weather: the keys choose the view

![Rain, wind, UV index and temperature](../../docs/screenshots/example-weather.png)

Each key stands for one view of the middle part and has a blue background while its view is
shown. The same key again returns to the rain forecast, and so does paging.

How it works: `input_select.panel_view` holds the view. The automation "choose a view" sets it from
the key event, and the sensor calculates all views with the same fields, so the layout only picks
one. The firmware knows nothing about views; the waste and power pages work the same way with the
same helper.

Needs a weather entity with hourly and daily forecasts, for example Met.no.

### Waste: next dates and five weeks

![Overview, the next dates of one type, and five weeks](../../docs/screenshots/example-bins.png)

- The overview shows the next collection of each type, in orange when it is due today or tomorrow.
- A short press on a key lists the next five dates of that type. A second press shows five weeks
  with all types; the icons then take the colours of the squares. A third press goes back.
- A long press says that the bins are outside. The reminder on the home page, the orange icon and
  the orange LED go away until the next collection.

Needs a calendar with the collections, for example a Local Calendar or an imported ICS file. `match`
in `BINS` is a text that occurs in the titles. Change names, texts and colours as you like, but keep
the four short names (`residual`, `cardboard`, `green`, `paper`): layout and package use them.

### Power: what uses it now, and when

![Consumers now, and the use of the last 24 hours](../../docs/screenshots/example-power.png)

- "Now" lists the largest consumers with their share of the total. What no sensor explains is
  "Everything else". The list is calculated every 10 seconds, and only while the page is open.
- "24 hours" draws the energy used per hour from Home Assistant's long-term statistics.

Needs a power sensor for the house in W, an energy meter in kWh with statistics (one that the
energy dashboard accepts), and power sensors of single devices.

### Music, with the album cover

![Music page with cover, title and volume](../../docs/screenshots/example-music.png)

Play and pause, next title (long press: previous) and volume, for any `media_player`. Home
Assistant fetches the cover, shrinks it and sends it only while the page is open. The panel never
gets the picture's address, because it contains an access token. Without a cover it shows a note.

Up to firmware `v0.3.0-imsandli.4` the first and last six rows of a cover stay dark.

### Leaving: is everything off?

![Five things open, and all set](../../docs/screenshots/example-leaving.png)

Lists lamps, music and doors that are still on or open; running appliances are only mentioned.
"All off" switches lamps and music off and returns to the home page. The key "Leaving" on the home
page opens it, which the panel does by itself.

### On every page

- **LEDs.** The key's front LED is red while the garage is open or the front door is not locked,
  and pulses after ten minutes. A back LED is orange while bins are due, another blinks red while
  the first door in `DOORS` is open. The panel runs blinking and pulsing itself.
- **Night.** From 22 to 6 the panel dims 90 s after the last key press, by its own clock.
- **Back to the start.** After 60 s without a key press the home page returns.
- **The door key only locks.** Anyone in front of the panel can press a key, so think before you
  add one that unlocks. The garage key does open the garage: remove it if the panel hangs outside.

## Build your own page

- Every key press fires the event `buttonplus_panel_button` with `panel`, `page`, `slot` and
  `gesture`. The automation "keys" shows the pattern: one line per key.
- Put calculations into a template sensor and let the layout read its attributes. Then a value is
  calculated once, not in every text.
- Keep an eye on memory: the fullest page here (weather) uses 25 KB of the 37 KB drawing memory on
  a V1 panel with two bars. `tools/simulate.py` prints the figures for your layout.
- More page ideas with fixed values (power prices, heating, solar) are in [../demo/](../demo/).

## Tested how

`tools/render_example.py` starts a throwaway Home Assistant without network, with these files and
an invented house (`tools/example_house/`). It presses the keys, checks what the automations did
(views, reminder, music, lock, garage, lamps, LED) and draws the pictures on this page. A second
run without any of the entities checks that no template fails.

Last run with Home Assistant 2026.12.4. The example is made from a setup that runs on a real V1
panel with two bars; the example files themselves have only run in the simulator.
