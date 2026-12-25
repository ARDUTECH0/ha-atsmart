"""Sensor platform for ATSmart: everything a unit measures as a number."""

from __future__ import annotations

from homeassistant.components.sensor import (
    SensorDeviceClass as C,
    SensorEntity,
    SensorEntityDescription as D,
    SensorStateClass,
)
from homeassistant import const
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    LIGHT_LUX,
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfApparentPower,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfFrequency,
    UnitOfPower,
    UnitOfPressure,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import ATSmartEntity, add_platform

# Its name changed, and the old one goes in 2027.8.
if hasattr(const, "UnitOfDensity"):
    _UG_M3 = const.UnitOfDensity.MICROGRAMS_PER_CUBIC_METER
else:
    _UG_M3 = const.CONCENTRATION_MICROGRAMS_PER_CUBIC_METER


def _d(kind: str, device_class: C | None, unit: str | None, digits: int | None, **more) -> D:
    return D(key=kind, device_class=device_class, native_unit_of_measurement=unit,
             suggested_display_precision=digits,
             state_class=more.pop("state_class", SensorStateClass.MEASUREMENT), **more)


KINDS = {d.key: d for d in (
    _d("temperature", C.TEMPERATURE, UnitOfTemperature.CELSIUS, 1),
    _d("humidity", C.HUMIDITY, PERCENTAGE, 0),
    _d("moisture", C.MOISTURE, PERCENTAGE, 0),
    _d("illuminance", C.ILLUMINANCE, LIGHT_LUX, 0),
    _d("pressure", C.ATMOSPHERIC_PRESSURE, UnitOfPressure.HPA, 0),
    _d("co2", C.CO2, "ppm", 0),
    _d("pm25", C.PM25, _UG_M3, 0),
    _d("voltage", C.VOLTAGE, UnitOfElectricPotential.VOLT, 0),
    _d("current", C.CURRENT, UnitOfElectricCurrent.AMPERE, 2),
    _d("power", C.POWER, UnitOfPower.WATT, 0),
    _d("apparent_power", C.APPARENT_POWER, UnitOfApparentPower.VOLT_AMPERE, 0),
    _d("power_factor", C.POWER_FACTOR, None, 2),
    _d("frequency", C.FREQUENCY, UnitOfFrequency.HERTZ, 1),
    # Only ever grows, which is what the Energy page of Home Assistant asks for.
    _d("energy", C.ENERGY, UnitOfEnergy.KILO_WATT_HOUR, 2,
       state_class=SensorStateClass.TOTAL_INCREASING),
    _d("battery", C.BATTERY, PERCENTAGE, 0, entity_category=EntityCategory.DIAGNOSTIC),
    _d("percent", None, PERCENTAGE, 0, icon="mdi:sprout"),
    _d("analog", None, None, None),
    # For whoever goes looking for a weak link: there, but not shown at first.
    _d("rssi", C.SIGNAL_STRENGTH, SIGNAL_STRENGTH_DECIBELS_MILLIWATT, 0,
       entity_category=EntityCategory.DIAGNOSTIC, entity_registry_enabled_default=False),
    _d("signal_quality", None, PERCENTAGE, 0, icon="mdi:signal",
       entity_category=EntityCategory.DIAGNOSTIC, entity_registry_enabled_default=False),
)}


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    add_platform(hass, entry, async_add_entities, KINDS, ATSmartSensor)


class ATSmartSensor(ATSmartEntity, SensorEntity):
    def __init__(self, hub, entry, endpoint) -> None:
        self.entity_description = KINDS[endpoint["kind"]]
        super().__init__(hub, entry, endpoint)

    @property
    def native_value(self):
        return self._ep.get("value")
