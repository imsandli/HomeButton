"""Firmware updates from the GitHub releases of the firmware's repository.

Home Assistant asks GitHub for the latest release, and on "Install" downloads the image and its
checksum itself and offers the image to the panel the same way the service `ota` does. The panel
never talks to GitHub: it needs no internet access, and the two TLS connections a GitHub download
takes would not fit a V1 board anyway.

Nothing installs by itself: an update restarts the panel for about a minute.

Only the request for the release list leaves the house (`firmware_repo: ""` switches it off).
"""
from __future__ import annotations

import asyncio
from datetime import timedelta
import hashlib
import logging

from aiohttp import ClientError, ClientTimeout

from homeassistant.components.update import UpdateDeviceClass, UpdateEntity, UpdateEntityFeature
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_track_time_interval

from . import DOMAIN, DOMAIN_CONF, SIGNAL_UPDATE, Panel

_LOGGER = logging.getLogger(__name__)
CHECK_EVERY = timedelta(hours=6)
# the old project name stays: installed versions look for it in a release
IMAGE = "homebutton.bin"  # the image for a V1 board in the dual-boot layout
CHECKSUMS = "SHA256SUMS"
BOARD = "v1"
MIN_RSSI = -75  # two downloads stalled at -78 dBm
MAX_IMAGE = 4 * 1024 * 1024
INSTALL_TIMEOUT = 300
API = "https://api.github.com/repos/{}/releases/latest"


class Release:
    """The latest release of the repository, shared by all panels."""

    def __init__(self, hass: HomeAssistant, repo: str) -> None:
        self.hass = hass
        self.repo = repo
        self.tag: str | None = None
        self.url: str | None = None
        self.notes: str | None = None
        self.assets: dict[str, str] = {}
        self.listeners: list = []

    async def async_check(self, _now=None) -> None:
        session = async_get_clientsession(self.hass)
        try:
            async with session.get(
                API.format(self.repo), headers={"Accept": "application/vnd.github+json"}, timeout=ClientTimeout(total=30)
            ) as response:
                if response.status != 200:
                    _LOGGER.warning("GitHub answered %s for the releases of %s", response.status, self.repo)
                    return
                data = await response.json()
        except (ClientError, TimeoutError, ValueError) as err:
            _LOGGER.warning("cannot read the releases of %s: %s", self.repo, err)
            return
        assets = {a.get("name"): a.get("browser_download_url") for a in data.get("assets") or [] if isinstance(a, dict)}
        if not isinstance(data.get("tag_name"), str) or not assets.get(IMAGE) or not assets.get(CHECKSUMS):
            _LOGGER.warning("the latest release of %s has no %s with %s", self.repo, IMAGE, CHECKSUMS)
            return
        self.tag, self.url, self.notes, self.assets = data["tag_name"], data.get("html_url"), data.get("body"), assets
        for listener in self.listeners:
            listener()

    async def async_download(self) -> bytes:
        """The image of the release, checked against the release's SHA256SUMS."""
        session = async_get_clientsession(self.hass)
        try:
            async with session.get(self.assets[CHECKSUMS], timeout=ClientTimeout(total=30)) as response:
                response.raise_for_status()
                sums = await response.text()
            async with session.get(self.assets[IMAGE], timeout=ClientTimeout(total=120)) as response:
                response.raise_for_status()
                if (response.content_length or 0) > MAX_IMAGE:
                    raise HomeAssistantError("the image is larger than a firmware slot")
                content = await response.read()
        except (ClientError, TimeoutError) as err:
            raise HomeAssistantError(f"download from GitHub failed: {err}") from err
        if len(content) > MAX_IMAGE:
            raise HomeAssistantError("the image is larger than a firmware slot")
        wanted = next((line.split()[0] for line in sums.splitlines() if line.split()[1:] == [IMAGE]), None)
        if wanted is None or hashlib.sha256(content).hexdigest() != wanted.lower():
            raise HomeAssistantError(f"{IMAGE} does not match the release's {CHECKSUMS}")
        return content


