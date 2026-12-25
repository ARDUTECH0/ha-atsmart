"""Binary sensor platform for ATSmart: doors, motion, smoke, leaks and inputs."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass as C,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import ATSmartEntity, add_platform

KINDS: dict[str, C | None] = {
    "contact": C.OPENING, "door": C.DOOR, "motion": C.MOTION, "smoke": C.SMOKE,
    "leak": C.MOISTURE, "gas": C.GAS, "vibration": C.VIBRATION, "alarm": C.SAFETY,
    "tamper": C.TAMPER, "thirsty": C.PROBLEM, "tank": None,
}
_ICONS = {"thirsty": "mdi:watering-can-outline", "tank": "mdi:water"}


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    add_platform(hass, entry, async_add_entities, KINDS, ATSmartBinarySensor)


class ATSmartBinarySensor(ATSmartEntity, BinarySensorEntity):
    def __init__(self, hub, entry, endpoint) -> None:
        kind = endpoint["kind"]
        self._attr_device_class = KINDS[kind]
        if kind in _ICONS:
            self._attr_icon = _ICONS[kind]
        if kind == "tamper":
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        super().__init__(hub, entry, endpoint)

    @property
    def is_on(self) -> bool | None:
        """None when the sensor has not said yet: "no smoke" is not a guess."""
        return self._ep.get("detected")
