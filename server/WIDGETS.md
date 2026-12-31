# Widgets and keys

Reference for the layout file. How the file is built, templates, LEDs and brightness:
[README.md](README.md#layout-file). Complete pages to copy from: [example/](example/README.md).

![The widgets described here, drawn by the simulator](../docs/screenshots/widgets.png)

`tools/render_widgets.py` draws the picture from the examples on this page.

## Every widget

| Key | Meaning |
|---|---|
| `id` | required, unique on its page, at most 31 characters |
| `type` | required, one of the types below |
| `align` | `top_left` (default), `top_mid`, `top_right`, `center`, `bottom_left`, `bottom_mid`, `bottom_right` |
| `x`, `y` | distance in pixels from that edge or corner, inward. With `top_mid`, `bottom_mid` and `center` an `x` may be negative (to the left) |

The large display is 320×240 pixels. Later widgets lie on top of earlier ones.

**Text.** Wherever a text is expected you can write the text alone or a mapping with its own style:
`{text: "12.4", size: 28, color: "#FFFFFF"}`. Fonts: `montserrat` in 14, 16, 18, 24 and 28
(default), `7segment` in 24 and 64. Characters: Latin letters with accents and umlauts, `°`,
`€`, dashes, quotes, arrows and common maths symbols. Line break: `\n` in double quotes.

**Colours** are `"#RRGGBB"`, in quotes.

**Icons** are named `mdi_<name>_<size>`: the name from Home Assistant with underscores in place of
hyphens, the size from 8 to 120 pixels, together at most 32 characters. `mdi:trash-can` in 48 pixels
is `mdi_trash_can_48`.

## Types

### `label`: a text

`text`, `size` (default 16), `font`, `color` (default gold).

```yaml
- {id: hello, type: label, align: top_left, x: 6, y: 4, size: 18, color: "#FFFFFF", text: "Label"}
```

### `clock`: time or date, by the panel's own clock

`fmt` as in [strftime](https://strftime.org) (default `%H:%M`), `size` (default 20), `font`, `color`.

```yaml
- {id: clock, type: clock, align: top_right, x: 6, y: 4, fmt: "%H:%M", font: 7segment, size: 24, color: "#FFC800"}
```

### `stat_block`: a value with caption and unit

`label`, `value`, `unit`, and `gap` between caption and value in pixels.

```yaml
- {id: outside, type: stat_block, align: top_left, x: 6, y: 36, label: Outside, value: "12.4", unit: "°C"}
```

### `icon_stat`: the same with an icon on the left

Also `icon` and `icon_color`.

```yaml
- {id: humidity, type: icon_stat, align: top_left, x: 110, y: 36, icon: mdi_water_percent_48, icon_color: "#64B5F6", label: Humidity, value: "48", unit: "%"}
```

### `icon`: an icon alone

`icon`, `icon_color`.

```yaml
- {id: sun, type: icon, align: top_right, x: 6, y: 40, icon: mdi_weather_sunny_48, icon_color: "#FFC800"}
```

### `divider`: a horizontal line

`w` (default 296), `color`.

```yaml
- {id: line, type: divider, align: top_mid, y: 94, w: 308, color: "#334155"}
```

### `bar_graph`: bars with two axis labels per side

| Key | Meaning |
|---|---|
| `bars` | list of `{v: value, c: "#RRGGBB"}`, or a template that returns it as JSON |
| `min`, `max` | value of an empty and of a full bar (default 0 and 1) |
| `h`, `bar_w`, `gap` | height of the graph (60), width of a bar (3), space between bars (1) |
| `min_bar_h` | height of the smallest bar (2) |
| `y_labels`, `x_labels` | `[bottom, top]` and `[left, right]` |
| `show_ticks` | `false` hides the tick marks |
| `size`, `color` | of the axis labels |

The width is `(bar_w + gap) × number of bars` plus the labels on the left; it is not cut to fit.

```yaml
- id: graph
  type: bar_graph
  align: top_left
  x: 6
  y: 102
  h: 60
  bar_w: 12
  gap: 3
  max: 10
  y_labels: ["0", "10"]
  x_labels: ["Mon", "Sun"]
  bars: [{v: 3, c: "#4CAF50"}, {v: 5, c: "#4CAF50"}, {v: 9, c: "#F44336"}, {v: 6, c: "#FF6D00"}, {v: 4, c: "#4CAF50"}, {v: 2, c: "#4CAF50"}, {v: 1, c: "#4CAF50"}]
```

### `arc_gauge`: a round gauge, 72 pixels wide

`value`, `min`, `max` (default 0 and 100, whole numbers), `color`. The value is written in the middle.

```yaml
- {id: battery, type: arc_gauge, align: top_left, x: 160, y: 104, value: "76", color: "#4CAF50", size: 18}
```

### `canvas`: draw it yourself

`w`, `h`, and `draw`: a list of commands, or a template that returns it as JSON. Positions count from
the top left corner of the canvas.

| Command | Keys |
|---|---|
| `fill_rect`, `rect` (outline) | `x`, `y`, `w`, `h`, `c` |
| `line` | `x`, `y`, `x2`, `y2`, `w` (thickness), `c` |
| `text` | `x`, `y`, `text`, `size`, `c` |

Every command is an object in the panel's drawing memory. Use few: one text with line breaks instead
of ten texts. A `fill_rect` in the background colour hides what lies below, which the
[example](example/layout.yaml) uses to switch between two views.

```yaml
- id: drawing
  type: canvas
  align: top_right
  x: 6
  y: 104
  w: 72
  h: 72
  draw:
    - {op: rect, x: 0, y: 0, w: 72, h: 72, c: "#A6A6A6"}
    - {op: fill_rect, x: 8, y: 40, w: 20, h: 24, c: "#64B5F6"}
    - {op: line, x: 8, y: 34, x2: 64, y2: 10, w: 2, c: "#FF6D00"}
    - {op: text, x: 32, y: 46, size: 14, c: "#FFFFFF", text: "Hi"}
```

### `media_player`: cover, title, artist and album

See [Layout file](README.md#layout-file) for the cover, and the music page of the
[example](example/README.md#music-with-the-album-cover).

| Key | Meaning |
|---|---|
| `w` | width of the whole widget |
| `cover`, `cover_size`, `show_cover` | picture address, size (32–160, default 120), `false` hides it |
| `state`, `show_state` | `playing`, `paused`, `idle`, `off` …; `false` hides the line |
| `title`, `artist`, `album` | texts; an empty line disappears |
| `artist_size`, `artist_color`, `album_size`, `album_color`, `state_color`, `icon_color` | style |

### `page_dots`, `page_name`, `status_dot`: usually in `global`

`page_dots` shows one dot per page (`active_color`), `page_name` the page's `name` (`size`, `font`,
`color`). `status_dot` is green while the panel is connected to Home Assistant and red otherwise.

```yaml
- {id: name, type: page_name, align: bottom_left, x: 6, y: 3, size: 14, color: "#A6A6A6"}
- {id: dots, type: page_dots, align: bottom_mid, y: 3}
- {id: link, type: status_dot, align: bottom_right, x: 4, y: 3}
```

## Key displays (`bars`)

Each bar has two keys with a small display (160×80): `bar1_l`, `bar1_r`, `bar2_l` … `bar3_r`.

| Key | Meaning |
|---|---|
| `icon`, `icon_color` | an icon on the left, 48 pixels fits |
| `sub`, `sub_size`, `sub_color` | the small line (default size 18, gold) |
| `label`, `label_size`, `label_color` | the large line (default size 24, white); next to an icon about 8 characters fit |
| `bg` | background colour |

A slot in `global.bars` appears on every page that does not define it. Write `bar1_l:` with nothing
after it to leave it empty on one page.

## What a key does (`buttons`)

**You usually need nothing here.** Every press is reported to Home Assistant as the event
`buttonplus_panel_button`, whether or not the key is in the layout. An automation decides what happens:

```yaml
triggers:
  - trigger: event
    event_type: buttonplus_panel_button
    event_data: {panel: hall, page: home, slot: bar1_l, gesture: short}
actions:
  - action: light.toggle
    target: {entity_id: light.hall}
```

Slots: `main_l` and `main_r` (the two keys of the large display), `bar1_l` … `bar3_r`.

| Gesture | When |
|---|---|
| `short` | pressed and released |
| `long` | held for half a second; reported while still held |
| `double` | pressed twice within a quarter of a second. Only for keys that have a `double:` entry in the layout, because their `short` then has to wait for a possible second press |

`buttons` is for what the panel does **by itself**, also without Home Assistant:

```yaml
buttons:
  main_l: {short: {local: page_prev}}
  main_r: {short: {local: page_next}}
  bar1_l: {long: {local: page_goto, target: leaving}}   # target: the id of a page
  bar1_r: {double: {}}                                  # nothing local, but report double presses
```

The event is still sent when a local action runs. An entry under a page replaces the one in `global`
for that key and gesture; `{short: {}}` on a page switches a global action off there.
`feedback_led: [2]` next to `local` flashes those LEDs on the press, `flash_color` sets the colour.