async def async_setup_platform(hass: HomeAssistant, config, async_add_entities, discovery_info=None) -> None:
    if discovery_info is None:
        return
    conf = hass.data[DOMAIN_CONF]
    release = Release(hass, conf["firmware_repo"])
    async_add_entities(PanelFirmware(panel, release, conf.get("ota_base_url")) for panel in hass.data[DOMAIN].values())
    async_track_time_interval(hass, release.async_check, CHECK_EVERY)
    hass.async_create_task(release.async_check())


class PanelFirmware(UpdateEntity):
    _attr_should_poll = False
    _attr_device_class = UpdateDeviceClass.FIRMWARE
    _attr_supported_features = UpdateEntityFeature.INSTALL | UpdateEntityFeature.PROGRESS | UpdateEntityFeature.RELEASE_NOTES

    def __init__(self, panel: Panel, release: Release, ota_base: str | None) -> None:
        self._panel = panel
        self._release = release
        self._ota_base = ota_base
        self._attr_name = f"Button+ {panel.name} firmware"
        self._attr_unique_id = f"buttonplus_panel_{panel.mac}_firmware"
        self.entity_id = f"update.buttonplus_{panel.name}_firmware"
        self._attr_title = f"HallKeys ({release.repo})"

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_UPDATE.format(self._panel.name), self._changed)
        )
        self._release.listeners.append(self._changed)
        self.async_on_remove(lambda: self._release.listeners.remove(self._changed))

    @callback
    def _changed(self) -> None:
        self.async_write_ha_state()

    @property
    def installed_version(self) -> str | None:
        version = self._panel.info.get("firmware_version")
        return str(version) if version else None

    @property
    def latest_version(self) -> str | None:
        # A panel whose board the releases are not built for is never offered one.
        if self._panel.info.get("board") not in (BOARD, None):
            return self.installed_version
        return self._release.tag or self.installed_version

    @property
    def release_url(self) -> str | None:
        return self._release.url

    def version_is_newer(self, latest_version: str, installed_version: str) -> bool:
        """An image reports its release tag, a local build `git describe` (tag-N-gHASH).

        So anything that does not start with the latest tag is older; a local build on top of
        the latest release is not offered that release.
        """
        return not installed_version.startswith(latest_version)

    async def async_update(self) -> None:
        """Ask GitHub now (action homeassistant.update_entity), without waiting for the next check."""
        await self._release.async_check()

    async def async_release_notes(self) -> str | None:
        return self._release.notes

    async def async_install(self, version: str | None, backup: bool, **kwargs) -> None:
        panel, release = self._panel, self._release
        await release.async_check()
        if release.tag is None:
            raise HomeAssistantError("no release known; GitHub could not be read")
        if version not in (None, release.tag):
            raise HomeAssistantError(f"only the latest release ({release.tag}) can be installed")
        if panel.ws is None or panel.ws.closed:
            raise HomeAssistantError(f"panel {panel.name} is not connected")
        if panel.info.get("board") != BOARD:
            raise HomeAssistantError(f"the releases are built for a {BOARD} board, this panel reports {panel.info.get('board')}")
        rssi = panel.info.get("rssi")
        if isinstance(rssi, (int, float)) and rssi < MIN_RSSI:
            raise HomeAssistantError(f"the panel's WiFi signal is too weak for an update ({rssi} dBm, at least {MIN_RSSI})")

        self._attr_in_progress = True
        self.async_write_ha_state()
        try:
            content = await release.async_download()
            before = panel.connected_since
            await panel.async_start_ota(self._ota_base, content)
            _LOGGER.info("%s: installing %s (%d bytes)", panel.name, release.tag, len(content))
            # Done when the panel has come back: after a restart into the new image, or with
            # the reason the update failed.
            async with asyncio.timeout(INSTALL_TIMEOUT):
                while not (panel.ws is not None and panel.connected_since not in (None, before)):
                    await asyncio.sleep(2)
        except TimeoutError as err:
            raise HomeAssistantError("the panel did not come back within 5 minutes") from err
        finally:
            self._attr_in_progress = False
            self.async_write_ha_state()
        if panel.info.get("ota_error"):
            raise HomeAssistantError(f"the update failed on the panel: {panel.info['ota_error']}")
        if self.version_is_newer(release.tag, self.installed_version or ""):
            raise HomeAssistantError(f"the panel came back with {self.installed_version}, not {release.tag}")
