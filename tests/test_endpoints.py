"""Run with: python -m unittest discover tests"""

import importlib.util
import pathlib
import sys
import unittest

_dir = pathlib.Path(__file__).parent.parent / "custom_components" / "atsmart"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, _dir / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


endpoints, protocol = _load("endpoints"), _load("protocol")


def build(state):
    return {e["id"][2:]: e for e in endpoints.build("S", protocol.normalize(state))}


class Build(unittest.TestCase):
    def test_board(self):
        e = build({
            "st": [True, False], "nm": ["Lamp", ""],
            "dm": [{"i": 4, "n": "Spot", "v": 30}], "fn": [{"i": 5, "n": "Fan", "v": 0}],
            "sh": [{"i": 2, "n": "Blind", "s": "open"}],
            "rg": [{"i": 1, "n": "Strip", "co": [1, 2, 3]}],
            "sn": [{"i": 7, "t": "dht", "n": "Room", "tp": 21, "hm": 40},
                   {"i": 8, "t": "analog", "n": "Power", "v": 12.5},
                   {"i": 9, "t": "digital", "n": "Gate", "v": 1}],
            "rs": -60,
        })
        self.assertEqual({k: v["kind"] for k, v in e.items()}, {
            "r0": "switch", "r1": "switch", "dim4": "light", "fan5": "fan", "sh2": "cover",
            "rgb1": "color", "temp7": "temperature", "hum7": "humidity", "an8": "analog",
            "dig9": "contact", "rssi": "rssi",
        })
        self.assertEqual(e["r1"]["name"], "Switch 2")
        self.assertIsNone(e["sh2"]["position"])
        self.assertTrue(e["dig9"]["detected"])

    def test_hub(self):
        e = build({
            "st": [False, True, False], "nm": ["", "Hall", ""], "lk": True,
            "sh": [{"i": 1017, "n": "Curtain", "s": "stop", "p": 40}],
            "sn": [{"i": 1, "t": "digital", "n": "Smoke", "v": False},
                   {"i": 2, "t": "dht", "n": "Room", "tp": 21.5}],
            "zb": {"dv": [
                {"a": "0xA", "n": "Wall", "c": [1], "on": True, "lq": 255},
                {"a": "0xB", "n": "Smoke", "bt": 90, "s": [{"i": 1, "k": "smoke", "kn": False}]},
                {"a": "0xC", "n": "Curtain", "l": [{"i": 1017, "k": "cover"}]},
                {"a": "0xD", "n": "Room", "s": [{"i": 2, "k": "temp"}]},
            ]},
        })
        self.assertNotIn("r0", e)  # a hole in its numbering
        self.assertEqual(e["r1"]["dev"], "0xA")
        self.assertEqual(e["dig1"]["kind"], "smoke")
        self.assertIsNone(e["dig1"]["detected"])  # it has not said yet
        self.assertIsNone(e["dig1"]["name"])
        self.assertEqual((e["sh1017"]["position"], e["sh1017"]["dev"]), (40, "0xC"))
        self.assertIn("temp2", e)
        self.assertNotIn("hum2", e)
        self.assertEqual(e["zb0xb:battery"]["value"], 90)
        self.assertEqual(e["zb0xa:lqi"]["value"], 100)
        self.assertNotIn("lock", e)  # "lk" on a hub is something else

    def test_lock(self):
        e = build({"t": "lock", "lk": True, "dr": False, "bt": 80, "tm": False})
        self.assertEqual(set(e), {"lock", "door", "battery", "tamper"})
        self.assertTrue(e["lock"]["locked"])

    def test_ir_hub(self):
        ac = {"power": True, "mode": "cool", "temp": 22, "fan": "low"}
        self.assertNotIn("ac", build({"ac": ac, "bn": [{"n": "TV Power"}]}))
        e = build({
            "ac": ac, "rg": {"on": True, "br": 100, "co": [255, 0, 0]},
            "bn": [{"n": "__ac_1_temp_18"}, {"n": "__ac_1_temp_26"}, {"n": "__ac_1_mode_cool"}],
        })
        self.assertEqual((e["ac"]["min"], e["ac"]["max"]), (18, 26))
        self.assertEqual(e["btn:__ac_1_temp_18"]["name"], "AC 18°")
        self.assertEqual((e["ring"]["brightness"], e["ring"]["rgb"]), (100, [255, 0, 0]))

    def test_meters_and_planter(self):
        e = build({"mt": [{"addr": 1, "name": "Main", "v": 220, "kwh": 5.5}]})
        self.assertEqual(e["mt1kwh"]["kind"], "energy")
        self.assertEqual(e["mt1v"]["name"], "Main Voltage")
        self.assertEqual(build({"mt": True}), {})
        e = build({"t": "planter", "soil": 30, "lux": -1, "thirsty": 2, "floatWet": True})
        self.assertIsNone(e["lux"]["value"])
        self.assertTrue(e["thirsty"]["detected"])

    def test_power_strip(self):
        names = ("Voltage", "Total Power", "Power 1", "Current 2", "Energy 1", "Temp 1", "Knob")
        state = {"sn": [{"i": i, "t": "analog", "n": n, "v": 1} for i, n in enumerate(names)]}
        e = build(state)
        self.assertEqual([x["kind"] for x in e.values()], [
            "voltage", "power", "power", "current", "energy", "temperature", "analog"])
        self.assertEqual([x["socket"] for x in e.values()], [None, None, "1", "2", "1", "1", None])
        ar = endpoints.build("S", protocol.normalize(state), "ar-EG")
        self.assertEqual([x["name"] for x in ar][1:3], ["إجمالي الاستهلاك", "الاستهلاك 1"])

    def test_nonsense(self):
        self.assertEqual(build({"st": None, "dm": [None], "sn": "x", "zb": 1, "ac": 3}), {})


if __name__ == "__main__":
    sys.exit(unittest.main())
