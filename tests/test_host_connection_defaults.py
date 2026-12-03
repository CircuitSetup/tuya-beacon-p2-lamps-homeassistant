import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


if importlib.util.find_spec("homeassistant.config_entries") is None:
    raise unittest.SkipTest("Home Assistant Core is required to exercise connection form defaults")

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.data_entry_flow import FlowManagerIndexView


class ConnectionDefaultsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        source = str(Path(__file__).resolve().parents[1] / "homeassistant")
        sys.path.insert(0, source)
        self.addCleanup(sys.path.remove, source)
        self.config_dir = directory.name

    async def defaults(self, options, address, entry=None):
        from custom_components.xlights_beacon import config_flow, supervisor

        flow = config_flow.XlightsBeaconConfigFlow()
        flow.hass = HomeAssistant(self.config_dir)
        flow.hass.config.internal_url = "https://home.example.net"
        flow.context, flow.handler, flow.flow_id = {}, "xlights_beacon", "connection-test"
        with (patch.object(supervisor, "_app_options", return_value=options) as app,
              patch.object(config_flow.network, "async_get_source_ip") as source):
            if isinstance(address, Exception):
                source.side_effect = address
            else:
                source.return_value = address
            form = await flow._connection("user" if entry is None else "reconfigure", None, entry)
            if entry is not None:
                app.assert_not_awaited()
                source.assert_not_awaited()
        fields = FlowManagerIndexView(None)._prepare_result_json(form)["data_schema"]
        return {field["name"]: field["description"]["suggested_value"] for field in fields
                if "suggested_value" in field.get("description", {})}

    async def test_prefers_installed_bridge_port_and_lan_address_without_suggesting_token(self):
        self.assertEqual(await self.defaults({"listen_port": "18199", "api_token": "private-value"}, "192.168.20.14"), {
            "bridge_url": "http://127.0.0.1:18199", "controller_host": "192.168.20.14", "universe": 1,
        })

    async def test_invalid_local_defaults_fall_back_to_the_default_port_and_internal_host(self):
        for port, address in ((0, "127.0.0.1"), (65536, "224.0.0.1"), (True, "169.254.5.6"),
                              (18199.5, "255.255.255.255"), ("bogus", HomeAssistantError("no interfaces"))):
            with self.subTest(port=port, address=address):
                defaults = await self.defaults({"listen_port": port}, address)
                self.assertEqual(defaults["bridge_url"], "http://127.0.0.1:8099")
                self.assertEqual(defaults["controller_host"], "home.example.net")

    async def test_reconfigure_keeps_saved_endpoints(self):
        saved = {"bridge_url": "http://bridge.local:9000", "controller_host": "show.local", "universe": 10}
        self.assertEqual(await self.defaults({}, "192.168.20.14", SimpleNamespace(data=saved)), saved)
