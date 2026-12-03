import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "homeassistant/custom_components/xlights_beacon"))
from receiver import RuntimeReceiver
from migration import migration_plan


class ReceiverTests(unittest.IsolatedAsyncioTestCase):
    async def test_existing_entry_never_starts_another_receiver_even_while_loading(self):
        hass = NS(config_entries=NS(async_entries=lambda _: [NS(data={"dmx": {"sacn": {}}})]), data={})
        factory = Mock()
        router = RuntimeReceiver(hass, None, factory=factory)
        self.assertEqual(await router.async_universes([1]), {})
        one = NS(sacn_universe=1)
        hass.data["dmx"] = {"entry": {"universes": {"u": one}}}
        self.assertEqual(await router.async_universes([1, 2]), {1: one})
        factory.assert_not_called()

    async def test_new_receiver_reuses_socket_for_an_added_universe_and_closes_owned_resources(self):
        proto = Mock()
        proto.setup = AsyncMock()
        proto.add_universe.side_effect = lambda row: NS(sacn_universe=next(iter(row)))
        dormant = NS(last_data=None, stream_task=None)
        transmitted = NS(last_data=bytearray([0, 1]), stream_task=None)
        proto.sacn_server.universes = {1: dormant, 513: transmitted}
        states_at_shutdown = []
        proto.sacn_server.stop_server.side_effect = lambda: states_at_shutdown.append(dict(proto.sacn_server.universes))
        factory = Mock(return_value=proto)
        hass = NS(data={}, config_entries=NS(async_entries=lambda _: []))
        receiver = RuntimeReceiver(hass, None, factory=factory)
        first = (await receiver.async_universes([1]))[1]
        self.assertIs((await receiver.async_universes([1, 513]))[1], first)
        self.assertEqual(await receiver.async_universes([1]), {1: first})
        self.assertEqual(proto.add_universe.call_count, 2)
        self.assertEqual(factory.call_count, 1)
        await receiver.async_close()
        proto.sacn_receiver.transport.close.assert_called_once()
        proto.sacn_server.stop_server.assert_called_once()
        self.assertEqual(states_at_shutdown, [{513: transmitted}])

    async def test_disabled_external_dmx_does_not_claim_the_socket(self):
        proto = Mock()
        proto.setup = AsyncMock()
        proto.add_universe.return_value = NS(sacn_universe=1)
        hass = NS(data={}, config_entries=NS(async_entries=lambda _: [
            NS(data={"dmx": {"sacn": {}}}, disabled_by="user"),
        ]))
        receiver = RuntimeReceiver(hass, None, factory=Mock(return_value=proto))
        self.assertEqual(list(await receiver.async_universes([1])), [1])
        proto.setup.assert_awaited_once()


class MigrationTests(unittest.TestCase):
    def test_preserves_primary_target_and_external_wifi_channel_reservation(self):
        row = {"entity_id": ["light.fixture1", "light.beacon1"], "variables": {"beacon_id": "lamp1", "start_channel": 1}}
        wifi = {"entity_id": ["light.fixture2", "light.front1"], "variables": {"interval_ms": 300}}
        channels = {NSKey(c): NS(dmx_indexes=[i]) for i, c in enumerate(("RED", "GREEN", "BLUE"), 4)}
        fixture = NS(entity_id="light.fixture2", channel_map=channels, _universe=NS(sacn_universe=1))
        hass = NS(data={"dmx": {"entry": {"fixture_entities": [fixture]}},
                        "xlights_beacon_legacy": {"routes": [row, wifi], "universe": 1,
                            "lamps": {"lamp1": {"name": "One", "target": None}}}})
        payload, issues, missing = migration_plan(hass, {"revision": 0, "legacy_targets": [None]})
        self.assertEqual(issues, [])
        self.assertFalse(missing)
        self.assertIsNone(payload["lamps"][0]["target"])
        self.assertEqual(payload["lamps"][0]["start_channel"], 1)
        self.assertEqual(payload["reservations"][0]["start_channel"], 4)
        self.assertEqual(payload["reservations"][0]["width"], 3)
        hass.data["dmx"].clear()
        self.assertTrue(migration_plan(hass, {"revision": 0, "legacy_targets": [None]})[2])
        corrected, _, missing = migration_plan(hass, {"revision": 0, "legacy_targets": [None]},
                                               {"light.fixture2": {"universe": 1, "start_channel": 4}})
        self.assertFalse(missing)
        self.assertEqual(corrected["reservations"], payload["reservations"])

    def test_legacy_light_with_no_show_route_is_imported_unmapped(self):
        hass = NS(data={"xlights_beacon_legacy": {"routes": [], "lamps": {
            "porch": {"name": "Porch", "target": None}}}})
        payload, issues, _ = migration_plan(hass, {"revision": 0, "legacy_targets": [None]})
        self.assertFalse(issues)
        self.assertEqual(payload["lamps"], [{"id": "porch", "name": "Porch",
                                            "transport": "beacon", "target": None, "mapped": False}])


class NSKey:
    def __init__(self, name):
        self.name = name
