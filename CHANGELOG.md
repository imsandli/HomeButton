# Changelog

Changes in HallKeys, the firmware for Button+ V1 panels. The firmware files are on the
[Releases page](https://github.com/imsandli/HallKeys/releases). How to update:
[server/README.md](server/README.md#updating).

## v0.9.0 (not released yet)

**The project is now called HallKeys** (before: HomeButton, like the original project). Nothing has to be
changed in an installation: the integration is still `buttonplus_panel`, the image `homebutton.bin`.
From here on HallKeys has version numbers of its own, without `-imsandli`; the integration has the same number.

**Changed: MQTT is gone.** The firmware no longer speaks MQTT, and nothing in this fork needed it.
Key presses, LEDs and brightness go through the integration. If you used the MQTT entities of the
original HomeButton, move those automations to the event `buttonplus_panel_button` first.

**New**

- Album covers in the `media_player` widget: Home Assistant fetches, shrinks and sends them.
- Six [ready-made pages](server/example/README.md) with sensors and automations.
- `tools/check_vendor_slot.py` tells from the backup whether the first flash is safe.
- The panel takes the time zone from Home Assistant; `tz_posix` is needed only for another one.
- The panel remembers its time zone, so the clock is right after a restart without the server.
- Documentation: installation step by step, [widgets and keys](server/WIDGETS.md),
  [troubleshooting](server/TROUBLESHOOTING.md).

**Fixed**

- The keys are now marked "offline" when the server is gone.
- LEDs that a page sets keep their colour after the panel reconnects.
- With `wake_consumes_press`, key presses are no longer lost when the panel is already bright.
- The status screen says that holding CONFIG for 10 s starts the original firmware, not "reset".
- The first and last six rows of an album cover are drawn.
- Old pages are deleted only after the new layout is stored, so a power cut does no harm.
- Integration: a change during a layout send is no longer lost or overwritten by an older value, and
  some layouts no longer break off the connection.

## v0.3.0-imsandli.1 to .4 (2026-12-29 and 2026-12-30)

See the notes of each [release](https://github.com/imsandli/HallKeys/releases).
