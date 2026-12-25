"""What a unit says and expects on the wire. No Home Assistant imports, so it can
be tested alone (tests/test_protocol.py).

Two things live here:
  * normalize(): newer firmware shortens its state keys ("st" for "states").
    Same table as the app (lib/home.dart, _normalizeDeviceJson) and the bridge
    (registry.js, normalizeStateKeys).
  * Signer: a claimed unit refuses a LAN command that is not signed with the
    account's secret. Same envelope as the app (lib/util/local_command_sig.dart).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from ipaddress import IPv4Address, IPv4Network
from typing import Any

_LAN = [IPv4Network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]


def is_lan_address(address: object) -> bool:
    """Whether this is an address on a home network, and nothing else. Units report
    their own address, so it is checked before connecting to it."""
    try:
        ip = IPv4Address(str(address))
    except ValueError:
        return False
    return any(ip in network for network in _LAN)


_KEYS = {
    "project": "pj", "board": "bd", "status": "s", "names": "nm", "states": "st",
    "dimmers": "dm", "fans": "fn", "rgbs": "rg", "shutters": "sh",
    "sensors": "sn", "buttons": "bn",
}
_LISTS = {"names", "states", "dimmers", "fans", "rgbs", "shutters", "sensors", "buttons"}
_ITEMS = {
    "dimmers": {"index": "i", "name": "n", "value": "v"},
    "fans": {"index": "i", "name": "n", "value": "v"},
    "rgbs": {"index": "i", "name": "n", "color": "co"},
    "shutters": {"index": "i", "name": "n", "state": "s", "position": "p"},
    "sensors": {"index": "i", "name": "n", "type": "t", "temp": "tp",
                "hum": "hm", "value": "v"},
    "buttons": {"name": "n"},
}


def _with_long_keys(data: dict, keys: dict[str, str]) -> dict:
    out = dict(data)
    for long, short in keys.items():
        if long not in out and short in out:
            out[long] = out[short]
    return out


def normalize(data: dict) -> dict:
    """A copy of [data] that has the long keys, whatever firmware sent it."""
    out = dict(data)
    for long, short in _KEYS.items():
        if long in out or short not in out:
            continue
        # "rg" is also the HALO's light ring, which is not a list.
        if long in _LISTS and not isinstance(out[short], list):
            continue
        out[long] = out[short]
    for key, fields in _ITEMS.items():
        if isinstance(out.get(key), list):
            out[key] = [
                _with_long_keys(item, fields)
                for item in out[key]
                if isinstance(item, dict)
            ]
    return out


def new_command_id() -> int:
    """Both copies of a command carry it, so a unit that hears it twice runs it
    once."""
    return secrets.randbelow(0x7FFFFFFF) + 1


class Signer:
    """Signs LAN commands for the units that ask for it."""

    def __init__(self, secret: str) -> None:
        self._secret = secret.encode()
        self._sender = new_command_id()
        self._last_ts = 0
        self._units: set[str] = set()
        self._starts: dict[str, int] = {}

    def note(self, serial: str, state: dict, *, lan: bool) -> None:
        """Learn from a state report whether [serial] reads signed commands.

        Its start number ("nc") is only believed from the LAN: the broker keeps
        the last cloud report, which can be from before a restart."""
        if state.get("sg") != 1:
            return
        self._units.add(serial)
        if not lan:
            return
        start = state.get("nc")
        if isinstance(start, int) and start > 0:
            self._starts[serial] = start
        else:
            self._starts.pop(serial, None)

    def signs(self, serial: str) -> bool:
        return serial in self._units

    def sign(self, serial: str, payload: dict[str, Any]) -> dict[str, str]:
        self._last_ts = max(int(time.time() * 1000), self._last_ts + 1)
        signed = {**payload, "to": serial}
        if serial in self._starts:
            signed["nc"] = self._starts[serial]
        signed.update(ts=self._last_ts, src=self._sender)
        body = json.dumps(signed, ensure_ascii=False, separators=(",", ":"))
        sig = hmac.new(self._secret, body.encode(), hashlib.sha256).hexdigest()
        return {"body": body, "sig": sig}
