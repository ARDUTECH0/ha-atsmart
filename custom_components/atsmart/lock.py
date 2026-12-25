"""Lock platform for ATSmart."""

from __future__ import annotations

import time

from homeassistant.components.lock import LockEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_call_later

from .entity import ATSmartEntity, add_platform

# How long an order may wait for the lock's own word.
WAIT_S = 10


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    add_platform(hass, entry, async_add_entities, ("lock",), ATSmartLock)


class ATSmartLock(ATSmartEntity, LockEntity):
    """Shown locked or unlocked only when the lock itself says so."""

    _want: bool | None = None
    _until = 0.0

    @property
    def is_locked(self) -> bool:
        return bool(self._ep.get("locked"))

    def _waiting_for(self, locked: bool) -> bool:
        return (
            self._want is locked
            and self.is_locked is not locked
            and time.monotonic() < self._until
        )

    @property
    def is_locking(self) -> bool:
        return self._waiting_for(True)

    @property
    def is_unlocking(self) -> bool:
        return self._waiting_for(False)

    async def _order(self, locked: bool) -> None:
        self._want, self._until = locked, time.monotonic() + WAIT_S
        self.async_write_ha_state()
        self.async_on_remove(
            async_call_later(self.hass, WAIT_S + 1, lambda _: self.schedule_update_ha_state())
        )
        await self._send({"lock": locked})

    async def async_lock(self, **kwargs) -> None:
        await self._order(True)

    async def async_unlock(self, **kwargs) -> None:
        await self._order(False)
