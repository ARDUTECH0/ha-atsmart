"""Cover platform for ATSmart (shutters / curtains / rollers)."""

from __future__ import annotations

import time

from homeassistant.components.cover import (
    ATTR_POSITION,
    CoverDeviceClass,
    CoverEntity,
    CoverEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import ATSmartEntity, add_platform

# Long enough for the slowest curtain. After it, one that stopped short is no
# longer said to be moving.
MOVING_S = 120


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    add_platform(hass, entry, async_add_entities, ("cover",), ATSmartCover)


class ATSmartCover(ATSmartEntity, CoverEntity):
    """Some say how far open they are, in percent. The others only say their last
    order: they open, close and stop, and claim no place."""

    _attr_device_class = CoverDeviceClass.CURTAIN
    _goal: int | None = None
    _goal_until = 0.0

    @property
    def supported_features(self) -> CoverEntityFeature:
        f = CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE | CoverEntityFeature.STOP
        if self.current_cover_position is not None:
            f |= CoverEntityFeature.SET_POSITION
        return f

    @property
    def current_cover_position(self) -> int | None:
        return self._ep.get("position")

    @property
    def assumed_state(self) -> bool:
        # Keeps both arrows usable when the place isn't known.
        return self.current_cover_position is None

    @property
    def is_closed(self) -> bool | None:
        if (at := self.current_cover_position) is not None:
            return at <= 1
        return {"close": True, "open": False}.get(self._ep.get("state"))

    def _heading(self) -> int:
        """1 while it opens, -1 while it closes, 0 when it rests or can't say."""
        at = self.current_cover_position
        if self._goal is None or at is None or time.monotonic() > self._goal_until:
            return 0
        return 0 if abs(self._goal - at) <= 2 else 1 if self._goal > at else -1

    @property
    def is_opening(self) -> bool:
        return self._heading() > 0

    @property
    def is_closing(self) -> bool:
        return self._heading() < 0

    @callback
    def _handle_update(self) -> None:
        if not self._heading():
            self._goal = None  # there: a later move is somebody else's
        super()._handle_update()

    async def _order(self, order: str | int, goal: int | None) -> None:
        self._goal, self._goal_until = goal, time.monotonic() + MOVING_S
        if self.current_cover_position is None:
            self._hub.optimistic(self._id, state=order)
        else:
            self.async_write_ha_state()
        await self._send({"shutter": {str(self._ep["chan_index"]): order}})

    async def async_open_cover(self, **kwargs) -> None:
        await self._order("open", 100)

    async def async_close_cover(self, **kwargs) -> None:
        await self._order("close", 0)

    async def async_stop_cover(self, **kwargs) -> None:
        await self._order("stop", None)

    async def async_set_cover_position(self, **kwargs) -> None:
        to = round(kwargs[ATTR_POSITION])
        await self._order({0: "close", 100: "open"}.get(to, to), to)
