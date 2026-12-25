"""Shared base entity for ATSmart, and the one way every platform adds its own."""

from __future__ import annotations

from collections.abc import Callable, Container

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import DeviceInfo, Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SIGNAL_NEW_ENDPOINTS, SIGNAL_UPDATE
from .hub import ATSmartHub


@callback
def add_platform(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
    kinds: Container[str],
    make: Callable[[ATSmartHub, ConfigEntry, dict], ATSmartEntity],
) -> None:
    """Add an entity for every endpoint of [kinds], now and as they turn up."""
    hub: ATSmartHub = hass.data[DOMAIN][entry.entry_id]
    @callback
    def _add(endpoints: list[dict]) -> None:
        if new := [ep for ep in endpoints if ep["kind"] in kinds]:
            async_add_entities([make(hub, entry, ep) for ep in new])

    _add(list(hub.endpoints.values()))
    entry.async_on_unload(
        async_dispatcher_connect(
            hass, SIGNAL_NEW_ENDPOINTS.format(entry.entry_id), _add
        )
    )


class ATSmartEntity(Entity):
    """Base for every ATSmart entity, keyed by its endpoint id."""

    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(self, hub: ATSmartHub, entry: ConfigEntry, endpoint: dict) -> None:
        self._hub = hub
        self._entry = entry
        self._id = endpoint["id"]
        self._serial = endpoint["serial"]
        self._dev: str | None = endpoint.get("dev")
        self._attr_unique_id = self._id
        self._set_name(endpoint["name"])
        self._keep_level()

    def _set_name(self, name: str | None) -> bool:
        """None leaves the name to what the entity measures, in the user's
        language. "" (or the device's own name again) is the device itself."""
        if name is None:
            return False
        device = self._hub.device_info(self._serial, self._dev)["name"]
        shown = None if name in ("", device) else name
        if getattr(self, "_attr_name", "") == shown:
            return False
        self._attr_name = shown
        return True

    @property
    def _ep(self) -> dict:
        """The latest endpoint state from the hub (single source of truth)."""
        return self._hub.endpoints.get(self._id, {})

    @property
    def available(self) -> bool:
        return not self._ep.get("gone") and self._hub.is_online(self._serial, self._dev)

    @property
    def extra_state_attributes(self) -> dict:
        # Shows whether control is currently going over the LAN or the cloud.
        return {"connection": self._hub.control_path(self._serial)}

    @property
    def device_info(self) -> DeviceInfo:
        # Only which one: the hub keeps the device itself up to date.
        info = self._hub.device_info(self._serial, self._dev)
        return DeviceInfo(identifiers=info["identifiers"])

    async def _send(self, payload: dict) -> None:
        await self._hub.async_send(self._serial, payload)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_UPDATE.format(self._entry.entry_id),
                self._handle_update,
            )
        )

    @callback
    def _keep_level(self) -> None:
        """For what turns on again where it was: note where it is."""

    @callback
    def _handle_update(self) -> None:
        self._keep_level()
        # Pick up a name the user later set on the board, then refresh state.
        self._set_name(self._ep.get("name"))
        self.async_write_ha_state()
