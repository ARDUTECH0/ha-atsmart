"""What each kind of unit looks like in Home Assistant, and what it is sent."""

from datetime import timedelta

import yaml
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

BOARD = {
    "pj": "Hall", "bd": "ESP32", "fw": "1.0", "st": [True, False], "nm": ["Lamp", "Spot"],
    "dm": [{"i": 4, "n": "Dim", "v": 30}], "fn": [{"i": 5, "n": "Fan", "v": 60}],
    "sh": [{"i": 2, "n": "Blind", "s": "stop"}],
    "rg": [{"i": 1, "n": "Strip", "co": [100, 0, 0]}],
    "sn": [{"i": 8 + i, "t": "analog", "n": n, "v": 12.5} for i, n in enumerate(
        ("Energy", "Voltage", "Current 1", "Power 1", "Power 2"))],
}
HUB = {
    "pj": "Home hub", "st": [False, True], "nm": ["", "Wall"], "lk": True,
    "sh": [{"i": 1017, "n": "Curtain", "s": "stop", "p": 40}],
    "sn": [{"i": 1, "t": "digital", "n": "Kitchen smoke", "v": False},
           {"i": 2, "t": "dht", "n": "Room", "tp": 21.5, "hm": 50}],
    "zb": {"dv": [
        {"a": "0xA", "n": "Wall", "c": [1], "on": True, "lq": 200},
        {"a": "0xB", "n": "Kitchen smoke", "bt": 90, "s": [{"i": 1, "k": "smoke"}]},
        {"a": "0xC", "n": "Curtain", "l": [{"i": 1017, "k": "cover"}]},
        {"a": "0xD", "n": "Room", "bt": 70, "s": [{"i": 2, "k": "climate"}]},
    ]},
}


def by_id(hass, account, unique_id):
    for e in er.async_entries_for_config_entry(er.async_get(hass), account.entry.entry_id):
        if e.unique_id == unique_id:
            return e.entity_id
    raise AssertionError(f"no entity for {unique_id}")


async def test_board(hass, account):
    await account.says("S", BOARD)
    get = lambda i: hass.states.get(by_id(hass, account, i))
    assert get("S:r0").state == "on"
    assert get("S:r0").name == "Hall Lamp"
    assert get("S:an8").attributes["unit_of_measurement"] == "kWh"
    assert get("S:an8").attributes["state_class"] == "total_increasing"

    assert await account.call("switch.turn_off", by_id(hass, account, "S:r0")) == [{"relays": {"0": False}}]
    assert get("S:r0").state == "off"

    dim = by_id(hass, account, "S:dim4")
    assert await account.call("light.turn_off", dim) == [{"dim": {"4": 0}}]
    assert await account.call("light.turn_on", dim) == [{"dim": {"4": 30}}]
    assert await account.call("light.turn_on", dim, brightness=255) == [{"dim": {"4": 100}}]

    fan = by_id(hass, account, "S:fan5")
    assert fan.startswith("fan.")
    assert hass.states.get(fan).attributes["percentage"] == 60
    assert await account.call("fan.turn_off", fan) == [{"fan": {"5": 0}}]
    assert await account.call("fan.turn_on", fan) == [{"fan": {"5": 60}}]
    assert await account.call("fan.set_percentage", fan, percentage=33) == [{"fan": {"5": 33}}]

    rgb = by_id(hass, account, "S:rgb1")
    assert get("S:rgb1").attributes["brightness"] == 100
    assert await account.call("light.turn_on", rgb, brightness=200) == [{"rgb": {"1": [200, 0, 0]}}]
    assert await account.call("light.turn_on", rgb, rgb_color=[0, 0, 255]) == [{"rgb": {"1": [0, 0, 200]}}]
    assert await account.call("light.turn_off", rgb) == [{"rgb": {"1": [0, 0, 0]}}]
    assert await account.call("light.turn_on", rgb) == [{"rgb": {"1": [0, 0, 200]}}]


async def test_comes_back_to_the_level_set_elsewhere(hass, account):
    await account.says("S", BOARD)
    await account.says("S", {"dm": [{"i": 4, "n": "Dim", "v": 80}]})
    await account.says("S", {"dm": [{"i": 4, "n": "Dim", "v": 0}]})
    dim = by_id(hass, account, "S:dim4")
    assert await account.call("light.turn_on", dim) == [{"dim": {"4": 80}}]


