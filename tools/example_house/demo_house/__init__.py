"""An invented house: every entity the example panel (server/example/) reads, with made-up values.

Then it plays someone at the panel: fires the panel's key events, lets the example's automations
answer, checks the result and exports the layout after each step for the simulator. Used by
tools/render_example.py in a throwaway Home Assistant; not meant for a real one.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import io
import math
from pathlib import Path
import shutil
import traceback

from homeassistant.components import calendar, cover, light, lock, media_player, weather
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import async_import_statistics
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.util import dt as dt_util

PAGES = ("home", "weather", "bins", "power", "music", "leaving")


class Lamp(light.LightEntity):
    _attr_should_poll = False
    _attr_color_mode = light.ColorMode.ONOFF
    _attr_supported_color_modes = {light.ColorMode.ONOFF}

    def __init__(self, name, on):
        self.entity_id, self._attr_name, self._attr_is_on = f"light.{name.lower()}", name, on

    async def async_turn_on(self, **kwargs):
        self._attr_is_on = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs):
        self._attr_is_on = False
        self.async_write_ha_state()


class Garage(cover.CoverEntity):
    _attr_should_poll = False
    _attr_name, _attr_is_closed = "Garage", True
    entity_id = "cover.garage"

    async def async_open_cover(self, **kwargs):
        self._attr_is_closed = False
        self.async_write_ha_state()

    async def async_close_cover(self, **kwargs):
        self._attr_is_closed = True
        self.async_write_ha_state()


class Door(lock.LockEntity):
    _attr_should_poll = False
    _attr_name, _attr_is_locked = "Front door", False
    entity_id = "lock.front_door"

    async def async_lock(self, **kwargs):
        self._attr_is_locked = True
        self.async_write_ha_state()


class Player(media_player.MediaPlayerEntity):
    _attr_should_poll = False
    _attr_name, _attr_state, _attr_volume_level = "Living room", media_player.MediaPlayerState.PLAYING, 0.35
    _attr_supported_features = (
        media_player.MediaPlayerEntityFeature.PLAY | media_player.MediaPlayerEntityFeature.PAUSE
        | media_player.MediaPlayerEntityFeature.VOLUME_SET | media_player.MediaPlayerEntityFeature.NEXT_TRACK
        | media_player.MediaPlayerEntityFeature.PREVIOUS_TRACK
    )
    _attr_media_title, _attr_media_artist, _attr_media_album_name = "Evening Light", "The Example Band", "Songs for a Wall Panel"
    _attr_media_content_type = media_player.MediaType.MUSIC
    _attr_media_image_hash = "invented"
    entity_id = "media_player.living_room"

    async def async_get_media_image(self):
        return await self.hass.async_add_executor_job(_album_cover), "image/png"

    async def async_media_play(self):
        self._attr_state = media_player.MediaPlayerState.PLAYING
        self.async_write_ha_state()

    async def async_media_pause(self):
        self._attr_state = media_player.MediaPlayerState.PAUSED
        self.async_write_ha_state()

    async def async_media_next_track(self):
        self._attr_media_title = "Second Song"
        self.async_write_ha_state()

    async def async_set_volume_level(self, volume):
        self._attr_volume_level = volume
        self.async_write_ha_state()


def _album_cover() -> bytes:
    """A drawn landscape, so that no real album is shown."""
    from PIL import Image, ImageDraw

    size = 480
    picture = Image.new("RGB", (size, size))
    draw = ImageDraw.Draw(picture)
    for y in range(size):
        t = y / size
        draw.line([(0, y), (size, y)], fill=(int(250 - 120 * t), int(120 - 50 * t), int(90 + 110 * t)))
    draw.ellipse((160, 110, 330, 280), fill=(255, 221, 140))
    draw.polygon([(0, 480), (0, 420), (150, 250), (300, 420), (380, 330), (480, 450), (480, 480)], fill=(38, 22, 56))
    out = io.BytesIO()
    picture.save(out, "PNG")
    return out.getvalue()


class Sky(weather.WeatherEntity):
    _attr_should_poll = False
    _attr_name, _attr_condition = "Home", "partlycloudy"
    _attr_native_temperature, _attr_native_temperature_unit = 7.0, "°C"
    _attr_native_pressure, _attr_native_pressure_unit, _attr_humidity = 1018, "hPa", 77
    _attr_native_wind_speed_unit, _attr_native_precipitation_unit = "km/h", "mm"
    _attr_supported_features = weather.WeatherEntityFeature.FORECAST_HOURLY | weather.WeatherEntityFeature.FORECAST_DAILY
    entity_id = "weather.home"

    async def async_forecast_hourly(self):
        start = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
        rain = [0, 0, 0.2, 0.9, 2.4, 1.6, 0.7, 0.2, 0, 0, 0.4, 1.1]
        wind = [12, 14, 16, 22, 28, 31, 29, 24, 19, 15, 12, 11]
        uv = [2.2, 2.8, 3.4, 4.1, 3.6, 2.9, 1.8, 0.9, 0.3, 0, 0, 0]
        return [
            {"datetime": (start + timedelta(hours=i)).isoformat(), "condition": "rainy" if rain[i % 12] else "cloudy",
             "native_temperature": round(7 + 4 * math.sin(i / 3.5), 1), "native_precipitation": rain[i % 12],
             "native_wind_speed": wind[i % 12], "wind_bearing": 270 + 5 * (i % 12), "uv_index": uv[i % 12]}
            for i in range(24)
        ]

    async def async_forecast_daily(self):
        start = dt_util.utcnow().replace(hour=12, minute=0, second=0, microsecond=0)
        days = [("rainy", 3, 8, 6), ("cloudy", 3, 8, 0), ("rainy", 3, 7, 4), ("partlycloudy", 2, 6, 0), ("sunny", 1, 5, 0), ("sunny", 0, 5, 0)]
        return [
            {"datetime": (start + timedelta(days=i)).isoformat(), "condition": c, "native_templow": low, "native_temperature": high,
             "native_precipitation": mm} for i, (c, low, high, mm) in enumerate(days)
        ]


class Dates(calendar.CalendarEntity):
    _attr_should_poll = False

    def __init__(self, name, events):
        self.entity_id, self._attr_name, self._events = f"calendar.{name.lower()}", name, events

    @property
    def event(self):
        return None

    async def async_get_events(self, hass, start_date, end_date):
        return [e for e in self._events if e.end_datetime_local > start_date and e.start_datetime_local < end_date]


def _calendars() -> list[Dates]:
    today = dt_util.now().date()
    day = lambda n: today + timedelta(days=n)  # noqa: E731
    at = lambda n, h, m: datetime(day(n).year, day(n).month, day(n).day, h, m, tzinfo=dt_util.get_default_time_zone())  # noqa: E731
    waste = [calendar.CalendarEvent(start=day(n), end=day(n + 1), summary=f"{kind} waste") for kind, first, every in
             (("Residual", 5, 7), ("Cardboard", 12, 28), ("Green", 5, 14), ("Paper", 1, 28)) for n in range(first, 99, every)]
    family = [calendar.CalendarEvent(start=at(1, 14, 30), end=at(1, 15, 30), summary="Dentist"),
              calendar.CalendarEvent(start=day(3), end=day(4), summary="School trip")]
    return [Dates("Waste", waste), Dates("Family", family)]


def _states(hass) -> None:
    for entity_id, value, unit in (
        ("sensor.indoor_temperature", 21.4, "°C"), ("sensor.outdoor_temperature", 7.0, "°C"), ("sensor.house_power", 2310, "W"),
        ("sensor.heat_pump_power", 1240, "W"), ("sensor.oven_power", 0, "W"), ("sensor.washing_machine_power", 480, "W"),
        ("sensor.computer_power", 145, "W"), ("sensor.fridge_power", 62, "W"), ("sensor.tv_power", 88, "W"),
    ):
        hass.states.async_set(entity_id, str(value), {"unit_of_measurement": unit})
    for entity_id, on in (("side_door", False), ("bathroom_window", True), ("washing_machine_running", True)):
        hass.states.async_set(f"binary_sensor.{entity_id}", "on" if on else "off")
    hass.states.async_set("alarm_control_panel.home", "disarmed")


def _statistics(hass) -> None:
    now = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
    use = [0.4, 0.3, 0.3, 0.3, 0.3, 0.4, 0.9, 1.3, 0.8, 0.5, 0.5, 0.7, 1.6, 0.9, 0.5, 0.5, 0.6, 1.1, 1.9, 1.5, 1.0, 0.8, 0.6, 0.5]
    total, rows = 1000.0, []
    for i in range(26, 0, -1):
        hour = now - timedelta(hours=i)
        total += use[hour.hour]
        rows.append({"start": hour, "state": total, "sum": total})
    async_import_statistics(hass, {
        "mean_type": StatisticMeanType.NONE, "has_sum": True, "name": None, "source": "recorder", "statistic_id": "sensor.house_energy",
        "unit_class": "energy", "unit_of_measurement": "kWh"}, rows)


async def async_setup(hass, config) -> bool:
    if (config["demo_house"] or {}).get("empty"):
        _run(hass, _play_empty)
        return True
    _states(hass)
    _statistics(hass)
    for component, entities in (
        (light, [Lamp("Kitchen", True), Lamp("Hall", True), Lamp("Office", True), Lamp("Bedroom", False)]), (cover, [Garage()]),
        (lock, [Door()]), (media_player, [Player()]), (weather, [Sky()]), (calendar, _calendars()),
    ):
        await hass.data[component.DATA_COMPONENT].async_add_entities(entities)

    _run(hass, _play)
    return True


def _run(hass, script) -> None:
    async def play(event) -> None:
        try:
            await script(hass)
            result = "ok"
        except Exception:  # noqa: BLE001  reported by render_example.py
            result = traceback.format_exc()
        await hass.async_add_executor_job(Path(hass.config.path("result.txt")).write_text, result)
        await hass.async_stop()

    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, play)


async def _play_empty(hass) -> None:
    """None of the entities exists: no template may fail, a value is then a dash."""
    panel = hass.data["buttonplus_panel"]["hall"]
    assert panel.layout_error is None, panel.layout_error
    await asyncio.sleep(3)
    for page in PAGES:
        panel.info["page"] = page
        panel._notify()
        await asyncio.sleep(0.3)
        await hass.async_block_till_done()
    wrong = [text for text, value in panel._values.items() if value == "?"]
    assert not wrong, f"templates with an error: {wrong}"
    # the panel follows Home Assistant's time zone
    assert panel.tz == "UTC0", panel.tz
    await hass.config.async_update(time_zone="America/New_York")
    await asyncio.sleep(0.5)
    await hass.async_block_till_done()
    assert panel.tz == "EST5EDT,M3.2.0,M11.1.0", panel.tz
    answer = await hass.services.async_call("buttonplus_panel", "export", {"panel": "hall"}, blocking=True, return_response=True)
    assert not answer["missing_icons"], answer
    await hass.async_add_executor_job(shutil.copytree, answer["path"], hass.config.path("exports", "empty"))


async def _play(hass) -> None:
    panel = hass.data["buttonplus_panel"]["hall"]
    assert panel.layout_error is None, panel.layout_error
    view = lambda: hass.states.get("input_select.panel_view").state  # noqa: E731
    state = lambda entity_id: hass.states.get(entity_id).state  # noqa: E731

    async def settle(seconds=0.3):
        await asyncio.sleep(seconds)
        await hass.async_block_till_done()

    async def show(page):
        panel.info["page"] = page  # what the panel reports after paging
        panel._notify()
        await settle()

    async def press(page, slot, gesture="short"):
        hass.bus.async_fire("buttonplus_panel_button", {"panel": "hall", "slot": slot, "gesture": gesture, "page": page})
        await settle()

    async def export(name):
        await settle()
        answer = await hass.services.async_call("buttonplus_panel", "export", {"panel": "hall"}, blocking=True, return_response=True)
        assert not answer["missing_icons"], answer
        wrong = [t for t, v in panel._values.items() if v == "?"]
        assert not wrong, f"templates with an error: {wrong}"
        await hass.async_add_executor_job(shutil.copytree, answer["path"], hass.config.path("exports", name))

    await settle(3)
    hass.bus.async_fire("event_template_reloaded")  # calculate once more, now that all entities are there
    await settle(3)

    for page in PAGES:
        await show(page)
        await export(page)

    await show("weather")
    for slot, name in (("bar1_l", "wind"), ("bar2_l", "uv"), ("bar2_r", "temperature")):
        await press("weather", slot)
        assert view() == name, view()
        await export(f"weather-{name}")
    await press("weather", "bar2_r")
    assert view() == "default", "the same key again must go back"

    await press("weather", "bar1_l")
    await show("bins")
    assert view() == "default", "paging must reset the view"
    await press("bins", "bar1_l")
    assert view() == "residual", view()
    await export("bins-residual")
    await press("bins", "bar1_l")
    assert view() == "weeks", view()
    await export("bins-weeks")
    await press("bins", "bar1_l")
    assert view() == "default", view()
    assert state("sensor.panel_calendar") == "Paper", state("sensor.panel_calendar")
    await press("bins", "bar2_r", "long")
    assert state("sensor.panel_calendar") == "nothing due", state("sensor.panel_calendar")

    await show("power")
    await press("power", "bar1_r")
    assert view() == "usage", view()
    await export("power-usage")

    await show("music")
    await press("music", "bar2_r")
    assert hass.states.get("media_player.living_room").attributes["volume_level"] == 0.4
    await press("music", "bar1_r")
    assert hass.states.get("media_player.living_room").attributes["media_title"] == "Second Song"
    await press("music", "bar1_l")
    assert state("media_player.living_room") == "paused"

    await show("home")
    await press("home", "bar2_l")
    assert state("lock.front_door") == "locked"
    await press("home", "bar1_r")
    assert state("cover.garage") == "open"
    assert panel._lookup(panel.layout.leds[2]) == "#F44336", "the garage key's LED must be red"
    await press("home", "bar1_r")
    assert state("cover.garage") == "closed" and panel._lookup(panel.layout.leds[2]) == ""

    await show("leaving")
    await press("music", "bar1_l")  # play again
    assert state("sensor.panel_leaving") == "5", state("sensor.panel_leaving")
    await press("leaving", "bar2_l")
    await press("leaving", "bar1_l")
    hass.states.async_set("binary_sensor.bathroom_window", "off")
    await settle()
    assert state("sensor.panel_leaving") == "0", state("sensor.panel_leaving")
    await export("leaving-done")
