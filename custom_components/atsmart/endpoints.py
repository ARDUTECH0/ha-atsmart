"""What a unit's state report holds, as a flat list of endpoints. No Home
Assistant imports, so it can be tested alone (tests/test_endpoints.py).

An endpoint is one thing to show: {"id", "serial", "kind", "name", ...values}.
  * "name" None: the entity is named by what it measures (Battery, Humidity...).
  * "dev" is the address of the Zigbee device behind it, on a hub.
  * "src" is the list of the report it came from. When that list comes again
    without it, it is gone. Reports are often partial, so a missing list says
    nothing.
The ids are the entities' unique ids: never change one.
"""

from __future__ import annotations

import re
from typing import Any

# What a number is, by how a board that measures power names it: "Voltage",
# "Total Power", "Power 1", "Outlet 1 Power".
_BY_NAME = re.compile(
    r"^(?:.+ )?(voltage|current|power|energy|frequency|temp)(?: (\d+))?$", re.I
)
# The words added to the user's own names, for whom Home Assistant is in Arabic.
_ARABIC = {
    "Temperature": "الحرارة", "Humidity": "الرطوبة", "Voltage": "الجهد",
    "Current": "التيار", "Power": "الاستهلاك", "Energy": "الطاقة",
    "Frequency": "التردد", "Temp": "الحرارة", "Total Power": "إجمالي الاستهلاك",
    "Total Energy": "إجمالي الطاقة", "Total Current": "إجمالي التيار",
    "Apparent power": "القدرة الظاهرية", "Power factor": "معامل القدرة",
    "Switch": "مفتاح", "Light": "إضاءة", "Fan": "مروحة", "Cover": "ستارة",
    "Sensor": "حساس", "Meter": "عداد", "Ring": "إضاءة الحلقة",
    "Air conditioner": "التكييف", "Signal quality": "جودة الإشارة",
    "Soil moisture": "رطوبة التربة", "Needs water": "محتاجة مياه",
    "Water tank": "خزان المياه", "Grow light": "إضاءة النمو",
    "Door": "الباب", "Tamper": "العبث بالقفل", "Battery": "البطارية",
    "Illuminance": "شدة الإضاءة", "Motion": "الحركة", "Smoke": "الدخان",
    "Remote": "الريموت", "Batteries": "البطاريات", "Consumption": "الاستهلاك والقياسات",
}
# What a hub says a number or an input is ("k").
_ZB_NUMBERS = {
    "lux": "illuminance", "pressure": "pressure", "co2": "co2", "pm25": "pm25",
    "volt": "voltage", "amp": "current", "watt": "power", "hz": "frequency",
    "kwh": "energy",
}
_ZB_INPUTS = {"motion", "contact", "smoke", "leak", "gas", "vibration", "alarm"}
# Every kind that is a yes or a no.
binary_kinds = (*sorted(_ZB_INPUTS), "door", "tamper", "thirsty", "tank")
# One meter of the PZEM board: its key, what it is.
_METER = (
    ("v", "voltage"), ("i", "current"), ("p", "power"), ("va", "apparent_power"),
    ("pf", "power_factor"), ("hz", "frequency"), ("kwh", "energy"),
)


def _list(s: dict, key: str) -> list:
    v = s.get(key)
    return v if isinstance(v, list) else []


def _dicts(s: dict, key: str) -> list[dict]:
    return [x for x in _list(s, key) if isinstance(x, dict)]


def _number(v: Any) -> float | int | None:
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def word(text: str, lang: str = "en") -> str:
    """[text] in the user's language. A number at its end stays."""
    if not lang.startswith("ar"):
        return text
    head, _, n = text.rpartition(" ")
    if n.isdigit() and head in _ARABIC:
        return f"{_ARABIC[head]} {n}"
    return _ARABIC.get(text, text)


def power_names(s: dict) -> dict[str, tuple[str, str | None]]:
    """name -> (kind, socket number) on a board that measures power. On any other,
    "Power" is only what somebody called an analog input."""
    out = {}
    for x in _dicts(s, "sensors"):
        name = str(x.get("name") or "").strip()
        if x.get("type") == "analog" and (m := _BY_NAME.match(name)):
            kind = m[1].lower()
            out[name] = ("temperature" if kind == "temp" else kind, m[2])
    return out if {"voltage", "current", "power"} <= {k for k, _ in out.values()} else {}


def is_hub(s: dict) -> bool:
    """Does this report list the devices behind a Zigbee hub."""
    return isinstance(s.get("zb"), dict) and isinstance(s["zb"].get("dv"), list)


def zigbee_devices(s: dict) -> dict[str, dict]:
    """The devices behind a hub, by address. Empty for any other board."""
    if not is_hub(s):
        return {}
    return {str(d["a"]): d for d in _dicts(s["zb"], "dv") if d.get("a")}