async def test_curtains(hass, account):
    await account.says("S", BOARD)
    blind = by_id(hass, account, "S:sh2")
    assert hass.states.get(blind).state == "unknown"
    assert await account.call("cover.open_cover", blind) == [{"shutter": {"2": "open"}}]
    assert hass.states.get(blind).state == "open"  # not "opening" for ever
    assert hass.states.get(blind).attributes.get("assumed_state") is True

    await account.says("H", HUB)
    curtain = by_id(hass, account, "H:sh1017")
    assert hass.states.get(curtain).attributes["current_position"] == 40
    assert await account.call("cover.set_cover_position", curtain, position=70) == [{"shutter": {"1017": 70}}]
    assert hass.states.get(curtain).state == "opening"
    await account.says("H", {**HUB, "sh": [{"i": 1017, "n": "Curtain", "s": "stop", "p": 70}]})
    assert hass.states.get(curtain).state == "open"
    await account.says("H", {**HUB, "sh": [{"i": 1017, "n": "Curtain", "s": "stop", "p": 0}]})
    assert hass.states.get(curtain).state == "closed"
    assert await account.call("cover.stop_cover", curtain) == [{"shutter": {"1017": "stop"}}]


async def test_hub_devices(hass, account):
    await account.says("H", HUB)
    devices = dr.async_get(hass)
    by_key = {
        key: d for d in dr.async_entries_for_config_entry(devices, account.entry.entry_id)
        for _, key in d.identifiers
    }
    hub, smoke = by_key["H"], by_key["H:0xB"]
    assert smoke.via_device_id == hub.id and smoke.name == "Kitchen smoke"
    entity = by_id(hass, account, "H:dig1")
    assert hass.states.get(entity).attributes["device_class"] == "smoke"
    assert hass.states.get(by_id(hass, account, "H:r1")).name == "Wall"
    assert hass.states.get(by_id(hass, account, "H:temp2")).name == "Room Temperature"

    await account.says("H", {k: v for k, v in HUB.items() if k != "zb"})
    assert "H:r0" not in account.hub.endpoints

    # One that dropped off the network, then one that was taken out of it.
    off = [{**d, "on": False} if d["a"] == "0xB" else d for d in HUB["zb"]["dv"]]
    await account.says("H", {**HUB, "zb": {"dv": off}})
    assert hass.states.get(entity).state == "unavailable"
    assert hass.states.get(by_id(hass, account, "H:r1")).state == "on"
    from custom_components.atsmart import async_remove_config_entry_device as remove
    assert not await remove(hass, account.entry, smoke)
    await account.says("H", {**HUB, "sn": HUB["sn"][1:],
                             "zb": {"dv": [d for d in HUB["zb"]["dv"] if d["a"] != "0xB"]}})
    assert hass.states.get(entity).state == "unavailable"
    assert await remove(hass, account.entry, smoke)
    devices.async_remove_device(smoke.id)
    await hass.async_block_till_done()
    assert hass.states.get(entity) is None
    await account.says("H", HUB)  # paired again
    assert hass.states.get(by_id(hass, account, "H:dig1")).state == "off"


async def test_lock_waits_for_its_word(hass, account):
    state = {"t": "lock", "pj": "Front door", "lk": True, "dr": False, "bt": 80, "tm": False}
    await account.says("L", state)
    lock = by_id(hass, account, "L:lock")
    assert (hass.states.get(lock).state, hass.states.get(lock).name) == ("locked", "Front door")
    assert await account.call("lock.unlock", lock) == [{"lock": False}]
    assert hass.states.get(lock).state == "unlocking"
    await account.says("L", {**state, "lk": False})
    assert hass.states.get(lock).state == "unlocked"
    assert hass.states.get(by_id(hass, account, "L:door")).state == "off"


async def test_air_conditioner_and_ring(hass, account):
    keys = ("power", "temp_18", "temp_26", "mode_cool", "mode_fan", "fan_low", "fan_high")
    state = {"pj": "IR", "bn": [{"n": f"__ac_1_{k}"} for k in keys] + [{"n": "TV"}],
             "ac": {"power": False, "mode": "cool", "temp": 22, "fan": "low"},
             "rg": {"on": False, "br": 100, "co": [255, 0, 0]}}
    await account.says("I", state)
    ac = by_id(hass, account, "I:ac")
    a = hass.states.get(ac)
    assert a.state == "off"
    assert a.attributes["hvac_modes"] == ["off", "cool", "fan_only"]
    assert (a.attributes["min_temp"], a.attributes["max_temp"]) == (18, 26)
    assert await account.call("climate.set_hvac_mode", ac, hvac_mode="fan_only") == [
        {"ac": {"power": True}}, {"ac": {"mode": "fan"}}]
    assert await account.call("climate.set_temperature", ac, temperature=24) == [{"ac": {"temp": 24}}]
    assert await account.call("climate.set_fan_mode", ac, fan_mode="high") == [{"ac": {"fan": "high"}}]
    assert await account.call("climate.turn_off", ac) == [{"ac": {"power": False}}]
    ring = by_id(hass, account, "I:ring")
    assert await account.call("light.turn_on", ring, rgb_color=[0, 9, 255]) == [
        {"ring": {"on": True, "color": [0, 9, 255]}}]
    assert await account.call("button.press", by_id(hass, account, "I:btn:TV")) == [{"send": "TV"}]


