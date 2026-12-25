"""ATSmart hub: one MQTT connection to the account broker plus best-effort local
WebSocket links to each unit on the LAN.

State and discovery flow over MQTT (the unit publishes <uid>/<serial>/state). When
a unit's LAN IP is known we also open ws://<ip>/ws and prefer it for commands, so
control is instant locally and still works over the cloud when away.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
from functools import partial
from typing import Any

import aiohttp
import paho.mqtt.client as mqtt

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.entity import DeviceInfo

from .const import (
    CONF_LOCAL,
    CONF_MQTT_HOST,
    CONF_MQTT_PORT,
    CONF_MQTT_USER,
    CONF_MQTT_PASS,
    CONF_UID,
    DOMAIN,
    MANUFACTURER,
    SIGNAL_NEW_ENDPOINTS,
    SIGNAL_UPDATE,
)
from .endpoints import build, is_hub, zigbee_devices
from .protocol import Signer, is_lan_address, new_command_id, normalize

_LOGGER = logging.getLogger(__name__)

# How to say a device is behind another changed: the old way stops in 2027.8.
_VIA_ID = "via_device_id" in inspect.signature(
    dr.DeviceRegistry.async_get_or_create
).parameters


class ATSmartHub:
    """Owns the broker connection and the in-memory device model."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.uid: str = entry.data[CONF_UID]
        self._host: str = entry.data[CONF_MQTT_HOST]
        self._port: int = entry.data[CONF_MQTT_PORT]
        self._user: str = entry.data[CONF_MQTT_USER]
        self._pass: str = entry.data[CONF_MQTT_PASS]
        self._use_local: bool = entry.data.get(CONF_LOCAL, True)
        self._signer = Signer(self._pass)

        # id -> endpoint dict (metadata + latest state); serial -> unit metadata.
        self.endpoints: dict[str, dict] = {}
        self.units: dict[str, dict] = {}
        self._registered: dict[tuple, DeviceInfo] = {}
        self._cloud = False  # is the broker link up

        self._client: mqtt.Client | None = None
        self._local: dict[str, "LocalLink"] = {}
        self._session: aiohttp.ClientSession | None = None

    # ── lifecycle ────────────────────────────────────────────────────────────
    async def async_start(self) -> None:
        self._session = async_get_clientsession(self.hass)
        cid = f"ha-atsmart-{self.uid[:8]}-{id(self) & 0xFFFF:x}"
        # paho-mqtt 2.x requires a CallbackAPIVersion; 1.x doesn't know it. Build
        # the client so the integration runs on either (HA ships 2.x now).
        try:
            client = mqtt.Client(
                mqtt.CallbackAPIVersion.VERSION1, client_id=cid, clean_session=True
            )
        except (AttributeError, TypeError):
            client = mqtt.Client(client_id=cid, clean_session=True)
        client.username_pw_set(self._user, self._pass)
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        client.reconnect_delay_set(min_delay=1, max_delay=30)
        self._client = client
        # connect_async + loop_start never block and auto-reconnect for us.
        await self.hass.async_add_executor_job(
            client.connect_async, self._host, self._port, 30
        )
        client.loop_start()

    async def async_stop(self) -> None:
        for link in list(self._local.values()):
            await link.stop()
        self._local.clear()
        if self._client:
            self._client.loop_stop()
            await self.hass.async_add_executor_job(self._client.disconnect)
            self._client = None

    # ── MQTT callbacks (run on the paho thread) ──────────────────────────────
    def _on_connect(self, client, _userdata, _flags, rc, *_args) -> None:
        if rc != 0:
            _LOGGER.error("ATSmart MQTT connect failed rc=%s", rc)
            return
        _LOGGER.info("ATSmart connected to broker as %s", self._user)
        client.subscribe([(f"{self.uid}/+/state", 0), (f"{self.uid}/+/status", 0)])
        self.hass.loop.call_soon_threadsafe(self._set_cloud, True)

    def _on_disconnect(self, *_args) -> None:
        self.hass.loop.call_soon_threadsafe(self._set_cloud, False)

    @callback
    def _set_cloud(self, up: bool) -> None:
        self._cloud = up
        self._dispatch_update()

    def _on_message(self, _client, _userdata, msg) -> None:
        try:
            parts = msg.topic.split("/")
            if len(parts) != 3:
                return
            _uid, serial, leaf = parts
            data = json.loads(msg.payload.decode(errors="ignore"))
        except (ValueError, UnicodeError):
            return
        if not isinstance(data, dict):
            return
        # Hop onto the HA event loop before touching HA internals.
        self.hass.loop.call_soon_threadsafe(
            partial(self._process, serial, leaf, data, kept=bool(msg.retain))
        )

    # ── state ingestion (event loop) ─────────────────────────────────────────
    @callback
    def _process(
        self, serial: str, leaf: str, data: dict, *, local: bool = False, kept: bool = False
    ) -> None:
        data = normalize(data)
        if leaf == "status":
            unit = self.units.setdefault(serial, {})
            unit["online"] = str(data.get("status", "")).lower() == "online"
            self._dispatch_update()
            return

        # leaf == "state"
        self._signer.note(serial, data, lan=local)
        # A Zigbee hub sends its state only to a socket that has proved it is
        # the account's. "hi" is it asking.
        if local and data.get("hi") == 1 and self._signer.signs(serial):
            self.hass.async_create_task(self._introduce(serial))
        unit = self.units.setdefault(serial, {})
        # A report the broker kept is the unit's last word, not a sign that it is
        # on now: its status says that.
        if kept:
            unit.setdefault("online", True)
        else:
            unit["online"] = True
        if is_hub(data):
            unit["devices"], unit["zb"] = zigbee_devices(data), data["zb"]
        elif "zb" in unit:
            # Without its device list a hub's numbers would read as a board's.
            data["zb"] = unit["zb"]
        unit["name"] = data.get("project") or unit.get("name") or serial
        unit["board"] = data.get("board", unit.get("board", ""))
        unit["fw"] = str(data.get("fw", unit.get("fw", "")))
        ip = data.get("ip")
        if ip:
            unit["ip"] = ip
            if self._use_local and not local and is_lan_address(ip):
                self._ensure_local(serial, ip)

        self._register_devices(serial, data)
        new = self._rebuild_endpoints(serial, data)
        if new:
            async_dispatcher_send(
                self.hass, SIGNAL_NEW_ENDPOINTS.format(self.entry.entry_id), new
            )
        self._dispatch_update()

    def _rebuild_endpoints(self, serial: str, s: dict) -> list[dict]:
        """Update self.endpoints from a state doc; return newly-seen endpoints."""
        new_eps: list[dict] = []
        seen: set[str] = set()
        for ep in build(serial, s, self.hass.config.language):
            eid = ep["id"]
            seen.add(eid)
            old = self.endpoints.get(eid)
            if old is None:
                self.endpoints[eid] = ep
                new_eps.append(ep)
            else:
                # In place: a kind an input turns out to be later stays as it was
                # added, since an entity can't change platform.
                old.update({k: v for k, v in ep.items() if k != "kind"}, gone=False)
        devices = zigbee_devices(s)
        for eid, ep in self.endpoints.items():
            if ep["serial"] != serial or eid in seen:
                continue
            if is_hub(s) and ep.get("dev") and ep["dev"] not in devices:
                ep["gone"] = True
            elif isinstance(s.get(ep.get("src")), list):
                ep["gone"] = True
        return new_eps

    def _register_devices(self, serial: str, s: dict) -> None:
        """Keep Home Assistant's device list in step: the unit, and behind a hub
        each Zigbee device."""
        registry = dr.async_get(self.hass)
        for dev in (None, *zigbee_devices(s)):
            info = self.device_info(serial, dev)
            key = next(iter(info["identifiers"]))
            if self._registered.get(key) == info:
                continue
            self._registered[key] = info
            behind: dict[str, Any] = {}
            if dev and _VIA_ID:
                behind = {"via_device_id": self.units[serial]["device_id"]}
            elif dev:
                behind = {"via_device": (DOMAIN, serial)}
            device = registry.async_get_or_create(
                config_entry_id=self.entry.entry_id, **info, **behind
            )
            if not dev:
                self.units[serial]["device_id"] = device.id

    def device_info(self, serial: str, dev: str | None = None) -> DeviceInfo:
        unit = self.units.get(serial, {})
        z = unit.get("devices", {}).get(dev) if dev else None
        if z is None:
            return DeviceInfo(
                identifiers={(DOMAIN, serial)},
                name=unit.get("name") or serial,
                manufacturer=MANUFACTURER,
                model=unit.get("board") or "Unit",
                sw_version=unit.get("fw") or None,
                serial_number=serial,
            )
        return DeviceInfo(
            identifiers={(DOMAIN, f"{serial}:{dev}")},
            name=z.get("n") or z.get("md") or dev,
            manufacturer=z.get("mf") or None,
            model=z.get("md") or None,
            sw_version=z.get("fw") or None,
        )

    @callback
    def forget(self, serial: str, dev: str | None = None) -> bool:
        """Drop a unit, or a Zigbee device behind one, that the user deletes.
        False while it is still there."""
        unit = self.units.get(serial, {})
        if dev in unit.get("devices", {}) if dev else self.is_online(serial):
            return False
        self.endpoints = {
            k: ep for k, ep in self.endpoints.items()
            if ep["serial"] != serial or (dev and ep.get("dev") != dev)
        }
        if not dev:
            self.units.pop(serial, None)
        # Should it come back, it is registered again.
        self._registered = {
            k: v for k, v in self._registered.items()
            if not (k[1] == f"{serial}:{dev}" if dev else k[1].split(":")[0] == serial)
        }
        return True

    @callback
    def _dispatch_update(self) -> None:
        async_dispatcher_send(self.hass, SIGNAL_UPDATE.format(self.entry.entry_id))

    # ── helpers used by entities ─────────────────────────────────────────────
    def is_online(self, serial: str, dev: str | None = None) -> bool:
        """Can the unit be reached, and the Zigbee device [dev] behind it."""
        unit = self.units.get(serial, {})
        if self.control_path(serial) != "local" and not (self._cloud and unit.get("online")):
            return False
        return not dev or unit.get("devices", {}).get(dev, {}).get("on") is not False

    def control_path(self, serial: str) -> str:
        """Which channel a command to this unit will currently take."""
        link = self._local.get(serial)
        return "local" if (link and link.connected) else "cloud"

    @callback
    def optimistic(self, endpoint_id: str, **changes) -> None:
        """Apply an expected state immediately so the UI responds instantly; the
        unit's echo (local or cloud, usually within ~100 ms) then confirms it."""
        ep = self.endpoints.get(endpoint_id)
        if not ep:
            return
        ep.update(changes)
        self._dispatch_update()

    async def async_send(self, serial: str, payload: dict[str, Any]) -> None:
        """Send a command, preferring the local link, falling back to the cloud."""
        payload = {**payload, "owner": self.uid, "cid": new_command_id()}
        link = self._local.get(serial)
        if link and link.connected:
            if self._signer.signs(serial):
                # The cloud copy goes out too: the unit may have restarted and
                # refuse this one. It runs a command it hears twice only once.
                await link.send(self._signer.sign(serial, payload))
            elif await link.send(payload):
                return
        if self._client:
            self._client.publish(
                f"{self.uid}/{serial}/set", json.dumps(payload), qos=1
            )

    async def _introduce(self, serial: str) -> None:
        link = self._local.get(serial)
        if link:
            await link.send(self._signer.sign(serial, {"action": "info"}))

    # ── local WebSocket links ────────────────────────────────────────────────
    def _ensure_local(self, serial: str, ip: str) -> None:
        link = self._local.get(serial)
        if link and link.ip == ip:
            return
        if link:
            self.hass.async_create_task(link.stop())
        link = LocalLink(self, serial, ip)
        self._local[serial] = link
        link.start()


