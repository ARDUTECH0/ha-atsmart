"""Light platform for ATSmart (dimmers, RGB, and the light ring of an IR hub)."""

from __future__ import annotations

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_RGB_COLOR,
    ColorMode,
    LightEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import ATSmartEntity, add_platform

KINDS = {}


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    add_platform(
        hass, entry, async_add_entities, KINDS,
        lambda hub, entry, ep: KINDS[ep["kind"]](hub, entry, ep),
    )


class ATSmartLight(ATSmartEntity, LightEntity):
    @property
    def is_on(self) -> bool:
        return bool(self._ep.get("on"))


class Dimmer(ATSmartLight):
    """A level from 0 to 100, where 0 is off."""

    _attr_color_mode = ColorMode.BRIGHTNESS
    _attr_supported_color_modes = {ColorMode.BRIGHTNESS}
    _last = 100

    @property
    def brightness(self) -> int:
        return round((self._ep.get("brightness") or 0) * 2.55)

    def _keep_level(self) -> None:
        self._last = self._ep.get("brightness") or self._last

    async def _set(self, level: int) -> None:
        self._hub.optimistic(self._id, on=level > 0, brightness=level)
        await self._send({"dim": {str(self._ep["chan_index"]): level}})

    async def async_turn_on(self, **kwargs) -> None:
        if ATTR_BRIGHTNESS in kwargs:
            await self._set(max(1, round(kwargs[ATTR_BRIGHTNESS] / 2.55)))
        else:
            await self._set(self._ep.get("brightness") or self._last)

    async def async_turn_off(self, **kwargs) -> None:
        await self._set(0)


class Rgb(ATSmartLight):
    """Three numbers, colour and brightness in one: black is off."""

    _attr_color_mode = ColorMode.RGB
    _attr_supported_color_modes = {ColorMode.RGB}
    _last = (255, 255, 255)

    @property
    def _raw(self) -> tuple[int, int, int]:
        """What it shows, or showed when it was last on."""
        now = tuple(self._ep.get("rgb") or (0, 0, 0))
        return now if sum(now) else self._last

    @property
    def brightness(self) -> int:
        return max(self._ep.get("rgb") or (0,))

    @property
    def rgb_color(self) -> tuple[int, int, int]:
        top = max(self._raw)
        return tuple(round(c * 255 / top) for c in self._raw)

    def _keep_level(self) -> None:
        self._last = self._raw

    async def _set(self, rgb: tuple[int, int, int]) -> None:
        self._hub.optimistic(self._id, on=sum(rgb) > 0, rgb=list(rgb))
        await self._send({"rgb": {str(self._ep["chan_index"]): list(rgb)}})

    async def async_turn_on(self, **kwargs) -> None:
        color = kwargs.get(ATTR_RGB_COLOR, self.rgb_color)
        level = kwargs.get(ATTR_BRIGHTNESS, max(self._raw))
        await self._set(tuple(round(c * level / 255) for c in color))

    async def async_turn_off(self, **kwargs) -> None:
        await self._set((0, 0, 0))


class Ring(ATSmartLight):
    """The ring keeps its colour, its brightness and whether it is on apart."""

    _attr_color_mode = ColorMode.RGB
    _attr_supported_color_modes = {ColorMode.RGB}
    _attr_icon = "mdi:circle-outline"

    @property
    def brightness(self) -> int:
        return self._ep.get("brightness") or 0

    @property
    def rgb_color(self) -> tuple[int, int, int]:
        return tuple(self._ep.get("rgb") or (255, 255, 255))

    async def _set(self, **changes) -> None:
        self._hub.optimistic(self._id, **changes)
        await self._send({"ring": {("color" if k == "rgb" else k): v for k, v in changes.items()}})

    async def async_turn_on(self, **kwargs) -> None:
        changes: dict = {"on": True}
        if ATTR_BRIGHTNESS in kwargs:
            changes["brightness"] = kwargs[ATTR_BRIGHTNESS]
        elif not self.brightness:
            changes["brightness"] = 128
        if ATTR_RGB_COLOR in kwargs:
            changes["rgb"] = list(kwargs[ATTR_RGB_COLOR])
        await self._set(**changes)

    async def async_turn_off(self, **kwargs) -> None:
        await self._set(on=False)


KINDS.update(light=Dimmer, color=Rgb, ring=Ring)