async def test_online(hass, account):
    await account.status("S", "offline")
    await account.says("S", BOARD, kept=True)  # the broker's copy, not the unit
    lamp = by_id(hass, account, "S:r0")
    assert hass.states.get(lamp).state == "unavailable"
    await account.says("S", BOARD)
    assert hass.states.get(lamp).state == "on"
    account.hub._set_cloud(False)
    assert hass.states.get(lamp).state == "unavailable"
    account.hub._set_cloud(True)
    assert hass.states.get(lamp).state == "on"
    await account.says("S", {"st": [True]})
    assert hass.states.get(by_id(hass, account, "S:r1")).state == "unavailable"
    assert hass.states.get(by_id(hass, account, "S:dim4")).state == "on"


async def test_every_unit_of_measure(hass, account):
    """Home Assistant refuses a unit that doesn't fit what is measured."""
    kinds = ("lux", "pressure", "co2", "pm25", "volt", "amp", "watt", "hz", "kwh")
    await account.says("H", {
        "pj": "Hub", "rs": -60,
        "sn": [{"i": i, "t": "analog", "n": "M", "v": 5} for i in range(len(kinds))],
        "zb": {"dv": [{"a": "0xE", "n": "M", "s": [{"i": i, "k": k} for i, k in enumerate(kinds)]}]},
    })
    for i in range(len(kinds)):
        state = hass.states.get(by_id(hass, account, f"H:an{i}"))
        assert float(state.state) == 5 and state.attributes["unit_of_measurement"]
    await account.says("P", {"mt": [{"addr": 1, "name": "Main", "v": 220, "i": 1, "p": 200,
                                     "va": 220, "pf": 0.9, "hz": 50, "kwh": 3}]})
    assert hass.states.get(by_id(hass, account, "P:mt1pf")).state == "0.9"
    await account.says("T", {"t": "planter", "soil": 30, "lux": -1, "thirsty": 2, "temp": 20,
                             "hum": 40, "floatWet": True, "lightDuty": 10})
    assert hass.states.get(by_id(hass, account, "T:lux")).state == "unknown"
    assert hass.states.get(by_id(hass, account, "T:thirsty")).state == "on"


async def test_old_fan_light_goes(hass, account):
    registry = er.async_get(hass)
    old = registry.async_get_or_create("light", "atsmart", "S:dim5", config_entry=account.entry)
    dim = registry.async_get_or_create("light", "atsmart", "S:dim4", config_entry=account.entry)
    await account.says("S", BOARD)
    assert registry.async_get(old.entity_id) is None
    assert registry.async_get(dim.entity_id)


async def test_dashboard(hass, account):
    await account.says("S", BOARD)
    await account.says("H", HUB)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=30))
    await hass.async_block_till_done(wait_background_tasks=True)
    text = account.file.read_text(encoding="utf-8")
    hall, hub = yaml.safe_load(text)["views"][0]["sections"]
    assert hall["cards"][0]["heading"] == "Hall"
    assert hall["cards"][1]["features"] == [{"type": "cover-open-close"}]
    cards = hall["cards"]
    lamp = next(i for i, c in enumerate(cards) if c.get("heading") == "Lamp")
    assert [b["entity"] for b in cards[lamp]["badges"]] == ["sensor.hall_current_1"]
    assert [c["entity"] for c in cards[lamp + 1:lamp + 3]] == ["switch.hall_lamp", "sensor.hall_power_1"]
    assert sum(c.get("entity") == "switch.hall_lamp" for c in cards) == 1
    assert [c.get("name", c.get("heading")) for c in hub["cards"]] == [
        "Home hub", "Curtain", "Wall", "Kitchen smoke", "Room", "Temperature", "Humidity",
        "Batteries", "Kitchen smoke", "Room"]
    for c in hall["cards"] + hub["cards"]:
        assert "entity" not in c or hass.states.get(c["entity"])
