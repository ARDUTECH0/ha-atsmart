"""The ATSmart integration."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.device_registry import DeviceEntry
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import DOMAIN, PLATFORMS, SIGNAL_NEW_ENDPOINTS
from .hub import ATSmartHub

_LOGGER = logging.getLogger(__name__)

# Units report one after another at a start: write the dashboard once for all.
DASHBOARD_DELAY_S = 15


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up ATSmart from a config entry."""
    hub = ATSmartHub(hass, entry)
    await hub.async_start()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = hub
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _keep_dashboard(hass, entry, hub)
    return True


def _keep_dashboard(hass: HomeAssistant, entry: ConfigEntry, hub: ATSmartHub) -> None:
    async def _write() -> None:
        from .dashboard import async_write_dashboard_file

        if not hub.endpoints:
            return  # nothing heard yet: leave the last one
        try:
            await async_write_dashboard_file(hass, hub)
        except OSError as err:
            _LOGGER.warning("Could not write the KUSH SMART dashboard file: %s", err)

    later = Debouncer(
        hass, _LOGGER, cooldown=DASHBOARD_DELAY_S, immediate=False, function=_write
    )

    @callback
    def _soon(_new: list | None = None) -> None:
        later.async_schedule_call()

    _soon()
    entry.async_on_unload(later.async_shutdown)
    entry.async_on_unload(
        async_dispatcher_connect(hass, SIGNAL_NEW_ENDPOINTS.format(entry.entry_id), _soon)
    )


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        hub: ATSmartHub = hass.data[DOMAIN].pop(entry.entry_id)
        await hub.async_stop()
    return unloaded


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: ConfigEntry, device: DeviceEntry
) -> bool:
    """Let the user delete a device that is no longer there."""
    hub: ATSmartHub = hass.data[DOMAIN][entry.entry_id]
    for domain, key in device.identifiers:
        if domain == DOMAIN and (key == entry.entry_id or not hub.forget(*key.split(":", 1))):
            return False
    return True
