"""Tests inside a real Home Assistant. They need Linux (or WSL) and
pytest-homeassistant-custom-component. From the root of this repository:
    python -m pytest tests/ha
"""

import pathlib
import sys
from unittest.mock import MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

ROOT = pathlib.Path(__file__).parent.parent.parent
sys.path.insert(0, str(ROOT))

import custom_components  # noqa: E402

# The test package brings a "custom_components" of its own: add ours to it.
if str(ROOT / "custom_components") not in list(custom_components.__path__):
    custom_components.__path__ = [
        str(ROOT / "custom_components"), *custom_components.__path__
    ]


class Account:
    """An account whose units are played by the test."""

    def __init__(self, hass, entry, client):
        self.hass, self.entry, self.client = hass, entry, client

    @property
    def hub(self):
        return self.hass.data["atsmart"][self.entry.entry_id]

    async def says(self, serial, data, **how):
        self.hub._process(serial, "state", data, **how)
        await self.hass.async_block_till_done()

    async def status(self, serial, word):
        self.hub._process(serial, "status", {"s": word})
        await self.hass.async_block_till_done()

    async def call(self, service, entity_id, **data):
        domain, name = service.split(".")
        self.client.publish.reset_mock()
        await self.hass.services.async_call(
            domain, name, {"entity_id": entity_id, **data}, blocking=True
        )
        await self.hass.async_block_till_done()
        return self.sent()

    def sent(self):
        import json

        out = []
        for c in self.client.publish.call_args_list:
            d = json.loads(c.args[1])
            d.pop("owner"), d.pop("cid")
            out.append(d)
        return out


@pytest.fixture
def mock_bluetooth_adapters():
    """No Bluetooth here, and the stand-in for it breaks on some versions."""


@pytest.fixture
async def account(hass, enable_custom_integrations, tmp_path):
    entry = MockConfigEntry(domain="atsmart", title="Test", data={
        "uid": "U" * 28, "mqtt_host": "broker.invalid", "mqtt_port": 1883,
        "mqtt_user": "u", "mqtt_pass": "p", "local_control": False,
    })
    entry.add_to_hass(hass)
    client = MagicMock()
    with (
        patch("custom_components.atsmart.hub.mqtt.Client", return_value=client),
        patch("custom_components.atsmart.dashboard.dashboard_file_path",
              return_value=tmp_path / "kush.yaml"),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        a = Account(hass, entry, client)
        a.file = tmp_path / "kush.yaml"
        a.hub._set_cloud(True)
        yield a
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
