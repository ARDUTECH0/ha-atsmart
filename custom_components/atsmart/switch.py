"""Switch platform for ATSmart (relays)."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import ATSmartEntity, add_platform


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    add_platform(hass, entry, async_add_entities, ("switch",), ATSmartSwitch)


class ATSmartSwitch(ATSmartEntity, SwitchEntity):
    @property
    def is_on(self) -> bool:
        return bool(self._ep.get("on"))

    async def _set(self, on: bool) -> None:
        self._hub.optimistic(self._id, on=on)
        await self._send({"relays": {str(self._ep["relay_index"]): on}})

    async def async_turn_on(self, **kwargs) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs) -> None:
        await self._set(False)