def pretty_button_name(raw: str) -> str:
    """Mirrors the firmware's own prettyBtn() (atgenx_halo.ino) so a learned
    key reads the same everywhere: "__ac_<id>_temp_24" -> "AC 24°", etc. A
    plain name the app sent directly (no "__type_id_key" shape) passes
    through unchanged."""
    if not raw.startswith("__"):
        return raw
    s = raw[2:]
    if "_" not in s:
        return raw
    t, rest = s.split("_", 1)
    if "_" not in rest:
        return raw
    key = rest.split("_", 1)[1]
    tl = {"ac": "AC", "rc": "Receiver", "tv": "TV"}.get(t, "Remote")
    if key.startswith("num_"):
        kl = key[4:]
    elif key.startswith("temp_"):
        kl = f"{key[5:]}°"
    elif key.startswith("mode_"):
        kl = key[5:]
    elif key.startswith("fan_"):
        kl = f"Fan {key[4:]}"
    else:
        kl = {
            "power": "Power", "power_off": "Power Off", "source": "Source",
            "mute": "Mute", "vol_up": "Vol +", "vol_dn": "Vol -",
            "ch_up": "Ch +", "ch_dn": "Ch -", "ok": "OK", "up": "Up",
            "down": "Down", "left": "Left", "right": "Right", "menu": "Menu",
            "home": "Home", "back": "Back", "exit": "Exit",
        }.get(key, key)
    return f"{tl} {kl}"


