"""Generate a Lovelace dashboard for KUSH SMART devices.

Home Assistant's dashboard storage isn't a stable API for a third-party
integration to write into directly (the collection that backs it lives as a
local variable inside the lovelace component's own async_setup, not on
hass.data). So this generates the file; the "Create dashboard" button in
button.py writes it and tells the user the one-time step to point a dashboard at
it. After that it is kept up to date from __init__.py: at every start, since an
update through HACS empties this folder, and whenever a device turns up.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import yaml

from homeassistant.const import MAJOR_VERSION, MINOR_VERSION
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN
from .endpoints import binary_kinds, word
from .hub import ATSmartHub

_LOGGER = logging.getLogger(__name__)

# Endpoint kind -> the entity domain it is registered under. Any kind not here is
# a number, so a sensor.
_DOMAINS = {
    "switch": "switch", "light": "light", "color": "light", "ring": "light",
    "fan": "fan", "cover": "cover", "lock": "lock", "climate": "climate",
    "button": "button", **dict.fromkeys(binary_kinds, "binary_sensor"),
}
# What comes first in a section: what you press, then what you read.
_ORDER = ("lock", "climate", "cover", "light", "fan", "switch", "binary_sensor", "sensor")
# What is measured about electricity, in the order shown, and its colour.
_MEASURES = {
    "power": "amber", "energy": "green", "current": "blue", "voltage": "purple",
    "temperature": "deep-orange", "apparent_power": "teal", "power_factor": "indigo",
    "frequency": "cyan",
}
# A tile that draws its history came with Home Assistant 2025.9. An older one
# would show an error in its place.
_TREND = (MAJOR_VERSION, MINOR_VERSION) >= (2025, 9)
_HIDDEN = {"rssi", "signal_quality"}


def _features(ep: dict) -> list[dict[str, Any]]:
    """The controls shown on the tile itself."""
    kind = ep["kind"]
    if kind in ("light", "color", "ring"):
        return [{"type": "light-brightness"}]
    if kind == "fan":
        return [{"type": "fan-speed"}]
    if kind == "lock":
        return [{"type": "lock-commands"}]
    if kind == "cover":
        more = [{"type": "cover-position"}] if ep.get("position") is not None else []
        return [{"type": "cover-open-close"}, *more]
    if kind == "climate":
        temp = any(k.startswith("temp_") for k in ep.get("learned", ()))
        return [{"type": "climate-hvac-modes"}, *([{"type": "target-temperature"}] if temp else [])]
    return []


def _heading(text: str, style: str = "title") -> dict[str, Any]:
    return {"type": "heading", "heading": text, "heading_style": style}


class _Unit:
    """One unit's cards."""

    def __init__(self, hass: HomeAssistant, hub: ATSmartHub, serial: str) -> None:
        self._registry = er.async_get(hass)
        self._hub = hub
        self._serial = serial
        self._lang = hass.config.language

    def _entry(self, ep: dict) -> er.RegistryEntry | None:
        """The entity of an endpoint, unless the user hid it or turned it off."""
        entity_id = self._registry.async_get_entity_id(
            _DOMAINS.get(ep["kind"], "sensor"), DOMAIN, ep["id"]
        )
        entry = self._registry.async_get(entity_id) if entity_id else None
        return None if entry is None or entry.disabled or entry.hidden else entry

    def _tile(self, ep: dict, entry: er.RegistryEntry, name: str | None = None) -> dict[str, Any]:
        # Under its device's heading the device's name would only repeat.
        name = name or entry.name or word(entry.original_name or "", self._lang)
        card: dict[str, Any] = {"type": "tile", "entity": entry.entity_id}
        if name:
            card["name"] = name
        if features := _features(ep):
            card["features"] = features
        return card

    def cards(self) -> list[dict[str, Any]]:
        mine = [
            (ep, entry)
            for ep in self._hub.endpoints.values()
            if ep["serial"] == self._serial and not ep.get("gone") and ep["kind"] not in _HIDDEN
            and (entry := self._entry(ep))
        ]
        climate = any(ep["kind"] == "climate" for ep, _ in mine)
        keys = [
            x for x in mine
            # The air conditioner's own keys are in its card already.
            if x[0]["kind"] == "button" and not (climate and x[0]["send_name"].startswith("__ac_"))
        ]
        rest = sorted(
            (x for x in mine if x[0]["kind"] != "button"),
            key=lambda x: _ORDER.index(_DOMAINS.get(x[0]["kind"], "sensor")),
        )
        batteries = [x for x in rest if x[0]["kind"] == "battery" and x[0].get("dev")]
        power, used = self._power(rest)
        by_device: dict[str | None, list] = {}
        for x in rest:
            if x not in batteries and x not in used:
                by_device.setdefault(x[0].get("dev"), []).append(x)

        out = [self._tile(*x) for x in by_device.pop(None, [])]
        # Behind a hub: a device with one thing to show is a tile with its name,
        # one with more is a heading and its tiles.
        many = []
        for dev, xs in by_device.items():
            name = self._device_name(dev)
            if len(xs) == 1:
                out.append(self._tile(*xs[0], name=xs[0][1].name or name))
            else:
                many += [_heading(name, "subtitle"), *(self._tile(*x) for x in xs)]
        out += many
        out += power
        if keys:
            out += [_heading(word("Remote", self._lang), "subtitle"), *(self._key(*x) for x in keys)]
        if batteries:
            out.append(_heading(word("Batteries", self._lang), "subtitle"))
            out += [self._tile(*x, name=self._device_name(x[0]["dev"])) for x in batteries]
        return out

    def _power(self, xs: list) -> tuple[list[dict[str, Any]], list]:
        """The cards of what measures power, and the endpoints they show: the
        whole strip first, then each socket with its switch and its readings."""
        sockets: dict[int, list] = {}
        meters: dict[str, list] = {}
        for x in xs:
            if x[0].get("socket"):
                sockets.setdefault(int(x[0]["socket"]), []).append(x)
            elif x[0].get("meter"):
                meters.setdefault(x[0]["meter"], []).append(x)
        cards: list[dict[str, Any]] = []
        used: list = []
        if sockets:
            total = [x for x in xs if "socket" in x[0] and not x[0]["socket"]
                     and x[0]["kind"] in _MEASURES]
            if total:
                cards += [_heading(word("Consumption", self._lang), "subtitle"),
                          *self._readings(total)]
            used += total
        for name, readings in meters.items():
            cards += [_heading(name, "subtitle"), *self._readings(readings)]
            used += readings
        for n, readings in sorted(sockets.items()):
            switch = next((x for x in xs if x[0].get("relay_index") == n - 1), None)
            name = (switch[1].name or switch[0]["name"]) if switch else word(f"Switch {n}", self._lang)
            main = next((x for x in readings if x[0]["kind"] == "power"), None)
            heading = _heading(name, "subtitle")
            heading["icon"] = "mdi:power-socket-eu"
            heading["badges"] = [
                {"type": "entity", "entity": entry.entity_id, "show_icon": True,
                 "show_state": True, "color": _MEASURES.get(ep["kind"], "grey")}
                for ep, entry in self._sorted(readings) if (ep, entry) != main
            ]
            cards.append(heading)
            if switch:
                card = self._tile(*switch, name=word("Switch", self._lang))
                cards.append({**card, "icon": "mdi:power", "color": "green",
                              "tap_action": {"action": "toggle"}})
            if main:
                # As tall as the switch beside it: the graph is the whole strip's.
                cards.append({**self._tile(*main, name=word("Power", self._lang)),
                              "color": _MEASURES["power"]})
            used += [x for x in (switch, *readings) if x]
        return cards, used

    @staticmethod
    def _sorted(xs: list) -> list:
        order = list(_MEASURES)
        return sorted(xs, key=lambda x: order.index(x[0]["kind"]) if x[0]["kind"] in order else 99)

    def _graph(self, x: tuple, name: str) -> dict[str, Any]:
        """A reading with its last day drawn under it, where that is known."""
        card = {**self._tile(*x, name=name), "color": _MEASURES[x[0]["kind"]],
                "grid_options": {"columns": 12}}
        if _TREND:
            card["features"] = [{"type": "trend-graph", "hours_to_show": 24}]
        return card

    def _readings(self, xs: list) -> list[dict[str, Any]]:
        """The power across the section, and the rest small, three in a row."""
        out = []
        for ep, entry in self._sorted(xs):
            name = entry.name or word(ep["kind"].replace("_", " ").capitalize(), self._lang)
            if ep["kind"] == "power":
                out.append(self._graph((ep, entry), name))
            else:
                out.append({**self._tile(ep, entry, name=name), "vertical": True,
                            "color": _MEASURES[ep["kind"]], "grid_options": {"columns": 4}})
        return out

    def _device_name(self, dev: str) -> str:
        return self._hub.device_info(self._serial, dev)["name"]

    def _key(self, ep: dict, entry: er.RegistryEntry) -> dict[str, Any]:
        """A remote has many keys: small ones, side by side."""
        return {
            "type": "button",
            "entity": entry.entity_id,
            "name": entry.name or ep["name"],
            "show_icon": False,
            "tap_action": {
                "action": "call-service",
                "service": "button.press",
                "target": {"entity_id": entry.entity_id},
            },
            "grid_options": {"columns": 3, "rows": 1},
        }