class LocalLink:
    """A best-effort ws://<ip>/ws connection to one unit on the LAN."""

    def __init__(self, hub: ATSmartHub, serial: str, ip: str) -> None:
        self._hub = hub
        self.serial = serial
        self.ip = ip
        self.connected = False
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._task: asyncio.Task | None = None
        self._stop = False

    def start(self) -> None:
        self._task = self._hub.hass.async_create_task(self._run())

    async def stop(self) -> None:
        self._stop = True
        if self._ws:
            await self._ws.close()
        if self._task:
            self._task.cancel()

    async def send(self, payload: dict) -> bool:
        if not self._ws or self._ws.closed:
            return False
        try:
            await self._ws.send_str(json.dumps(payload))
            return True
        except (aiohttp.ClientError, ConnectionError):
            return False

    async def _run(self) -> None:
        session = self._hub._session
        delay = 2
        while not self._stop:
            try:
                async with session.ws_connect(
                    f"ws://{self.ip}/ws", heartbeat=20, timeout=10
                ) as ws:
                    self._ws = ws
                    self.connected = True
                    self._hub._dispatch_update()
                    delay = 2
                    _LOGGER.debug("ATSmart local link up: %s (%s)", self.serial, self.ip)
                    async for msg in ws:
                        if msg.type != aiohttp.WSMsgType.TEXT:
                            continue
                        try:
                            data = json.loads(msg.data)
                        except ValueError:
                            continue
                        if isinstance(data, dict):
                            self._hub._process(self.serial, "state", data, local=True)
            except (aiohttp.ClientError, asyncio.TimeoutError, ConnectionError):
                pass
            finally:
                self.connected = False
                self._ws = None
                if not self._stop:
                    self._hub._dispatch_update()
            if self._stop:
                break
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)