def build(serial: str, s: dict, lang: str = "en") -> list[dict]:
    """Every endpoint in a normalized state report."""
    w = lambda text: word(text, lang)  # noqa: E731
    of = " - " if lang.startswith("ar") else " "  # between a name and what is measured
    out: list[dict] = []

    def add(tail: str, kind: str, name: str | None, **more: Any) -> None:
        out.append({"id": f"{serial}:{tail}", "serial": serial, "kind": kind,
                    "name": name, **more})

    # ── what a hub knows about the device behind each number ────────────────
    devices = zigbee_devices(s)
    relay_dev: dict[int, str] = {}
    light_dev: dict[int, str] = {}
    sensor_dev: dict[int, tuple[str, dict]] = {}
    for addr, d in devices.items():
        for i in _list(d, "c"):
            relay_dev[i] = addr
        for x in _dicts(d, "l"):
            light_dev[x.get("i")] = addr
        for x in _dicts(d, "s"):
            sensor_dev[x.get("i")] = (addr, x)

    # ── relays (states[] is indexed by relay ordinal) ────────────────────────
    names = _list(s, "names")
    for i, on in enumerate(_list(s, "states")):
        if is_hub(s) and i not in relay_dev:
            continue  # a hole in a hub's numbering, not a switch
        add(f"r{i}", "switch", (names[i] if i < len(names) and names[i] else w(f"Switch {i + 1}")),
            relay_index=i, on=on is True, src="states", dev=relay_dev.get(i))

    # ── lights, fans, covers ─────────────────────────────────────────────────
    for d in _dicts(s, "dimmers"):
        i = d.get("index")
        add(f"dim{i}", "light", d.get("name") or w(f"Light {i}"), chan_index=i,
            on=(d.get("value") or 0) > 0, brightness=d.get("value") or 0,
            src="dimmers", dev=light_dev.get(i))
    for d in _dicts(s, "fans"):
        i = d.get("index")
        add(f"fan{i}", "fan", d.get("name") or w(f"Fan {i}"), chan_index=i,
            speed=d.get("value") or 0, src="fans", dev=light_dev.get(i))
    for r in _dicts(s, "rgbs"):
        i = r.get("index")
        color = r.get("color")
        color = [int(c or 0) for c in color[:3]] if isinstance(color, list) and len(color) >= 3 else [0, 0, 0]
        add(f"rgb{i}", "color", r.get("name") or f"RGB {i}", chan_index=i,
            on=sum(color) > 0, rgb=color, src="rgbs", dev=light_dev.get(i))
    for c in _dicts(s, "shutters"):
        i = c.get("index")
        add(f"sh{i}", "cover", c.get("name") or w(f"Cover {i}"), chan_index=i,
            state=c.get("state") or "stop", position=_number(c.get("position")),
            src="shutters", dev=light_dev.get(i))

    # The light ring of an IR hub: an object under the key others use for a list.
    ring = s.get("ring") if isinstance(s.get("ring"), dict) else s.get("rg")
    if isinstance(ring, dict) and "on" in ring:
        color = ring.get("co") or ring.get("color")
        add("ring", "ring", w("Ring"), on=ring.get("on") is True,
            brightness=ring.get("br", ring.get("brightness")) or 0,
            rgb=color if isinstance(color, list) and len(color) == 3 else [255, 255, 255])

    # ── sensors ──────────────────────────────────────────────────────────────
    measures = power_names(s)
    for x in _dicts(s, "sensors"):
        i = x.get("index")
        dev, info = sensor_dev.get(i, (None, {}))
        # On a hub a sensor carries its device's name, which the device already
        # shows: it is named by what it measures unless the user named it.
        name = info.get("n") if dev else str(x.get("name") or w("Sensor")).strip()
        known = info.get("kn") is not False
        at = {"src": "sensors", "dev": dev}
        kind = x.get("type")
        if kind == "dht":
            both = lambda what: f"{name}{of}{w(what)}" if name else None  # noqa: E731
            if "temp" in x and info.get("k") != "hum":
                add(f"temp{i}", "temperature", both("Temperature"), value=_number(x.get("temp")), **at)
            if "hum" in x and info.get("k") != "temp":
                add(f"hum{i}", "humidity", both("Humidity"), value=_number(x.get("hum")), **at)
        elif kind == "analog":
            what, socket = measures.get(name, (None, None))
            if dev:
                what = _ZB_NUMBERS.get(info.get("k"))
            elif what:
                name = w(name)
            add(f"an{i}", what or "analog", name or (None if what else x.get("name") or w("Sensor")),
                value=_number(x.get("value")) if known else None, socket=socket, **at)
        elif kind == "digital":
            what = info.get("k") if info.get("k") in _ZB_INPUTS else "contact"
            add(f"dig{i}", what, name,
                detected=(x.get("value") in (True, 1)) if known else None, **at)

    for addr, d in devices.items():
        short = addr.replace(":", "").lower()
        if _number(d.get("bt")) is not None:
            add(f"zb{short}:battery", "battery", None, value=d["bt"], dev=addr)
        if _number(d.get("lq")) is not None:
            add(f"zb{short}:lqi", "signal_quality", w("Signal quality"),
                value=round(d["lq"] * 100 / 255), dev=addr)

    # ── the meter board: a row for each meter on its bus ────────────────────
    key = "meters" if isinstance(s.get("meters"), list) else "mt"
    meters = _dicts(s, key)
    for m in meters:
        name = m.get("name") or w(f"Meter {m.get('addr')}")
        for k, kind in _METER:
            add(f"mt{m.get('addr')}{k}", kind, f"{name}{of}{w(kind.replace('_', ' ').capitalize())}",
                value=_number(m.get(k)), src=key, meter=name)

    # ── a door lock. Only a lock has a door: "lk" is something else elsewhere ─
    if isinstance(s.get("lk"), bool) and "dr" in s:
        add("lock", "lock", "", locked=s["lk"])
        add("door", "door", None, detected=s.get("dr") is True)
        if "tm" in s:
            add("tamper", "tamper", None, detected=s.get("tm") is True)
        if (_number(s.get("bt")) or -1) >= 0:
            add("battery", "battery", None, value=s["bt"])

    # ── the planter ──────────────────────────────────────────────────────────
    if s.get("t") == "planter":
        if "soil" in s:
            add("soil", "moisture", w("Soil moisture"), value=_number(s["soil"]))
        if "thirsty" in s:
            add("thirsty", "thirsty", w("Needs water"), detected=(_number(s["thirsty"]) or 0) > 0)
        if "temp" in s:
            add("temp", "temperature", None, value=_number(s["temp"]))
        if "hum" in s:
            add("hum", "humidity", None, value=_number(s["hum"]))
        if "lux" in s:
            lux = _number(s["lux"])
            add("lux", "illuminance", None, value=lux if lux is None or lux >= 0 else None)
        if "floatWet" in s:
            add("tank", "tank", w("Water tank"), detected=s["floatWet"] is True)
        if "lightDuty" in s:
            add("lightduty", "percent", w("Grow light"), value=_number(s["lightDuty"]))

    # ── learned IR/RF keys, and the air conditioner made of some of them ────
    keys = [b["name"] for b in _dicts(s, "buttons") if b.get("name")]
    for raw in keys:
        add(f"btn:{raw}", "button", pretty_button_name(raw), send_name=raw, src="buttons")
    ac = s.get("ac")
    if isinstance(ac, dict):
        learned = [k.split("_", 4)[-1] for k in keys if k.startswith("__ac_")]
        temps = [int(k[5:]) for k in learned if k.startswith("temp_") and k[5:].isdigit()]
        if learned:
            add("ac", "climate", w("Air conditioner"), power=ac.get("power") is True,
                mode=ac.get("mode") or "cool", temp=_number(ac.get("temp")) or 24,
                fan=ac.get("fan") or "auto", learned=learned,
                min=min(temps, default=16), max=max(temps, default=30))

    # ── the unit itself ──────────────────────────────────────────────────────
    if _number(s.get("rs")) is not None:
        add("rssi", "rssi", None, value=s["rs"])
    return out
