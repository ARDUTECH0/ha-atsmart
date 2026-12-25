"""Run with: python -m unittest discover tests"""

import hashlib
import hmac
import importlib.util
import json
import pathlib
import unittest

_path = (pathlib.Path(__file__).parent.parent
         / "custom_components" / "atsmart" / "protocol.py")
_spec = importlib.util.spec_from_file_location("protocol", _path)
protocol = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(protocol)


class Normalize(unittest.TestCase):
    def test_short_keys(self):
        s = protocol.normalize({
            "pj": "Hall", "bd": "ESP32", "st": [True, False], "nm": ["A", "B"],
            "dm": [{"i": 4, "n": "Lamp", "v": 30}],
            "sh": [{"i": 2, "n": "Blind", "s": "open"}],
            "rg": [{"i": 1, "n": "Strip", "co": [1, 2, 3]}],
            "sn": [{"i": 7, "t": "dht", "n": "Room", "tp": 21, "hm": 40}],
            "bn": [{"n": "TV Power", "pr": "NEC"}],
        })
        self.assertEqual(s["project"], "Hall")
        self.assertEqual(s["states"], [True, False])
        self.assertEqual(s["dimmers"][0]["value"], 30)
        self.assertEqual(s["shutters"][0]["state"], "open")
        self.assertEqual(s["rgbs"][0]["color"], [1, 2, 3])
        self.assertEqual(s["sensors"][0]["temp"], 21)
        self.assertEqual(s["buttons"][0]["name"], "TV Power")

    def test_status(self):
        self.assertEqual(protocol.normalize({"d": "X", "s": "online"})["status"], "online")

    def test_long_keys_stay(self):
        old = {"project": "Hall", "states": [True],
               "dimmers": [{"index": 1, "name": "L", "value": 5}]}
        self.assertEqual(protocol.normalize(old), old)

    def test_the_light_ring_is_not_a_colour_channel(self):
        self.assertNotIn("rgbs", protocol.normalize({"rg": {"on": True}}))


class Sign(unittest.TestCase):
    def test_only_units_that_ask(self):
        s = protocol.Signer("secret")
        s.note("A", {"fw": "1"}, lan=True)
        s.note("B", {"sg": 1}, lan=False)
        self.assertFalse(s.signs("A"))
        self.assertTrue(s.signs("B"))

    def test_envelope(self):
        s = protocol.Signer("secret")
        s.note("B", {"sg": 1, "nc": 9}, lan=True)
        e = s.sign("B", {"relays": {"0": True}, "name": "صالة"})
        self.assertEqual(
            e["sig"],
            hmac.new(b"secret", e["body"].encode(), hashlib.sha256).hexdigest())
        body = json.loads(e["body"])
        self.assertEqual((body["to"], body["nc"]), ("B", 9))
        self.assertEqual(body["relays"], {"0": True})
        again = json.loads(s.sign("B", {})["body"])
        self.assertGreater(again["ts"], body["ts"])

    def test_the_start_number_comes_from_the_lan_only(self):
        s = protocol.Signer("secret")
        s.note("B", {"sg": 1, "nc": 9}, lan=False)
        self.assertNotIn("nc", json.loads(s.sign("B", {})["body"]))


class Lan(unittest.TestCase):
    def test_only_home_addresses(self):
        for good in ("192.168.1.20", "10.0.0.5", "172.16.4.4"):
            self.assertTrue(protocol.is_lan_address(good), good)
        for bad in ("8.8.8.8", "127.0.0.1", "192.168.1.20:80", "a.local", "", None, 5):
            self.assertFalse(protocol.is_lan_address(bad), bad)


if __name__ == "__main__":
    unittest.main()
