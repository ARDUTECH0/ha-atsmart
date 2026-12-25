"""Fan platform for ATSmart."""

from __future__ import annotations

from typing import Any

from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import ATSmartEntity, add_platform


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    registry = er.async_get(hass)

    def make(hub, entry, ep) -> ATSmartFan:
        # Up to 1.4.2 a fan was a light. A channel is one or the other.
        old = f"{ep['serial']}:dim{ep['chan_index']}"
        if old not in hub.endpoints and (
            entity_id := registry.async_get_entity_id("light", DOMAIN, old)
        ):
            registry.async_remove(entity_id)
        return ATSmartFan(hub, entry, ep)

    add_platform(hass, entry, async_add_entities, ("fan",), make)


class ATSmartFan(ATSmartEntity, FanEntity):
    """A speed from 0 to 100, where 0 is off."""

    _attr_supported_features = FanEntityFeature.SET_SPEED
    # Named by newer versions of Home Assistant; older ones assume them.
    for _name in ("TURN_ON", "TURN_OFF"):
        _attr_supported_features |= getattr(FanEntityFeature, _name, 0)
    del _name
    _last = 100

    @property
    def percentage(self) -> int:
        return self._ep.get("speed") or 0

    @property
    def is_on(self) -> bool:
        return self.percentage > 0

    def _keep_level(self) -> None:
        self._last = self.percentage or self._last

    async def async_set_percentage(self, percentage: int) -> None:
        self._hub.optimistic(self._id, speed=percentage)
        await self._send({"fan": {str(self._ep["chan_index"]): percentage}})

    async def async_turn_on(
        self, percentage: int | None = None, preset_mode: str | None = None, **kwargs: Any
    ) -> None:
        if percentage is None:
            percentage = self.percentage or self._last
        await self.async_set_percentage(percentage)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.async_set_percentage(0)
