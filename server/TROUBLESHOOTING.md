# Troubleshooting

**Look here first**

- **On the panel:** a short press on the CONFIG button shows its network, MAC, firmware version and
  the server link for a few seconds. "Server: Connected" there means connected to Home Assistant
  (up to `v0.3.0-imsandli.4` it says "Studio").
- **In Home Assistant:** `sensor.buttonplus_<name>` with its attributes (signal, memory, last
  restart, `layout_error`), and the log. For more detail, add this and restart:

  ```yaml
  logger:
    logs:
      custom_components.buttonplus_panel: debug
  ```

> **CONFIG button:** short press = status. Held for 10 s it starts the vendor firmware
> (up to `v0.3.0-imsandli.4` the status screen wrongly calls that "reset"). Held for 3 s **while the
> panel starts**, it deletes WiFi, server address, token and layout; you then repeat step 5 of the
> [installation](../README.md#install).

## The panel does not connect

| What you see | Cause and remedy |
|---|---|
| No network address on the status screen | Wrong WiFi name or password, or a 5 GHz-only network: the panel knows only 2.4 GHz. Send the `provision` line again |
| Log: "panel from … refused (unknown MAC or token)" | `mac` in `configuration.yaml` is not the one on the status screen, or the token is another one. Compare with `<config>/.storage/buttonplus_panel` and send the `provision` line again |
| Network is there, nothing in the log | The panel does not reach the address in `ws_url`. It must end in `/api/buttonplus_panel/ws`. Check host name, port and firewall from the panel's network |
| Only with `wss://` | The certificate must be valid and issued by a public authority; a self-signed one is refused. The proxy must pass WebSockets |
| The sensor does not exist | The integration did not load: look for `buttonplus_panel` in the log |

## The layout

| What you see | Cause and remedy |
|---|---|
| Changes do not appear | Call `buttonplus_panel.reload`. With an error in the file the old layout stays; the reason is in the attribute `layout_error` |
| "a template works only on a widget or a bar" | The panel cannot change that value later, so a template is refused there |
| "… widgets including global, at most 48" | Too many widgets on this page |
| `?` in place of a value | The template failed. The log says which one and why |
| An icon is missing | Log: "icon … is not available". The name is wrong; `mdi:trash-can` is written `mdi_trash_can_48` |
| Bars missing in a graph | The template must return JSON (`\| to_json`), with values between `min` and `max` |
| Parts of a page are missing | The drawing memory is full. `tools/simulate.py` shows the figures, see [Memory](../README.md#memory-on-a-v1-board) |
| No album cover, only a note | Log: "no cover for …". The player offers no picture, or does not deliver it in time |

## Clock, brightness, keys

| What you see | Cause and remedy |
|---|---|
| The clock is wrong by hours, or it dims at the wrong time | Check the time zone in Home Assistant (Settings, System, General), see [Time zone](README.md#time-zone) |
| It never dims | Without `dim_from_h` and `dim_to_h` it dims all day after `idle_timeout_s`; with them only between those hours, and only once the panel has got the time from the server |
| Keys say "offline" | No link to the server for 20 s. Paging still works |
| A key does nothing | Listen to the event `buttonplus_panel_button` (Developer tools, Events) and press it. If the event comes, the automation is the problem: compare `panel`, `page`, `slot` and `gesture` |
| `double` never comes | The key needs a `double:` entry in the layout, see [Keys](WIDGETS.md#what-a-key-does-buttons) |

## The panel restarts

`watchdog_reason` says why the panel restarted itself:

| Value | Meaning |
|---|---|
| `no_network` | no network address for 5 minutes. After three restarts in a row it stops trying this |
| `no_server` | no link to Home Assistant for 30 minutes, for example during a long outage |
| `low_heap` | less than 12 KB of memory free for a minute: make the fullest page lighter |
| `ota_stalled`, `ota_too_long`, `ota_no_relink` | a firmware download got stuck. The old firmware keeps running |
| `requested` | the service `restart` |

If it is empty, look at `reset_reason`: `power_on` is a power cut, `software` a normal restart (after
an update, for example). `panic` or a watchdog is a fault in the firmware: please report it.

## A firmware update fails

The old firmware keeps running, and `ota_error` says where it stopped. Most often the signal is weak
(`rssi` below −75), or `ota_base_url` is an address the panel does not reach.

## Report a problem

[Open an issue](https://github.com/imsandli/HallKeys/issues/new/choose). The form asks for what is
needed. **Remove tokens, WiFi passwords and private data** from logs, layouts and screenshots first.
