"""Climate platform for ATSmart: the air conditioner behind an IR hub."""

from __future__ import annotations

from homeassistant.components.climate import (
    ATTR_HVAC_MODE,
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import ATSmartEntity, add_platform

_MODES = {
    "cool": HVACMode.COOL, "heat": HVACMode.HEAT, "dry": HVACMode.DRY,
    "fan": HVACMode.FAN_ONLY, "auto": HVACMode.AUTO,
}
_FANS = ("auto", "low", "medium", "high")


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    add_platform(hass, entry, async_add_entities, ("climate",), ATSmartClimate)


class ATSmartClimate(ATSmartEntity, ClimateEntity):
    """Its keys were learned from the real remote: only those are offered. The
    unit sends one key an order, so a change is one thing at a time."""

    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_target_temperature_step = 1
    _enable_turn_on_off_backwards_compatibility = False

    def _learned(self, prefix: str) -> list[str]:
        return [k[len(prefix):] for k in self._ep.get("learned", ()) if k.startswith(prefix)]

    @property
    def supported_features(self) -> ClimateEntityFeature:
        f = ClimateEntityFeature(0)
        for name in ("TURN_ON", "TURN_OFF"):  # not in older Home Assistant
            f |= getattr(ClimateEntityFeature, name, ClimateEntityFeature(0))
        if self._learned("temp_"):
            f |= ClimateEntityFeature.TARGET_TEMPERATURE
        if self.fan_modes:
            f |= ClimateEntityFeature.FAN_MODE
        return f

    @property
    def hvac_modes(self) -> list[HVACMode]:
        learned = self._learned("mode_")
        # One with no mode keys can still be turned on in the mode it is in.
        on = [_MODES[m] for m in _MODES if m in learned] or [self._mode]
        return [HVACMode.OFF, *on]

    @property
    def _mode(self) -> HVACMode:
        return _MODES.get(self._ep.get("mode"), HVACMode.COOL)

    @property
    def hvac_mode(self) -> HVACMode:
        return self._mode if self._ep.get("power") else HVACMode.OFF

    @property
    def fan_modes(self) -> list[str] | None:
        learned = self._learned("fan_")
        return [f for f in _FANS if f in learned] or None

    @property
    def fan_mode(self) -> str | None:
        return self._ep.get("fan")

    @property
    def target_temperature(self) -> float | None:
        return self._ep.get("temp")

    @property
    def min_temp(self) -> float:
        return self._ep.get("min", 16)

    @property
    def max_temp(self) -> float:
        return self._ep.get("max", 30)

    async def _set(self, **changes) -> None:
        self._hub.optimistic(self._id, **changes)
        await self._send({"ac": changes})

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        if hvac_mode == HVACMode.OFF:
            await self._set(power=False)
            return
        if not self._ep.get("power"):
            await self._set(power=True)
        if hvac_mode != self._mode:
            await self._set(mode=next(k for k, v in _MODES.items() if v == hvac_mode))

    async def async_set_temperature(self, **kwargs) -> None:
        if (mode := kwargs.get(ATTR_HVAC_MODE)) is not None:
            await self.async_set_hvac_mode(mode)
        if (temp := kwargs.get(ATTR_TEMPERATURE)) is not None:
            await self._set(temp=round(temp))

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        await self._set(fan=fan_mode)

    async def async_turn_on(self) -> None:
        await self._set(power=True)

    async def async_turn_off(self) -> None:
        await self._set(power=False)