def generate_dashboard_config(hass: HomeAssistant, hub: ATSmartHub) -> dict[str, Any]:
    """Build a Sections-view dashboard: one section per unit."""
    sections: list[dict[str, Any]] = []
    for serial, unit in sorted(
        hub.units.items(), key=lambda kv: (kv[1].get("name") or kv[0]).lower()
    ):
        if cards := _Unit(hass, hub, serial).cards():
            sections.append(
                {"type": "grid", "cards": [_heading(unit.get("name") or serial), *cards]}
            )

    if not sections:
        sections = [{
            "type": "grid",
            "cards": [{
                "type": "markdown",
                "content": (
                    "No KUSH SMART devices seen yet. They show up here on "
                    "their own once a unit is online."
                ),
            }],
        }]

    return {
        "title": "KUSH SMART",
        "views": [{
            "title": "KUSH SMART",
            "path": "kush-smart",
            "icon": "mdi:home-automation",
            "type": "sections",
            "dense_section_placement": True,
            "sections": sections,
        }],
    }


def dashboard_file_path(hass: HomeAssistant) -> Path:
    return Path(hass.config.path("custom_components", DOMAIN, "dashboards", "kush_smart.yaml"))


async def async_write_dashboard_file(hass: HomeAssistant, hub: ATSmartHub) -> Path:
    """Generate the dashboard YAML and write it to disk. Returns the file path."""
    config = generate_dashboard_config(hass, hub)
    path = dashboard_file_path(hass)

    def _write() -> None:
        text = yaml.dump(config, default_flow_style=False, sort_keys=False, allow_unicode=True)
        if path.exists() and path.read_text(encoding="utf-8") == text:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        _LOGGER.debug("Dashboard YAML written: %s", path)

    await hass.async_add_executor_job(_write)
    return path
