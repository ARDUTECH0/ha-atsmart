"""Button platform for ATSmart.

Two different kinds of button live here:
  - ATSmartButton: one per learned IR/RF key (IR/RF hub boards, e.g.
    atgenx_halo). Pressing one replays that key exactly once.
  - ATSmartDashboardButton: one per account, always present. Pressing it
    (re)generates the KUSH SMART dashboard YAML — see dashboard.py for why
    that's a generated file rather than something created live.
"""

from __future__ import annotations

import logging

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, MANUFACTURER
from .entity import ATSmartEntity, add_platform
from .hub import ATSmartHub

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([ATSmartDashboardButton(hass.data[DOMAIN][entry.entry_id], entry)])
    add_platform(hass, entry, async_add_entities, ("button",), ATSmartButton)


class ATSmartButton(ATSmartEntity, ButtonEntity):
    async def async_press(self) -> None:
        await self._send({"send": self._ep["send_name"]})


class ATSmartDashboardButton(ButtonEntity):
    """Generate/refresh the KUSH SMART dashboard file, on demand."""

    _attr_has_entity_name = True
    _attr_name = "Create dashboard"
    _attr_icon = "mdi:view-dashboard-outline"
    _attr_should_poll = False

    def __init__(self, hub: ATSmartHub, entry: ConfigEntry) -> None:
        self._hub = hub
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_create_dashboard"

    @property
    def device_info(self) -> DeviceInfo:
        # Its own "service" device, not any one unit — this button covers the
        # whole account.
        return DeviceInfo(
            identifiers={(DOMAIN, self._entry.entry_id)},
            name="KUSH SMART",
            manufacturer=MANUFACTURER,
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_press(self) -> None:
        from .dashboard import async_write_dashboard_file  # local: keeps yaml off the hot import path

        try:
            path = await async_write_dashboard_file(self.hass, self._hub)
        except OSError as err:
            _LOGGER.error("Could not write the KUSH SMART dashboard file: %s", err)
            await self.hass.services.async_call(
                "persistent_notification", "create",
                {
                    "title": "KUSH SMART Dashboard",
                    "notification_id": f"{DOMAIN}_dashboard_ready",
                    "message": f"Couldn't write the dashboard file: {err}",
                },
            )
            return

        await self.hass.services.async_call(
            "persistent_notification", "create",
            {
                "title": "KUSH SMART Dashboard",
                "notification_id": f"{DOMAIN}_dashboard_ready",
                "message": (
                    f"Dashboard file ready:\n\n`{path}`\n\n"
                    "One-time step to use it — add this to `configuration.yaml` "
                    "(Settings -> Add-ons -> File editor, or however you "
                    "normally reach it), then **restart Home Assistant**:\n\n"
                    "```yaml\n"
                    "lovelace:\n"
                    "  dashboards:\n"
                    "    kush-smart:\n"
                    "      mode: yaml\n"
                    "      title: KUSH SMART\n"
                    "      icon: mdi:home-automation\n"
                    "      show_in_sidebar: true\n"
                    "      filename: custom_components/atsmart/dashboards/kush_smart.yaml\n"
                    "```\n\n"
                    "\"KUSH SMART\" then shows up in the sidebar on its own, "
                    "and reads this file live — no copy/paste, and no need to "
                    "repeat this step. Devices you add later are put in it on "
                    "their own."
                ),
            },
        )
