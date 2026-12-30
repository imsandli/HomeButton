"""State of a panel: connected/disconnected, with reset reason, memory and layout revision."""
from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from . import DOMAIN, SIGNAL_UPDATE, Panel

ATTRIBUTES = (
    "firmware_version", "board", "bar_count", "reset_reason", "watchdog_reason", "watchdog_restarts",
    "uptime_s", "heap_free", "heap_min", "heap_largest", "rssi", "ip", "page", "temp_c", "chip_temp_c", "ota_error",
)


async def async_setup_platform(hass: HomeAssistant, config, async_add_entities, discovery_info=None) -> None:
    if discovery_info is None:
        return
    async_add_entities(PanelSensor(panel) for panel in hass.data[DOMAIN].values())


class PanelSensor(SensorEntity):
    _attr_should_poll = False
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["connected", "disconnected"]
    _attr_icon = "mdi:gesture-tap-button"

    def __init__(self, panel: Panel) -> None:
        self._panel = panel
        self._attr_name = f"Button+ {panel.name}"
        self._attr_unique_id = f"buttonplus_panel_{panel.mac}"
        self.entity_id = f"sensor.buttonplus_{panel.name}"

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_UPDATE.format(self._panel.name), self._changed)
        )

    @callback
    def _changed(self) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> str:
        return "connected" if self._panel.ws is not None else "disconnected"

    @property
    def extra_state_attributes(self) -> dict:
        panel = self._panel
        attrs = {key: panel.info[key] for key in ATTRIBUTES if key in panel.info}
        attrs["layout_rev"] = panel.layout.rev if panel.layout else None
        attrs["layout_error"] = panel.layout_error
        return attrs
